"""Turns the brain's state into a premultiplied-alpha picture."""
import math
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from PIL import Image, ImageDraw, ImageFont

FRAMES = Path(__file__).resolve().parent / "frames"
BASE_W, BASE_H = 360, 290          # canvas in base units; paws sit at bottom-centre
RES = 2                            # frames are stored at RES x base units
FADE = 0.13
CACHE_LIMIT = 140       # posed frames kept, roughly 40 MB
SQUASH_STEP = 50        # squash/stretch rounded to 1/50: landings reuse their frames
LEAPS = ("jump", "pounce")   # quick pose changes: made ready on load, not mid-air
FX_RATE = 12            # hearts, "z"s and bubbles redraw this many times a second


def _bgra(img):
    """Premultiplied image in the byte order Windows wants."""
    r, g, b, a = img.split()
    return Image.merge("RGBA", (b, g, r, a)).convert("RGBa")


def _clamped(img):
    """To numpy, keeping colour <= alpha (resampling can overshoot)."""
    out = np.array(img)
    np.minimum(out[..., :3], out[..., 3:], out=out[..., :3])
    return out


@lru_cache(maxsize=64)
def _font(size, bold=True):
    try:
        return ImageFont.truetype("segoeuib.ttf" if bold else "segoeui.ttf", size)
    except OSError:
        return ImageFont.load_default(size)


@lru_cache(maxsize=8)
def _symbols(size):
    try:
        return ImageFont.truetype("seguisym.ttf", size)
    except OSError:
        return _font(size)


