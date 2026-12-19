"""Regression tests for natural-language memory recall and general knowledge routing."""

import pytest

from lab_v4_dev.intent.intent_parser import _is_general_cultural_request
from lab_v4_dev.nlu.conversation_semantics import classify_conversation_semantics


@pytest.mark.parametrize(
    "question",
    [
        "هل تتذكر شيئاً ناقشناه سابقاً عن مشروع فني؟",
        "ما اسم المشروع الذي صرحت به قبل قليل؟",
        "ما الهدف الذي ذكرته عن المشروع في رسالتي السابقة؟",
    ],
)
def test_project_reference_does_not_suppress_dialogue_history_recall(question):
    signal = classify_conversation_semantics(question)

    assert signal["conversation_act"] == "CONVERSATION_HISTORY_QUERY"
    assert signal["conversation_domain"] == "general"


def test_ancient_civilizations_are_recognized_as_general_cultural_topics():
    assert _is_general_cultural_request("بلاد الرافدين ومصر القديمة")
    assert _is_general_cultural_request("تاريخ حضارات بلاد الرافدين ومصر القديمة")
