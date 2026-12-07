"""Physical pixel order of the room strip — one place, every engine.

The strip is mounted with its data-in end on one side of the monitor while the
engines all draw left-to-right, so the frame has to be mirrored once, right
before the UDP send. WLED's own per-segment `rev` does not apply to realtime
(DRGB) data, and this firmware would not register an uploaded ledmap, so the
mirror lives here.

Flip STRIP_REVERSED if the strip is ever re-mounted the other way round.
"""

STRIP_REVERSED = True


def order(px):
    """Reverse a flat [r,g,b, r,g,b, ...] sequence, pixel-wise."""
    if not STRIP_REVERSED:
        return px
    n = len(px) // 3
    return [px[i * 3 + j] for i in range(n - 1, -1, -1) for j in range(3)]


def order_frame(frame):
    """Reverse a (n_pixels, 3) array along the pixel axis."""
    return frame[::-1] if STRIP_REVERSED else frame
