"""Coats, eye colours and collars for the cat, made by recolouring its frames.

The app calls:
    OPTIONS                      what the customise window offers, and swatch colours
    recolor(rgba, look, left)    one frame (H x W x 4 uint8, straight alpha) in a look
    recolor_both(rgba, look)     (facing right, facing left or None), sharing the work
    needs_left(look)             True when facing left needs its own frames (odd eyes)

A coat drawn by hand can sit in frames/coats/<coat name>/<frame>.png (same names
and size as frames/): it is used as-is instead of a recolour, then eyes and
collar apply.
"""
from pathlib import Path

import numpy as np
from PIL import Image

DRAWN = Path(__file__).resolve().parent / "frames" / "coats"
VERSION = 2          # bump when recolouring changes: cached looks are then made again

# Where the nose is (x, y on the frame's canvas) in frames that draw it brown,
# in shadow, where its colour can't tell it from the fur: it's kept as drawn.
NOSES = {"sleep_0": (435, 318), "sleep_1": (435, 316), "sleep_2": (433, 316),
         "sleep_3": (433, 317), "jump_4": (474, 299)}

# ------------------------------------------------------------ the choices
# coat: dark-to-light colour ramp the fur's lightness is mapped onto
COATS = {
    "Original": None,
    "Ginger": [(58, 26, 12), (150, 68, 24), (224, 128, 58), (250, 196, 138)],
    "Silver": [(32, 32, 38), (92, 92, 102), (165, 165, 175), (222, 222, 230)],
    "Tuxedo": [(12, 11, 16), (28, 26, 34), (52, 49, 60), (92, 88, 102)],
    "Cream": [(122, 86, 58), (198, 158, 114), (234, 204, 164), (250, 236, 212)],
    "Chocolate": [(36, 20, 14), (92, 54, 34), (148, 98, 68), (200, 158, 122)],
}
# eyes: (hue in degrees, saturation x, brightness x)
EYES = {
    "Green": None,
    "Amber": (40, 1.15, 1.05),
    "Copper": (24, 1.25, 0.95),
    "Blue": (205, 1.1, 1.05),
    "Odd-eyed": "odd",
}
ODD = ("Blue", "Amber")            # the cat's right eye, its left eye
# collar: (hue in degrees, saturation x, brightness x)
COLLARS = {
    "Red": None,
    "Blue": (215, 1.0, 1.15),
    "Green": (135, 0.9, 0.95),
    "Pink": (330, 0.55, 1.35),
    "Purple": (275, 0.85, 1.05),
    "Black": (230, 0.15, 0.4),
}
ORIGINAL = {"coat": "Original", "eyes": "Green", "collar": "Red"}

# swatches for the customise window: (fill, second colour or None)
SWATCH = {
    "coat": {"Original": ((186, 140, 96), (226, 132, 58)),
             **{k: (tuple(v[2]), tuple(v[0])) for k, v in COATS.items() if v}},
    "eyes": {"Green": ((150, 170, 60), None), "Amber": ((214, 160, 40), None),
             "Copper": ((196, 100, 36), None), "Blue": ((70, 140, 214), None),
             "Odd-eyed": ((70, 140, 214), (214, 160, 40))},
    "collar": {"Red": ((210, 40, 46), None), "Blue": ((50, 100, 220), None),
               "Green": ((40, 160, 80), None), "Pink": ((240, 130, 180), None),
               "Purple": ((140, 70, 200), None), "Black": ((40, 38, 46), None)},
}
OPTIONS = {"coat": list(COATS), "eyes": list(EYES), "collar": list(COLLARS)}


def needs_left(look):
    return look.get("eyes") == "Odd-eyed"


# ------------------------------------------------------------ finding parts
def _hsv(rgb):
    h = np.array(Image.fromarray(rgb).convert("HSV")).astype(np.float32)
    return h[..., 0] * (360 / 256), h[..., 1] / 255, h[..., 2] / 255


def _grow(m, steps):
    for _ in range(steps):
        g = m.copy()
        g[1:] |= m[:-1]; g[:-1] |= m[1:]; g[:, 1:] |= m[:, :-1]; g[:, :-1] |= m[:, 1:]
        m = g
    return m


def _clumps(m, k, need):
    """Only pixels in solid patches: drops thin edge pixels that share a colour."""
    c = np.pad(m.astype(np.int32), k).cumsum(0).cumsum(1)
    c = np.pad(c, ((1, 0), (1, 0)))
    n = c[2 * k + 1:, 2 * k + 1:] - c[:-2 * k - 1, 2 * k + 1:] \
        - c[2 * k + 1:, :-2 * k - 1] + c[:-2 * k - 1, :-2 * k - 1]
    return m & (n >= need)


def _pieces(m):
    """Connected pieces of a mask, as lists of (y, x)."""
    todo = set(zip(*np.nonzero(m)))
    while todo:
        stack, piece = [todo.pop()], []
        while stack:
            y, x = stack.pop()
            piece.append((y, x))
            for n in ((y + 1, x), (y - 1, x), (y, x + 1), (y, x - 1),
                      (y + 1, x + 1), (y - 1, x - 1), (y + 1, x - 1), (y - 1, x + 1)):
                if n in todo:
                    todo.remove(n)
                    stack.append(n)
        yield piece


def _bands(m, long=28, big=90):
    """Only the long or big pieces: the collar, not the nose that shares its red."""
    out = np.zeros_like(m)
    for piece in _pieces(m):
        ys, xs = zip(*piece)
        if len(piece) >= big or max(max(xs) - min(xs), max(ys) - min(ys)) >= long:
            out[tuple(np.array(piece).T)] = True
    return out


