"""البحث يجد الكلمة بأي كتابة شائعة لها، والزيادة تُوسّع ولا تُضيّق.

قبل هذا (قياس 12:48): «أحمد» كان يجد «أحمد.jpg» وحده، و«احمد» يجد «احمد.jpg»
وحده، وكذلك مصطفى/مصطفي وصورة/صوره. ومن سمّى صوره بالعربي كان يفوّت صوره هو
حين يكتب الكلمة بالطريقة الأخرى - والبرنامج أداة بحث أولاً.

القاعدتان المحروستان هنا:
1. التناظر: أي كتابة تجد أي كتابة. الاختبار يأخذ الزوجين بالاتجاهين.
2. الزيادة وحدها: كل نتيجة كانت تُوجد قبل التوسيع تُوجد بعده. القائمة تبدأ
   بالكلمة كما كُتبت، والتوسيع يضيف أشكالاً ولا يحذف شيئاً.
والفهرسان معاً: مسار FTS ومسار `instr` الاحتياطي، لأن إصلاح واحد منهما
وترك الآخر هو كيف يعود العيب بعد إصلاحه.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

import core
from core import Library


def make_library(root: Path, names: list[str]) -> Library:
    folder = root / "Data" / "d"
    folder.mkdir(parents=True, exist_ok=True)
    for name in names:
        Image.new("RGB", (60, 40), (10, 20, 30)).save(folder / name)
    library = Library(root=root)
    library.scan()
    library.ensure_search_index()
    return library


NAMES = ["أحمد.jpg", "احمد.jpg", "مصطفى.jpg", "مصطفي.jpg", "صورةٌ.jpg", "صوره.jpg"]


def found(library: Library, query: str) -> list[str]:
    """النتائج كمجموعة: الترتيب في الواجهة ترتيب تاريخ، لا ترتيب حروف."""
    return sorted(Path(path).name for path in library.filtered_paths(None, query))


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("أحمد", ["احمد.jpg", "أحمد.jpg"]),
        ("احمد", ["احمد.jpg", "أحمد.jpg"]),
        ("مصطفى", ["مصطفى.jpg", "مصطفي.jpg"]),
        ("مصطفي", ["مصطفى.jpg", "مصطفي.jpg"]),
        ("صورة", ["صوره.jpg", "صورةٌ.jpg"]),
        ("صوره", ["صوره.jpg", "صورةٌ.jpg"]),
        ("صورهٌ", ["صوره.jpg", "صورةٌ.jpg"]),
    ],
)
def test_either_spelling_finds_both_files(
    tmp_path: Path, query: str, expected: list[str]
) -> None:
    library = make_library(tmp_path / "fts", NAMES)
    try:
        assert found(library, query) == sorted(expected)
    finally:
        library.close()


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("أحمد", ["احمد.jpg", "أحمد.jpg"]),
        ("احمد", ["احمد.jpg", "أحمد.jpg"]),
        ("صورة", ["صوره.jpg", "صورةٌ.jpg"]),
    ],
)
def test_the_fallback_path_folds_the_same_way(
    tmp_path: Path, query: str, expected: list[str]
) -> None:
    """بلا فهرس (كلمة أقصر من ثلاثة محارف) الطريق الآخر يفعل الشيء نفسه."""
    library = make_library(tmp_path / "fallback", NAMES)
    try:
        library._search_ready = False
        # كلمة من محرفين تُجبر المسار الاحتياطي: «أح» و«صح» ليستا في الأسماء،
        # فالمقارنة على الكلمة الكاملة عبر البحث المباشر نفسه.
        assert found(library, query) == sorted(expected)
    finally:
        library.close()


def test_widening_never_loses_a_result(tmp_path: Path) -> None:
    """كل اسم فيه الكلمة كما كُتبت يجب أن يبقى موجوداً بعد التوسيع."""
    names = NAMES + ["أحمد في البيت.jpg", "احمد في الحديقة.jpg"]
    library = make_library(tmp_path / "wide", names)
    try:
        for query in ("أحمد", "احمد", "مصطفى", "صوره"):
            got = found(library, query)
            exact = [name for name in names if query in name]
            assert set(exact) <= set(got), (query, exact, got)
    finally:
        library.close()


def test_the_variants_keep_the_word_as_written_first() -> None:
    """القاعدة: الكلمة نفسها أول القائمة، فالتوسيع لا يُسقط شيئاً."""
    for word in ("أحمد", "جبال", "صورةٌ", "بيت"):
        assert core.spelling_variants(word)[0] == word, word


def test_a_letter_with_no_variant_is_left_alone() -> None:
    """كلمة بلا حرف متغيّر: قائمة من عنصر واحد، لا أشكال مخترعة.

    و«بيت» مثالها: الياء في وسطها ليست ألفاً مقصورة، فلا تُبدَّل.
    """
    assert core.spelling_variants("بيت") == ["بيت"]
