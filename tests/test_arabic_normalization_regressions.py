import pytest

from lab_v4_dev.intent.fuzzy_normalizer import deep_normalize, similarity
from lab_v4_dev.intent.normalizer import normalize


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("أإآٱ", "اااا"),
        ("ي ى ی ې", "ي ي ي ي"),
        ("ة ک ڪ", "ه ك ك"),
        ("مُحَمَّد", "محمد"),
        ("كلمةـممتدة", "كلمه ممتده".replace(" ", "")),
        ("  نص\n\t  آخر  ", "نص اخر"),
        ("الرام", "الرام"),
    ],
)
def test_shared_normalizer_folds_arabic_unicode_without_semantic_guessing(raw, expected):
    assert normalize(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("الجلصة رقم ىقم", "جلسه رقم رقم"),
        ("ناذا كنا نقول", "ماذا كنا نقول"),
        ("اكتب ملهص", "اكتب ملخص"),
        ("اصترجع الجلسه المحفوضه", "استرجع جلسه المحفوظه"),
        ("ابحت في الذاكره", "ابحث في ذاكره"),
        ("استعاده الجلسه", "استعاده جلسه"),
        ("مساخة التخزين", "مساحه التخزين"),
        ("سيستم الهاتف", "نظام الهاتف"),
    ],
)
def test_deep_normalizer_expands_common_arabic_typo_and_search_variants(raw, expected):
    assert deep_normalize(raw) == expected


def test_alias_matching_is_token_bounded_not_arbitrary_substring_replacement():
    assert deep_normalize("كلمة جلصة") == "كلمه جلسه"
    assert deep_normalize("مجلصة") == "مجلصه"


def test_similarity_uses_the_same_canonical_forms_as_search():
    assert similarity("الجلصة رقم ىقم", "الجلسة رقم رقم") == 1.0
