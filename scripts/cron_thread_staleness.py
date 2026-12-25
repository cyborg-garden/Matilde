#!/usr/bin/env python3
"""Refresh status prefixes on explicitly configured project threads."""

import argparse
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from time import monotonic
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from cron_common import hermes_home, read_json, record_failure, settings, state_lock, write_state


API_ROOT = "https://discord.com/api/v10"
USER_AGENT = "DiscordBot (https://github.com/cyborg-garden/Matilde, 1.0)"
PREFIXES = ("🟢", "🟡", "🟠", "🔴")
THREAD_TYPES = (10, 11, 12)
ID_PATTERN = re.compile(r"[1-9][0-9]{0,19}")
PAGE_SIZE = 100


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Keep the authorization header on the fixed API origin.
        return None


def load_targets(home):
    token, raw_threads, channel = settings(home, ("DISCORD_BOT_TOKEN",),
                                           ("STALENESS_THREAD_IDS",), ("STALENESS_CHANNEL_ID",))
    config = read_json(home / "state" / "staleness_config.json")
    threads = raw_threads.split(",") if raw_threads else config.get("thread_ids", [])
    channel = channel or config.get("channel_id")
    if not isinstance(threads, list):
        raise ValueError("Expected a list of thread IDs")
    threads = [str(thread).strip() for thread in threads]
    if any(not ID_PATTERN.fullmatch(thread) for thread in threads):
        raise ValueError("Invalid thread ID")
    if channel is not None and not ID_PATTERN.fullmatch(str(channel)):
        raise ValueError("Invalid parent channel ID")
    if threads and not token:
        raise ValueError("Missing bot credential")
    return token, list(dict.fromkeys(threads)), str(channel) if channel is not None else None


def api_client(token):
    opener = build_opener(NoRedirects())
    deadline = monotonic() + 90

    def request(path, payload=None):
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise TimeoutError("Thread refresh exceeded its time budget")
        headers = {"Authorization": f"Bot {token}", "User-Agent": USER_AGENT}
        data = None
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = Request(API_ROOT + path, data=data, headers=headers,
                          method="GET" if payload is None else "PATCH")
        with opener.open(request, timeout=min(10, remaining)) as response:
            return json.load(response)

    return request


def latest_human_message(request, thread_path):
    before = ""
    while True:
        messages = request(f"{thread_path}/messages?limit={PAGE_SIZE}{before}")
        for message in messages:
            author = message.get("author")
            if author and not (author.get("bot") or author.get("system") or message.get("webhook_id")):
                return datetime.fromisoformat(message["timestamp"].replace("Z", "+00:00"))
        if len(messages) < PAGE_SIZE:
            return None
        cursor = str(messages[-1]["id"])
        if not ID_PATTERN.fullmatch(cursor) or before == f"&before={cursor}":
            raise ValueError("Invalid history cursor")
        before = f"&before={cursor}"


def status_prefix(age):
    for days, prefix in zip((3, 14, 30), PREFIXES):
        if age < timedelta(days=days):
            return prefix
    return PREFIXES[-1]


def refresh_thread(request, thread, parent, now):
    path = f"/channels/{thread}"
    channel = request(path)
    if channel["type"] not in THREAD_TYPES or (parent and channel.get("parent_id") != parent):
        raise ValueError("Configured target is not a thread in the expected channel")
    # Renaming an archived thread would require reopening it.
    if channel.get("thread_metadata", {}).get("archived"):
        return False
    last_message = latest_human_message(request, path)
    if last_message is None:
        return False
    prefix = status_prefix(now - last_message)
    old_title = channel["name"]
    title = re.sub(r"^(?:[🟢🟡🟠🔴]\ufe0f?\s*)+", "", old_title).strip()
    if not title:
        return False
    new_title = f"{prefix} {title}"[:100].rstrip()
    if new_title == old_title:
        return False
    request(path, {"name": new_title})
    return True


def refresh(home):
    token, threads, parent = load_targets(home)
    request = api_client(token)
    now = datetime.now(timezone.utc)
    renamed = 0
    failed = False
    for thread in threads:
        try:
            renamed += refresh_thread(request, thread, parent, now)
        except HTTPError as exc:
            exc.close()
            if exc.code not in (400, 403, 404):
                raise
            failed = True
        except (KeyError, TypeError, ValueError):
            failed = True
    return renamed, failed


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    output = parser.add_mutually_exclusive_group()
    output.add_argument("--quiet", dest="verbose", action="store_false", default=False)
    output.add_argument("--verbose", action="store_true")
    verbose = parser.parse_args(argv).verbose
    home = hermes_home()
    path = home / "state" / "staleness_run.json"
    try:
        with state_lock(path) as locked:
            if not locked:
                return 0
            state = read_json(path)
            try:
                renamed, failed = refresh(home)
            except Exception:
                renamed, failed = 0, True
            if failed:
                if record_failure(path, state):
                    print("Thread refresh failed for three consecutive runs.")
            else:
                write_state(path, {"consecutive_failures": 0})
            if verbose:
                print(f"Updated {renamed} project thread(s)." + (" Some refreshes failed." if failed else ""))
    except (OSError, ValueError, TypeError):
        print("Thread refresh could not use its local state.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
