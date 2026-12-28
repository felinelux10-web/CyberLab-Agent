# CyberLab Agent — typo-tolerant Arabic normalization
from __future__ import annotations

import re

from lab_v4_dev.intent.normalizer import normalize


# Phrase corrections are explicit, reviewable aliases rather than unrestricted
# substring replacement. Additions here must preserve the original input and
# must not authorize an operation by themselves.
SOUND_MAP = {
    "خال": "حال",
    "خاله": "حاله",
    "خالة": "حالة",
    "مساخة": "مساحة",
    "مساحه": "مساحة",
    "ماهة": "ماهي",
    "ماهو": "ما هو",
    "اسناؤها": "اسماؤها",
    "اسناءها": "اسماؤها",
    "اسناوها": "اسماؤها",
    "اسماوها": "اسماؤها",
    "حللملف": "حلل ملف",
    "اقراملف": "اقرأ ملف",
    "كيبورد": "لوحة",
    "سيستم": "نظام",
    # Common Arabic keyboard/phonetic errors observed in dialogue and
    # saved-session requests.
    "جلصة": "جلسة",
    "جلسته": "جلسته",
    "ىقم": "رقم",
    "ناذا": "ماذا",
    "ملهص": "ملخص",
    "ملخص": "ملخص",
    "اصترجع": "استرجع",
    "استرجاع": "استرجاع",
    "استرجاعه": "استرجاعه",
    "استرجع": "استرجع",
    "الجلسه": "الجلسة",
    "الجلسات": "الجلسات",
    "الذاكره": "الذاكرة",
    "ذاكره": "ذاكرة",
    "المحفوضه": "المحفوظة",
    "محفوضه": "محفوظة",
    "المحفوض": "المحفوظ",
    "محفوض": "محفوظ",
    "ابحت": "ابحث",
    "البحت": "البحث",
    "بحت": "بحث",
    "استعد": "استرجع",
    "استعاده": "استعادة",
    "استعاده الجلسه": "استعادة الجلسة",
}

# Canonical token aliases are applied only to complete tokens. This avoids
# changing unrelated words that merely contain the same character sequence.
_TOKEN_ALIASES = {
    "جلصة": "جلسة",
    "ىقم": "رقم",
    "ناذا": "ماذا",
    "ملهص": "ملخص",
    "اصترجع": "استرجع",
    "الجلسه": "الجلسة",
    "الذاكره": "الذاكرة",
    "المحفوضه": "المحفوظة",
    "محفوضه": "محفوظة",
    "المحفوض": "المحفوظ",
    "محفوض": "محفوظ",
    "ابحت": "ابحث",
    "البحت": "البحث",
    "بحت": "بحث",
}
_TOKEN_RE = re.compile(r"[\w]+|[^\w\s]+|\s+", flags=re.UNICODE)


def deep_normalize(text: str) -> str:
    """Return a typo-tolerant search/matching form of Arabic text."""
    result = normalize(str(text or ""))
    tokens = _TOKEN_RE.findall(result)
    corrected = [_TOKEN_ALIASES.get(token, token) for token in tokens]
    result = "".join(corrected)

    # Multi-word aliases are applied longest-first and only at token
    # boundaries. Single-token aliases above are handled without substrings.
    for wrong in sorted(
        (key for key in SOUND_MAP if " " in key),
        key=len,
        reverse=True,
    ):
        pattern = r"(?<!\w)" + re.escape(normalize(wrong)) + r"(?!\w)"
        result = re.sub(
            pattern,
            normalize(SOUND_MAP[wrong]),
            result,
            flags=re.UNICODE,
        )

    return re.sub(r"\s+", " ", result).strip()


def similarity(a: str, b: str) -> float:
    """Normalized Levenshtein similarity over conservative canonical forms."""
    a, b = deep_normalize(a).casefold(), deep_normalize(b).casefold()

    if a == b:
        return 1.0
    if not a or not b:
        return 0.0

    if len(a) < len(b):
        a, b = b, a

    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i]
        for j, cb in enumerate(b, 1):
            current.append(min(
                current[j - 1] + 1,
                previous[j] + 1,
                previous[j - 1] + (ca != cb),
            ))
        previous = current

    return 1.0 - (previous[-1] / max(len(a), len(b)))
