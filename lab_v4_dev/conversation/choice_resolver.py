"""Resolve short references to options offered in the immediately preceding reply.

This is deliberately local and deterministic. It does not guess when the last
assistant message did not contain a parseable multi-option list.
"""
from __future__ import annotations

import re


_ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")
_ORDINALS = {
    "الاول": 1, "اول": 1, "الاولى": 1, "اولى": 1,
    "الثاني": 2, "الثانية": 2, "الثانيه": 2, "ثاني": 2,
    "الثالث": 3, "الثالثة": 3, "الثالثه": 3, "ثالث": 3,
    "الرابع": 4, "الرابعة": 4, "الرابعه": 4, "رابع": 4,
    "الخامس": 5, "الخامسة": 5, "الخامسه": 5, "خامس": 5,
    "السادس": 6, "السادسة": 6, "السادسه": 6, "سادس": 6,
    "السابع": 7, "السابعة": 7, "سابع": 7,
    "الثامن": 8, "الثامنة": 8, "الثامنه": 8, "ثامن": 8,
    "التاسع": 9, "التاسعة": 9, "التاسعه": 9, "تاسع": 9,
    "العاشر": 10, "العاشرة": 10, "العاشره": 10, "عاشر": 10,
}
_OPTION_LINE = re.compile(
    r"^\s*(?:[-*•]\s*)?"
    r"(?:(?:ال)?(?:اقتراح|خيار|اختيار)\s*(?:رقم\s*)?)?"
    r"([0-9٠-٩]{1,2})\s*[.)、:：-]\s*(.*?)\s*$"
)
_LABELLED_OPTION_LINE = re.compile(
    r"^\s*(?:[-*•]\s*)?(?:ال)?(?:اقتراح|خيار|اختيار)\s*"
    r"(?:رقم\s*)?([0-9٠-٩]{1,2})\s*[:：.)-]\s*(.*?)\s*$"
)
_ORDINAL_OPTION_LINE = re.compile(
    r"^\s*(?:[-*•]\s*)?(?:ال)?(?:اقتراح|خيار|اختيار)\s+"
    r"(الأول|الاول|الأولى|الاولى|الثاني|الثانية|الثانيه|الثالث|الثالثة|الثالثه|"
    r"الرابع|الرابعة|الرابعه|الخامس|الخامسة|الخامسه|السادس|السادسة|السادسه|"
    r"السابع|السابعة|الثامن|الثامنة|التاسع|التاسعة|العاشر|العاشرة)\s*[:：.)-]\s*(.*?)\s*$"
)

def _clean(value: str) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip(" \t-*•")


def _parse_options(assistant_text: str) -> dict[int, str]:
    options: dict[int, str] = {}
    current = None
    for line in str(assistant_text or "").splitlines():
        match = (
            _LABELLED_OPTION_LINE.match(line)
            or _OPTION_LINE.match(line)
        )
        if match:
            number = int(match.group(1).translate(_ARABIC_DIGITS))
            value = _clean(match.group(2))
            if value:
                options[number] = value
                current = number
            else:
                current = None
            continue
        ordinal_match = _ORDINAL_OPTION_LINE.match(line)
        if ordinal_match:
            ordinal = ordinal_match.group(1).replace("أ", "ا")
            number = _ORDINALS.get(ordinal)
            value = _clean(ordinal_match.group(2))
            if number and value:
                options[number] = value
                current = number
            continue
        # Wrapped descriptions belong to the option line immediately above.
        if current is not None and line[:1].isspace() and _clean(line):
            options[current] = _clean(options[current] + " " + _clean(line))
    return options if len(options) >= 2 else {}


def _selected_number(user_text: str) -> int | None:
    value = _clean(user_text).casefold().translate(_ARABIC_DIGITS)
    value = value.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
    value = value.strip(".,،؛:!?؟")
    if value.isdigit():
        return int(value)

    ordinal_map = {
        key.replace("أ", "ا"): number for key, number in _ORDINALS.items()
    }
    tokens = value.split()
    if not tokens:
        return None

    # Permit concise and interrogative forms: "اقتراح 3", "الخيار الثالث",
    # "أختار الثالث", and "ما هو الاقتراح الثالث؟".
    allowed_nouns = {"اقتراح", "الاقتراح", "خيار", "الخيار", "اختيار", "الاختيار"}
    allowed_verbs = {"اختار", "اختر", "اخترت", "اقصد", "اعني", "انا"}
    interrogatives = {"ما", "ماذا", "اي", "اية", "هو", "هي", "كان", "كانت"}
    stripped = list(tokens)
    while stripped and stripped[0] in interrogatives:
        stripped.pop(0)
    while stripped and stripped[0] in allowed_verbs:
        stripped.pop(0)
    if stripped and stripped[0] in allowed_nouns:
        stripped.pop(0)
        if stripped and stripped[0] == "رقم":
            stripped.pop(0)
    if len(stripped) == 1:
        token = stripped[0]
        if token.isdigit():
            return int(token)
        return ordinal_map.get(token)
    return None


def resolve_assistant_option_choice(user_text: str, assistant_text: str) -> dict | None:
    """Resolve a concise user selection against options in the last assistant reply."""
    options = _parse_options(assistant_text)
    if not options:
        return None
    normalized_reply = str(assistant_text or "").casefold()
    choice_frame = any(marker in normalized_reply for marker in (
        "اقتراح", "اقتراحات", "خيار", "خيارات", "اختيار",
        "بديل", "بدائل", "اختر", "اختار",
        "option", "options", "alternative", "alternatives", "choose",
    ))
    if not choice_frame:
        return None
    number = _selected_number(user_text)
    if number is None or number not in options:
        return None
    return {
        "number": number,
        "text": options[number],
        "options_count": len(options),
        "source": "immediately_previous_assistant_reply",
    }
