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
CACHE_LIMIT = 90        # posed frames kept, roughly 25 MB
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


class Renderer:
    def __init__(self, scale):
        self.set_scale(scale)

    def set_scale(self, scale):
        self.s = scale
        self.w, self.h = round(BASE_W * scale), round(BASE_H * scale)
        self.sprites = {}
        for path in FRAMES.glob("*_*.png"):       # includes the props
            if path.name.startswith("_"):
                continue
            name, n = path.stem.rsplit("_", 1)
            img = _bgra(Image.open(path).convert("RGBA"))
            size = (max(1, round(img.width * scale / RES)), max(1, round(img.height * scale / RES)))
            self.sprites[name, int(n)] = img.resize(size, Image.LANCZOS)
        self.cache = {}
        self.props = {}
        self.fx_key = self.fx = self.fx_body = self.fx_out = None
        self.key = None
        self.shown = self.previous = None
        self.fade = 0.0

    # a sprite placed on the canvas with squash/stretch and mirroring
    def _body(self, pose, facing, sx, sy):
        key = (pose, facing, round(sx, 2), round(sy, 2))
        if key not in self.cache:
            img = self.sprites[pose]
            if facing < 0:
                img = img.transpose(Image.FLIP_LEFT_RIGHT)
            if key[2] != 1 or key[3] != 1:
                img = img.resize((max(1, round(img.width * key[2])),
                                  max(1, round(img.height * key[3]))), Image.BICUBIC)
            canvas = Image.new("RGBa", (self.w, self.h))
            canvas.paste(img, ((self.w - img.width) // 2, self.h - img.height))
            if len(self.cache) >= CACHE_LIMIT:
                del self.cache[next(iter(self.cache))]          # oldest first
            self.cache[key] = _clamped(canvas)
        return self.cache[key]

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
            body = ((self.previous.astype(np.uint16) * (256 - a) +
                     body.astype(np.uint16) * a) >> 8).astype(np.uint8)
            self.fade -= dt

        if brain.particles or brain.bubble_t > 0:
            body = self._with_effects(body, brain)
        return body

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

    def prop(self, name):
        """A still prop, same format as frame(); cached so redraws are free."""
        if name not in self.props:
            self.props[name] = _clamped(self.sprites[name, 0])
        return self.props[name]

    def item(self, kind, facing):
        """The mug, its spill or the toy mouse."""
        if (kind, facing) not in self.props:
            img = self.sprites[kind, 0]
            if facing < 0:
                img = img.transpose(Image.FLIP_LEFT_RIGHT)
            self.props[kind, facing] = _clamped(img)
        return self.props[kind, facing]

    def yarn(self, spin):
        """The rolling yarn ball, same format as frame()."""
        img = self.sprites["yarn", 0]
        side = int(max(img.size) * 1.5)
        canvas = Image.new("RGBa", (side, side))
        canvas.paste(img, ((side - img.width) // 2, (side - img.height) // 2))
        return _clamped(canvas.rotate(-math.degrees(spin), Image.BICUBIC))
