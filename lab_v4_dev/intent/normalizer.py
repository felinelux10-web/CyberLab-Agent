# CyberLab Agent — shared Arabic text normalization
from __future__ import annotations

import re
import unicodedata


_ARABIC_CHAR_MAP = str.maketrans({
    "أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا",
    "ى": "ي", "ئ": "ي", "ؤ": "و",
    "ة": "ه",
    "ک": "ك", "ڪ": "ك",
    "ی": "ي", "ې": "ي", "ۍ": "ي",
    "ـ": "",
})

_DIACRITICS_RE = re.compile(r"[\u064B-\u065F\u0670\u06D6-\u06ED]")
_ARTICLE_RE = re.compile(r"(?<!\w)ال(?=\w)", flags=re.UNICODE)
_SPACE_RE = re.compile(r"\s+")


def normalize(text: str) -> str:
    """Canonicalize Arabic orthography without guessing lexical meaning.

    This function is deliberately conservative: it handles Unicode variants,
    diacritics, tatweel, spacing and the historical article-folding behavior.
    Typo/phonetic correction belongs to deep_normalize().
    """
    value = unicodedata.normalize("NFKC", str(text or ""))
    value = value.translate(_ARABIC_CHAR_MAP)
    value = _DIACRITICS_RE.sub("", value)
    value = value.replace("\u0640", "")
    value = _ARTICLE_RE.sub("", value)
    value = _SPACE_RE.sub(" ", value).strip()
    return value
