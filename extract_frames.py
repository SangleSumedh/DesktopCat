"""Cut the strips in art/ into aligned animation frames (frames/<anim>_<n>.png).

All frames face RIGHT and share one canvas whose bottom-centre is the cat's
ground point. They are stored at RES times the on-screen base size.
"""
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

import walk_rig

ROOT = Path(__file__).resolve().parent
ART, OUT = ROOT / "art", ROOT / "frames"

RES = 2
CANVAS_W, CANVAS_H = 320 * RES, 200 * RES
HEAD = 42 * RES            # every strip is scaled so the head is this wide

# anim: file, frame count, head width as drawn in that file, horizontal anchor
STRIPS = {
    "sit": ("catsprite2.png", 4, 400, "centre"),
    "stretch": ("cat_stretch_strip.png", 6, 133, "hind"),
    "play": ("cat_paw_play_sprite_strip.jpg", 6, 78, "hind"),
    "jump": ("catsprite5.png", 6, 176, "centre"),
    "sleep": ("cat_sleep_sprite_strip.jpg", 4, 106, "centre"),
    "run": ("cat_sprint_strip.png", 6, 151, "nose"),
}
# a sheet laid out as a grid is read row by row; this reorders those frames
# (run: 0 must be a gathered push-off and 2 the full stretch, for leaps)
ORDER = {"run": (0, 3, 1, 2, 4, 5)}
STRIPS["scamper"] = ("cat_scamper_strip.png", 6, 97, "centre")    # after the mouse
STRIPS["pounce"] = ("cat_pounce_strip.webp", 6, 86, "centre")
STAND = ("catsprite1.png", 509)
BAT_HEAD = 175                    # art/cat_bat.webp: one pose, with a ball to remove
BAT_GROUND, BAT_BALL = 714, (886, 612, 996, 720)
BALL_SIZE, TREE_HEIGHT = 34 * RES, 260 * RES
# in art/cat_tree.webp pixels: where paws rest on each shelf (x, y), and the trunk's left face
SHELVES = [(545, 60), (800, 318), (370, 449)]
BOARDS = [(340, 743), (609, 968), (255, 479)]       # each shelf's board, left and right ends
TRUNK_X = 484
# The other trees, art/trees/<id>.png, in the order the menu lists them. In
# their art's pixels: each shelf as (left, right, y where paws rest), and the
# trunk's left face; then the height to draw the tree at, in base units.
TREES = {
    "rustic": ("Rustic log", [(575, 1150, 440), (1064, 1530, 925), (200, 665, 1276)], 720, 270),
    "birch": ("Birch", [(425, 915, 380), (942, 1321, 880), (400, 840, 1370)], 516, 290),
    "walnut": ("Walnut", [(425, 915, 380), (942, 1321, 880), (400, 840, 1370)], 516, 290),
    "condo": ("Condo", [(1315, 1754, 322), (622, 1116, 710), (1160, 1700, 905)], 1460, 230),
    "cosy": ("Cosy bed", [(470, 1258, 674), (1110, 1480, 1086), (180, 640, 1228)], 498, 270),
}
# the ball itself in art/props.png, without its loose ends (they look odd rolling)
BALL_CIRCLE = (258, 534, 1020, 1296)


def components(mask):
    """8-connected components as a list of (ys, xs) index arrays."""
    h, w = mask.shape
    seen = np.zeros_like(mask)
    found = []
    for y, x in zip(*np.nonzero(mask)):
        if seen[y, x]:
            continue
        seen[y, x] = True
        stack, pts = [(y, x)], []
        while stack:
            cy, cx = stack.pop()
            pts.append((cy, cx))
            for v in range(max(cy - 1, 0), min(cy + 2, h)):
                for u in range(max(cx - 1, 0), min(cx + 2, w)):
                    if mask[v, u] and not seen[v, u]:
                        seen[v, u] = True
                        stack.append((v, u))
        arr = np.array(pts)
        found.append((arr[:, 0], arr[:, 1]))
    return found


def keyed(name):
    art = np.array(Image.open(ART / name).convert("RGBA"))
    r, g, b = (art[..., i].astype(int) for i in range(3))
    art[np.minimum(r, b) - g > 70] = 0          # background and pink fringes
    return art


