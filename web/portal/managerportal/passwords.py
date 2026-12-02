"""Manager passwords, stored with Django's password hashers (never readable)."""
from django.contrib.auth import password_validation
from django.contrib.auth.hashers import check_password, make_password
from django.core.exceptions import ValidationError

MIN = 10
MAX = 128


def problem(password, again, email="", name=""):
    """A sentence saying what is wrong with a new password, or ''."""
    if password != again:
        return "The two passwords are not the same."
    if "\x00" in password:
        return "This password cannot be used."
    if len(password) < MIN:
        return f"The password needs at least {MIN} characters."
    if len(password) > MAX:
        return f"The password can have at most {MAX} characters."
    if password != password.strip():
        return "A password cannot start or end with a space."
    if password.isdigit():
        return "A password cannot be only numbers."
    if len(set(password)) < 4:
        return "This password is too easy to guess."
    try:
        password_validation.CommonPasswordValidator().validate(password)
    except ValidationError:
        return "This is a very common password. Choose another one."
    lowered = password.lower()
    for word in [email.lower(), email.split("@")[0].lower()] + name.lower().split():
        if len(word) >= 4 and word in lowered and len(lowered) - len(word) < 6:
            return "The password is too close to your name or e-mail address."
    return ""


def hash_new(password):
    return make_password(password)


def matches(password, stored, upgrade=None):
    """True when the password fits. When there is no stored password, the same work is done anyway,
    so the time taken does not show whether a login exists."""
    if not stored:
        make_password(password)
        return False
    return check_password(password, stored, setter=upgrade)
