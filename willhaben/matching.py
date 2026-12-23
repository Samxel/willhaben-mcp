"""Title matching: words, spec terms however they are spelled, and the
reserved/sold marker sellers put in the title."""

import re
import unicodedata
from typing import Optional


_UMLAUTS = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue", "ß": "ss"})


def fold(s: str) -> str:
    """Lowercase, umlauts spelled out and accents stripped, so "Grün" and
    "gruen" compare equal."""
    text = unicodedata.normalize("NFC", str(s)).translate(_UMLAUTS)
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()


def norm(s: str) -> str:
    """Normalise a label for lookup: lowercase, strip accents, drop all spaces."""
    return "".join(fold(s).split())


def stem(s: str) -> str:
    """A rough German stem, so a singular finds the plural a label uses:
    "Kinderwagen" and "Kinderwägen", "Sofa" and "Sofas"."""
    bare = re.sub(r"([aou])e", r"\1", norm(s))
    return re.sub(r"(?:en|er|e|n|s)$", "", bare) if len(bare) > 3 else bare


_TOKEN_RE = re.compile(r"[a-z0-9]+")
# Ads fuse series and model number ("RTX4070", "iPhone13Pro"); split those so a
# keyword written with a space still matches, and the other way round. Short
# names need three digits, or "PS5" and "S23" would fall apart.
_FUSED_RE = re.compile(r"^([a-z]{2,4}(?=\d{3})|[a-z]{5,})(\d{1,5})([a-z]{0,5})$")


def _words(text: str) -> list[str]:
    out = []
    for token in _TOKEN_RE.findall(fold(text or "")):
        fused = _FUSED_RE.match(token)
        out.extend(filter(None, fused.groups()) if fused else [token])
    return out


def tokens(text: str) -> set:
    """Comparable word tokens of a title or keyword. Fused model codes are
    replaced by their parts on both sides, so "RTX4070" and "RTX 4070" match
    each other whichever one the keyword uses."""
    return set(_words(text))


# "8/128GB" and "8+128 GB" are RAM and storage sharing one unit
_SHARED_UNIT_RE = re.compile(r"(\d+)\s*[/+]\s*\d+\s*([a-z]+)")


def spec_tokens(text: str) -> set:
    """The tokens of an ad text plus every number joined with the word after
    it, so "128 GB" also carries "128gb"."""
    words = _words(text)
    joined = {a + b for a, b in zip(words, words[1:]) if a.isdigit() and b.isalpha()}
    shared = {number + unit for number, unit in _SHARED_UNIT_RE.findall(fold(text or ""))}
    return set(words) | joined | shared


# A number and its unit: sellers write the same storage size as "128GB",
# "128 GB", "128gb" or "256Gb", so a term given in one of those has to match all.
_NUM_UNIT_RE = re.compile(r"^(\d+)\s*([a-z]+)$")


def term_words(term: str) -> set:
    """The words a filter term needs, a number with its unit being one word."""
    folded = fold(term).strip()
    match = _NUM_UNIT_RE.match(folded)
    return {"".join(match.groups())} if match else tokens(folded)


def has_term(words: set, term: set) -> bool:
    """Whether an ad's ``spec_tokens`` carry a filter term. A word matches in
    full, or as the tail of a German compound ("kabel" catches "Ladekabel"), but
    never one that merely starts with it -- otherwise "pro" would throw away
    every "Prozessor" and "provisionsfrei" and be useless for separating an
    iPhone 13 from an iPhone 13 Pro. One with a number only matches in full, or
    "8gb" would be found in "128gb"."""
    # "un" turns the meaning round: "befristet" must not catch "unbefristet"
    return all(t in words or (not t[0].isdigit() and any(w.endswith(t) and w != "un" + t for w in words))
               for t in term)


# willhaben has no reserved/sold flag in the API -- sellers write it into the
# title, in every bracket style there is: "(reserviert)", "*reserviert*",
# "RESERVIERT - ...". Only those set-apart forms count, so a title that merely
# talks about it ("Artikel werden nicht reserviert", "Verkauft wird ...") is not
# a match.
_TALK = r"(?!\s+(?:wird|werden)\b)"


def _marker_re(words: str) -> re.Pattern:
    return re.compile(
        # bracketed or leading, in any case ...
        rf"(?i:(?:^\s*|[(\[*/|-]\s*)(?:{words})\b{_TALK}|\b(?:{words})\s*[)\]*])"
        # ... or shouted anywhere in the title
        rf"|(?<!NICHT )(?<!UND )(?<!ZU )\b(?:{words.upper()})\b(?i:{_TALK})"
    )


_RESERVED_RE = re.compile(_marker_re("reserviert|reserved|vergeben").pattern
                          + r"|(?i:(?<!nicht )(?<!nichts )\b(?:reserviert|reserved)[\s!.]*$)")
_SOLD_RE = _marker_re("verkauft|sold|abgeholt")


def ad_status(title: Optional[str], ad: Optional[dict] = None) -> tuple[str, bool]:
    """``(status, reserved)`` for an ad. willhaben only ever reports "active",
    so the real state comes from the marker sellers put in the title."""
    status = ((ad or {}).get("advertStatus") or {}).get("id") or "active"
    text = title or ""
    if status == "active" and _SOLD_RE.search(text):
        status = "sold"
    elif status == "active" and _RESERVED_RE.search(text):
        status = "reserved"
    return status, status == "reserved"