def shrink(art, k):
    img = Image.fromarray(art).convert("RGBa")
    img = img.resize((round(img.width * k), round(img.height * k)), Image.LANCZOS)
    return np.array(img.convert("RGBA"))


def load(name, head):
    """Key out the magenta, then shrink to the common head size."""
    return shrink(keyed(name), HEAD / head)


def bat_frame():
    """The cat tapping with a front paw, minus the drawn ball and floor line."""
    art = keyed("cat_bat.webp")
    art[BAT_GROUND:] = 0
    mask = Image.new("L", (art.shape[1], art.shape[0]))
    ImageDraw.Draw(mask).ellipse(BAT_BALL, fill=255)
    art[np.array(mask) > 0] = 0
    small = shrink(art, HEAD / BAT_HEAD)
    ys, xs = max(components(small[..., 3] > 40), key=lambda c: len(c[0]))
    keep = np.zeros(small.shape[:2], bool)
    keep[ys, xs] = True
    img = Image.fromarray(small * keep[..., None])
    img = img.crop(img.getbbox())
    return place(img, (CANVAS_W - img.width) / 2)


def ball():
    """The ball from art/props.png."""
    art = keyed("props.png")
    mask = Image.new("L", (art.shape[1], art.shape[0]))
    ImageDraw.Draw(mask).ellipse(BALL_CIRCLE, fill=255)
    img = Image.fromarray(art * (np.array(mask)[..., None] > 0))
    img = img.crop(img.getbbox())
    return Image.fromarray(shrink(np.array(img), BALL_SIZE / img.width))


# trees whose art is recoloured: id -> (the art, which pixels, new colours dark to light)
RECOLOURED = {
    "walnut": ("birch", "wood", [(38, 22, 14), (74, 45, 28), (112, 72, 45), (150, 104, 68)]),
    # the cream plush was too bright to sit beside all day: forest green
    "condo": ("condo", "fabric", [(34, 42, 36), (58, 72, 61), (84, 101, 87), (112, 130, 114)]),
}


def recoloured(art, part, stops):
    """Each pixel of `part` takes the colour on `stops` that its lightness
    picks, so grain, pile and shading stay. "wood" is every warm pixel (the
    birch's cushion stays green); "fabric" the pale, unsaturated ones (the
    condo's sisal posts and doorway stay)."""
    hsv = np.array(Image.fromarray(art[..., :3]).convert("HSV")).astype(int)
    hue, sat = hsv[..., 0] * 360 // 255, hsv[..., 1] / 255
    lum = art[..., :3].astype(float) @ [0.299, 0.587, 0.114] / 255
    if part == "wood":
        where = (hue < 60) | (hue > 340)
    else:
        where = (sat < 0.3) & (lum > 0.45)
    where &= art[..., 3] > 0
    lo, hi = np.percentile(lum[where], [2, 98])
    t = np.clip((lum - lo) / (hi - lo), 0, 1) * (len(stops) - 1)
    i = np.minimum(t.astype(int), len(stops) - 2)
    ramp, f = np.array(stops, float), (t - i)[..., None]
    out = art.copy()
    out[where, :3] = (ramp[i] * (1 - f) + ramp[i + 1] * f)[where].astype(np.uint8)
    return out


