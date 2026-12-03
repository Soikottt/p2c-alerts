"""Keeps buyer names away from managers.

The first protection is that the manager pages never read buyer, target or campaign columns at all (see data.py).
This file is the second one, for text written by people or by an admin screen: publisher names, category texts,
admin messages and e-mails to managers are checked against every buyer and target name the database knows.

It finds names that are written in the text (also with other capital letters, punctuation or spacing).
It cannot recognise a nickname or a description of a buyer, so admins must still write carefully.
"""
import re
import unicodedata

from . import store

REDACTED = "[removed]"
MIN_LENGTH = 3          # shorter names would hide ordinary words
COMPACT_LENGTH = 6      # from this length a name is also found when the spaces are left out or added
PLACEHOLDERS = {"none", "no value", "unknown", "null", "n a", "no buyer", "undefined", "no target"}
COMPANY_ENDINGS = {"llc", "inc", "ltd", "co", "corp", "corporation", "company", "limited", "llp", "plc", "gmbh"}
PUBLIC_MAIL = {"gmail.com", "googlemail.com", "yahoo.com", "outlook.com", "hotmail.com", "live.com", "icloud.com",
               "aol.com", "proton.me", "protonmail.com", "msn.com", "mail.com", "zoho.com", "yandex.com"}


def normal(value):
    """Lower case words only: no accents, no invisible characters, punctuation becomes a space."""
    decomposed = unicodedata.normalize("NFKD", str(value if value is not None else ""))
    kept = "".join(c for c in decomposed if unicodedata.category(c) not in ("Mn", "Cf"))
    return " ".join(re.sub(r"[\W_]+", " ", kept.casefold()).split())


def _variants(value):
    name = normal(value)
    if not name or name in PLACEHOLDERS:
        return []
    out = [name]
    words = name.split()
    while len(words) > 1 and words[-1] in COMPANY_ENDINGS:
        words = words[:-1]
        short = " ".join(words)
        if len(short) >= 4:
            out.append(short)
    return out


def terms_from(values, emails=()):
    out = set()
    for value in values:
        out.update(v for v in _variants(value) if len(v) >= MIN_LENGTH)
    for text in emails:
        for address in re.split(r"[,;\s]+", str(text or "")):
            if "@" not in address:
                continue
            domain = address.rsplit("@", 1)[1].lower().strip(".")
            for part in (address, "" if domain in PUBLIC_MAIL else domain):
                word = normal(part)
                if len(word) >= MIN_LENGTH:
                    out.add(word)
    return out


TERMS_TTL = 120          # seconds the list of known names is kept in memory (it needs five database questions to build)
_cache = {}


def load_terms(campaigns=True):
    import time
    hit = _cache.get(campaigns)
    if hit and time.monotonic() - hit[0] < TERMS_TTL:
        return hit[1]
    terms = _load_terms(campaigns)
    _cache[campaigns] = (time.monotonic(), terms)
    return terms


def forget_terms():
    _cache.clear()


def _load_terms(campaigns=True):
    names, emails = [], []
    for r in store.q("SELECT name, ringba_buyer_id, buyer_email, extra_cc FROM buyers"):
        names += [r["name"], r["ringba_buyer_id"]]
        emails += [r["buyer_email"], r["extra_cc"]]
    for r in store.q("SELECT name, ringba_target_id, buyer_name FROM targets"):
        names += [r["name"], r["ringba_target_id"], r["buyer_name"]]
    names += [r["buyer"] for r in store.q("SELECT DISTINCT buyer FROM daily_stats")]
    if campaigns:       # campaign names are secret in free text; the Calls page shows one unless it holds a buyer / target name
        names += [r["campaign"] for r in store.q("SELECT DISTINCT campaign FROM daily_stats")]
        names += [r["campaign_name"] for r in store.q("SELECT DISTINCT campaign_name FROM calls WHERE campaign_name IS NOT NULL LIMIT 5000")]
    return terms_from(names, emails)


class Guard:
    def __init__(self, terms=None):
        self._terms = terms

    @property
    def terms(self):
        if self._terms is None:
            self._terms = load_terms()          # an error here stops the page: nothing is shown unchecked
        return self._terms

    def found(self, text):
        """The buyer / target words found in this text (for the admin), or an empty list."""
        words = normal(text)
        if not words:
            return []
        padded, compact = f" {words} ", words.replace(" ", "")
        out = []
        for term in self.terms:
            if f" {term} " in padded:
                out.append(term)
            else:
                squeezed = term.replace(" ", "")
                if len(squeezed) >= COMPACT_LENGTH and squeezed in compact:
                    out.append(term)
        return sorted(out)

    def contains(self, text):
        return bool(self.found(text))

    def clean(self, text, instead=REDACTED):
        """The text, or `instead` when it mentions a buyer or target. The whole text is replaced, never only a part."""
        if text is None or text == "":
            return text
        return instead if self.contains(text) else text

    def publisher(self, publisher_id, name):
        if not name:
            return f"Publisher #{publisher_id}"
        return self.clean(name, f"Publisher #{publisher_id}")


def buyer_only():
    """A guard that knows buyer and target names but not campaign names: it decides if a campaign name may be shown."""
    return Guard(load_terms(campaigns=False))
