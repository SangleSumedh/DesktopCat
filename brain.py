"""The cat's behaviour, moods and physics. No Windows or drawing code in here.

Coordinates are screen pixels; (x, y) is the point between the cat's paws.
`world` supplies: floor_at(x, y), x_range(), top_at(x, y), platforms(),
cursor(), idle_seconds(), tree() -> (x of the cat tree's left trunk, floor y) or None,
active_window() -> id of the window being used, hour() -> 0 to 23.
Platforms with a negative id are the shelves of the cat tree.
"""
import bisect
import math
import random

from walk_rig import CYCLE as WALK_CYCLE, FRAMES as WALK_FRAMES

GRAVITY = 1900.0
LEAP_GRAVITY = 1500.0   # long hunting leaps hang in the air a little
WALK_SPEED = 55.0
RUN_SPEED = 440.0
RUN_STRIDE = 39.0       # distance per run frame
TAP_GAP = 0.5           # taps closer than this belong together; then they are counted
BAT_REACH = 106         # ball x minus cat x when the paw taps it
MUG_HALF, MUG_TALL = 17, 32    # the mug's half width and height
MUG_PAW = 67            # mug x minus cat x when the sitting swat (play) reaches it
# stand, half down, the full bow, half up, back arched with eyes shut, stand
STRETCH = [(0, .6), (1, .55), (2, 1.4), (3, .45), (4, 1.0), (5, .7)]
RESTING = ("sit", "loaf", "sleep", "groom")
CIRCLES = 3             # times round the cat with the pointer to make it spin
# the four views of a turn (front, right, back, left): pose and which way it faces
TURN = ((("spin", 0), 1), (("spin", 1), 1), (("spin", 2), 1), (("spin", 1), -1))
SPIN_TIME = 3.5         # each of the two spins
SPIN_PAUSE = 1.3        # the startled look between them
# (start, end) of every note in one spin of sounds/spin.wav; the second spin repeats
# them SPIN_TIME + SPIN_PAUSE later. The cat turns only while a note is sounding.
BEATS = ((0.00, .11), (.14, .26), (.29, .41), (.44, .55), (.58, .71),
         (.87, .99), (1.02, 1.14), (1.16, 1.28), (1.31, 1.43), (1.45, 1.57), (1.60, 1.72),
         (1.75, 1.86), (1.89, 2.01), (2.04, 2.16), (2.19, 2.30), (2.33, 2.46),
         (2.62, 2.74), (2.77, 2.89), (2.91, 3.03), (3.06, 3.18), (3.20, 3.32), (3.35, 3.48))
BREAK = 0.08            # a silence longer than this is a stop, not just the next note
SLEEP = (180, 420)      # seconds asleep in one go
NIGHT = (23, 6)         # sleepy from the first hour until the second
WORK_SPELL = 3600       # seconds at the computer before it suggests a break
AWAY = 180              # this long without input counts as having had one
MOUSE_SPEED = RUN_SPEED * 1.01          # a whisker faster than the cat
MOUSE_TIRED = 170.0     # once it runs out of puff
ZOOM_SPEED = 670.0      # flat out, well above an ordinary run
ZOOM_STRIDE = 46.0      # distance per sprint frame at that speed
TURN_TIME = 0.18        # her skid when it doubles back
MOUSE_CHASE = (8, 12)   # seconds it runs before it tires
PEEK_SLIDE = 0.8        # seconds to slip behind the screen edge, and to come back