class Splash:
    """Shown while the frames load: the cat's face in a ring that fills up."""
    SIZE = 120                          # base units across
    RING = 7                            # ring thickness, base units
    ACCENT = (222, 172, 46)             # golden
    TRACK = (128, 128, 128, 120)        # the unfilled ring, visible on any wallpaper

    def __init__(self, scale, sit=None):
        """`sit` is the front-facing sit frame to take the face from (RGBA array)."""
        n = round(self.SIZE * scale)
        r_out, r_in = n / 2 - 1, n / 2 - 1 - self.RING * scale
        y, x = np.mgrid[:n, :n] + 0.5 - n / 2
        dist = np.hypot(x, y)
        # 1 inside the ring, fading over one pixel at both edges
        ring = np.clip(r_out - dist + 0.5, 0, 1) * np.clip(dist - r_in + 0.5, 0, 1)
        self.where = ring > 0                                 # only these pixels change
        self.ring = ring[self.where]
        self.angle = ((np.arctan2(x, -y) / (2 * np.pi)) % 1)[self.where]   # 0 at top, clockwise
        self.edge = 1.5 / (2 * np.pi * r_out)                 # a soft end, ~1.5 px

        face = self._face(round(2 * (r_in - 3 * scale)), sit)
        base = Image.new("RGBA", (n, n))
        base.alpha_composite(face, ((n - face.width) // 2, (n - face.height) // 2))
        track = np.zeros((n, n, 4), np.float32)
        track[...] = self.TRACK
        track[..., 3] *= ring
        base.alpha_composite(Image.fromarray(track.round().astype(np.uint8)))
        self.base = _clamped(_bgra(base))
        self.under = self.base[self.where].astype(np.float32)
        b, g, r = self.ACCENT[2], self.ACCENT[1], self.ACCENT[0]
        self.accent = np.array([b, g, r, 255], np.float32)

    @staticmethod
    def _face(side, sit=None):
        """The head and chest of the front-facing sit, cut into a circle `side` across."""
        cat = (Image.fromarray(sit) if sit is not None
               else Image.open(FRAMES / "sit_0.png").convert("RGBA"))
        cat = cat.crop(cat.getbbox())
        crop = round(cat.width * 1.04)
        # centre on the head (the tail curls out to one side, so the whole
        # picture's middle isn't the face's)
        alpha = np.array(cat.getchannel("A"))[: crop // 2] > 40
        cols = np.flatnonzero(alpha.any(axis=0))
        mid = (cols[0] + cols[-1] + 1) / 2
        square = Image.new("RGBA", (crop, crop))
        square.alpha_composite(cat, (round(crop / 2 - mid), crop // 20))
        square = square.resize((side, side), Image.LANCZOS)
        ss = 4
        mask = Image.new("L", (side * ss, side * ss))
        ImageDraw.Draw(mask).ellipse((0, 0, side * ss - 1, side * ss - 1), fill=255)
        alpha = np.array(square.getchannel("A"), np.float32)
        alpha *= np.array(mask.resize((side, side), Image.LANCZOS), np.float32) / 255
        square.putalpha(Image.fromarray(alpha.round().astype(np.uint8)))
        return square

    def picture(self, progress):
        """Premultiplied BGRA array with the ring `progress` (0..1) full."""
        p = max(0.0, min(1.0, progress))
        fill = self.ring * np.clip((p - self.angle) / self.edge, 0, 1)
        out = self.base.copy()
        out[self.where] = (self.under + (self.accent - self.under) * fill[:, None]).round()
        return out


class Renderer:
    def __init__(self, scale, progress=None, look=None):
        self.look = look
        self.set_scale(scale, progress)

    def set_scale(self, scale, progress=None, look=False):
        """Load every frame at `scale`; `progress(fraction)` is called as they load.

        `look` is the cat's frames in another coat, as packs.load_look gives
        them ({name: image}, {name: image facing left}): they replace the
        plain ones. None for the plain cat; False keeps the current look.
        """
        if look is not False:
            self.look = look
        sprites, left = {}, {}            # swapped in at the end, never seen half-full
        paths = sorted(p for p in FRAMES.glob("*_*.png") if not p.name.startswith("_"))
        dressed, dressed_left = self.look or ({}, {})
        jobs = []
        for path in paths:                        # includes the props
            jobs.append((sprites, path, dressed.get(path.stem, path)))
            if path.stem in dressed_left:
                jobs.append((left, path, dressed_left[path.stem]))
        for done, (into, path, source) in enumerate(jobs, 1):
            name, n = path.stem.rsplit("_", 1)
            picture = source if isinstance(source, Image.Image) else Image.open(source)
            img = _bgra(picture.convert("RGBA"))
            size = (max(1, round(img.width * scale / RES)), max(1, round(img.height * scale / RES)))
            img = img.resize(size, Image.LANCZOS)
            # clamped once here, so posing it later never has to
            into[name, int(n)] = Image.frombuffer("RGBa", img.size, _clamped(img).tobytes(),
                                                  "raw", "RGBa", 0, 1)
            if progress:
                progress(done / len(jobs))
        self.s = scale
        self.w, self.h = round(BASE_W * scale), round(BASE_H * scale)
        self.sprites, self.left = sprites, left
        self.cache = {}
        self.boxes = {}                   # where each cached frame has pixels
        self.props = {}
        self.fx_key = self.fx = self.fx_body = self.fx_out = None
        self.key = None
        self.shown = self.previous = None
        self.fade = 0.0
        for name, n in list(self.sprites):    # warm up the leaps, both ways round
            if name in LEAPS:
                for facing in (1, -1):
                    self._body((name, n), facing, 1.0, 1.0)

    # a sprite placed on the canvas with squash/stretch and mirroring
    def _body(self, pose, facing, sx, sy):
        key = (pose, facing, round(sx * SQUASH_STEP) / SQUASH_STEP,
               round(sy * SQUASH_STEP) / SQUASH_STEP)
        if key in self.cache:
            self.cache[key] = body = self.cache.pop(key)        # now the most recent
            return body
        img = self.sprites[pose]
        if facing < 0:
            img = self.left.get(pose, img).transpose(Image.FLIP_LEFT_RIGHT)
        if key[2] != 1 or key[3] != 1:
            # bilinear: quick, and it can't overshoot, so the sprite stays clamped
            img = img.resize((max(1, round(img.width * key[2])),
                              max(1, round(img.height * key[3]))), Image.BILINEAR)
        x, y = (self.w - img.width) // 2, self.h - img.height
        left, top = max(0, x), max(0, y)
        right, bottom = min(self.w, x + img.width), min(self.h, y + img.height)
        canvas = np.zeros((self.h, self.w, 4), np.uint8)
        canvas[top:bottom, left:right] = np.asarray(img)[top - y:bottom - y, left - x:right - x]
        if len(self.cache) >= CACHE_LIMIT:
            old = self.cache.pop(next(iter(self.cache)))        # least recently used
            self.boxes.pop(id(old), None)
        self.cache[key] = canvas
        self.boxes[id(canvas)] = (top, bottom, left, right)
        return canvas

    def frame(self, brain, dt):
        """BGRA premultiplied uint8 array of shape (h, w, 4)."""
        anim, index = brain.pose
        # Cross-fade between different poses; walk/run cycles stay crisp.
        key = (anim, index if anim in ("sleep", "stretch", "pounce", "roll", "huh") else 0)
        body = self._body(brain.pose, brain.facing, brain.sx, brain.sy)
        if key != self.key:
            quick = {anim, self.key[0] if self.key else anim} & {"jump", "run", "pounce", "bat", "scamper"}
            self.previous, self.fade = self.shown, (FADE * 0.5 if quick else FADE)
            self.fade_len = self.fade
            self.key = key
        self.shown = body
        if brain.state == "spin":                   # turning must stay crisp
            self.fade = 0.0
        if self.fade > 0 and self.previous is not None:
            a = int(256 * (1 - self.fade / self.fade_len))
            body = self._blend(self.previous, body, a)
            self.fade -= dt

        if brain.particles or brain.bubble_t > 0:
            body = self._with_effects(body, brain)
        return body

    def _blend(self, before, after, a):
        """`a`/256 of the way from one frame to the other, worked out only
        where either has pixels (the rest of the canvas is empty in both)."""
        boxes = [self.boxes.get(id(f)) for f in (before, after)]
        if None in boxes:
            top, bottom, left, right = 0, self.h, 0, self.w
        else:
            top, bottom = min(b[0] for b in boxes), max(b[1] for b in boxes)
            left, right = min(b[2] for b in boxes), max(b[3] for b in boxes)
        out = np.zeros_like(after)
        region = (slice(top, bottom), slice(left, right))
        size = (right - left, bottom - top)
        one, two = (Image.frombuffer("RGBA", size, np.ascontiguousarray(f[region]),
                                     "raw", "RGBA", 0, 1) for f in (before, after))
        out[region] = np.asarray(Image.blend(one, two, a / 256))   # in C: ~4x numpy
        return out

    def _with_effects(self, body, brain):
        """Lay hearts, "z"s and bubbles over the cat, doing as little as possible:
        they redraw at FX_RATE, only the area they cover is blended, and an
        unchanged picture is returned as the very same array."""
        particles = [dict(q, age=int(q["age"] * FX_RATE) / FX_RATE) for q in brain.particles]
        fade = min(1.0, brain.bubble_t * 4)
        bubble = (brain.bubble, int(fade * 8)) if brain.bubble_t > 0 else None
        key = (tuple((q["kind"], q["age"], q["x"], q["y"]) for q in particles),
               bubble, brain.facing)
        if key != self.fx_key:
            view = SimpleNamespace(particles=particles, bubble=brain.bubble,
                                   bubble_t=bubble[1] / 32 if bubble else 0.0,
                                   facing=brain.facing)
            layer = self._effects(view)
            box = layer.getbbox()
            self.fx = box and (box, np.array(_bgra(layer.crop(box))).astype(np.uint16))
            self.fx_key, self.fx_body = key, None
        if body is not self.fx_body:
            out = body
            if self.fx:
                (left, top, right, bottom), fx = self.fx
                out = body.copy()
                under = out[top:bottom, left:right].astype(np.uint16)
                out[top:bottom, left:right] = fx + under * (255 - fx[..., 3:]) // 255
            self.fx_body, self.fx_out = body, out
        return self.fx_out

    def _effects(self, brain):
        s = self.s
        layer = Image.new("RGBA", (self.w, self.h))
        draw = ImageDraw.Draw(layer)
        for p in brain.particles:
            k = p["age"] / p["life"]
            alpha = int(255 * min(1.0, (1 - k) * 2, k * 6))
            x = self.w / 2 + (p["x"] + math.sin(p["age"] * 3 + p["phase"]) * 7) * s
            y = self.h - (p["y"] + k * 65) * s
            if p["kind"] == "z":
                draw.text((x + k * 22 * s * brain.facing, y), "z",
                          font=_font(max(8, int((14 + 14 * k) * s))), anchor="mm",
                          fill=(255, 255, 255, alpha), stroke_width=max(1, int(2 * s)),
                          stroke_fill=(60, 60, 110, alpha))
            elif p["kind"] in ("?", "!", "anger", "note"):
                text, colour = {"?": ("?", (255, 255, 255)), "!": ("!", (255, 220, 60)),
                                "anger": ("#", (230, 50, 50)),
                                "note": ("\u266a", (120, 190, 255))}[p["kind"]]
                font = (_font(max(10, int(28 * s))) if p["kind"] != "note"
                        else _symbols(max(10, int(30 * s))))
                draw.text((x, y), text, font=font, anchor="mm", fill=colour + (alpha,),
                          stroke_width=max(1, int(2 * s)), stroke_fill=(50, 35, 60, alpha))
            else:
                r = 6.5 * s
                colour = (240, 70, 110, alpha)
                draw.ellipse((x - 2 * r, y - r, x, y + r), fill=colour)
                draw.ellipse((x, y - r, x + 2 * r, y + r), fill=colour)
                draw.polygon([(x - 1.9 * r, y + .4 * r), (x + 1.9 * r, y + .4 * r),
                              (x, y + 2.2 * r)], fill=colour)
        if brain.bubble_t > 0 and brain.bubble:
            alpha = int(255 * min(1.0, brain.bubble_t * 4))
            font = _font(max(10, int(17 * s)))
            width = draw.textlength(brain.bubble, font=font) + 22 * s
            height = 28 * s
            x, bottom = self.w / 2 + brain.facing * 28 * s, self.h - 150 * s
            draw.rounded_rectangle((x - width / 2, bottom - height, x + width / 2, bottom),
                                   radius=13 * s, fill=(255, 255, 255, alpha),
                                   outline=(60, 45, 40, alpha), width=max(1, int(2 * s)))
            draw.polygon([(x - 6 * s, bottom - 2), (x + 6 * s, bottom - 2),
                          (x - brain.facing * 8 * s, bottom + 9 * s)],
                         fill=(255, 255, 255, alpha))
            draw.text((x, bottom - height / 2), brain.bubble, font=font, anchor="mm",
                      fill=(60, 45, 40, alpha))
        return layer

    def prop(self, name, n=0):
        """A still prop, same format as frame(); cached so redraws are free."""
        key = "prop", name, n
        if key not in self.props:
            self.props[key] = _clamped(self.sprites[name, n])
        return self.props[key]

    def item(self, kind, facing):
        """The mug, its spill or the toy mouse."""
        if (kind, facing) not in self.props:
            img = self.sprites[kind, 0]
            if facing < 0:
                img = img.transpose(Image.FLIP_LEFT_RIGHT)
            self.props[kind, facing] = _clamped(img)
        return self.props[kind, facing]

    def item_scene(self, thing):
        """The mug (standing, falling turned, or spilt) with any coffee drops
        in flight: (picture, left, top) on screen."""
        if thing.get("turn") is not None:                     # tumbling: by its middle
            degrees = round(math.degrees(thing["turn"]) / 4) * 4 % 360
            key = "turned", thing["facing"], thing["side"] * degrees
            if key not in self.props:
                img = self.sprites["mug", 0]
                if thing["facing"] < 0:
                    img = img.transpose(Image.FLIP_LEFT_RIGHT)
                self.props[key] = img.rotate(-thing["side"] * degrees, Image.BICUBIC, expand=True)
            img = self.props[key]
            left = round(thing["cx"] - img.width / 2)
            top = round(thing["cy"] - img.height / 2)
        else:
            if not thing.get("drops"):
                picture = self.item(thing["kind"], thing["facing"])
                h, w = picture.shape[:2]
                return picture, round(thing["x"] - w / 2), round(thing["y"] - h)
            img = self.sprites[thing["kind"], 0]
            if thing["facing"] < 0:
                img = img.transpose(Image.FLIP_LEFT_RIGHT)
            left, top = round(thing["x"] - img.width / 2), round(thing["y"] - img.height)
        drops = thing.get("drops") or []
        if not drops:
            return _clamped(img), left, top
        # a canvas round the cup and every drop, drawn as small pixel blobs
        sizes = [max(2, round(d[4] * self.s)) for d in drops]
        x0 = min([left] + [round(d[0]) - n for d, n in zip(drops, sizes)])
        y0 = min([top] + [round(d[1]) - n for d, n in zip(drops, sizes)])
        x1 = max([left + img.width] + [round(d[0]) + n for d, n in zip(drops, sizes)])
        y1 = max([top + img.height] + [round(d[1]) + n for d, n in zip(drops, sizes)])
        canvas = Image.new("RGBa", (x1 - x0, y1 - y0))
        canvas.paste(img, (left - x0, top - y0))
        draw = ImageDraw.Draw(canvas)
        for d, n in zip(drops, sizes):
            x, y = round(d[0]) - x0, round(d[1]) - y0
            draw.rectangle((x - n // 2, y - n // 2, x - n // 2 + n - 1, y - n // 2 + n - 1),
                           fill=(74, 44, 24, 255))
            if n >= 3:                                        # a glint
                draw.point((x - n // 2, y - n // 2), fill=(138, 92, 58, 255))
        return _clamped(canvas), x0, y0

    def yarn(self, spin):
        """The rolling yarn ball, same format as frame()."""
        img = self.sprites["yarn", 0]
        side = int(max(img.size) * 1.5)
        canvas = Image.new("RGBa", (side, side))
        canvas.paste(img, ((side - img.width) // 2, (side - img.height) // 2))
        return _clamped(canvas.rotate(-math.degrees(spin), Image.BICUBIC))
