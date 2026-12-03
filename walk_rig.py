"""Builds a smooth walk cycle by animating the legs and tail of ONE standing pose.

Rigging a single drawing keeps the markings identical while the cat steps.
Outlines are in base canvas units on art/catsprite1.png, as placed by
extract_frames.standing_frame().
"""
import math

import numpy as np
from PIL import Image, ImageDraw

FRAMES = 24
STANCE = 0.65           # share of the cycle each paw spends on the ground
REACH = 13.0            # paw travels +-REACH around the hip
CYCLE = 2 * REACH / STANCE      # ground covered per cycle, in base canvas units
PAW = 12                # height of the part of a leg that moves rigidly
LIFT = 8.0

# outline, hip y, ground y, paw-minus-hip x as drawn, resting x, gait phase, near side
LEGS = {
    "far_hind": ([(143, 164), (147, 158), (162, 158), (158, 166), (150, 172), (149, 178),
                  (154, 184), (163, 189), (165, 197), (145, 197), (137, 188), (134, 180),
                  (133, 170), (139, 167)], 163, 196, 5, -2, .50, False),
    "far_fore": ([(208, 162), (224, 158), (223, 166), (223, 180), (225, 186), (231, 190),
                  (231, 199), (214, 199), (213, 190), (210, 180), (208, 170)],
                 163, 197, 6, 4, .75, False),
    "near_hind": ([(111, 160), (141, 160), (141, 166), (131, 170), (123, 174), (122, 178),
                   (122, 188), (128, 192), (128, 200), (109, 200), (109, 175), (107, 170),
                   (110, 164)], 162, 199, -7, -2, .00, True),
    "near_fore": ([(185, 162), (208, 162), (206, 168), (205, 180), (206, 188), (213, 192),
                   (213, 200), (194, 200), (191, 190), (189, 180), (187, 172)],
                  163, 200, 6, 4, .25, True),
}


def _sample(src, sx, sy):
    """Bilinear lookup in a float premultiplied image; outside is transparent."""
    h, w = src.shape[:2]
    padded = np.pad(src, ((1, 2), (1, 2), (0, 0)))
    sx, sy = np.clip(sx + 1, 0, w + 1), np.clip(sy + 1, 0, h + 1)
    x0, y0 = np.floor(sx).astype(int), np.floor(sy).astype(int)
    fx, fy = (sx - x0)[..., None], (sy - y0)[..., None]
    return ((padded[y0, x0] * (1 - fx) + padded[y0, x0 + 1] * fx) * (1 - fy) +
            (padded[y0 + 1, x0] * (1 - fx) + padded[y0 + 1, x0 + 1] * fx) * fy)


def _step(phase):
    """(horizontal position -1..1, lift 0..1) of a paw at this point in the cycle."""
    if phase < STANCE:                       # planted: slides straight back
        return 1 - 2 * phase / STANCE, 0.0
    u = (phase - STANCE) / (1 - STANCE)      # swinging forward through the air
    return -math.cos(math.pi * u), math.sin(math.pi * u)


def _over(bottom, top):
    return top + bottom * (1 - top[..., 3:] / 255)


def build(image, res):
    """FRAMES RGBA images of the walk cycle; `image` is at `res` x base units."""
    art = np.array(image.convert("RGBa")).astype(float)
    h, w = art.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w].astype(float)

    taken = np.zeros((h, w), bool)
    below = np.zeros((h, w), bool)
    layers = {}
    for name, (outline, hip, *_) in sorted(LEGS.items(), key=lambda kv: not kv[1][-1]):
        mask = Image.new("1", (w, h))
        ImageDraw.Draw(mask).polygon([(x * res, y * res) for x, y in outline], fill=1)
        own = np.array(mask) & ~taken
        taken |= own
        below |= own & (yy >= hip * res)
        layers[name] = art * (own & (yy >= (hip - 6) * res))[..., None]
    # leftovers under the belly belong to no leg and would float (the tail stays)
    stray = (yy > 170 * res) & (xx > 106 * res) & ~taken
    body = art * (~below & ~stray)[..., None]

    out = []
    for n in range(FRAMES):
        t = n / FRAMES
        bob = res * (1 - math.cos(4 * math.pi * t)) / 2
        sway = 4 * res * math.sin(2 * math.pi * t)
        tip = np.clip((116 * res - xx) / (46 * res), 0, 1) ** 2      # tail end moves most
        torso = _sample(body, xx, yy - bob - sway * tip)

        posed = {}
        for name, (_, hip, ground, drawn, rest, offset, _near) in LEGS.items():
            swing, lift = _step((t + offset) % 1)
            lift *= LIFT * res
            hip, ground = hip * res, ground * res
            top, ankle = hip + bob, ground - PAW * res
            # rows: the thigh compresses, the paw moves up rigidly
            upper = hip + (yy - top) * (ankle - hip) / (ankle - lift - top)
            sy = np.where(yy < top, yy - bob, np.where(yy < ankle - lift, upper, yy + lift))
            bend = np.clip((sy - hip) / (ankle + 4 * res - hip), 0, 1)
            shift = (rest + REACH * swing - drawn) * res * bend
            posed[name] = _sample(layers[name], xx - shift, sy)

        frame = _over(posed["far_hind"], posed["far_fore"])
        frame = _over(frame, torso)
        frame = _over(_over(frame, posed["near_hind"]), posed["near_fore"])
        pixels = np.clip(frame + 0.5, 0, 255).astype(np.uint8)
        np.minimum(pixels[..., :3], pixels[..., 3:], out=pixels[..., :3])
        out.append(Image.frombytes("RGBa", (w, h), pixels.tobytes()).convert("RGBA"))
    return out