def parts(a):
    """Masks of the coat, collar, ear/nose pink, bell and eyes in one frame."""
    h, s, v = _hsv(a[..., :3])
    op = a[..., 3] > 0
    warm = (h < 50) | (h >= 330)
    collar = op & ((h < 14) | (h >= 340)) & (s > 0.55) & (v > 0.35)
    pink = op & ((h >= 330) | (h < 14)) & (s > 0.2) & (s <= 0.55) & (v > 0.62)
    coat = op & warm & (s > 0.2) & ~collar & ~pink & (v > 0.06)
    # the bell shares the fur's colours: find it by where it is, under the collar
    gold = op & (h >= 22) & (h < 64) & (s > 0.28) & (v > 0.38)
    bell = _grow(collar, 8) & op & (h >= 36) & (h < 64) & (s > 0.4) & (v > 0.78)
    for _ in range(7):
        bell = _grow(bell, 1) & gold
    coat &= ~bell
    eyes = op & (h >= 46) & (h < 150) & (s > 0.22) & (v > 0.2) & ~bell
    eyes = _clumps(eyes, 4, 10)
    collar_solid = _grow(_bands(_clumps(collar, 3, 12)), 1) & collar
    return dict(coat=coat, collar=collar_solid, bell=bell, eyes=eyes, hsv=(h, s, v))


def _eye_sides(e, gap=5):
    """Image-left eye (the cat's right in front and side views) and the other."""
    cols = np.flatnonzero(e.any(0))
    if len(cols) == 0:
        return e, e
    breaks = np.flatnonzero(np.diff(cols) > gap)
    if len(breaks) == 0:
        return e, np.zeros_like(e)          # one eye showing: the near one
    left = e.copy()
    left[:, cols[breaks[0]] + 1:] = False
    return left, e & ~left


# ------------------------------------------------------------ recolouring
def _ramp(t, stops):
    stops = np.array(stops, np.float32)
    x = np.linspace(0, 1, len(stops))
    return np.stack([np.interp(t, x, stops[:, c]) for c in range(3)], -1)


def _lum(rgb):
    return rgb[..., :3].astype(np.float32) @ np.array([0.299, 0.587, 0.114], np.float32) / 255


def _shift(a, where, spec):
    """Set the hue of `where` pixels, scaling saturation and brightness."""
    if spec is None or not where.any():
        return
    hue, sk, vk = spec
    few = np.ascontiguousarray(a[where, :3][None])          # just these pixels, as one row
    hsv = np.array(Image.fromarray(few).convert("HSV")).astype(np.float32)
    hsv[..., 0] = round(hue * 256 / 360) % 256
    hsv[..., 1] = np.clip(hsv[..., 1] * sk, 0, 255)
    hsv[..., 2] = np.clip(hsv[..., 2] * vk, 0, 255)
    rgb = np.array(Image.fromarray(hsv.round().astype(np.uint8), "HSV").convert("RGB"))
    a[where, :3] = rgb[0]


def recolor(a, look, left=False, name=None):
    """`a` in `look`; `left` gives the frame for facing left (odd eyes swap)."""
    right, other = recolor_both(a, look, name, left)
    return other if left and other is not None else right


def recolor_both(a, look, name=None, left=True):
    """The frame in `look` facing right, and facing left when that differs
    (else None). Finding the parts and the coat is done once for both."""
    coat = look.get("coat", "Original")
    drawn = DRAWN / coat / f"{name}.png" if name else None
    drawn = drawn if drawn and drawn.exists() else None
    if drawn:
        a = np.array(Image.open(drawn).convert("RGBA"))
    box = Image.fromarray(a).getbbox()          # work on the cat only, not the empty canvas
    if not box:
        return a, None
    x0, y0, x1, y1 = max(0, box[0] - 2), max(0, box[1] - 2), box[2] + 2, box[3] + 2
    cat = np.ascontiguousarray(a[y0:y1, x0:x1])
    p = parts(cat)
    if name in NOSES:                           # leave the nose as drawn
        nx, ny = NOSES[name][0] - x0, NOSES[name][1] - y0
        yy, xx = np.ogrid[:cat.shape[0], :cat.shape[1]]
        p["coat"] &= (xx - nx) ** 2 + (yy - ny) ** 2 > 6.5 ** 2
    if COATS.get(coat) and not drawn:
        t = np.clip((_lum(cat[p["coat"]]) - 0.12) / (0.78 - 0.12), 0, 1)
        cat[p["coat"], :3] = _ramp(t, COATS[coat]).round().astype(np.uint8)
    _shift(cat, p["collar"], COLLARS.get(look.get("collar")))

    def placed(piece):
        out = np.zeros_like(a)
        out[y0:y1, x0:x1] = piece
        return out

    eyes = EYES.get(look.get("eyes"))
    if eyes != "odd":
        _shift(cat, p["eyes"], eyes)
        return placed(cat), None
    near, far = _eye_sides(p["eyes"])
    out = []
    for facing_left in (False, True) if left else (False,):
        piece = cat.copy()
        right_eye, left_eye = EYES[ODD[0]], EYES[ODD[1]]
        if facing_left:                         # flipped later: the near eye is its left
            right_eye, left_eye = left_eye, right_eye
        _shift(piece, near, right_eye)
        _shift(piece, far, left_eye)
        out.append(placed(piece))
    return out[0], (out[1] if len(out) > 1 else None)
