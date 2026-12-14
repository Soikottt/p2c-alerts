"""Slows down PIN guessing. Counts wrong logins in memory (it starts again after a restart)."""
import threading
import time
import unicodedata

# (how many wrong tries, within how many seconds)
NAME_LIMITS = ((5, 15 * 60), (20, 24 * 60 * 60))
ADDRESS_LIMITS = ((30, 15 * 60),)
MAX_KEYS = 5000
_LONGEST = 24 * 60 * 60

_lock = threading.Lock()
_fails = {}


def _keys(name, address):
    # Spellings the database treats as the same name must share one counter (for example "İ" and "i").
    clean = unicodedata.normalize("NFKD", name or "").replace("\u0307", "").strip().casefold()
    return (("name:" + clean, NAME_LIMITS), ("address:" + (address or ""), ADDRESS_LIMITS))


def _wait_for(times, limits, now):
    wait = 0
    for count, window in limits:
        recent = [t for t in times if now - t < window]
        if len(recent) >= count:
            wait = max(wait, int(recent[-count] + window - now) + 1)
    return wait


def _prune(now):
    for k in [k for k, v in _fails.items() if not v or now - v[-1] >= _LONGEST]:
        del _fails[k]
    if len(_fails) > MAX_KEYS:                       # someone is trying thousands of names: drop the oldest
        for k in sorted(_fails, key=lambda k: _fails[k][-1])[:len(_fails) - MAX_KEYS]:
            del _fails[k]


def _wait_locked(name, address, now):
    return max(_wait_for(_fails.get(k, []), limits, now) for k, limits in _keys(name, address))


def seconds_to_wait(name, address, now=None):
    now = time.monotonic() if now is None else now
    with _lock:
        return _wait_locked(name, address, now)


def reserve(name, address, now=None):
    """Call BEFORE checking a PIN. Returns 0 and counts the try, or the seconds to wait.
    Counting first means many tries sent at the same moment cannot slip past the limit."""
    now = time.monotonic() if now is None else now
    with _lock:
        wait = _wait_locked(name, address, now)
        if wait:
            return wait
        for k, _ in _keys(name, address):
            _fails[k] = [t for t in _fails.get(k, []) if now - t < _LONGEST] + [now]
        if len(_fails) > MAX_KEYS:
            _prune(now)
        return 0


def release(name, address, success):
    """After a correct PIN: forget this name's wrong tries. After a database error: take this one try back."""
    (name_key, _), (address_key, _) = _keys(name, address)
    with _lock:
        if success:
            _fails.pop(name_key, None)
        elif _fails.get(name_key):
            _fails[name_key].pop()
        if _fails.get(address_key):
            _fails[address_key].pop()


def reset():
    with _lock:
        _fails.clear()


def is_locked(name, address):
    """True when this name or address is waiting after too many wrong tries (used to send one security e-mail)."""
    with _lock:
        return _wait_locked(name, address, time.monotonic()) > 0
