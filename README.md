# Desktop Cat

A cat that lives on your screen, animated from the strips in `art/`.

**Start:** download `DesktopCat.exe` from [Releases](https://github.com/SangleSumedh/DesktopCat/releases/latest) and double-click it (or run `cat.pyw` if you have Python).
**Quit:** `Ctrl+Alt+Q`, or right-click the cat and choose Quit.

## Playing with the cat

| Do this | The cat |
|---|---|
| Click | meows and purrs, with hearts |
| Double-click | after half a second, chases the pointer until it catches it or you sweep it through the cat |
| Triple-click | extra purring |
| Click 6 times quickly | gets annoyed and runs off |
| Drag and let go | dangles, then falls (you can throw it) |
| Right-click | opens the menu |
| `Ctrl+Alt+H` | hides or shows the cat |
| `Ctrl+Alt+G` | ghost mode: all clicks pass through it |

On its own it walks, runs, sits, blinks, loafs, grooms, stretches, plays with its ball, chases the
cursor now and then, climbs the cat tree (it appears in the far right corner only
when the cat goes near),
climbs onto windows that aren't maximised, and naps on the
bottom edge of the screen or on top of the taskbar.

The menu also has: always chase my mouse, climb on windows, hide during
full-screen apps, show or hide the cat tree, start with Windows (off by default), and three sizes.

## Moods

- Rest the pointer near it while it sits: slow blink, the cat way of saying "I love you"
- Whip the pointer past it: it jumps back, then chases the pointer until it catches it
- Come back after a couple of minutes away: it greets you
- Ignore it for a while: it comes over to ask for attention
- Wiggle the pointer low down beside it and it may hunt it, once in a while
- Sometimes it gets the zoomies

## Requirements

Windows, Python 3, `pip install pillow numpy`.

## Files

- `art/`: the source strips (magenta or transparent background)
- `extract_frames.py`: cuts the strips into `frames/` (rerun if the art changes)
- `walk_rig.py`: animates the legs and tail of one frame into a 24-frame walk (outlines fit `art/catsprite1.png`)
- `brain.py`: behaviour and physics (speeds and habits are tuned here)
- `render.py`: squash and stretch, cross-fades, hearts, "z"s, speech bubbles
- `cat.pyw`: the transparent always-on-top window, mouse input and menu
- `test_cat.py`: checks that run without opening a window
- `build.py`: packages everything into `dist/DesktopCat.exe`; the `.exe` keeps its
  settings in `%LOCALAPPDATA%\DesktopCat`

## Releases

Pre-built `DesktopCat.exe` binaries are distributed under [GitHub Releases](https://github.com/SangleSumedh/DesktopCat/releases) rather than committed to `dist/`.

To build `dist/DesktopCat.exe` from source:

```bash
pip install pyinstaller pillow numpy
python build.py
```
