"""Local configuration and state shared by the script-only jobs."""

import fcntl
import json
import os
import re
import shlex
import tempfile
from contextlib import contextmanager
from pathlib import Path


FAILURE_THRESHOLD = 3


def hermes_home():
    return Path(os.environ.get("HERMES_HOME", "/opt/data"))


def settings(home, *key_groups):
    """Take the first environment value in each group, then try the local file."""
    values = [next((os.environ[key] for key in keys if os.environ.get(key)), None)
              for keys in key_groups]
    if all(values):
        return values

    wanted = {key for keys, value in zip(key_groups, values) if value is None for key in keys}
    file_values = {}
    try:
        with (home / ".env").open(encoding="utf-8") as env_file:
            if os.fstat(env_file.fileno()).st_mode & 0o077:
                raise PermissionError("Credential file must be private")
            for line in env_file:
                key, separator, value = line.strip().removeprefix("export ").partition("=")
                if not separator or key.strip() not in wanted:
                    continue
                value = value.strip()
                if value.startswith(("'", '"')):
                    parts = shlex.split(value, comments=True)
                    value = parts[0] if parts else ""
                else:
                    value = re.split(r"\s+#", value, maxsplit=1)[0]
                file_values[key.strip()] = value
    except FileNotFoundError:
        pass

    return [
        value or next((file_values[key] for key in keys if file_values.get(key)), None)
        for keys, value in zip(key_groups, values)
    ]


def read_json(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    if not isinstance(data, dict):
        raise ValueError("Expected a JSON object")
    return data


@contextmanager
def state_lock(path):
    """An overlapping tick has no work to do while another owns the state."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(path.with_suffix(".lock"), os.O_CREAT | os.O_RDWR, 0o600)
    with os.fdopen(fd, "rb") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        yield True


def write_state(path, data):
    """Replace state atomically. The temporary file is created with mode 0600."""
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, encoding="utf-8",
                                     delete=False) as temporary:
        pending = Path(temporary.name)
        try:
            json.dump(data, temporary)
            temporary.close()
            pending.replace(path)
        finally:
            pending.unlink(missing_ok=True)


def record_failure(path, state):
    failures = state.get("consecutive_failures", 0) + 1
    write_state(path, {**state, "consecutive_failures": failures})
    return failures == FAILURE_THRESHOLD
