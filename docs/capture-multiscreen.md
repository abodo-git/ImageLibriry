# Capture across screens and scales

The capture overlay is one full-screen window on one monitor, holding a single
image of every monitor's pixels squeezed into that window. That cannot be made
correct with better arithmetic: at that point the window and the pixels are
different objects, and the mapping factor is a guess that has to be wrong
somewhere.

Until this is fixed the overlay refuses the setups it cannot draw correctly and
says why (see `unsupported_reason` in `capture.py`, tested with two monitors and
with 150% scaling). A refusal is a temporary state, not the answer.

## Two honest designs

**A. One overlay window per monitor.** Each monitor gets its own full-screen
window, its own frozen grab at that monitor's native pixels, and its own origin.
A drag happens inside exactly one window, so the pointer-to-pixel mapping is
local: one window, one scale, one origin.

**B. One window spanning the virtual desktop.** One window covers the union of
all monitors, including negative origins, with the union image inside it.

| | A. one window per monitor | B. one window over the union |
| --- | --- | --- |
| DPI | each window takes its monitor's DPI, so the image is 1:1 with that monitor's pixels | a window has one DPI; on Windows with per-monitor scaling the content is rescaled on the monitors whose scale differs, so the image is not 1:1 anywhere except the primary |
| Drag mapping | local to the window the drag started in: one scale, one origin | one mapping across monitors of different scale; every crossing is a conversion, and the conversion is where the error lives |
| Negative origins | each window carries its own origin; the union never enters the hot path | the window must be positioned at the union origin, which Windows does not always honour across mixed DPI |
| Mixed DPI | the normal case, handled by construction | the case that breaks |
| Cost | N windows: dismissal, focus, z-order, and a home for the results strip | one window: simpler lifecycle, but the geometry is unsolvable in the mixed-DPI case |

**Pick: A.** The reason is not that it is simpler, it is that it removes the
cross-monitor conversion from the drawing path. A rectangle is always drawn
inside the window it was dragged in, at that window's own scale, and the crop is
taken from that monitor's own grab at native pixels. B keeps the conversion and
hopes the arithmetic holds; on a laptop with an external screen at a different
scale it does not.

What A costs, and has to be built: a window per monitor with its own grab and
origin; dismissal that closes all of them; a drag that belongs to exactly one
window (the one where the button went down); and the results strip drawn on that
same window, so it appears where the selection is. Everything else (search, the
two marks, the sentence) is unchanged.

## The invariant

A rectangle drawn on any monitor lands on exactly those pixels of that monitor,
at any scale, including negative origins and mixed DPI across screens.

## The pass/fail table

Every row is measured on a real Windows session and reports the geometry it
measured, not a claim. Columns:

- setup: how many monitors, their positions, and each monitor's scale
- enumerated monitors: what `monitors()` returned, `(x, y, w, h, scale)` per monitor
- overlay coverage: the rectangles the overlay windows actually occupied
- drag: the pointer path in screen pixels (start and end)
- selection drawn: the rectangle that appeared on screen, in screen pixels
- crop: the pixel rectangle handed to the search, in that monitor's coordinates
- error: `dx, dy, dw, dh` between the drag and the crop
- verdict: pass when all four errors are 0, fail otherwise

Rows to run:

1. one monitor, 100%
2. one monitor, 125%, 150%, 175%, 200%
3. two monitors, same scale, secondary to the right
4. two monitors, secondary to the left (negative origin)
5. two monitors, secondary above (negative origin on y)
6. two monitors, mixed DPI (laptop 150% plus external 100%)
7. drag started on the secondary, app window on the primary
8. drag that crosses the boundary between two monitors

Rows 7 and 8 also say what the tool does when a drag crosses screens: with
design A the drag belongs to the monitor it started on, and the part outside it
is not selected. That is a decision to state in the interface, not a bug to
discover later.
