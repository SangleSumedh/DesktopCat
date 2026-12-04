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
| Drag it while it loafs | stays loafed and settles where you put it |
| Right-click | opens the menu |
| `Ctrl+Alt+H` | hides or shows the cat |
| `Ctrl+Alt+G` | ghost mode: all clicks pass through it |

## Tricks and easter eggs

All of these are also in the right-click menu under **Tricks**.

| Do this | The cat |
|---|---|
| Circle the pointer around it three times | does the spinning cat: spins, stares, spins again |
| Pick it up and shake it | lands with a "huh?" |
| Rest the pointer on it while it sits | rolls over for a belly rub |
| Come back after a while away | sometimes brings you a toy mouse |
| **Tricks → Peekaboo** | slips half behind the screen edge and watches you |
| **Tricks → Sit on my window** | jumps onto the window you are using, then dozes there |
| **Tricks → Chase a mouse** (now and then on its own) | tucks in and watches the mouse, then chases and pounces on it |
| Work for an hour without a three-minute pause | comes over, meows and stretches: time for a break |

Naps are curled up or belly up, half and half (it hops off the cat tree to sprawl), and last three to seven
minutes. Rarely, it also says "huh?" or pushes a mug over.
Tick **Sounds** in the menu (off by default) to hear it: purring while it
loafs or sleeps, a meow when you click or pick it up and when it greets you, and sounds for the
spin and huh tricks.
Tick **Background music** (also off by default) for quiet looping music at 3% volume; it pauses
while the cat is hidden.
**Surprise me with easter eggs** in the menu turns off the circling, shaking, gift and rare
random tricks.
From 11 pm to 6 am it naps more and can still get the zoomies (**Sleepy at night** in the menu).
**Remind me to take breaks** turns the hourly reminder off. The window visit needs a window that
isn't maximised, with **Climb on windows** ticked.

On its own it walks, runs, sits, blinks, loafs, grooms, stretches, plays with its ball, chases the
cursor now and then, climbs the cat tree (it appears in the far right corner only
when the cat goes near),
climbs onto windows that aren't maximised, and naps on the
bottom edge of the screen or on top of the taskbar.

The menu also has: always chase my mouse, climb on windows, hide during
full-screen apps, show or hide the cat tree, start with Windows (off by default), and three sizes.

## Moods

- Rest the pointer near it while it sits: slow blink, the cat way of saying "I love you"
- Whip the pointer past it (unless it is loafing): it jumps back, then chases the pointer until it catches it
- Come back after a couple of minutes away: it greets you
- Ignore it for a while: it comes over to ask for attention
- Wiggle the pointer low down beside it and it may hunt it, once in a while
- Sometimes it gets the zoomies

## Updates

The `.exe` asks GitHub for the latest release shortly after starting and every six hours
(turn off with **Check for updates automatically**). It only downloads after you say yes, and
keeps the file only if it matches the release's SHA-256.

## Requirements

Windows, Python 3, `pip install pillow numpy`.

## Files

- `art/`: the source strips (magenta or transparent background)
- `extract_frames.py`: cuts the strips into `frames/` (rerun if the art changes)
- `walk_rig.py`: animates the legs and tail of one frame into a 24-frame walk (outlines fit `art/catsprite1.png`)
- `brain.py`: behaviour and physics (speeds and habits are tuned here)
- `render.py`: squash and stretch, cross-fades, hearts, "z"s, speech bubbles
- `cat.pyw`: the transparent always-on-top window, mouse input and menu
- `music.py`: the background music player
- `updater.py`, `version.py`: the update check; `test_updater.py` tests it offline
- `test_cat.py`: checks that run without opening a window
- `build.py`: packages everything into `dist/DesktopCat.exe`; the `.exe` keeps its
  settings in `%LOCALAPPDATA%\DesktopCat`

## Releases

Pre-built `DesktopCat.exe` binaries are distributed under [GitHub Releases](https://github.com/SangleSumedh/DesktopCat/releases) rather than committed to `dist/`.

For the Microsoft Store, `python build_store.py` makes `dist/store/*.msix` (see
`STORE_LISTING.md` and `PRIVACY.md`). That version leaves updating to the Store.

To publish an update: raise `VERSION` in `version.py`, build, then create a release tagged
`v<VERSION>` with `DesktopCat.exe` attached.

To build `dist/DesktopCat.exe` from source:

```bash
pip install pyinstaller pillow numpy
python build.py
```

## Licence

The code is under the [MIT License](LICENSE). The cat artwork is all rights reserved, and the
Pixabay audio keeps its own licence (see Credits).

## Credits

Audio from [Pixabay](https://pixabay.com/) (used under the Pixabay Content License):

- Background music (`sounds/music.mp3`): [Medieval Folk Music](https://pixabay.com/music/modern-classical-medieval-folk-music-505203/) by **Watermelon_Beats**
- Purr (`sounds/purr.wav`): `purring cat_01` (ID `63402`) by **freesound_community** on Pixabay
- Meow 1 (`sounds/meow1.wav`): `cat-meow` (ID `81626`) by **freesound_community** on Pixabay
- Meow 2 (`sounds/meow2.wav`): [Cat Meow 1 FX](https://pixabay.com/sound-effects/cat-meow-1-fx-306178/) by **SOUND_GARAGE**
- Meow 3 (`sounds/meow3.wav`): [Cat Meow 8 FX](https://pixabay.com/sound-effects/cat-meow-8-fx-306184/) by **SOUND_GARAGE**

(`sounds/spin.wav` and `sounds/huh.wav` are synthesized procedurally by `make_sounds.py`.)
