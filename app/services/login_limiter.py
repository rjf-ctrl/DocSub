import time
from collections import defaultdict

WINDOW_SECONDS = 15 * 60
MAX_FAILURES = 5

_failures: dict[str, list[float]] = defaultdict(list)


def _key(username: str, client_ip: str) -> str:
    return f"{username.strip().lower()}|{client_ip}"


def is_locked(username: str, client_ip: str) -> bool:
    now = time.monotonic()
    keys = (
        _key(username, client_ip),
        f"username:{username.strip().lower()}",
        f"ip:{client_ip}",
    )
    for key in keys:
        recent = [t for t in _failures[key] if now - t < WINDOW_SECONDS]
        _failures[key] = recent
        if len(recent) >= MAX_FAILURES:
            return True
    return False


def record_failure(username: str, client_ip: str) -> None:
    now = time.monotonic()
    keys = (
        _key(username, client_ip),
        f"username:{username.strip().lower()}",
        f"ip:{client_ip}",
    )
    for key in keys:
        recent = [t for t in _failures[key] if now - t < WINDOW_SECONDS]
        recent.append(now)
        _failures[key] = recent


def clear_failures(username: str, client_ip: str) -> None:
    for key in (
        _key(username, client_ip),
        f"username:{username.strip().lower()}",
        f"ip:{client_ip}",
    ):
        _failures.pop(key, None)


def reset() -> None:
    _failures.clear()
