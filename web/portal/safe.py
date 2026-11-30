"""Only ever send the browser to a page of this app."""
from django.utils.http import url_has_allowed_host_and_scheme


def local_next(request, fallback):
    value = request.POST.get("next", "")
    if (value.startswith("/") and not value.startswith("//") and "\\" not in value
            and url_has_allowed_host_and_scheme(value, allowed_hosts={request.get_host()},
                                                require_https=request.is_secure())):
        return value
    return fallback


def scrub(text, limit=300):
    """An error text for the screen: one line (when short), and never a secret of this app."""
    import os

    import config  # main project
    text = "" if text is None else str(text)
    secrets = [config.get_secret(n) or os.getenv(n) for n in
               ("SMTP_PASSWORD", "TELEGRAM_BOT_TOKEN", "RINGBA_API_TOKEN", "RINGBA_ACCOUNT_ID", "DATABASE_URL",
                "ADMIN_PIN", "DJANGO_SECRET_KEY")] + [config.SMTP_PASSWORD, config.RINGBA_TOKEN, config.RINGBA_ACCOUNT_ID]
    for secret in sorted((str(s) for s in secrets if s and len(str(s)) >= 4), key=len, reverse=True):
        text = text.replace(secret, "***")
    return text[:limit]
