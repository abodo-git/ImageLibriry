"""الملف التنفيذي يُبنى كل يوم، ولا يصل إلى يد أحد بلا وسم.

قيس قبل الإصلاح: البناء كان يعمل فقط حين يختار من يشغّل الوظيفة خيار
``build``، وهو فارغ افتراضياً — فمرّت أيام لم يُبنَ فيها الملف التنفيذي مرة
واحدة، ولم يكن في السجل ما يقول ذلك. ووظيفة لا تعمل إلا بطلب لا تُصدَّق:
نجاحها في المرة الوحيدة التي جُرِّبت لا يقول إنها ما زالت تعمل.

والقاعدة الثانية في الملف نفسه: البناء ليس نشراً. الرفع والإصدار مشروطان
بوسم، فما يُبنى من فرع يُثبت أنه يُبنى ولا يترك ملفاً يُنزَّل.
"""

from __future__ import annotations

from pathlib import Path

WORKFLOW = Path(__file__).resolve().parent.parent / ".github" / "workflows" / "windows.yml"


def _text() -> str:
    return WORKFLOW.read_text(encoding="utf-8")


def _step_block(name: str) -> str:
    """جسم الخطوة المسماة، من سطر ``- name:`` إلى الخطوة التالية."""
    lines = _text().splitlines()
    marker = f"      - name: {name}"
    start = None
    for number, line in enumerate(lines):
        if line.rstrip() == marker:
            start = number
            break
    assert start is not None, f"no step named {name!r}"
    body = [lines[start]]
    for line in lines[start + 1 :]:
        if line.startswith("      - name: "):
            break
        body.append(line)
    return "\n".join(body)


def test_a_build_runs_without_anyone_asking() -> None:
    """التشغيل المجدول موجود، ومهمة البناء تعمل فيه — لا البوابة وحدها."""
    text = _text()
    assert "\n  schedule:\n" in text, "the workflow has no schedule trigger"
    assert 'cron: "' in text, "the schedule carries no cron"

    build_if = ""
    for line in text.splitlines():
        if line.startswith("    if: ${{ inputs.build == true"):
            build_if = line
            break
    assert build_if, "the build job has no if: condition"
    assert "github.event_name == 'schedule'" in build_if, (
        "the scheduled run would skip the build: " + build_if
    )
    assert "inputs.build == true" in build_if, (
        "a manual run can no longer ask for a build: " + build_if
    )


def test_a_build_from_a_branch_leaves_nothing_to_download() -> None:
    """الرفع والإصدار مشروطان بوسم: بناءُ فرع لا ينتج ملفاً يُنزَّل."""
    upload = _step_block("Upload the artifact")
    assert "if: startsWith(github.ref, 'refs/tags/')" in upload, upload

    publish = _step_block("Publish the exe, or say why it was left alone")
    assert "if: startsWith(github.ref, 'refs/tags/')" in publish, publish


def test_the_built_file_says_what_it_was() -> None:
    """البناء اليومي لا يرفع ملفاً، فالأثر نفسه يجب أن يقول ما بُني."""
    said = _step_block("Say what was built")
    assert "GITHUB_STEP_SUMMARY" in said, said
    assert "sha256sum" in said and "stat -c%s" in said, said