def cat_tree(name="cat_tree.webp", shelves=None, trunk=TRUNK_X, height=TREE_HEIGHT, recolour=None):
    """A tree, plus where its shelves are (base units from its bottom centre)."""
    art = keyed(name)
    if recolour:
        art = recoloured(art, *recolour)
    small = shrink(art, 0.25)
    ys, xs = max(components(small[..., 3] > 40), key=lambda c: len(c[0]))
    box = (xs.min() * 4 - 4, ys.min() * 4 - 4, xs.max() * 4 + 8, ys.max() * 4 + 8)
    region = np.zeros_like(art)                    # leaves out the sparkle mark
    region[box[1]:box[3], box[0]:box[2]] = art[box[1]:box[3], box[0]:box[2]]
    left, top, right, bottom = Image.fromarray(region).getchannel("A").point(
        lambda v: 255 if v > 40 else 0).getbbox()
    k = height / (bottom - top)
    img = Image.fromarray(shrink(region[top:bottom, left:right], k))
    base, middle = k / RES, (left + right) / 2
    # each shelf: [x, y, half the width paws may use, board's left end, its right end]
    if shelves is None:                        # the original: one width for all
        spots = [[(x - middle) * base, (bottom - y) * base, 38,
                  (x0 - middle) * base, (x1 - middle) * base]
                 for (x, y), (x0, x1) in zip(SHELVES, BOARDS)]
    else:                                      # paws stay a little inside the edges
        spots = [[((x0 + x1) / 2 - middle) * base, (bottom - y) * base,
                  max(24.0, (x1 - x0) / 2 * base - 6), (x0 - middle) * base,
                  (x1 - middle) * base] for x0, x1, y in shelves]
    layout = {"shelves": spots, "trunk": (trunk - middle) * base}
    return img, layout


def cat_trees():
    """frames/tree_<n>.png for every tree, and tree.json: their names and layouts."""
    img, layout = cat_tree()
    img.save(OUT / "tree_0.png")
    found = [dict(id="classic", name="Classic", **layout)]
    for n, (ident, (name, shelves, trunk, height)) in enumerate(TREES.items(), 1):
        source, *recolour = RECOLOURED.get(ident, (ident,))
        img, layout = cat_tree(f"trees/{source}.png", shelves, trunk, height * RES, recolour)
        img.save(OUT / f"tree_{n}.png")
        found.append(dict(id=ident, name=name, **layout))
    (OUT / "tree.json").write_text(json.dumps(found, indent=1))


def reading_order(blobs):
    """Blobs row by row (top first), each row left to right."""
    blobs = sorted(blobs, key=lambda c: c[0].mean())
    gap = 0.5 * float(np.median([c[0].max() - c[0].min() for c in blobs]))
    rows = [[blobs[0]]]
    for b in blobs[1:]:
        if b[0].mean() - rows[-1][-1][0].mean() > gap:
            rows.append([])
        rows[-1].append(b)
    return [b for row in rows for b in sorted(row, key=lambda c: c[1].min())]


def cats(name, count, head):
    """The `count` largest blobs of a strip, left to right, each tightly cropped."""
    sheet = load(name, head)
    blobs = sorted(components(sheet[..., 3] > 40), key=lambda c: -len(c[0]))[:count]
    if len(blobs) < count or len(blobs[-1][0]) < 0.3 * len(blobs[0][0]):
        raise SystemExit(f"{name}: could not find {count} separate cats")
    out = []
    for ys, xs in reading_order(blobs):
        mask = np.zeros(sheet.shape[:2], bool)
        mask[ys, xs] = True
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):     # keep soft edges
            mask |= np.roll(mask, (dy, dx), (0, 1)) & (sheet[..., 3] > 0)
        img = Image.fromarray(sheet * mask[..., None])
        out.append(img.crop(img.getbbox()))
    return out


def anchor(img, kind):
    """x inside the image that should stay put from frame to frame."""
    if kind == "centre":
        return img.width / 2
    if kind == "nose":
        return img.width - 40 * RES
    alpha = np.array(img)[..., 3]              # leftmost hind paw / tail on the floor
    return float(np.nonzero(alpha[-6 * RES:].max(0) > 40)[0][0]) + 30 * RES


def place(img, x):
    canvas = Image.new("RGBA", (CANVAS_W, CANVAS_H))
    canvas.paste(img, (round(x), CANVAS_H - img.height))
    return canvas


def standing_frame():
    img = cats(STAND[0], 1, STAND[1])[0]
    return place(img, (CANVAS_W - img.width) / 2)


# anim: file, frames in the file, which to keep, height of the first frame in base units
BY_HEIGHT = {
    "spin": ("cat_loaf_views.png", 3, (0, 1, 2), 76),     # front, side, back
    "surprise": ("cat_surprise.png", 1, (0,), 115),
    "back": ("cat_back.webp", 1, (0,), 140),          # spare: not used yet
    "huh": ("cat_huh_strip.png", 4, (0, 1, 2, 3), 134),
    # frames 1 and 2 dangle the tail below the floor, so they are skipped
    "roll": ("cat_roll_strip.png", 6, (0, 3, 4, 5), 80),
}


