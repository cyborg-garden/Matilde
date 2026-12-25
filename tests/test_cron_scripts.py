"""Offline tests for the two script-only cron jobs."""

import importlib
import io
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from pathlib import Path
from unittest.mock import MagicMock
from urllib.error import HTTPError

import pytest


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def cron(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    for name in ("GMAIL_IMAP_USER", "GMAIL_IMAP_APP_PASSWORD", "EMAIL_ADDRESS",
                 "EMAIL_PASSWORD", "DISCORD_BOT_TOKEN", "STALENESS_THREAD_IDS",
                 "STALENESS_CHANNEL_ID"):
        monkeypatch.delenv(name, raising=False)
    env = tmp_path / ".env"
    env.write_text('EMAIL_ADDRESS=example@example.com\nEMAIL_PASSWORD="mail-test-only"\n'
                   'DISCORD_BOT_TOKEN=bot-test-only\n', encoding="utf-8")
    env.chmod(0o600)
    return importlib.import_module("cron_gmail_check"), importlib.import_module("cron_thread_staleness")


def imap(cron, monkeypatch, unread=b"", message=None, validity=b"17"):
    mail, _ = cron
    session = MagicMock()
    session.__enter__.return_value = session
    session.login.return_value = ("OK", [b""])
    session.select.return_value = ("OK", [b""])
    session.response.return_value = ("UIDVALIDITY", [validity])
    session.uid.side_effect = lambda command, *_: (
        ("OK", [unread]) if command == "SEARCH" else ("OK", [(b"literal", message)])
    )
    connect = MagicMock(return_value=session)
    monkeypatch.setattr(mail.imaplib, "IMAP4_SSL", connect)
    return session, connect


def test_empty_inbox_is_silent_and_uses_file_credentials(cron, monkeypatch, capsys):
    mail, _ = cron
    session, _ = imap(cron, monkeypatch)
    assert mail.main() == 0
    assert capsys.readouterr() == ("", "")
    session.login.assert_called_once_with("example@example.com", "mail-test-only")
    session.select.assert_called_once_with("INBOX", readonly=True)
    session.uid.assert_called_once_with("SEARCH", None, "UNSEEN")


def test_digest_decodes_mime_marks_only_delivered_uids_and_handles_uid_reset(
    cron, monkeypatch, tmp_path, capsys,
):
    mail, _ = cron
    message = EmailMessage()
    message["From"] = "Example <example@example.com>"
    message["Subject"] = "Réunion"
    message["Date"] = "Mon, 7 Dec 2026 09:00:00 +0000"
    message.set_content("Plain café.\n\nSecond line. @everyone", cte="quoted-printable")
    message.add_alternative("<p>Ignore this version</p>", subtype="html")
    message.add_attachment("Ignore this attachment", filename="notes.txt")
    session, _ = imap(cron, monkeypatch, b"1 2 3 4 5", message.as_bytes())
    assert mail.main() == 0
    out, err = capsys.readouterr()
    assert not err
    assert out.count("Réunion") == 4
    assert "Plain café. Second line." in out
    assert "example@example.com" in out
    assert "07 Dec 2026" in out
    assert "=C3" not in out and "Ignore this" not in out and "@everyone" not in out
    assert all(call.args[2].startswith("(BODY.PEEK[]") for call in session.uid.call_args_list[1:])
    path = tmp_path / "state" / "gmail_seen_uids.json"
    assert json.loads(path.read_text())["last_uid"] == 4
    assert path.stat().st_mode & 0o777 == 0o600
    assert mail.main() == 0
    assert capsys.readouterr().out.count("Réunion") == 1
    assert mail.main() == 0
    assert capsys.readouterr() == ("", "")
    imap(cron, monkeypatch, b"1", message.as_bytes(), validity=b"18")
    assert mail.main() == 0
    assert capsys.readouterr().out.count("Réunion") == 1


@pytest.mark.parametrize("error", [TimeoutError, OSError, "abort"])
def test_transient_error_reconnects_before_counting_a_failed_tick(cron, monkeypatch, capsys, error):
    mail, _ = cron
    session, connect = imap(cron, monkeypatch)
    exception = mail.imaplib.IMAP4.abort if error == "abort" else error
    connect.side_effect = [exception("private service error"), session]
    assert mail.main() == 0
    assert connect.call_count == 2
    assert capsys.readouterr() == ("", "")


def test_transient_fetch_failure_does_not_advance_cursor_or_deliver_partial_digest(
    cron, monkeypatch, tmp_path, capsys,
):
    mail, _ = cron
    message = EmailMessage()
    message["Subject"] = "Synthetic update"
    message.set_content("First line.")
    session, connect = imap(cron, monkeypatch)
    session.uid.side_effect = [
        ("OK", [b"1 2"]), ("OK", [(b"literal", message.as_bytes())]),
        mail.imaplib.IMAP4.abort("private socket error"), TimeoutError("private socket error"),
    ]
    assert mail.main() == 0
    assert connect.call_count == 2
    assert capsys.readouterr() == ("", "")
    state = tmp_path / "state" / "gmail_seen_uids.json"
    assert json.loads(state.read_text()) == {"consecutive_failures": 1}
    imap(cron, monkeypatch, b"1 2", message.as_bytes())
    assert mail.main() == 0
    assert capsys.readouterr().out.count("Synthetic update") == 2


def test_mail_alerts_once_per_failure_streak_and_recovers(cron, monkeypatch, tmp_path, capsys):
    mail, _ = cron
    _, connect = imap(cron, monkeypatch)
    connect.side_effect = mail.imaplib.IMAP4.abort("private service error")
    assert [mail.main() for _ in range(4)] == [0, 0, 1, 0]
    out, err = capsys.readouterr()
    assert not out
    assert err == "Mail check failed for three consecutive runs.\n"
    assert connect.call_count == 8
    imap(cron, monkeypatch)
    assert mail.main() == 0
    path = tmp_path / "state" / "gmail_seen_uids.json"
    assert json.loads(path.read_text())["consecutive_failures"] == 0
    assert capsys.readouterr() == ("", "")


def response(payload):
    return io.BytesIO(json.dumps(payload).encode())


def test_quiet_rename_uses_latest_human_and_file_config(cron, monkeypatch, tmp_path, capsys):
    _, threads = cron
    config = tmp_path / "state" / "staleness_config.json"
    config.parent.mkdir()
    config.write_text('{"channel_id": "12", "thread_ids": ["34"]}', encoding="utf-8")
    now = datetime.now(timezone.utc)
    title = {"type": 11, "name": "🟢 Project title", "parent_id": "12"}
    responses = [
        title,
        [{"author": {"bot": True}, "timestamp": now.isoformat()},
         {"author": {"bot": False}, "timestamp": (now - timedelta(days=20)).isoformat()}],
        {"type": 11, "name": "🟠 Project title"},
    ]
    opener = MagicMock()
    opener.open.side_effect = [response(payload) for payload in responses]
    monkeypatch.setattr(threads, "build_opener", lambda *_: opener)
    assert threads.main([]) == 0
    assert capsys.readouterr() == ("", "")
    metadata, history, rename = [call.args[0] for call in opener.open.call_args_list]
    assert metadata.full_url.endswith("/channels/34")
    assert history.full_url.endswith("/channels/34/messages?limit=100")
    assert rename.get_method() == "PATCH"
    assert rename.get_header("Authorization") == "Bot bot-test-only"
    assert rename.get_header("User-agent").startswith("DiscordBot (")
    assert json.loads(rename.data) == {"name": "🟠 Project title"}


def test_thread_history_paginates_and_skips_webhooks(cron, monkeypatch, capsys):
    _, threads = cron
    monkeypatch.setenv("STALENESS_THREAD_IDS", "34,34")
    now = datetime.now(timezone.utc)
    request = MagicMock(side_effect=[
        {"type": 12, "name": "🔴 Project title"},
        [{"author": {}, "webhook_id": "7", "id": str(i)} for i in range(100, 0, -1)],
        [{"author": {"id": "8"}, "timestamp": (now - timedelta(days=35)).isoformat()}],
    ])
    monkeypatch.setattr(threads, "api_client", lambda _: request)
    assert threads.main(["--verbose"]) == 0
    assert capsys.readouterr().out == "Updated 0 project thread(s).\n"
    assert request.call_count == 3
    assert request.call_args.args[0].endswith("before=1")


def test_archived_thread_is_left_silent_and_untouched(cron, monkeypatch, capsys):
    _, threads = cron
    monkeypatch.setenv("STALENESS_THREAD_IDS", "34")
    request = MagicMock(return_value={
        "type": 11, "name": "Archived thread", "thread_metadata": {"archived": True},
    })
    monkeypatch.setattr(threads, "api_client", lambda _: request)
    assert threads.main([]) == 0
    request.assert_called_once_with("/channels/34")
    assert capsys.readouterr() == ("", "")


def test_thread_failures_alert_once_and_skip_targets_outside_parent(
    cron, monkeypatch, tmp_path, capsys,
):
    _, threads = cron
    monkeypatch.setenv("STALENESS_THREAD_IDS", "34,56")
    monkeypatch.setenv("STALENESS_CHANNEL_ID", "12")
    request = MagicMock(side_effect=lambda path: (
        {"type": 11, "name": "Project", "parent_id": "99"} if path.endswith("/34")
        else {"type": 11, "name": "Project", "parent_id": "12"}
        if path.endswith("/56") else []
    ))
    monkeypatch.setattr(threads, "api_client", lambda _: request)
    assert [threads.main([]) for _ in range(4)] == [0, 0, 0, 0]
    assert capsys.readouterr() == ("Thread refresh failed for three consecutive runs.\n", "")
    assert all(call.args[0] != "/channels/34/messages?limit=100" for call in request.call_args_list)
    assert all(len(call.args) == 1 for call in request.call_args_list)
    request.side_effect = HTTPError("https://example.com", 429, "private API error", None, None)
    assert threads.main(["--quiet"]) == 0
    assert capsys.readouterr() == ("", "")
    monkeypatch.setenv("STALENESS_THREAD_IDS", "56")
    request.side_effect = [
        {"type": 11, "name": "Project", "parent_id": "12"}, [],
    ]
    assert threads.main([]) == 0
    assert json.loads((tmp_path / "state" / "staleness_run.json").read_text()) == {
        "consecutive_failures": 0,
    }


@pytest.mark.parametrize(("days", "prefix"), [(0, "🟢"), (3, "🟡"), (14, "🟠"), (30, "🔴")])
def test_staleness_thresholds(cron, days, prefix):
    _, threads = cron
    assert threads.status_prefix(timedelta(days=days) - timedelta(microseconds=1)) != prefix or days == 0
    assert threads.status_prefix(timedelta(days=days)) == prefix


def test_setup_installs_and_updates_only_managed_cron_files(tmp_path):
    home = tmp_path / "home"
    source_repo = tmp_path / "package"
    setup_template = (ROOT / "docker" / "instance-setup.sh").read_text(encoding="utf-8")
    assert 'PACKAGE_DIR="{{PACKAGE_DIR}}"' in setup_template
    substitutions = {
        "PACKAGE_DIR": "custom-checkout",
        "PACKAGE_NAME": "Fixture package",
        "GITHUB_ORG": "example",
        "PACKAGE_REPO": "fixture-package",
        "SKILL_NAME": "fixture-skill",
        "PLUGIN_NAME": "fixture-plugin",
    }
    for key, value in substitutions.items():
        setup_template = setup_template.replace("{{" + key + "}}", value)
    setup = tmp_path / "instance-setup.sh"
    setup.write_text(setup_template, encoding="utf-8")
    shutil.copytree(ROOT / "docker", source_repo / "docker")
    shutil.copytree(ROOT / "hermes-skill", source_repo / "hermes-skill")
    (source_repo / "scripts").mkdir()
    for script in (ROOT / "scripts").glob("cron_*.py"):
        shutil.copyfile(script, source_repo / "scripts" / script.name)
    (home / "scripts").mkdir(parents=True)
    (home / "scripts" / "custom.py").write_text("operator-owned\n")
    env = {
        "PATH": os.defpath + os.pathsep + os.environ.get("PATH", ""),
        "HERMES_HOME": str(home),
        "PACKAGE_REPO_URL": str(source_repo),
        "HOME": str(tmp_path),
    }
    git = ["git", "-C", str(source_repo)]
    subprocess.run([*git, "init", "-q"], env=env, check=True, capture_output=True)

    def commit_package():
        subprocess.run([*git, "add", "."], env=env, check=True, capture_output=True)
        subprocess.run([*git, "-c", "user.name=Test", "-c", "user.email=example@example.com",
                        "commit", "-qm", "Package fixture"], env=env, check=True, capture_output=True)

    commit_package()
    for run in range(2):
        subprocess.run(["bash", str(setup)], env=env, check=True, capture_output=True)
        assert (home / "custom-checkout" / ".git").is_dir()
        for source in (source_repo / "scripts").glob("cron_*.py"):
            installed = home / "scripts" / source.name
            assert not installed.is_symlink()
            assert installed.read_bytes() == source.read_bytes()
        if not run:
            with (source_repo / "scripts" / "cron_common.py").open("a") as updated:
                updated.write("\n# New version\n")
            commit_package()
    assert (home / "scripts" / "custom.py").read_text() == "operator-owned\n"
    subprocess.run([sys.executable, str(home / "scripts" / "cron_thread_staleness.py"), "--help"],
                   env=env, check=True, capture_output=True)
