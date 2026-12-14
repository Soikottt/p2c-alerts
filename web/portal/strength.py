"""Rules for a new PIN / passphrase of a web login. Old PINs keep working until they are changed."""
MIN_ADMIN = 10
MIN_USER = 8
COMMON = {"password", "passw0rd", "letmein", "welcome", "qwerty", "admin", "administrator", "p2calerts", "changeme", "iloveyou"}


def problem(pin, role="user", name=""):
    """'' if the PIN is good, else a short sentence saying what to change."""
    least = MIN_ADMIN if role == "admin" else MIN_USER
    if len(pin) < least:
        return f"A {'admin' if role == 'admin' else 'user'} PIN needs at least {least} characters. A few words in a row is easy to remember."
    low = pin.lower()
    if len(set(low)) <= 3:
        return "This PIN repeats the same few characters. Use a longer mix or a few words."
    if low.isdigit() and ("0123456789" in low or "9876543210" in low or low in ("1234567890", "12345678901")):
        return "This PIN is a number run (like 1234567890). Choose something less guessable."
    if any(low.startswith(word) or low == word for word in COMMON) and len(set(low)) < 12:
        return "This PIN is too common. Choose something else."
    if name and len(name) >= 3 and name.casefold() in low:
        return "The PIN must not contain the user's name."
    return ""