def pieces(art, count):
    """The `count` largest blobs of keyed art, left to right, as boxes and masks."""
    small = shrink(art, 0.25)
    blobs = sorted(components(small[..., 3] > 40), key=lambda c: -len(c[0]))[:count]
    out = []
    for ys, xs in sorted(blobs, key=lambda c: c[1].min()):
        mask = np.zeros(small.shape[:2], bool)
        mask[ys, xs] = True
        for _ in range(2):                              # grow to keep the soft edges
            for shift in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                mask |= np.roll(mask, shift, (0, 1))
        full = np.array(Image.fromarray(mask).resize((art.shape[1], art.shape[0]), Image.NEAREST))
        only = Image.fromarray(art * full[..., None])
        out.append(only.crop(only.getchannel("A").point(lambda v: 255 if v > 40 else 0).getbbox()))
    return out


def by_height(name, count, keep, height):
    images = pieces(keyed(name), count)
    k = height * RES / images[0].height
    out = [Image.fromarray(shrink(np.array(images[i]), k)) for i in keep]
    return [place(i, (CANVAS_W - i.width) / 2) for i in out]


def item(name, width=None, height=None, keep_all=False):
    """A small prop, `width` or `height` base units big."""
    art = keyed(name)
    if keep_all:                                      # a splash is many pieces
        h, w = art.shape[:2]
        art[int(h * .86):, int(w * .86):] = 0         # the sparkle mark
        img = Image.fromarray(art)
        img = img.crop(img.getchannel("A").point(lambda v: 255 if v > 40 else 0).getbbox())
    else:
        img = pieces(art, 1)[0]
    k = width * RES / img.width if width else height * RES / img.height
    return Image.fromarray(shrink(np.array(img), k))


def main():
    OUT.mkdir(exist_ok=True)
    for old in OUT.glob("*.png"):
        old.unlink()
    frames = {}
    for anim, (name, count, head, kind) in STRIPS.items():
        images = cats(name, count, head)
        images = [images[i] for i in ORDER.get(anim, range(count))]
        points = [anchor(i, kind) for i in images]
        # centre the row on the canvas without breaking the common anchor
        shift = float(np.median([i.width / 2 - p for i, p in zip(images, points)]))
        frames[anim] = [place(i, CANVAS_W / 2 - p - shift) for i, p in zip(images, points)]
    frames["walk"] = walk_rig.build(standing_frame(), RES)
    frames["bat"] = [bat_frame()]
    for anim, spec in BY_HEIGHT.items():
        frames[anim] = by_height(*spec)

    for anim, images in frames.items():
        for n, img in enumerate(images):
            img.save(OUT / f"{anim}_{n}.png")
    ball().save(OUT / "yarn_0.png")
    item("mug.png", height=32).save(OUT / "mug_0.png")
    item("mug_spilled.png", width=52, keep_all=True).save(OUT / "spill_0.png")
    item("toy_mouse.png", width=54).save(OUT / "mouse_0.png")
    cat_trees()

    # Contact sheet for eyeballing the result (every 4th walk frame).
    rows = [(a, f[::4] if a == "walk" else f) for a, f in frames.items()]
    contact = Image.new("RGBA", (CANVAS_W * 6, CANVAS_H * len(rows)), (70, 150, 120, 255))
    for r, (_, images) in enumerate(rows):
        for n, img in enumerate(images[:6]):
            contact.alpha_composite(img, (n * CANVAS_W, r * CANVAS_H))
    contact.resize((contact.width // 2, contact.height // 2), Image.LANCZOS).save(OUT / "_contact.png")
    print(f"wrote {sum(map(len, frames.values())) + 2} frames to {OUT}")


if __name__ == "__main__":
    import sys
    if sys.argv[1:] == ["trees"]:              # just the trees; leaves the cat alone
        cat_trees()
    else:
        main()
