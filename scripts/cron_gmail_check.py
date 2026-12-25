#!/usr/bin/env python3
"""Deliver a bounded unread-mail digest from a script-only job."""

import email
import imaplib
import re
import ssl
import sys
from email import policy

from cron_common import hermes_home, read_json, record_failure, settings, state_lock, write_state


IMAP_HOST = "imap.gmail.com"
IMAP_PORT = 993
TIMEOUT = 10
DIGEST_SIZE = 4


def require_ok(response):
    status, data = response
    if status != "OK":
        raise imaplib.IMAP4.error("Mailbox command failed")
    return data


def unread_messages(user, password, state):
    with imaplib.IMAP4_SSL(IMAP_HOST, IMAP_PORT, ssl_context=ssl.create_default_context(),
                          timeout=TIMEOUT) as mailbox:
        require_ok(mailbox.login(user, password))
        require_ok(mailbox.select("INBOX", readonly=True))
        _, validity = mailbox.response("UIDVALIDITY")
        if not validity or not validity[0] or not validity[0].isdigit():
            raise imaplib.IMAP4.error("Missing mailbox UID validity")
        uid_validity = int(validity[0])
        last_uid = 0
        if (user, uid_validity) == (state.get("mailbox"), state.get("uid_validity")):
            last_uid = state.get("last_uid", 0)

        data = require_ok(mailbox.uid("SEARCH", None, "UNSEEN"))
        uids = sorted({int(uid) for uid in (data[0] or b"").split() if int(uid) > last_uid})
        digest = []
        for uid in uids[:DIGEST_SIZE]:
            data = require_ok(mailbox.uid("FETCH", str(uid), "(BODY.PEEK[]<0.262144>)"))
            raw = next((part[1] for part in data if isinstance(part, tuple)), None)
            if raw is not None:
                digest.append(message_summary(raw, password))
            # A message expunged between SEARCH and FETCH yields no literal.
            last_uid = uid
    return digest, {"mailbox": user, "uid_validity": uid_validity, "last_uid": last_uid}


def safe_text(value, length, password):
    text = " ".join(str(value).replace(password, "[redacted]").split())
    # Incoming mail is untrusted chat text. Break mentions and escape markup.
    text = re.sub(r"@(?=everyone\b|here\b|[!&]?[0-9])", "@\u200b", text)
    text = re.sub(r"([\\`*_\[\]()<>~|])", r"\\\1", text)
    # Count UTF-16 units so even an emoji-heavy digest fits in a chat message.
    encoded = text.encode("utf-16-le", errors="replace")
    if len(encoded) <= 2 * length:
        return text
    return encoded[:2 * (length - 1)].decode("utf-16-le", errors="ignore").rstrip("\\") + "…"


def message_summary(raw, password):
    message = email.message_from_bytes(raw, policy=policy.default)
    part = message.get_body(preferencelist=("plain",))
    body = ""
    if part is not None:
        try:
            body = part.get_content(errors="replace")
        except (LookupError, UnicodeError):
            body = (part.get_payload(decode=True) or b"").decode("utf-8", errors="replace")
    sender = safe_text(message.get("From", "unknown"), 95, password)
    subject = safe_text(message.get("Subject", "(no subject)"), 95, password)
    date = safe_text(message.get("Date", "unknown date"), 42, password)
    snippet = safe_text(body, 175, password)
    return f"• {subject}\n  From {sender} · {date}" + (f"\n  {snippet}" if snippet else "")


def check_mail(home, state):
    user, password = settings(home, ("GMAIL_IMAP_USER", "EMAIL_ADDRESS"),
                              ("GMAIL_IMAP_APP_PASSWORD", "EMAIL_PASSWORD"))
    if not user or not password:
        raise ValueError("Missing mailbox credentials")
    try:
        return unread_messages(user, password, state)
    except (imaplib.IMAP4.abort, OSError):
        # A timed-out connection cannot be reused. Retry the entire read once.
        return unread_messages(user, password, state)


def main():
    home = hermes_home()
    path = home / "state" / "gmail_seen_uids.json"
    try:
        with state_lock(path) as locked:
            if not locked:
                return 0
            state = read_json(path)
            try:
                digest, cursor = check_mail(home, state)
            except Exception:
                # Provider exception text can contain account or credential data.
                if record_failure(path, state):
                    print("Mail check failed for three consecutive runs.", file=sys.stderr)
                    return 1
                return 0
            write_state(path, {**cursor, "consecutive_failures": 0})
            if digest:
                print("New unread mail\n" + "\n".join(digest))
    except (OSError, ValueError, TypeError):
        print("Mail check could not use its local state.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