class Brain:
    def __init__(self, world, scale=1.0, rng=None):
        self.world = world
        self.s = scale
        self.rng = rng or random.Random()
        lo, hi = world.x_range()
        self.x = lo + (hi - lo) * 0.7
        self.y = world.floor_at(self.x, 0)
        self.vx = self.vy = 0.0
        self.facing = -1
        self.platform = None          # id being stood on, None = taskbar
        self.explore = True           # may jump onto windows
        self.chase_always = False
        self.energy = 0.8
        self.state, self.t, self.data = "sit", 0.0, {}
        self.pose = ("sit", 0)
        self.sx = self.sy = 1.0
        self.lift = 0.0               # little hops that don't leave the current state
        self.particles = []
        self.bubble, self.bubble_t = "", 0.0
        self.meow = False             # set when it has something to say aloud
        self.yarn = None              # dict(x, y, vx, spin)
        self.item = None              # mug, spill or toy mouse lying about
        self.prey = None              # a live mouse, drawn like an item
        self.easter_eggs = True       # tricks that set themselves off
        self.night_mode = True
        self.break_reminder = True
        self.active = 0.0             # seconds at the computer since the last real break
        self._circle = (None, 0.0, 0.0)       # pointer angle, total turned, since when
        self.clicks = []
        self.taps = 0                 # taps in the current quick run
        self.zoom_left = 0
        self.hunting = False          # double-tapped: after the pointer until caught
        self.clock = 0.0
        self.cursor_speed = 0.0
        self.cursor_still = 0.0
        self._last_cursor = world.cursor()
        self._last_idle = 0.0
        self.last_touch = 0.0         # when someone last paid attention
        self.next = {"chase": 150.0, "love": 6.0, "startle": 15.0, "curious": 10.0,
                     "stalk": 240.0, "belly": 20.0, "spin": 0.0,
                     "mouse": 120.0}
        self.teasing = 0.0            # how long the pointer has played near the cat
        self._enter_sit(3.0)

    # ------------------------------------------------------------ helpers
    def set_state(self, state, **data):
        self.state, self.t, self.data = state, 0.0, data
        self.sx = self.sy = 1.0
        if state != "play":
            self.yarn = None
        if state != "mousing":
            self.prey = None
        if self.item and self.item["life"] is None and state != "mug" and not self.item["falling"]:
            self.item = None          # interrupted before it got to the mug

    def say(self, text, seconds=1.6):
        self.bubble, self.bubble_t = text, seconds

    def face(self, direction):
        self.facing = 1 if direction >= 0 else -1

    def clamp_x(self, x):
        lo, hi = self.world.x_range()
        return max(lo + 55 * self.s, min(hi - 55 * self.s, x))

    def emit(self, kind, dx, dy, life):
        self.particles.append(dict(kind=kind, x=dx, y=dy, age=0.0, life=life,
                                   phase=self.rng.uniform(0, 6.3)))

    def hearts(self, count):
        for _ in range(count):
            self.emit("heart", self.rng.uniform(-35, 35), self.rng.uniform(110, 135), 1.4)

    def current_platform(self):
        for p in self.world.platforms():
            ident, x1, x2, y = p
            if ident == self.platform and x1 - 10 <= self.x <= x2 + 10:
                return p
        return None

    def on_tree(self):
        return self.platform is not None and self.platform < 0

    def shelves(self):
        return [p for p in self.world.platforms() if p[0] < 0]

    def _pointer_close(self):
        """Pointer low down and near, where a cat would take it for prey."""
        cx, cy = self.world.cursor()
        return abs(cx - self.x) < 350 * self.s and -40 * self.s < self.y - cy < 260 * self.s

    def _busy(self):
        return self.state in ("air", "drag", "crouch")

    # ------------------------------------------------------- things to do
    def _enter_sit(self, seconds=None):
        self.set_state("sit", dur=seconds or self.rng.uniform(3, 8),
                       blink=self.rng.uniform(1, 3), love=None, yawn=0.0)

    def walk_to(self, x, run=False, then=None):
        x = self.clamp_x(x)
        if self.platform is not None:
            p = self.current_platform()
            if p:
                x = max(p[1] + 30 * self.s, min(p[2] - 30 * self.s, x))
        self.face(x - self.x)
        self.set_state("run" if run else "walk", target=x, then=then, dist=0.0)

    def jump_to(self, tx, ty, then=None):
        self.face(tx - self.x)
        self.set_state("crouch", target=(self.clamp_x(tx), ty), then=then)

    def _take_off(self, vx, vy, gravity, then, leap=False):
        self.set_state("air", then=then, gravity=gravity, v0=max(-vy, 1.0), leap=leap)
        self.vx, self.vy = vx, vy
        self.platform = None
        self.y -= 1

    def _launch(self, tx, ty, then):
        g = GRAVITY * self.s
        rise = max(self.y - ty, 0) + 55 * self.s
        vy = -math.sqrt(2 * g * rise)
        flight = -vy / g + math.sqrt(max(2 * (ty - (self.y - rise)) / g, 0))
        self._take_off((tx - self.x) / flight, vy, g, then)

    def pounce(self, then="chase"):
        """A long, high leap at the cursor, straight out of whatever it was doing."""
        s = self.s
        cx, cy = self.world.cursor()
        g = LEAP_GRAVITY * s
        ceiling = self.world.top_at(self.x, self.y) + 150 * s
        rise = max(90 * s, min(self.y - (cy + 60 * s), self.y - ceiling))
        vy = -math.sqrt(2 * g * rise)
        dx = cx - self.x
        if abs(dx) > 20 * s:
            self.face(dx)
        speed = abs(dx) / (-vy / g)                 # be at the cursor at the top
        speed = max(220 * s, min(1100 * s, speed))
        self._take_off(self.facing * speed, vy, g, then, leap=True)

    def fall(self, vx=0.0, vy=0.0, then=None):
        self.platform = None
        self.vx, self.vy = vx, vy
        self.set_state("air", then=then, gravity=GRAVITY * self.s, v0=None, leap=False)

    def get_down(self, then=None):
        """Hop from a window or the cat tree to the floor."""
        tree = self.world.tree()
        if self.on_tree() and tree:
            tx = tree[0] - self.rng.uniform(90, 220) * self.s
        else:
            tx = self.x + self.rng.choice([-1, 1]) * self.rng.uniform(100, 260) * self.s
        tx = self.clamp_x(tx)
        self.jump_to(tx, self.world.floor_at(tx, self.y), then=then)

    def stretch(self):
        self.set_state("stretch")

    def sleep(self):
        if self.platform is not None and not self.on_tree():   # nap on the taskbar
            self.get_down(then="sleep")
        else:
            self.set_state("sleep", dur=self.rng.uniform(*SLEEP), z=1.0)

    def belly_nap(self):
        self.set_state("sleep", dur=self.rng.uniform(*SLEEP), z=1.0, belly=True)

    def loaf(self):
        self.set_state("loaf", dur=self.rng.uniform(8, 20))

    def groom(self):
        if self._busy():
            return
        self.set_state("groom", dur=self.rng.uniform(3.5, 6))

    def wake(self):
        self.stretch()

    def play(self):
        if self._busy():
            return
        if self.on_tree():
            self.get_down(then="play")
            return
        self.set_state("play", hits=self.rng.randint(5, 8), phase="watch", p=0.0,
                       wait=self.rng.uniform(0.8, 1.4), dist=0.0)
        side = self.facing
        if self.clamp_x(self.x + side * 220 * self.s) != self.x + side * 220 * self.s:
            side = -side
        self.face(side)
        self.yarn = dict(x=self.x + side * 160 * self.s, y=self.y, vx=0.0, spin=0.0)

    def chase(self, seconds=None):
        if self._busy():
            return
        self.leaps = 2                # then it loses interest (unless always chasing)
        self.set_state("chase", until=self.clock + (seconds or self.rng.uniform(4, 6)),
                       dist=0.0, cool=0.25, running=True)

    def hunt(self):
        """Go after the pointer until it is caught or passes through the cat."""
        self.chase(30)
        if self.state != "chase":
            return
        self.hunting, self._armed, self._hunt_start = True, False, self.clock
        self._rel = self._pointer_offset()

    def _pointer_offset(self):
        cx, cy = self.world.cursor()
        return cx - self.x, cy - self.y

    def _on_body(self, dx, dy):
        return abs(dx) < 70 * self.s and -130 * self.s < dy < 10 * self.s

    def _check_catch(self):
        if self.state not in ("chase", "air", "land", "crouch") \
                or self.clock - self._hunt_start > 30:
            self.hunting = False             # something else took over, or gave up
            return
        before, now = self._rel, self._pointer_offset()
        self._rel = now
        if not self._armed:                  # the double tap itself is on the cat
            if not self._on_body(*now):
                self._armed = True
            elif self.clock - self._hunt_start > 1.5:
                self.caught()
            return
        # test the whole path since last tick, so a quick swipe through counts
        for i in range(9):
            k = i / 8
            if self._on_body(before[0] + (now[0] - before[0]) * k,
                             before[1] + (now[1] - before[1]) * k):
                self.caught()
                return

    def caught(self):
        self.hunting = False
        if self.state in ("air", "land", "crouch"):
            self.data["then"] = "caught"     # finish the jump, then settle
        else:
            self._calm()

    def _calm(self):
        self.next["chase"] = max(self.next["chase"], self.clock + 240)
        self.next["stalk"] = max(self.next["stalk"], self.clock + 300)
        self.hearts(2)
        self._enter_sit(7)

    def stalk(self):
        if self._busy():
            return
        cx, _ = self.world.cursor()
        self.face(cx - self.x)
        self.set_state("stalk")

    def zoomies(self):
        if self._busy():
            return
        if self.platform is not None:
            self.get_down(then="zoomies")     # start once on the floor
            return
        self.zoom_left = self.rng.randint(7, 11)
        self._zoom_leg()

    def _zoom_leg(self):
        lo, hi = self.world.x_range()
        far = hi if self.x < (lo + hi) / 2 else lo
        self.walk_to(self.x + (far - self.x) * self.rng.uniform(.4, .8), run=True, then="zoom")
        length = abs(self.data["target"] - self.x)
        # most dashes have a leap somewhere in the middle
        self.data["hop"] = length * self.rng.uniform(.25, .7)             if length > 200 * self.s and self.rng.random() < 0.65 else None

    def _zoom_jump(self, forward, up):
        self._take_off(self.facing * forward * self.s, -up * self.s, LEAP_GRAVITY * self.s,
                       "zoom", leap=True)

    def come_here(self, run=True):
        cx, _ = self.world.cursor()
        if self.platform is not None:
            self.get_down(then="come")
        else:
            self.walk_to(cx, run=run, then="meow")

    def peek(self):
        """Slip half behind the edge of the screen and watch from there."""
        if self._busy():
            return
        if self.platform is not None:
            self.get_down(then="peek")
            return
        lo, hi = self.world.x_range()
        # the cat tree has the right-hand corner
        left = self.world.tree() is not None or self.x < (lo + hi) / 2
        home = self.clamp_x(lo if left else hi)
        if abs(self.x - home) > 4:
            self.walk_to(home, run=abs(self.x - home) > 600 * self.s, then="peek")
            return
        self.face(1 if left else -1)
        self.set_state("peek", home=home, edge=lo if left else hi - 1,
                       dur=self.rng.uniform(8, 12))

    def _active_spot(self):
        """The widest uncovered stretch of the title bar of the window in use."""
        ident = self.world.active_window()
        spans = [p for p in self.world.platforms()
                 if p[0] == ident and p[0] >= 0 and p[2] - p[1] >= 140 * self.s]
        return max(spans, key=lambda p: p[2] - p[1], default=None) if self.explore else None

    def visit(self):
        """Go and sit on the window being used, and doze off there."""
        if self._busy():
            return
        spot = self._active_spot()
        if spot is None:                      # maximised, covered, or climbing is off
            self.emit("?", 45, 125, 1.4)
            self._enter_sit()
            return
        ident, x1, x2, y = spot
        s = self.s
        if self.platform == ident:
            self._settle_on_window()
            return
        if self.platform is not None:
            self.get_down(then="visit")
            return
        target = self.clamp_x(max(x1 + 60 * s, min(x2 - 60 * s, self.x)))
        if abs(target - self.x) < 60 * s:     # right underneath: step aside for a run-up
            target = self.clamp_x(max(x1 + 60 * s, min(x2 - 60 * s, self.x + 100 * s)))
        if abs(target - self.x) > 330 * s:
            side = -1 if self.x < target else 1
            self.walk_to(target + side * 220 * s, run=True, then="visit")
        else:
            self.jump_to(target, y, then="visited")

    def _settle_on_window(self):
        self._enter_sit(self.rng.uniform(6, 12))
        self.data["doze"] = True

    def remind(self):
        """Time for a break: come over, meow and have a good stretch."""
        if self._busy():
            return
        if self.platform is not None:
            self.get_down(then="remind")
            return
        cx, _ = self.world.cursor()
        side = 1 if cx >= self.x else -1
        spot = self.clamp_x(cx - side * 110 * self.s)
        if abs(cx - self.x) > 200 * self.s and abs(spot - self.x) > 4:
            self.walk_to(spot, run=abs(spot - self.x) > 400 * self.s, then="nudge")
        else:
            self.nudge()

    def nudge(self):
        cx, _ = self.world.cursor()
        self.face(cx - self.x)
        self.meow = True
        self.emit("!", 45, 125, 3.0)
        self.stretch()

    def watch_activity(self, dt):
        """Count time at the computer; also called while the cat is hidden."""
        self.active = 0.0 if self.world.idle_seconds() >= AWAY else self.active + dt

    def is_night(self):
        start, end = NIGHT
        return self.night_mode and (self.world.hour() >= start or self.world.hour() < end)

    def mouse_hunt(self):
        """A mouse turns up: tuck in, watch it, then give chase."""
        if self._busy():
            return
        if self.platform is not None:
            self.get_down(then="mouse_hunt")
            return
        s = self.s
        lo, hi = self.world.x_range()
        side = self.rng.choice([-1, 1])
        if not lo + 40 * s < self.x + side * 450 * s < hi - 40 * s:
            side = 1 if self.x < (lo + hi) / 2 else -1        # where there is room
        self.face(side)
        self.item = None
        self.hunting = False
        self.set_state("mousing", phase="watch", p=0.0, dist=0.0,
                       wait=self.rng.uniform(2.5, 4), run=self.rng.uniform(*MOUSE_CHASE))
        x = max(lo + 40 * s, min(hi - 40 * s, self.x + side * 300 * s))
        self.prey = dict(kind="mouse", x=x, y=self.y, facing=-side, age=0.0, life=None,
                         falling=False)

    # ------------------------------------------------------------ tricks
    def spin(self):
        """The spinning cat."""
        if self._busy():
            return
        self.set_state("spin", note=None, was=self.facing)

    def huh(self):
        if self._busy():
            return
        self.emit("?", 45, 125, 2.0)
        self.set_state("huh")

    def roll(self):
        """Flop over and show the belly."""
        if self._busy():
            return
        if self.on_tree():
            self.get_down(then="roll")
            return
        self.set_state("roll", dur=self.rng.uniform(6, 9))

    def gift(self):
        """Fetch the toy mouse over to the pointer."""
        if self._busy():
            return
        if self.platform is not None:
            self.get_down(then="gift")
            return
        cx, _ = self.world.cursor()
        side = 1 if cx >= self.x else -1
        spot = cx - side * 90 * self.s
        self.walk_to(spot, run=abs(spot - self.x) > 400 * self.s, then="present")

    def present(self):
        cx, _ = self.world.cursor()
        self.face(cx - self.x)
        self._enter_sit(7)
        self.meow = True
        self.item = dict(kind="mouse", x=self.clamp_x(self.x + self.facing * 70 * self.s),
                         y=self.y, vx=0.0, vy=0.0, age=0.0, life=20.0, falling=False,
                         facing=self.facing)
        self.hearts(3)

    def knock_mug(self):
        """Look at you. Push the mug off. Look at you again. Up on the cat
        tree when it's out (the higher the better), else off a window or
        just over on the floor."""
        if self._busy():
            return
        if self.world.tree() is not None and self._mug_on_tree():
            return
        if self.on_tree():
            self.get_down(then="knock_mug")
            return
        s = self.s
        edge = None
        p = self.current_platform() if self.platform is not None else None
        if p and p[2] - p[1] > 220 * s:                # up on a window: push it off the edge
            side = 1 if p[2] - self.x < self.x - p[1] else -1
            edge = p[2] if side > 0 else p[1]
            spot = edge - side * (BAT_REACH + 20) * s
            if abs(spot - self.x) > 4:
                self.walk_to(spot, then="knock_mug")
                return
        else:
            side = self.facing
            if self.clamp_x(self.x + side * 180 * s) != self.x + side * 180 * s:
                side = -side
        self.face(side)
        self.set_state("mug", pushes=0, edge=edge)
        self.item = dict(kind="mug", x=self.x + side * (BAT_REACH - 4) * s, y=self.y, vx=0.0,
                         vy=0.0, age=0.0, life=None, falling=False, facing=side)

    def _mug_spots(self):
        """Shelves the mug can go off: (shelf, which way, its edge, where the
        cat sits, where the mug starts, whether it falls clear to the floor)."""
        s, found = self.s, []
        boards = getattr(self.world, "boards", {})
        lo, hi = self.world.x_range()
        shelves = self.shelves()
        inward = 1 if self.world.tree()[0] < (lo + hi) / 2 else -1     # off the screen's side
        for shelf in shelves:
            ident, x1, x2, y = shelf
            left, right = boards.get(ident, (x1 - 6 * s, x2 + 6 * s))
            for side, edge in ((-1, left), (1, right)):
                if side != inward:                       # never off the screen's edge
                    continue
                cat = min(x2, max(x1, edge - side * (MUG_HALF + 3 + MUG_PAW) * s))
                mug = cat + side * MUG_PAW * s
                if side * (edge - mug) < 6 * s:          # no room for her and the mug
                    continue
                near, far = sorted((edge, edge + side * 70 * s))
                if not lo < near and far < hi:
                    continue
                clear = not any(other[3] > y and boards.get(other[0], other[1:3])[0] < far
                                and boards.get(other[0], other[1:3])[1] > near
                                for other in shelves if other[0] != ident)
                found.append((shelf, side, edge, cat, mug, clear))
        return found

    def _mug_on_tree(self):
        """Get to a good shelf, or start pushing if already there. False when
        no shelf will do (then the mug goes elsewhere)."""
        s = self.s
        if not self.shelves():                           # only there once we're near
            tree = self.world.tree()
            near = self.clamp_x(tree[0] - 150 * s)
            if self.platform is not None:
                self.get_down(then="knock_mug")
            elif abs(self.x - near) > 5:
                self.walk_to(near, run=abs(self.x - near) > 600 * s, then="knock_mug")
            else:
                return False                             # here, and still no shelves
            return True
        spots = self._mug_spots()
        if not spots:
            return False
        mine = [p for p in spots if p[0][0] == self.platform]
        if mine and abs(self.x - mine[0][3]) < 8 * s:    # in place: begin
            shelf, side, edge, cat, mug, _ = mine[0]
            self.x = cat
            self.face(side)
            self.set_state("mug", pushes=0, edge=edge, shelf=True)
            self.item = dict(kind="mug", x=mug, y=shelf[3], vx=0.0, vy=0.0, age=0.0,
                             life=None, falling=False, facing=-side, goal=None)
            return True
        if mine:                  # straight there: walk_to keeps clear of the ends
            if self.state == "walk" and self.data.get("then") == "knock_mug":
                self.x = mine[0][3]                      # (didn't make it: never loop)
                return self._mug_on_tree()
            self.face(mine[0][3] - self.x)
            self.set_state("walk", target=mine[0][3], then="knock_mug", dist=0.0)
            return True
        if self.platform is not None and not self.on_tree():
            self.get_down(then="knock_mug")
            return True
        # the higher the shelf, the better the drop; best of all, all the way down
        shelf, side, edge, cat, mug, _ = max(
            spots, key=lambda p: -p[0][3] + 150 * s * p[5] + self.rng.uniform(0, 60 * s))
        if self.platform is None and abs(cat - self.x) > 330 * s:
            away = -1 if self.x < cat else 1
            self.walk_to(cat + away * 220 * s, run=True, then="knock_mug")
        else:
            self.jump_to(cat, shelf[3], then="knock_mug")
        return True

    def _spill(self):
        self.item.update(kind="spill", falling=False, vx=0.0, vy=0.0, age=0.0, life=6.0)

    # the mug going over a shelf's edge: it tips round the corner, then falls
    # turning as fast as it was when it left, eased so it lands on its side
    def _tip(self, item):
        s = self.s
        side = -item["facing"]                     # the mug faces back at the cat
        item.update(falling=True, turn=0.06, spin=1.6, side=side, free=False,
                    pivot=(item["x"], item["y"]), drops=item.get("drops", []), spilt=0)

    def _tumble(self, item, dt):
        s, g = self.s, GRAVITY * self.s
        side, half = item["side"], MUG_TALL / 2 * s
        if not item["free"]:                       # pivoting on the edge
            # a box toppling off a corner: its weight pulls it round faster
            item["spin"] += 0.75 * g / half * math.sin(item["turn"]) * dt
            item["turn"] += item["spin"] * dt
            px, py = item["pivot"]
            item["cx"] = px + side * half * math.sin(item["turn"])
            item["cy"] = py - half * math.cos(item["turn"])
            if item["turn"] >= 0.7:                # off the corner: let go
                w, a = item["spin"], item["turn"]
                item.update(free=True, vx=side * (w * half * math.cos(a) + 45 * s),
                            vy=w * half * math.sin(a))
                # land on its side (a quarter or three quarters round): the
                # one nearest its natural spin, reached by easing that spin
                floor = self._mug_lands(item) - MUG_HALF * s
                drop = max(floor - item["cy"], 1.0)
                t = (-item["vy"] + math.sqrt(item["vy"] ** 2 + 2 * g * drop)) / g
                natural = a + w * t
                rest = min((math.pi / 2, 1.5 * math.pi, 2.5 * math.pi),
                           key=lambda r: abs(r - natural) if r > a + 0.3 else 99)
                item.update(spin=(rest - a) / t, rest=rest)
        else:
            item["vy"] += g * dt
            item["cx"] += item["vx"] * dt
            item["cy"] += item["vy"] * dt
            item["turn"] += item["spin"] * dt
            floor = item["lands"]
            if item["cy"] >= floor - MUG_HALF * s:
                self._landed(item, floor)
                return
        # the coffee pours out once the cup leans far enough: ~35 drops a
        # second, however often frames come
        if item["turn"] > 0.85:
            item["pour"] = item.get("pour", 0.0) + 35 * dt
        while item.get("pour", 0.0) >= 1 and item["spilt"] < 22:
            item["pour"] -= 1
            item["spilt"] += 1
            a, push = item["turn"], 70 * s
            mx = item["cx"] + side * half * math.sin(a)
            my = item["cy"] - half * math.cos(a)
            item["drops"].append([mx, my, item.get("vx", 0.0) + side * push * math.sin(a)
                                  + self.rng.uniform(-25, 25) * s,
                                  item.get("vy", 0.0) - push * math.cos(a)
                                  + self.rng.uniform(-25, 25) * s,
                                  self.rng.choice((3, 3, 4))])

    def _mug_lands(self, item):
        """Where the falling mug comes down: the first board under its path
        (a lower shelf), else the floor. Kept in item["lands"]."""
        s, g = self.s, GRAVITY * self.s
        boards = getattr(self.world, "boards", {})
        floor = self.world.floor_at(item["cx"], item["cy"])
        lands = floor
        for ident, x1, x2, y in sorted(self.shelves(), key=lambda p: p[3]):
            drop = y - MUG_HALF * s - item["cy"]
            if drop <= 0 or y >= floor:
                continue
            t = (-item["vy"] + math.sqrt(item["vy"] ** 2 + 2 * g * drop)) / g
            x = item["cx"] + item["vx"] * t
            left, right = boards.get(ident, (x1, x2))
            if left + 6 * s < x < right - 6 * s:
                lands = y
                break
        item["lands"] = lands
        return lands

    def _landed(self, item, floor):
        """Thud: on its side in a puddle, coffee splashing out."""
        s = self.s
        mouth = 1 if round((item["rest"] - math.pi / 2) / math.pi) % 2 == 0 else -1
        side = item["side"] * mouth                # which way the mouth points
        for _ in range(12):
            item["drops"].append([item["cx"] + side * 14 * s, floor - 4 * s,
                                  side * self.rng.uniform(30, 170) * s + self.rng.uniform(-40, 40) * s,
                                  -self.rng.uniform(140, 300) * s, self.rng.choice((3, 3, 4))])
        x = item["cx"] + side * 8 * s              # the spill picture's cup is off-centre
        for key in ("turn", "spin", "pivot", "free", "rest", "cx", "cy", "goal", "tips", "pour", "lands"):
            item.pop(key, None)
        item["on_shelf"] = floor < self.world.floor_at(x, floor - 1)
        item.update(x=x, y=floor, kind="spill", facing=side, falling=False, vx=0.0, vy=0.0, age=0.0, life=6.0)

    def _update_drops(self, item, dt):
        """Drops of coffee in flight: [x, y, vx, vy, size]; gone when they land."""
        drops = item.get("drops")
        if not drops:
            return
        g = GRAVITY * self.s
        boards = getattr(self.world, "boards", {})
        shelves = [(boards.get(p[0], p[1:3]), p[3]) for p in self.shelves()]
        kept = []
        for d in drops:
            before = d[1]
            d[3] += g * dt
            d[0] += d[2] * dt
            d[1] += d[3] * dt
            if d[1] >= self.world.floor_at(d[0], d[1]):
                continue
            if any(before < y <= d[1] and left < d[0] < right for (left, right), y in shelves):
                continue                                 # landed on a shelf
            kept.append(d)
        item["drops"] = kept

    def _update_item(self, dt):
        item = self.item
        item["age"] += dt
        self._update_drops(item, dt)
        if item.get("goal") is not None and not item["falling"]:     # being slid along
            step = 110 * self.s * dt
            gap = item["goal"] - item["x"]
            item["x"] = item["goal"] if abs(gap) <= step else item["x"] + math.copysign(step, gap)
            if item["x"] == item["goal"]:
                item["goal"] = None
                if item.get("tips"):
                    self._tip(item)
        if item.get("turn") is not None:
            self._tumble(item, dt)
        elif item["falling"]:
            item["vy"] += GRAVITY * self.s * dt
            floor = self.world.floor_at(item["x"], item["y"])
            item["y"] = min(floor, item["y"] + item["vy"] * dt)
            item["x"] += item["vx"] * dt
            if item["y"] >= floor:
                self._spill()
        elif item["life"] is not None and item["age"] > item["life"]:
            self.item = None
        elif item.get("on_shelf") and not self.shelves():   # the tree's gone: so is it
            self.item = None

    def _watch_circles(self):
        """Has the pointer been drawn round and round the cat?"""
        last, turned, since = self._circle
        if not self.easter_eggs or self.state not in RESTING + ("walk",) \
                or self.clock < self.next["spin"]:
            self._circle = (None, 0.0, self.clock)
            return
        cx, cy = self.world.cursor()
        dx, dy = cx - self.x, cy - (self.y - 70 * self.s)
        if not 40 * self.s < math.hypot(dx, dy) < 330 * self.s or self.clock - since > 8:
            self._circle = (None, 0.0, self.clock)
            return
        angle = math.atan2(dy, dx)
        if last is not None:
            step = (angle - last + math.pi) % math.tau - math.pi
            if step * turned < 0 and abs(step) > 0.12:          # changed direction
                turned, since = step, self.clock
            else:
                turned += step
        self._circle = (angle, turned, since)
        if abs(turned) >= CIRCLES * math.tau * 0.95:
            self._circle = (None, 0.0, self.clock)
            self.next["spin"] = self.clock + 20
            self.spin()

    def climb(self):
        """Jump up to a shelf of the cat tree."""
        if self._busy():
            return
        shelves = [p for p in self.shelves() if p[0] != self.platform]
        if not shelves:                      # the tree only appears once we're near
            tree = self.world.tree()
            if tree is None:
                return
            near = self.clamp_x(tree[0] - 150 * self.s)
            if self.platform is not None:
                self.get_down(then="climb")
            elif abs(self.x - near) > 5:
                self.walk_to(near, run=abs(self.x - near) > 600 * self.s, then="climb")
            else:
                self._enter_sit()
            return
        ident, x1, x2, y = self.rng.choice(shelves)
        target = (x1 + x2) / 2
        if self.platform is not None and not self.on_tree():
            self.get_down(then="climb")
        elif self.platform is None and abs(target - self.x) > 330 * self.s:
            side = -1 if self.x < target else 1
            self.walk_to(target + side * 220 * self.s, run=True, then="climb")
        else:
            self.jump_to(target, y, then="perched")

    # ------------------------------------------------------ user actions
    def pet(self):
        if self.state == "drag":
            return
        if self.hunting:                      # a click on it counts as caught
            self.meow = True
            self.last_touch = self.clock
            self.clicks = []
            self.caught()
            self.say("purr~ got it!", 1.8)
            return
        if self.state == "air":
            return
        if self.state == "peek":
            self.x = self.clamp_x(self.x)     # come all the way out
        self.meow = True
        self.last_touch = self.clock
        quick = bool(self.clicks) and self.clock - self.clicks[-1] < TAP_GAP
        self.taps = self.taps + 1 if quick else 1
        self.clicks = [c for c in self.clicks if self.clock - c < 2.5] + [self.clock]
        if len(self.clicks) >= 6:
            self.clicks = []
            self.taps = 0
            self.say("hmph!")
            self.emit("anger", 40, 125, 1.5)
            if self.platform is not None:
                self.get_down()
            else:
                away = -1 if self.x > sum(self.world.x_range()) / 2 else 1
                self.walk_to(self.x + away * 400 * self.s, run=True)
            return
        if self.state == "sleep":
            self.say("mrrp...?")
        else:
            self.say(self.rng.choice(["meow!", "purr~", "mew", "prrrr", "nya!"]))
        if self.taps >= 3:
            self.say("prrrrrr~")
            self.emit("note", -45, 110, 1.6)
        self.hearts(3)
        if self.state != "roll":              # belly rubs: stay put
            self.set_state("happy")

    def pick_up(self):
        self.last_touch = self.clock
        self.platform = None
        self.hunting = False
        self.taps = 0
        loafed = self.state == "loaf" or self.data.get("then") == "loafed"
        self.meow = not loafed                # a loaf is moved without complaint
        self.set_state("drag", trail=[], way=0, last=self.x, turns=[], loafed=loafed)

    def drop(self):
        if self.state != "drag":
            return
        if self.data["loafed"]:               # set down, not thrown: it stays a loaf
            self.fall(then="loafed")
            return
        trail = self.data["trail"]
        vx = vy = 0.0
        if len(trail) > 1:
            (t0, x0, y0), (t1, x1, y1) = trail[0], trail[-1]
            if t1 > t0:
                vx = max(-1200, min(1200, (x1 - x0) / (t1 - t0)))
                vy = max(-1200, min(600, (y1 - y0) / (t1 - t0)))
        shaken = self.easter_eggs and len(self.data["turns"]) >= 5
        self.fall(vx, vy, then="huh" if shaken else None)

    # ------------------------------------------------------------ update
    def update(self, dt):
        self.clock += dt
        self.t += dt
        self.bubble_t = max(0.0, self.bubble_t - dt)
        for p in self.particles:
            p["age"] += dt
        self.particles = [p for p in self.particles if p["age"] < p["life"]]
        if self.item:
            self._update_item(dt)
        self.watch_activity(dt)

        cx, cy = self.world.cursor()
        speed = math.hypot(cx - self._last_cursor[0], cy - self._last_cursor[1]) / max(dt, 1e-3)
        self._last_cursor = (cx, cy)
        self.cursor_speed += (speed - self.cursor_speed) * min(1.0, dt * 3)
        self.cursor_still = self.cursor_still + dt if speed < 5 else 0.0
        playful = 200 < self.cursor_speed < 1600 and self._pointer_close()
        self.teasing = self.teasing + dt if playful else max(0.0, self.teasing - dt)

        if self.state not in ("air", "drag"):
            self._stay_grounded()
        self.sx = self.sy = 1.0        # squash/stretch is set afresh every tick
        self.lift = 0.0
        self._watch_circles()
        self._react(speed)
        if self.break_reminder and self.active >= WORK_SPELL and not self.hunting \
                and self.state in RESTING + ("walk",):
            self.active = 0.0
            self.remind()
        getattr(self, "_do_" + self.state)(dt)
        # exactly two taps, and no third one followed: go hunting
        if self.taps == 2 and self.clock - self.clicks[-1] >= TAP_GAP:
            self.taps = 0
            self.hunt()
        if self.hunting:
            self._check_catch()

        tired = {"run": .012, "chase": .015, "play": .008, "walk": .003}
        if self.state == "sleep":
            self.energy = min(1.0, self.energy + dt * .015)
        else:
            self.energy = max(0.0, self.energy - dt * tired.get(self.state, .0015))

        if self.chase_always and self.state in ("sit", "loaf", "walk") and self.t > 0.5:
            if abs(cx - self.x) > 90 * self.s or self.cursor_speed > 300:
                if self.platform is not None:
                    self.get_down(then="chase")
                else:
                    self.chase()

    def _react(self, speed):
        """Moods set off by what the person is doing."""
        idle = self.world.idle_seconds()
        returned = self._last_idle > 120 and idle < 2
        self._last_idle = idle
        if self.state not in RESTING and self.state != "walk":
            return
        cx, cy = self.world.cursor()
        near = math.hypot(cx - self.x, cy - (self.y - 80 * self.s))

        if returned:                                     # welcome back!
            self.meow = True
            self.last_touch = self.clock
            self.hearts(2)
            if self.easter_eggs and self.rng.random() < 0.35:
                self.gift()
            else:
                self.come_here(run=False)
        elif self.state == "sit" and self.cursor_still > 2.5 and not self.on_tree() \
                and self.clock > self.next["belly"] and self._on_body(cx - self.x, cy - self.y):
            self.next["belly"] = self.clock + 120      # a pointer resting on it: belly up
            self.roll()
        elif speed > 2500 and abs(self._circle[1]) < math.pi and near < 140 * self.s and self.clock > self.next["startle"] \
                and self.state not in ("walk", "loaf"):     # a loaf is unbothered
            self.next["startle"] = self.clock + 30
            away = -1 if cx > self.x else 1
            self.face(-away)
            self._take_off(away * 190 * self.s, -640 * self.s, GRAVITY * self.s, "startled")
        elif self.clock - self.last_touch > 900 and idle < 30 and self.state != "sleep":
            self.last_touch = self.clock                 # "hey, look at me"
            self.meow = True
            self.emit("?", 45, 125, 2.0)
            self.come_here(run=False)

    def _stay_grounded(self):
        if self.platform is not None:
            p = self.current_platform()
            if p is None or abs(p[3] - self.y) > 80:
                self.fall()
            else:
                self.y = p[3]                  # ride along with the window
        else:
            floor = self.world.floor_at(self.x, self.y)
            if floor - self.y > 12:
                self.fall()
            else:
                self.y = floor

    def _decide(self):
        rng, s = self.rng, self.s
        idle = self.world.idle_seconds()
        night = self.is_night()
        sleepy = 0.2 + max(0.0, 0.6 - self.energy) * 6 + (5.0 if idle > 120 else 0) \
            + (2.5 if night else 0)
        if self.on_tree():
            options = {"sit": 2.0, "loaf": 2.5, "sleep": sleepy + 0.8, "groom": 1.2,
                       "down": 1.3, "climb": 0.7}
        else:
            reachable = []
            if self.explore:
                for ident, x1, x2, y in self.world.platforms():
                    if ident == self.platform or ident < 0 or x2 - x1 < 140 * s:
                        continue
                    if not 40 * s < self.y - y < 650 * s:
                        continue
                    tx = max(x1 + 50 * s,
                             min(x2 - 50 * s, self.x + rng.uniform(-250, 250) * s))
                    if abs(tx - self.x) < 600 * s:
                        reachable.append((tx, y))
            cx, cy = self.world.cursor()
            moving = self.teasing > 1.2 and self.clock > self.next["chase"]
            prey = (self.platform is None and self.clock > self.next["stalk"]
                    and self._pointer_close() and abs(cx - self.x) > 130 * s
                    and self.cursor_speed > 40)
            window = self._active_spot()
            options = {
                "walk": 2.5 if night else 4.0,
                "run": (0.3 if night else 0.8) * self.energy,
                "sit": 2.0,
                "loaf": 1.0,
                "groom": 1.0,
                "stretch": 0.6,
                "sleep": sleepy,
                "play": 0.9 * self.energy,
                # at night they can strike however tired it is
                "zoomies": 0.25 if night or self.energy > 0.6 else 0,
                "peek": 0.15,
                "mouse_hunt": 0.25 if self.platform is None and self.energy > 0.3
                and self.clock > self.next["mouse"] else 0,
                "visit": 0.35 if window and window[0] != self.platform else 0,
                "up": 1.0 if reachable else 0,
                "down": 1.0 if self.platform is not None else 0,
                "chase": 1.0 if moving else 0,
                "stalk": 0.5 if prey else 0,
                "climb": 0.8 if self.world.tree() else 0,
                "roll": 0.35,
                "spin": 0.04 if self.easter_eggs else 0,
                "huh": 0.1 if self.easter_eggs else 0,
                "knock_mug": 0.06 if self.easter_eggs else 0,
            }
        choice = rng.choices(list(options), list(options.values()))[0]
        if choice in ("walk", "run"):
            distance = rng.uniform(120, 500) * s * rng.choice([-1, 1])
            if choice == "run":
                distance *= 1.8
            if abs(self.clamp_x(self.x + distance) - self.x) < 80 * s:
                distance = -distance
            self.walk_to(self.x + distance, run=choice == "run")
        elif choice == "sit":
            self._enter_sit()
        elif choice == "up":
            self.jump_to(*rng.choice(reachable))
        elif choice == "down":
            self.get_down()
        elif choice == "chase":
            self.next["chase"] = self.clock + rng.uniform(240, 480)
            self.chase()
        elif choice == "mouse_hunt":
            self.next["mouse"] = self.clock + rng.uniform(600, 1200)
            self.mouse_hunt()
        elif choice == "stalk":
            self.next["stalk"] = self.clock + rng.uniform(300, 600)
            self.stalk()
        else:
            getattr(self, choice)()

    # ------------------------------------------------------------ states
    def _do_sit(self, dt):
        """Waiting around: front on, breathing, blinking, with small moods."""
        d = self.data
        self.sy = 1 + 0.012 * math.sin(self.clock * 2.6)
        cx, cy = self.world.cursor()
        near = math.hypot(cx - self.x, cy - (self.y - 80 * self.s))

        d["blink"] -= dt
        if d["blink"] < -0.18:
            d["blink"] = self.rng.uniform(2, 5)
            if self.energy < 0.45 and self.rng.random() < 0.35:
                d["yawn"] = 1.4
        frame = 0 if d["blink"] >= 0 else 1 if d["blink"] > -.05 else 2 if d["blink"] > -.13 else 3

        # a slow blink is how a cat says it loves you
        if d["love"] is None and near < 170 * self.s and self.cursor_still > 1.5 \
                and self.clock > self.next["love"]:
            self.next["love"] = self.clock + 25
            d["love"] = 0.0
            self.hearts(1)
        if d["love"] is not None:
            d["love"] += dt
            frame = 1 if d["love"] < 0.35 else 2 if d["love"] < 1.3 else 3
            if d["love"] > 1.7:
                d["love"] = None
        elif d["yawn"] > 0:
            d["yawn"] -= dt
            frame = 2
            self.sy = 1 + 0.05 * math.sin(math.pi * min(1.0, d["yawn"] / 1.4))
        elif 170 * self.s < near < 380 * self.s and self.cursor_speed > 400 \
                and self.clock > self.next["curious"]:
            self.next["curious"] = self.clock + 18
            self.emit("?", 40, 125, 1.4)         # puzzled; the head tilt is huh()'s alone
        self.pose = ("sit", frame)
        if self.t > d["dur"]:
            if d.get("doze"):                 # curl up right there on the window
                self.set_state("sleep", dur=self.rng.uniform(60, 150), z=1.0, belly=False)
            else:
                self._decide()

    def _do_loaf(self, dt):
        d = self.data
        self.pose = ("spin", 1)       # side-on loaf, eyes open: awake, unlike the curled nap
        self.sy = 1 + 0.02 * math.sin(self.clock * 2.2)
        if self.t > d["dur"]:
            self._enter_sit(2)

    def _do_groom(self, dt):
        self.pose = ("play", 1 if int(self.t / 0.32) % 2 else 2)
        self.sy = 1 - 0.025 * abs(math.sin(self.t * math.pi / 0.32))
        if self.t > self.data["dur"]:
            self._enter_sit()

    def _step(self, target, speed, dt):
        """Move horizontally; returns True on arrival."""
        step = speed * self.s * dt
        left = target - self.x
        if abs(left) <= step:
            self.x = target
            return True
        self.x += math.copysign(step, left)
        self.data["dist"] += step
        return False

    def _gait(self, anim):
        dist = self.data["dist"] / self.s
        if anim == "walk":
            return "walk", int(dist / WALK_CYCLE * WALK_FRAMES) % WALK_FRAMES
        if anim == "scamper":
            return "scamper", int(dist / ZOOM_STRIDE) % 6
        return "run", int(dist / RUN_STRIDE) % 6

    def _do_walk(self, dt, speed=WALK_SPEED, anim="walk"):
        self.pose = self._gait(anim)
        if not self._step(self.data["target"], speed, dt):
            return
        then = self.data.get("then")
        if then == "climb":
            self.climb()
        elif then == "zoom":
            self.zoom_left -= 1
            if self.zoom_left > 0:
                self._zoom_leg()
                move = self.rng.random()
                if move < 0.35:                      # bound into the next dash
                    self._zoom_jump(420, self.rng.uniform(560, 760))
                elif move < 0.55:                    # or spring straight up first
                    self._zoom_jump(40, self.rng.uniform(700, 850))
            else:
                self._enter_sit(4)
        elif then in ("present", "knock_mug", "peek", "visit", "nudge"):
            getattr(self, then)()
        elif then == "meow":
            self.meow = True
            self._enter_sit(5)
        else:
            self._enter_sit(self.rng.uniform(1.5, 4))

    def _do_run(self, dt):
        if self.data.get("then") != "zoom":
            self._do_walk(dt, RUN_SPEED, "run")
            return
        hop = self.data.get("hop")
        if hop is not None and self.data["dist"] >= hop and self.zoom_left > 1:
            self.zoom_left -= 1
            self._zoom_jump(500, self.rng.uniform(480, 800))
            self.pose = ("scamper", 0)
            return
        self._do_walk(dt, ZOOM_SPEED, "scamper")

    def _do_crouch(self, dt):
        self.pose = ("jump", 0)
        self.sx = 1 + 0.025 * math.sin(self.t * 38)          # butt wiggle
        self.sy = 1 - 0.06 * min(1.0, self.t / 0.3)
        if self.t > 0.45:
            tx, ty = self.data["target"]
            self._launch(tx, ty, self.data["then"])

    def _do_stalk(self, dt):
        cx, _ = self.world.cursor()
        self.face(cx - self.x)
        self.pose = ("jump", 0)
        self.sy = 0.94
        self.sx = 1 + (0.035 * math.sin(self.t * 30) if self.t > 0.7 else 0)
        if self.t > 1.5:
            self.pounce(then="pounced")

    def _air_pose(self):
        d = self.data
        if d["v0"] is None:                           # a fall or a throw
            return ("jump", 4 if self.vy > 150 * self.s else 2)
        sprint = "scamper" if d["then"] == "zoom" else "run"
        if d["leap"] and self.t < 0.07:
            return (sprint, 0)                         # hind legs bunch and push
        r = self.vy / d["v0"]
        if r < -0.7:
            return ("jump", 1)
        if r < -0.3:
            return ("jump", 2)
        if r < 0.25:
            # fully stretched over the top
            return ("scamper", 1) if sprint == "scamper" else ("run", 2)
        return ("jump", 3 if r < 0.65 else 4)

    def _do_air(self, dt):
        old_y = self.y
        g = self.data["gravity"]
        self.vy = min(self.vy + g * dt, 1800 * self.s)
        self.y += self.vy * dt
        nx = self.x + self.vx * dt
        if nx != self.clamp_x(nx):
            self.vx = -self.vx * 0.4
        self.x = self.clamp_x(nx)
        if abs(self.vx) > 40 and self.data["then"] != "startled":
            self.face(self.vx)

        top = self.world.top_at(self.x, self.y) + 150 * self.s
        if self.y < top and self.vy < 0:
            self.y, self.vy = top, 0.0
        self.pose = ("spin", 1) if self.data["then"] == "loafed" else self._air_pose()

        if self.vy <= 0:
            return
        floor = self.world.floor_at(self.x, old_y)
        landing = None
        for ident, x1, x2, y in self.world.platforms():
            if not (x1 <= self.x <= x2 and old_y <= y <= self.y and y < floor):
                continue
            if ident >= 0 and not self.explore:
                continue
            if landing is None or y < landing[1]:
                landing = (ident, y)
        if landing:
            self.platform, self.y = landing
        elif self.y >= floor:
            self.platform, self.y = None, floor
        else:
            return
        then = self.data.get("then")
        run_on = self.vx
        self.vx = self.vy = 0.0
        if then == "loafed":                  # no landing bounce: carry on loafing
            self.next["belly"] = max(self.next["belly"], self.clock + 60)
            self.loaf()
            self.pose = ("spin", 1)
            return
        resume = then in ("chase", "zoom")
        self.set_state("land", then=then, slide=run_on if resume else 0.0)
        self.pose = ("jump", 4)

    def _do_land(self, dt):
        then = self.data.get("then")
        if then in ("chase", "zoom"):                 # hit the ground running
            if self.platform is None:
                self.x = self.clamp_x(self.x + self.data["slide"] * 0.6 * dt)
            self.pose = ("jump", 4) if self.t < 0.07                 else ("scamper" if then == "zoom" else "run", 0)
            self.sy = 0.95
            if self.t > 0.14:
                if then == "chase":
                    self.chase_resume()
                else:
                    self._zoom_leg()
            return
        squash = max(0.0, 1 - self.t / 0.2)
        self.sy, self.sx = 1 - 0.11 * squash, 1 + 0.07 * squash
        self.pose = ("jump", 4 if self.t < 0.17 else 5)
        if self.t <= 0.34:
            return
        if then == "caught":
            self._calm()
        elif then == "perched":
            if self.on_tree():
                self.rng.choice([self.loaf, self.loaf, self.sleep, self._enter_sit])()
            else:
                self._enter_sit()
        elif then == "startled":
            self.hunt()                      # fright over: now it wants whatever that was
        elif then == "pounced":                      # one go, then act unbothered
            self.rng.choice([self.groom, self._enter_sit])()
        elif then == "come":
            self.come_here()
        elif then == "visited":
            if self.platform is not None and self.platform >= 0:
                self._settle_on_window()
            else:                                    # the window moved: oh well
                self._enter_sit()
        elif then in ("sleep", "climb", "play", "zoomies", "chase", "huh", "roll",
                      "gift", "knock_mug", "belly_nap", "peek", "visit", "remind",
                      "mouse_hunt"):
            getattr(self, then)()
        else:
            self._enter_sit(self.rng.uniform(1, 3))

    def chase_resume(self):
        until = max(getattr(self, "_chase_until", 0), self.clock + 1.0)
        self.set_state("chase", until=until, dist=0.0, cool=0.35, running=True)

    def _do_chase(self, dt):
        """Sprint and leap only: the hunt never slows to a walk."""
        d, s = self.data, self.s
        cx, cy = self.world.cursor()
        dx, up = cx - self.x, self.y - cy
        self._chase_until = d["until"]
        d["cool"] -= dt
        calm = self.chase_always and self.cursor_still > 3 and abs(dx) < 90 * s
        if calm or (self.clock > d["until"] and not self.chase_always):
            self._enter_sit(3)
            return
        high = up > 90 * s
        may_leap = self.hunting or self.chase_always or self.leaps > 0
        if may_leap and d["cool"] <= 0 and ((high and abs(dx) < 700 * s)
                                            or 130 * s < abs(dx) < 480 * s):
            self.leaps -= 1
            self.pounce()
            return
        # keep running until really close; start again only once it moves away
        d["running"] = abs(dx) > (60 if d["running"] else 140) * s
        if d["running"] and self.clamp_x(cx) != self.x:
            self.face(dx)
            before = self.x
            self._step(self.clamp_x(cx), RUN_SPEED * (1.25 if abs(dx) > 600 * s else 1.0), dt)
            if self.platform is not None and self.current_platform() is None:
                self.x = before
                self.fall(self.facing * 300 * s, -300 * s, then="chase")
                return
            self.pose = self._gait("run")
        elif not high:                                     # got it: swat
            self.face(dx)
            self.pose = ("play", (1, 2, 3)[int(self.t / 0.13) % 3])
        else:                                              # gather for another leap
            self.pose = ("jump", 0)
            self.sx = 1 + 0.03 * math.sin(self.t * 32)

    def _do_stretch(self, dt):
        total = 0.0
        for frame, seconds in STRETCH:
            total += seconds
            if self.t < total:
                self.pose = ("stretch", frame)
                if frame == 2:                # a shiver at the bottom
                    self.sx = 1 + 0.025 * math.sin(self.t * 5)
                return
        self._enter_sit()

    def _do_sleep(self, dt):
        d = self.data
        if "belly" not in d:                  # curled up, or on its back: a coin toss
            d["belly"] = self.rng.random() < 0.5
            if d["belly"] and self.on_tree():     # shelves are too narrow to sprawl on
                self.get_down(then="belly_nap")
                return
        if self.t < 0.8:                      # settle down first
            if d["belly"]:
                self.pose = ("roll", 0)
            else:
                self.pose = ("jump", 0)
                self.sy = 1 - 0.08 * self.t / 0.8
            return
        if d["belly"]:
            self.pose = ("roll", 3)
        else:
            self.pose = ("sleep", (0, 1, 2, 1)[int(self.t / 1.4) % 4])
        self.sy = 1 + 0.022 * math.sin(self.t * 1.9)
        d["z"] -= dt
        if d["z"] <= 0:
            d["z"] = 1.15
            x, y = (62, 50) if d["belly"] else (45, 85)       # above the head
            self.emit("z", self.facing * x, y, 2.6)
        if self.t > d["dur"] and self.world.idle_seconds() < 120:
            self.wake()

    def _do_happy(self, dt):
        bounce = math.sin(self.t * 11) * max(0.0, 1 - self.t / 0.9)
        self.sy, self.sx = 1 + 0.07 * bounce, 1 - 0.045 * bounce
        self.pose = ("sit", 2 if self.t < 1.3 else 0)
        if self.t > 1.9:
            self._enter_sit()

    def _do_drag(self, dt):
        cx, cy = self.world.cursor()
        old = self.x
        loafed = self.data["loafed"]
        self.x, self.y = cx, cy + (40 if loafed else 95) * self.s    # held by its middle
        if abs(self.x - old) > 2:
            self.face(self.x - old)
        d = self.data
        if abs(self.x - d["last"]) > 14 * self.s:            # count quick changes of direction
            way = 1 if self.x > d["last"] else -1
            if way == -d["way"]:
                d["turns"] = [t for t in d["turns"] if self.clock - t < 1.5] + [self.clock]
            d["way"], d["last"] = way, self.x
        trail = d["trail"]
        trail.append((self.clock, self.x, self.y))
        del trail[:-6]
        if loafed:
            self.pose = ("spin", 1)
        else:
            self.pose = ("jump", 1)
            self.sy = 1 + 0.05 + 0.025 * math.sin(self.clock * 9)

    def _phase(self, name, **extra):
        self.data.update(phase=name, p=0.0, hit=False, **extra)

    def _kick(self, low, high):
        self.yarn["vx"] = self.facing * self.rng.uniform(low, high) * self.s
        self.data["hits"] -= 1
        self.data["hit"] = True

    def _after_touch(self):
        """What a cat does next with a toy: it varies."""
        if self.data["hits"] <= 0:
            self.rng.choice([self.groom, self.loaf, self._enter_sit])()
        else:
            self._phase("watch", wait=self.rng.uniform(0.3, 1.3))

    def _do_play(self, dt):
        d, s, ball = self.data, self.s, self.yarn
        ball["x"] += ball["vx"] * dt
        ball["spin"] += ball["vx"] * dt / (16 * s)
        ball["vx"] *= max(0.0, 1 - 2.2 * dt)
        if ball["x"] != self.clamp_x(ball["x"]):
            ball["x"], ball["vx"] = self.clamp_x(ball["x"]), -ball["vx"]
        if self.platform is not None:
            p = self.current_platform()
            if p and not p[1] + 20 <= ball["x"] <= p[2] - 20:
                ball["x"] = max(p[1] + 20, min(p[2] - 20, ball["x"]))
                ball["vx"] = -ball["vx"]
        ball["y"] = self.y

        gap = ball["x"] - self.x
        reach = BAT_REACH * s
        d["p"] += dt
        phase = d["phase"]

        if phase == "watch":                  # crouch, eyes on it, wiggle
            self.face(gap)
            self.pose = ("pounce", 0)
            if d["p"] > d["wait"] * 0.6:
                self.sx = 1 + 0.03 * math.sin(d["p"] * 34)
            if d["p"] > d["wait"] and abs(ball["vx"]) < 90 * s:
                if abs(gap) > 330 * s:
                    self._phase("approach")
                else:
                    move = self.rng.choices(["approach", "pounce", "rear"], [5, 3, 1])[0]
                    if move == "pounce" and abs(gap) < 110 * s:
                        move = "approach"
                    self._phase(move, start=self.x,
                                end=self.clamp_x(ball["x"] - math.copysign(reach, gap)))

        elif phase == "approach":             # trot up to where the paw can reach
            self.face(gap)
            target = self.clamp_x(ball["x"] - math.copysign(reach, gap))
            fast = abs(gap) > 260 * s
            arrived = self._step(target, RUN_SPEED * .7 if fast else WALK_SPEED * 1.6, dt)
            self.pose = self._gait("run" if fast else "walk")
            if arrived or d["p"] > 5:
                self._phase("tap" if self.rng.random() < 0.7 else "dab")

        elif phase == "tap":                  # reach out and poke it
            self.pose = ("pounce", 4) if d["p"] < 0.2 or d["p"] > 0.6 else ("bat", 0)
            if d["p"] > 0.28 and not d["hit"]:
                self._kick(150, 330)
            if d["p"] > 0.8:
                self._after_touch()

        elif phase == "pounce":               # spring onto it
            u = min(1.0, max(0.0, (d["p"] - 0.14) / 0.42))
            self.x = d["start"] + (d["end"] - d["start"]) * u
            self.lift = 80 * s * math.sin(math.pi * u)
            self.pose = ("pounce", 1 if u == 0 else 2 if u < 0.6 else 3)
            if u >= 1 and not d["hit"]:
                self._kick(220, 420)
            if d["p"] > 0.75:
                self.pose = ("pounce", 4)
            if d["p"] > 1.0:
                self._after_touch()

        elif phase == "rear":                 # up on the hind legs
            self.face(gap)
            self.pose = ("pounce", 0) if d["p"] < 0.15 or d["p"] > 0.8 else ("pounce", 1)
            if d["p"] > 1.0:
                self._phase("approach")

        else:                                 # "dab": sit and bat it back and forth
            self.face(gap)
            self.pose = ("play", (0, 1, 2, 3, 2, 1)[int(d["p"] / 0.13) % 6])
            if d["p"] > 0.4 and not d["hit"]:
                self._kick(70, 140)
            if d["p"] > 0.8:
                self._after_touch()

    def _do_mousing(self, dt):
        d, s, mouse = self.data, self.s, self.prey
        mouse["age"] += dt
        mouse["y"] = self.y
        d["p"] += dt
        gap = mouse["x"] - self.x

        if d["phase"] == "watch":             # tucked low, not taking her eyes off it
            self.face(gap)
            self.pose = ("pounce", 0)
            if d["p"] > d["wait"] - 0.8:      # the wiggle before she goes
                self.sx = 1 + 0.03 * math.sin(d["p"] * 34)
            if int(d["p"] / 0.7) % 3 == 1:    # the mouse has a sniff about
                mouse["x"] += math.sin(d["p"] * 18) * 14 * s * dt
            if d["p"] >= d["wait"]:
                mouse["facing"] = self.facing           # it bolts
                d.update(phase="chase", p=0.0)

        elif d["phase"] == "chase":
            lo, hi = self.world.x_range()
            tired = d["p"] > d["run"]                   # it can't keep that up for ever
            speed = MOUSE_TIRED if tired else MOUSE_SPEED
            x = mouse["x"] + mouse["facing"] * speed * s * dt
            if not lo + 40 * s < x < hi - 40 * s:       # cornered: double back
                mouse["facing"] = -mouse["facing"]
                x = max(lo + 40 * s, min(hi - 40 * s, x))
            mouse["x"] = x
            mouse["y"] = self.y - abs(math.sin(mouse["age"] * 30)) * 3 * s    # scurrying
            gap = x - self.x
            if d["p"] > 0.35:                           # a moment to react
                if gap * self.facing < -50 * s:         # it slipped past: skid round
                    self.face(gap)
                    d["turn"] = TURN_TIME
                d["turn"] = max(0.0, d.get("turn", 0.0) - dt)
                before = self.x
                if not d["turn"]:
                    self.x = self.clamp_x(self.x + self.facing * RUN_SPEED * s * dt)
                moved = abs(self.x - before)
                d["dist"] += moved
                # legs only go when she does: gathered up while turning or at the wall
                self.pose = ("scamper", int(d["dist"] / s / RUN_STRIDE) % 6) if moved                     else ("jump", 0)
            close = 0 < gap * self.facing < 190 * s
            if tired and (close or d["p"] > d["run"] + 8):
                self.face(gap)
                end = self.clamp_x(x - self.facing * 70 * s)
                d.update(phase="pounce", p=0.0, start=self.x, end=end)
                mouse["y"] = self.y

        else:                                           # the leap that gets it
            u = min(1.0, d["p"] / 0.45)
            self.x = d["start"] + (d["end"] - d["start"]) * u
            self.lift = 85 * s * math.sin(math.pi * u)
            self.pose = ("pounce", 2 if u < 0.6 else 3 if u < 1 else 4)
            if d["p"] > 0.8:                            # got it
                caught = dict(mouse, x=self.clamp_x(self.x + self.facing * 70 * s), y=self.y,
                              vx=0.0, vy=0.0, age=0.0, life=8.0)
                self._enter_sit(6)
                self.item = caught
                self.meow = True
                self.hearts(2)

    def _do_peek(self, dt):
        d = self.data
        out = min(1.0, self.t / PEEK_SLIDE, max(0.0, d["dur"] - self.t) / PEEK_SLIDE)
        self.x = d["home"] + (d["edge"] - d["home"]) * out * out * (3 - 2 * out)
        blink = self.t % 2.7
        self.pose = ("sit", 2 if 2.5 < blink < 2.62 else 0)
        if self.t >= d["dur"]:
            self.x = d["home"]
            self._enter_sit(3)

    # ------------------------------------------------------- trick states
    def _do_spin(self, dt):
        """Spin, stop to stare, then spin again."""
        d = self.data
        second = self.t - SPIN_TIME - SPIN_PAUSE
        if SPIN_TIME <= self.t and second < 0:           # the pause between them
            self.pose, self.facing = ("surprise", 0), d["was"]
            return
        u = self.t if self.t < SPIN_TIME else second
        if u >= SPIN_TIME:
            self.facing = d["was"]
            self._enter_sit(3)
            return
        number = bisect.bisect_right(BEATS, (u, math.inf)) - 1       # note under way or just over
        start, end = BEATS[number]
        following = BEATS[number + 1][0] if number + 1 < len(BEATS) else SPIN_TIME
        if u >= end and following - end > BREAK:         # the music stops, so does the cat
            self.pose, self.facing = TURN[0]
            return
        part = min(0.999, (u - start) / (end - start))
        self.pose, self.facing = TURN[(number * 2 + 1 + int(part * 2)) % 4]    # half a turn a note
        bounce = math.sin(math.pi * part)
        self.sx, self.sy = 1 - 0.08 * bounce, 1 + 0.05 * bounce
        self.lift = 9 * self.s * bounce
        beat = (self.t >= SPIN_TIME, number)
        if number % 3 == 0 and d["note"] != beat:
            d["note"] = beat
            self.emit("note", self.rng.uniform(-70, 70), self.rng.uniform(70, 120), 1.2)

    def _do_huh(self, dt):
        # a blank stare, then the head tilts
        for frame, until in ((0, .5), (1, 1.1), (2, 1.7), (3, 2.8)):
            if self.t < until:
                self.pose = ("huh", frame)
                return
        self._enter_sit(2)

    def _do_roll(self, dt):
        d = self.data
        left = d["dur"] - self.t
        if self.t < 0.5 or left < 0.5:
            frame = 0                                    # lying, on the way over or back
        elif left < 3:
            frame = 3                                    # flat out, eyes shut
            self.sy = 1 + 0.02 * math.sin(self.t * 2.4)
        else:
            frame = 1 if int(self.t / 0.7) % 2 else 2    # wriggle
        self.pose = ("roll", frame)
        if left <= 0:
            self._enter_sit(3)

    def _do_mug(self, dt):
        """Three slow pushes, with a long look at you in between."""
        d, item = self.data, self.item
        starts = (1.4, 2.8, 4.2)
        self.pose = ("sit", 0)
        for number, start in enumerate(starts):
            u = self.t - start
            if 0 <= u < 0.7:
                if d.get("shelf"):                     # sitting: a paw out to it
                    self.pose = ("play", 1) if 0.2 <= u < 0.55 else ("play", 2)
                else:
                    self.pose = ("bat", 0) if 0.2 <= u < 0.55 else ("pounce", 4)
                if u >= 0.28 and d["pushes"] == number and item:
                    d["pushes"] += 1
                    self._push_mug(last=number == len(starts) - 1)
        if 5.2 < self.t < 6.4:
            self.pose = ("sit", 2)                        # slow blink: no regrets
        if self.t > 7:
            self._enter_sit(3)

    def _push_mug(self, last):
        item, edge, side = self.item, self.data["edge"], self.facing
        if self.data.get("shelf"):                 # slide it along to the edge
            room = side * (edge - item["x"])
            if last:
                item.update(goal=edge, tips=True)
            else:
                item["goal"] = item["x"] + side * min(room * 0.3, 8 * self.s)
            return
        if not last:
            item["x"] += side * 7 * self.s
        elif edge is None:
            item["x"] += side * 12 * self.s
            self._spill()
        else:
            item.update(x=edge + side * 14 * self.s, vx=side * 40 * self.s, falling=True)
