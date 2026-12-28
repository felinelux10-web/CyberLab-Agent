import pytest

from lab_v4_dev.conversation.choice_resolver import resolve_assistant_option_choice


ASSISTANT_OPTIONS = """يمكننا المتابعة بأحد الاقتراحات:
1. إصلاح آلية حفظ السياق بعد كل تبادل.
2. تحسين استرجاع الموضوعات السابقة.
3. ربط اختياراتك بقائمة الاقتراحات التي عرضتها عليك.
"""


@pytest.mark.parametrize(
    ("user_text", "expected_number"),
    [
        ("اقتراح 3", 3),
        ("الخيار الثالث", 3),
        ("أختار الخيار الثالث", 3),
        ("اختيار رقم ٢", 2),
        ("1", 1),
        ("الثاني", 2),
        ("ما هو الاقتراح الثالث؟", 3),
        ("اختر الخيار الثالث", 3),
    ],
)
def test_resolves_short_choice_against_immediately_previous_assistant_options(
    user_text, expected_number
):
    result = resolve_assistant_option_choice(user_text, ASSISTANT_OPTIONS)

    assert result is not None
    assert result["number"] == expected_number
    assert result["options_count"] == 3
    assert result["text"]


def test_returns_exact_selected_option_text_not_just_its_number():
    result = resolve_assistant_option_choice("اقتراح 3", ASSISTANT_OPTIONS)

    assert result["text"] == "ربط اختياراتك بقائمة الاقتراحات التي عرضتها عليك."


def test_does_not_guess_when_previous_assistant_reply_has_no_option_list():
    assert resolve_assistant_option_choice(
        "اقتراح 3", "يمكننا إصلاح السياق ثم اختبار الحوار."
    ) is None


def test_does_not_guess_when_selected_option_is_out_of_range():
    assert resolve_assistant_option_choice("اقتراح 4", ASSISTANT_OPTIONS) is None


def test_does_not_treat_a_numbered_procedure_as_an_option_list():
    procedural_reply = (
        "خطوات تنفيذ العمل:\\n"
        "1. افحص المدخلات.\\n"
        "2. تحقق من النتيجة.\\n"
        "3. احفظ التقرير."
    )
    assert resolve_assistant_option_choice("اقتراح 3", procedural_reply) is None


def test_does_not_resolve_unrelated_numeric_question_as_a_choice():
    assert resolve_assistant_option_choice(
        "كم عدد الاختبارات؟", ASSISTANT_OPTIONS
    ) is None
