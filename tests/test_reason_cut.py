"""السبب الطويل يُقصّ عند كلمة، ولا يُقطع حرف عن علاماته ولا لام عن ألفها.

أسباب هذا التطبيق نصوص نظام تحمل المسار الكامل. قيس أن مساراً عربياً عميقاً
يبلغ 300 حرف فعلاً (8 مجلدات ← 304 حرفاً، وسبب اللون المركّب ← 409)، فالقطع
ليس نظرياً. والقطع في منتصف كلمة أو بين لام وألفها يظهر حرفاً مكسوراً، وهو
أسوأ من سبب مختصر.
"""

from __future__ import annotations

import unicodedata

from PIL import Image

from core import REASON_LIMIT, shorten_reason


def test_a_short_reason_is_returned_unchanged() -> None:
    text = "UnidentifiedImageError: cannot identify image file 'a/b.jpg'"
    assert shorten_reason(text) == text


def test_a_long_reason_is_cut_at_a_word_boundary() -> None:
    text = " ".join(["كلمة"] * 200)
    cut = shorten_reason(text)
    assert len(cut) <= REASON_LIMIT + 1, len(cut)
    assert cut.endswith("…")
    body = cut[:-1]
    # آخر ما قبل النقاط كلمة كاملة، وما بعدها في الأصل مسافة.
    assert text[len(body)] == " ", repr(text[len(body) - 5 : len(body) + 5])


def test_a_cut_never_lands_between_a_lam_and_its_alef() -> None:
    # لام وألف عند موضع القطع تماماً
    text = "أ" * (REASON_LIMIT - 1) + "\u0644\u0627" + "ب" * 50
    cut = shorten_reason(text)
    assert not cut.rstrip("…").endswith("\u0644"), "قُطع بين لام وألفها"


def test_a_cut_never_orphans_a_combining_mark() -> None:
    # علامات تركيب تعبر موضع القطع: لا يبدأ ما بعد القطع بعلامة تابعة لما قبله
    text = "ب" * (REASON_LIMIT - 2) + "\u0627" + "\u064e" * 10
    cut = shorten_reason(text)
    body = cut[:-1]
    assert body, cut
    # الحرف التالي في الأصل ليس علامة تركيب: أي أن العلامات لم تُفصل عن أساسها
    nxt = text[len(body)] if len(body) < len(text) else ""
    assert not unicodedata.combining(nxt), f"قُطعت علامة عن أساسها: {nxt!r}"


def test_the_recorded_thumb_failure_is_shortened(tmp_path) -> None:
    from pathlib import Path

    from core import Library

    root = Path(tmp_path) / "lib"
    (root / "Data" / "d").mkdir(parents=True)
    # صورة حقيقية: الخريطة تقرأ صور المكتبة، فسجلّ مسار لا صفّ له لا يُقرأ
    # (قرار 79).
    Image.new("RGB", (40, 30), (10, 20, 30)).save(root / "Data" / "d" / "2026-01-01_030405.jpg")
    library = Library(root=root)
    long_reason = " ".join(["خطأ"] * 200)
    library.record_thumb_failure("d/2026-01-01_030405.jpg", long_reason)
    stored = library.thumb_failure_map()["d/2026-01-01_030405.jpg"]
    assert len(stored) <= REASON_LIMIT + 1, len(stored)
    assert stored.endswith("…")
    library.close()
