"""Build dist/DesktopCat.exe:  python build.py   (needs: pip install pyinstaller pillow numpy)"""
import shutil
import sys
import tempfile
from pathlib import Path

import PyInstaller.__main__
from PIL import Image

ROOT = Path(__file__).resolve().parent


def face():
    """The cat's face, cut from the front-facing sit, as a square picture."""
    cat = Image.open(ROOT / "frames" / "sit_0.png")
    cat = cat.crop(cat.getbbox())
    side = round(cat.width * 1.04)
    square = Image.new("RGBA", (side, side))
    square.alpha_composite(cat.crop((0, 0, cat.width, min(side, cat.height))),
                           ((side - cat.width) // 2, 0))
    return square


def make_icon(path):
    face().resize((256, 256), Image.LANCZOS).save(
        path, sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])


def main():
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        icon = tmp / "cat.ico"
        make_icon(icon)
        frames = tmp / "frames"          # only what the app loads
        shutil.copytree(ROOT / "frames", frames, ignore=shutil.ignore_patterns("_*"))
        add = ";" if sys.platform == "win32" else ":"
        PyInstaller.__main__.run([
            str(ROOT / "cat.pyw"),
            "--name", "DesktopCat", "--onefile", "--noconsole", "--noconfirm", "--clean",
            "--icon", str(icon),
            "--paths", str(ROOT),
            "--add-data", f"{frames}{add}frames",
            "--add-data", f"{ROOT / 'sounds'}{add}sounds",
            "--exclude-module", "tkinter",
            "--distpath", str(ROOT / "dist"),
            "--workpath", str(tmp / "work"),
            "--specpath", str(tmp),
        ])
    exe = ROOT / "dist" / "DesktopCat.exe"
    print(f"built {exe} ({exe.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
