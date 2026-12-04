"""The cat in another look (coat, eyes, collar; see coats.py): its frames made
once, kept on disk, and loaded back for the Renderer."""
import hashlib
import json
import shutil

import numpy as np
from PIL import Image

import coats

PROPS = {"yarn", "mug", "spill", "mouse", "tree"}      # frames that aren't the cat


def look_key(look, version=1):
    """Names a look's cache; coats.VERSION is part of it, so a change to the
    recolouring makes the looks afresh."""
    text = json.dumps([look, version], sort_keys=True)
    return hashlib.sha1(text.encode()).hexdigest()[:12]


def is_original(look):
    return all(look.get(k) == v for k, v in coats.ORIGINAL.items())


def build_look(look, frames, cache, progress=None):
    """The cat's frames in `look`, made once and kept as cache/<key>.npz.

    One file rather than a folder of PNGs: Windows' virus scan checks each new
    file on its first read, which made 164 fresh frames take ~9 s to open.
    Keys are frame names ("walk_0", and "left/walk_0" when facing left needs
    its own), each cropped to the cat, with "<name>@" its (x, y) on the
    canvas and "_size" the canvas (w, h).
    """
    out = cache / f"{look_key(look, coats.VERSION)}.npz"
    if out.exists():
        return out
    cache.mkdir(parents=True, exist_ok=True)
    left = coats.needs_left(look)
    paths = sorted(p for p in frames.glob("*_*.png")
                   if not p.name.startswith("_") and p.stem.rsplit("_", 1)[0] not in PROPS)
    arrays = {}

    def keep(key, a):
        box = Image.fromarray(a).getbbox() or (0, 0, 1, 1)
        arrays[key] = a[box[1]:box[3], box[0]:box[2]]
        arrays[key + "@"] = np.array(box[:2])

    for done, path in enumerate(paths, 1):
        a = np.array(Image.open(path).convert("RGBA"))
        arrays["_size"] = np.array([a.shape[1], a.shape[0]])
        right, other = coats.recolor_both(a, look, name=path.stem)
        keep(path.stem, right)
        if left and other is not None:
            keep("left/" + path.stem, other)
        if progress:
            progress(0.9 * done / len(paths))
    partial = out.with_suffix(".part.npz")
    np.savez_compressed(partial, **arrays)
    partial.replace(out)                       # only ever a whole file under the real name
    if progress:
        progress(1.0)
    return out


def load_look(path):
    """{frame name: full-canvas RGBA image} from build_look's file, and the
    same for facing left."""
    data = np.load(path)
    w, h = (int(v) for v in data["_size"])
    right, left = {}, {}
    for key in data.files:
        if key.endswith("@") or key == "_size":
            continue
        canvas = Image.new("RGBA", (w, h))
        x, y = (int(v) for v in data[key + "@"])
        canvas.paste(Image.fromarray(data[key]), (x, y))
        if key.startswith("left/"):
            left[key[5:]] = canvas
        else:
            right[key] = canvas
    return right, left


def tidy(cache, keep):
    """Drop cached looks other than `keep` (each is ~12 MB)."""
    if cache.is_dir():
        for old in cache.iterdir():
            if old.name == keep:
                continue
            if old.is_dir():
                shutil.rmtree(old, ignore_errors=True)
            else:
                old.unlink(missing_ok=True)
