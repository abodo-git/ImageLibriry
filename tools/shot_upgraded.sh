#!/bin/bash
# صورة للشاشة على مكتبة للقراءة فقط (أو قابلة للكتابة): أداة القياس التي ترى
# ما يراه صاحب المكتبة. تُنادى من `tests/test_write_buttons_are_greyed_in_read_only.py`
# بمقاس واحد في الحالتين، فتُقارن البكسلات لا الأعلام.
#   الاستعمال: shot_upgraded.sh <out.png> [width] [height] [display]
#   يرسم الشاشة على مكتبة **بشكل نسخة سابقة**: المصغرات موجودة وبصمة القياس
#   غائبة، وهي الحالة التي يفتح فيها صاحب المكتبة نسخته بعد التحديث.
set -u
OUT="$1"; WW="${2:-1200}"; WH="${3:-850}"; DISP="${4:-:8${RANDOM:0:1}}"
cd "$(dirname "$0")/.." || exit 1
BASE=$(mktemp -d /tmp/shot-XXXX)
export XDG_CONFIG_HOME="$BASE/config"
export IMAGELIBRARY_FAILURE_LOG="$BASE/logs/failures.log"
.venv/bin/python - "$BASE" <<'PY' || exit 1
import os, sys
from pathlib import Path
base = Path(sys.argv[1])
root = base / "lib"
from PIL import Image
for i in range(6):
    p = root / "Data" / ("رحلاتي" if i % 2 else "أعمال") / f"2026-09-0{i+1}_101010.jpg"
    p.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (800, 600), (30 + i * 20, 60, 120)).save(p)
from core import Library, save_library_root
lib = Library(root=root, scan_now=False)
lib.scan()
while lib.fill_missing_thumbs(50):
    pass
lib.close()
# الحالة بعد التحديث: المصغرات على القرص، وبصمة القياس غائبة.
lib = Library(root=root, scan_now=False)
lib.conn.execute("UPDATE items SET thumb_stamp = NULL")
lib.conn.commit()
lib.close()
save_library_root(root)
PY
Xvfb "$DISP" -screen 0 1600x1000x24 -dpi 96 >"$BASE/xvfb.log" 2>&1 &
XPID=$!
sleep 2
export DISPLAY="$DISP"
xfwm4 >"$BASE/wm.log" 2>&1 &
WM=$!
sleep 2
.venv/bin/python main.py >"$BASE/app.log" 2>&1 &
APP=$!
sleep 14
WID=$(xdotool search --class "flet" 2>/dev/null | tail -1)
if [ -z "$WID" ]; then echo "NO_WINDOW"; tail -5 "$BASE/app.log"; kill $APP $WM $XPID 2>/dev/null; exit 1; fi
xdotool windowsize "$WID" "$WW" "$WH"; sleep 4
GEO=$(xwininfo -id "$WID" | awk '/Absolute upper-left X/{x=$4} /Absolute upper-left Y/{y=$4} /Width/{w=$2} /Height/{h=$2} END{print x, y, w, h}')
mkdir -p "$(dirname "$OUT")"
xwd -root -silent -display "$DISP" > "$BASE/root.xwd"
ffmpeg -y -loglevel error -i "$BASE/root.xwd" "$BASE/root.png"
.venv/bin/python - "$GEO" "$BASE/root.png" "$OUT" <<'PY'
import sys
from PIL import Image
x, y, w, h = (int(v) for v in sys.argv[1].split())
Image.open(sys.argv[2]).crop((x, y, x + w, y + h)).save(sys.argv[3])
print("SHOT", sys.argv[3])
PY
kill $APP 2>/dev/null; kill $WM 2>/dev/null; sleep 1; kill $XPID 2>/dev/null
rm -rf "$BASE"
