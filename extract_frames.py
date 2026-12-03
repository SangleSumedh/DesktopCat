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
    "stretch": ("catsprite3.png", 5, 192, "hind"),
    "play": ("cat_paw_play_sprite_strip.jpg", 6, 78, "hind"),
    "jump": ("catsprite5.png", 6, 176, "centre"),
    "sleep": ("cat_sleep_sprite_strip.jpg", 4, 106, "centre"),
    "run": ("cat_sprint_sprite_strip.jpg", 6, 47, "nose"),
}
STRIPS["pounce"] = ("cat_pounce_strip.webp", 6, 86, "centre")
STAND = ("catsprite1.png", 509)
BAT_HEAD = 175                    # art/cat_bat.webp: one pose, with a ball to remove
BAT_GROUND, BAT_BALL = 714, (886, 612, 996, 720)
BALL_SIZE, TREE_HEIGHT = 34 * RES, 260 * RES
# in art/cat_tree.webp pixels: where paws rest on each shelf (x, y), and the trunk's left face
SHELVES = [(545, 60), (800, 318), (370, 449)]
TRUNK_X = 484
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


def cat_tree():
    """The tree, plus where its shelves are (base units from its bottom centre)."""
    art = keyed("cat_tree.webp")
    small = shrink(art, 0.25)
    ys, xs = max(components(small[..., 3] > 40), key=lambda c: len(c[0]))
    box = (xs.min() * 4 - 4, ys.min() * 4 - 4, xs.max() * 4 + 8, ys.max() * 4 + 8)
    region = np.zeros_like(art)                    # leaves out the sparkle mark
    region[box[1]:box[3], box[0]:box[2]] = art[box[1]:box[3], box[0]:box[2]]
    left, top, right, bottom = Image.fromarray(region).getchannel("A").point(
        lambda v: 255 if v > 40 else 0).getbbox()
    k = TREE_HEIGHT / (bottom - top)
    img = Image.fromarray(shrink(region[top:bottom, left:right], k))
    base, middle = k / RES, (left + right) / 2
    layout = {"shelves": [[(x - middle) * base, (bottom - y) * base] for x, y in SHELVES],
              "trunk": (TRUNK_X - middle) * base}
    return img, layout


def cats(name, count, head):
    """The `count` largest blobs of a strip, left to right, each tightly cropped."""
    sheet = load(name, head)
    blobs = sorted(components(sheet[..., 3] > 40), key=lambda c: -len(c[0]))[:count]
    if len(blobs) < count or len(blobs[-1][0]) < 0.3 * len(blobs[0][0]):
        raise SystemExit(f"{name}: could not find {count} separate cats")
    out = []
    for ys, xs in sorted(blobs, key=lambda c: c[1].min()):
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
    "tilt": ("cat_huh.webp", 1, (0,), 138),
    # frames 1 and 2 dangle the tail below the floor, so they are skipped
    "roll": ("cat_roll_strip.png", 6, (0, 3, 4, 5), 80),
    "knead": ("cat_knead_strip.png", 4, (0, 1, 2, 3), 134),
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
    tree, layout = cat_tree()
    tree.save(OUT / "tree_0.png")
    (OUT / "tree.json").write_text(json.dumps(layout))

    # Contact sheet for eyeballing the result (every 4th walk frame).
    rows = [(a, f[::4] if a == "walk" else f) for a, f in frames.items()]
    contact = Image.new("RGBA", (CANVAS_W * 6, CANVAS_H * len(rows)), (70, 150, 120, 255))
    for r, (_, images) in enumerate(rows):
        for n, img in enumerate(images[:6]):
            contact.alpha_composite(img, (n * CANVAS_W, r * CANVAS_H))
    contact.resize((contact.width // 2, contact.height // 2), Image.LANCZOS).save(OUT / "_contact.png")
    print(f"wrote {sum(map(len, frames.values())) + 2} frames to {OUT}")


if __name__ == "__main__":
    main()
