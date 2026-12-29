"""
UGC Safety & Moderation Filter for Anonymous Global Wave Reflections.
Strips URLs, phone numbers, email addresses, social handles, and profanity/slurs
so the collective post-quest wave remains 100% warm, anonymous, and family-safe.
"""

from __future__ import annotations

import re

_URL_RE = re.compile(r"(https?://\S+|www\.\S+|\b[a-z0-9-]+\.(com|net|org|io|app|gg|xyz)\b)", re.I)
_EMAIL_RE = re.compile(r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+")
_PHONE_RE = re.compile(r"(\+?\d[\d\s().-]{7,}\d)")
_HANDLE_RE = re.compile(r"(^|\s)@[a-zA-Z0-9_.]{2,}")

_BLOCKED_TERMS = {
    "fuck",
    "shit",
    "bitch",
    "asshole",
    "bastard",
    "dick",
    "pussy",
    "slut",
    "whore",
    "kill yourself",
    "kys",
    "suicide",
    "nazi",
    "racist",
    "scam",
    "crypto",
    "telegram",
    "whatsapp me",
    "onlyfans",
}


def is_safe_anonymous_reflection(text: str) -> tuple[bool, str]:
    """
    Validates and normalizes a 1-sentence anonymous reflection (8..180 chars).
    Returns (is_approved, normalized_single_line).
    """
    if not text:
        return False, ""

    cleaned = " ".join(text.strip().split())
    if len(cleaned) < 8:
        return False, ""
    if len(cleaned) > 180:
        cleaned = cleaned[:177].rstrip() + "..."

    lowered = cleaned.lower()
    if _URL_RE.search(cleaned) or _EMAIL_RE.search(cleaned) or _PHONE_RE.search(cleaned):
        return False, ""
    if _HANDLE_RE.search(cleaned):
        return False, ""

    for term in _BLOCKED_TERMS:
        if re.search(rf"\b{re.escape(term)}\b", lowered):
            return False, ""

    return True, cleaned
