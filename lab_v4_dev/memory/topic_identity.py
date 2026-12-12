"""Deterministic exact-label identity for durable dialogue topics.

This module deliberately performs orthographic normalization only. It does
not use fuzzy similarity, stemming, embeddings, or broad synonym matching to
merge distinct topics.
"""

from __future__ import annotations

import hashlib
import re


def normalize_topic_label(value: object) -> str:
    text = str(value or "").casefold()
    text = (
        text.replace("أ", "ا")
        .replace("إ", "ا")
        .replace("آ", "ا")
        .replace("ى", "ي")
        .replace("ة", "ه")
        .replace("ـ", "")
    )
    text = re.sub(r"[\u064b-\u065f\u0670]", "", text)
    text = re.sub(r"[^a-z0-9\u0621-\u064a\s]", " ", text)
    return " ".join(text.split())


def topic_id_for_label(value: object) -> str | None:
    normalized = normalize_topic_label(value)
    if len(normalized) < 2:
        return None
    digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:24]
    return f"topic_{digest}"
