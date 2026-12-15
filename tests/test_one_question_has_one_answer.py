"""السؤال الواحد له جواب واحد، قبل بناء فهرس البحث وبعده.

قيس (01:20) في مكتبة 20,000 صورة: «c1» كان يعطي **5000** صورة قبل بناء الفهرس
و**0** بعده. السبب أن شرط المطابقة كان مكتوباً مرتين: نسخة للفهرس (كل نصّ فيه
الكلمة) ونسخة للاحتياطي (اسم، أو مقطع يبدأ بالكلمة، أو تاريخ)، والنسختان
تختلفان في أقل من ثلاثة محارف لأن فهرس المحارف الثلاثة لا يطابقها.

فالحارس هنا ليس حالتين بل **مساواة**: جدول أسئلة يُسأل مرتين على المكتبة نفسها،
مرة والفهرس غير مبني ومرة وهو مبني، والمجموعتان لا بد أن تتطابقا حرفياً. أي
تغيير مستقبلي يجعل فرعاً أذكى من الآخر يسقط هنا، ولا يحتاج أحد أن يتذكّر أن
الفرعين يجب أن يتفقا.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image

import core
from core import Library

# أسئلة تقيس الحدود التي اختلفت: محرف، محرفان، ثلاثة، اسم مجلد، اسم مجلد
# بأصفار، رقم في الاسم، امتداد، مسار بفاصل، تاريخ، كلمة عربية بكتابتين، كلمة
# ليست في المكتبة، وكلمتان معاً.
QUERIES = (
    "1",
    "10",
    "c1",
    "c10",
    "c05",
    "سفر",
    "صورة",
    "صوره",
    "p1",
    "p10",
    "p100",
    "jpg",
    "src",
    "src/c10",
    "2026-09",
    "2026-09-01",
    "c1 صورة",
    "avel",
    "travel",
    "zzz",
)


def build(root: Path) -> Library:
    """مكتبة فيها ما يقيس الفرق: مجلدات متشابهة البداية وتواريخ وكتابتان."""
    plan = {
        "src/c1": [f"صورة {n}.jpg" for n in range(3)],
        "src/c10": [f"صورة {n}.jpg" for n in range(4)],
        "src/c05": ["صوره 1.jpg", "بحيرة.jpg"],
        "سفر": ["p1.jpg", "p10.jpg", "p100.jpg"],
        # مجلد فيه كلمة في وسط مقطعه لا في أوله: الفرعان القديمان اختلفا عليه
        # (الفهرس يطابق كل نصّ في المسار، والاحتياطي بادئة المقطع).
        "travel-2024": ["قطة.jpg", "بحر.jpg"],
    }
    for folder, names in plan.items():
        directory = root / "Data" / folder
        directory.mkdir(parents=True, exist_ok=True)
        for name in names:
            Image.new("RGB", (60, 40), (10, 20, 30)).save(directory / name)
    library = Library(root=root, scan_now=False)
    library.scan()
    # تاريخان ثابتان: التاريخ المتغيّر يجعل «2026-09» رهناً بيوم التشغيل.
    library.conn.execute(
        "UPDATE items SET date = '2026-09-01 10:00:00' WHERE rel_path LIKE 'src/c1%'"
    )
    library.conn.execute(
        "UPDATE items SET date = '2026-09-02 10:00:00' WHERE rel_path LIKE 'src/c10%'"
    )
    library.conn.commit()
    return library


def answers(library: Library) -> dict[str, set[str]]:
    """جواب كل سؤال كمجموعة مسارات: الترتيب ترتيب عرض، لا ترتيب مطابقة."""
    return {query: {entry.rel_path for entry in library.search(query)} for query in QUERIES}


def without_index(library: Library) -> dict[str, set[str]]:
    library._search_ready = False
    return answers(library)


def with_index(library: Library) -> dict[str, set[str]]:
    library._set_meta(core._SEARCH_META, "")
    library.conn.commit()
    library._search_ready = False
    assert library.ensure_search_index() is not None, "الفهرس لم يُبنَ"
    return answers(library)


def divergences(before: dict[str, set[str]], after: dict[str, set[str]]) -> dict[str, str]:
    return {
        query: (
            f"قبل: {len(before[query])}، بعد: {len(after[query])}،"
            f" في الأول وحده: {sorted(before[query] - after[query])[:3]}،"
            f" في الثاني وحده: {sorted(after[query] - before[query])[:3]}"
        )
        for query in QUERIES
        if before[query] != after[query]
    }


def test_the_two_branches_return_the_same_set(tmp_path: Path) -> None:
    library = build(tmp_path)
    try:
        before = without_index(library)
        after = with_index(library)
        assert divergences(before, after) == {}, divergences(before, after)
    finally:
        library.close()


def test_the_guard_is_not_vacuous(tmp_path: Path) -> None:
    """مساواة بين فراغين ليست حارساً: الأسئلة تُصيب مكتبة فيها صور."""
    library = build(tmp_path)
    try:
        after = with_index(library)
        # «c1» يطابق كل مقطع يبدأ بها: مجلدها و«c10» معه. هذا هو معنى المطابقة
        # الواحد (بادئة المقطع)، لا تفضيل فرع على فرع.
        assert after["c1"] == {f"src/c1/صورة {n}.jpg" for n in range(3)} | {
            f"src/c10/صورة {n}.jpg" for n in range(4)
        }, after["c1"]
        # و«c10» مقطعه وحده: البادئة لا تنزل إلى ما هو أقصر منها.
        assert after["c10"] == {f"src/c10/صورة {n}.jpg" for n in range(4)}, after["c10"]
        assert after["سفر"] == {"سفر/p1.jpg", "سفر/p10.jpg", "سفر/p100.jpg"}
        assert after["zzz"] == set()
        assert sum(1 for paths in after.values() if paths) >= 8, after
    finally:
        library.close()


def test_the_guard_catches_the_two_branches_drifting(tmp_path: Path, monkeypatch) -> None:
    """حارس لا يفشل أبداً ليس حارساً: الشكل القديم (نسختان) يسقط هنا."""
    real_where = core.Library._where

    def old_where(self, category=None, query="", exclude=None, status="ok"):
        clauses = ["status = ?"]
        params: list = [status]
        if category is not None:
            clauses.append("folder = ?" if category == "" else "folder LIKE ?")
            params.append(category if category == "" else category + "%")
        words = [word for word in query.lower().split() if word]
        if words and self._search_ready and all(len(word) >= 3 for word in words):
            clauses.append(
                "rowid IN (SELECT rowid FROM items_fts WHERE items_fts MATCH ?)"
            )
            params.append(
                " AND ".join(
                    "("
                    + " OR ".join('"' + variant + '"' for variant in core.spelling_variants(word))
                    + ")"
                    for word in words
                )
            )
        else:
            for word in words:
                parts = []
                for variant in core.spelling_variants(word):
                    clause = "(instr(lower(name), ?) > 0"
                    params.append(variant)
                    if core.looks_like_a_date(word):
                        clause += " OR instr(lower(substr(date, 1, 16)), ?) > 0"
                        params.append(variant)
                    clause += " OR instr('/' || lower(rel_path), '/' || ?) > 0"
                    params.append(variant)
                    if core.looks_like_a_path(word):
                        clause += " OR instr(lower(rel_path), ?) > 0"
                        params.append(variant)
                    parts.append(clause + ")")
                clauses.append("(" + " OR ".join(parts) + ")")
        if exclude:
            clauses.append("rel_path NOT IN (" + ",".join("?" for _ in exclude) + ")")
            params += list(exclude)
        return " AND ".join(clauses), params

    library = build(tmp_path)
    try:
        before = without_index(library)
        monkeypatch.setattr(core.Library, "_where", old_where)
        after = with_index(library)
        monkeypatch.setattr(core.Library, "_where", real_where)
        found = divergences(before, after)
        # «avel» في وسط مقطع «travel-2024»: الفهرس القديم يجده، والاحتياطي لا.
        assert "avel" in found, found
        assert "قبل: 0" in found["avel"], found["avel"]
    finally:
        library.close()
