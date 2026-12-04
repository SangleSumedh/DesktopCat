"""Headless checks: python test_cat.py  (no windows are opened)."""
import math
import random
import wave

import numpy as np

from brain import BEATS, SPIN_PAUSE, SPIN_TIME, Brain
from render import Renderer


class FakeWorld:
    def __init__(self):
        self.mouse, self.idle = (900, 500), 0.0
        self.windows = [(111, 500, 1100, 700)]
        self.has_tree = True
        self.active, self.time_of_day = None, 12
        self.shelves = [(-1, 1730, 1800, 780), (-2, 1815, 1885, 865)]

    def floor_at(self, x, y):
        return 1032

    def top_at(self, x, y):
        return 0

    def x_range(self):
        return 0, 1920

    def cursor(self):
        return self.mouse

    def idle_seconds(self):
        return self.idle

    def active_window(self):
        return self.active

    def hour(self):
        return self.time_of_day

    def platforms(self):
        return self.windows + (self.shelves if self.has_tree else [])

    def tree(self):
        return (1750, 1032) if self.has_tree else None


def run(brain, renderer, seconds, seen, dt=1 / 60, draw_every=7):
    for i in range(int(seconds / dt)):
        brain.update(dt)
        seen.add(brain.state)
        assert 0 <= brain.x <= 1920, (brain.state, brain.x)
        assert -200 < brain.y <= 1032.5, (brain.state, brain.y)
        assert brain.pose in renderer.sprites, brain.pose
        assert 0.8 < brain.sx < 1.2 and 0.8 < brain.sy < 1.2, (brain.state, brain.sx, brain.sy)
        if i % draw_every == 0:
            pixels = renderer.frame(brain, dt * draw_every)
            assert pixels.shape == (renderer.h, renderer.w, 4)
            assert (pixels[..., :3] <= pixels[..., 3:]).all()


def main():
    world, renderer, seen = FakeWorld(), Renderer(1.0), set()
    brain = Brain(world, 1.0, random.Random(1))

    # zoomies: faster than any run, in the sprint art, with plenty of leaps
    for seed in range(20):
        cat = Brain(world, 1.0, random.Random(seed))
        cat.platform, cat.x, cat.y = None, 900, 1032
        cat.explore = False
        was_shelves, world.has_tree = world.has_tree, False
        cat.zoomies()
        leaps, fastest, poses, last = 0, 0.0, set(), cat.state
        for _ in range(60 * 40):
            before, state = cat.x, cat.state
            cat.update(1 / 60)
            if state == cat.state == "run":
                fastest = max(fastest, abs(cat.x - before) * 60)
                poses.add(cat.pose[0])
            leaps += cat.state == "air" and last != "air"
            last = cat.state
            assert cat.pose in renderer.sprites and 0 <= cat.x <= 1920, (cat.pose, cat.x)
            if cat.state == "sit":
                break
        world.has_tree = was_shelves
        assert cat.state == "sit" and leaps >= 2 and fastest > 450, (seed, cat.state, leaps, fastest)
        assert poses == {"scamper"}, poses

    # a long unattended life, with the mouse wandering about
    rng = random.Random(2)
    for _ in range(900):
        world.mouse = (rng.randint(0, 1919), rng.randint(0, 1079))
        run(brain, renderer, 2, seen, draw_every=40)

    for action in (brain.play, brain.chase, brain.stretch, brain.sleep, brain.pet, brain.come_here,
                   brain.climb, brain.groom, brain.zoomies, brain.loaf,
                   brain.stalk):
        brain.fall()
        run(brain, renderer, 3, seen)
        action()
        run(brain, renderer, 8, seen)

    # zoomies starting from up high must get down first, then dash about
    fresh = Brain(world, 1.0, random.Random(5))
    fresh.platform, fresh.x, fresh.y = 111, 800, 700
    fresh.zoomies()
    run(fresh, renderer, 12, seen)

    # double tap starts a hunt; sweeping the pointer through the cat ends it
    def double_tap(cat):
        cat.platform, cat.x, cat.y = None, 400, 1032
        cat._enter_sit(30)
        world.mouse = (400, 980)
        cat.pet()
        run(cat, renderer, 0.15, seen)
        cat.pet()
        assert not cat.hunting               # still waiting for a possible third tap
        run(cat, renderer, 0.6, seen)
        assert cat.state == "chase" and cat.hunting, cat.state

    world.windows, world.has_tree = [], False
    hunter = Brain(world, 1.0, random.Random(11))
    double_tap(hunter)
    world.mouse = (1400, 500)                 # far and high: it keeps after it
    run(hunter, renderer, 0.4, seen)
    assert hunter.hunting, hunter.state
    world.mouse = (int(hunter.x) - 400, int(hunter.y) - 60)
    hunter.update(1 / 60)
    world.mouse = (int(hunter.x) + 400, int(hunter.y) - 60)     # one quick swipe
    hunter.update(1 / 60)
    assert not hunter.hunting
    run(hunter, renderer, 3, seen)
    assert hunter.state == "sit", hunter.state

    # left alone, it catches a motionless pointer by itself and calms down
    for spot in ((1300, 960), (1000, 450), (400, 980)):
        hunter = Brain(world, 1.0, random.Random(12))
        double_tap(hunter)
        world.mouse = spot
        for i in range(60 * 20):
            hunter.update(1 / 60)
            if not hunter.hunting:
                break
        assert not hunter.hunting and i < 60 * 15, (spot, i, hunter.state, hunter.x, hunter.y)
        run(hunter, renderer, 3, seen)
        assert hunter.state == "sit", (spot, hunter.state)
        print(f"pointer at {spot}: caught after {i / 60:.1f}s")

    # three taps are extra petting, not a hunt
    cat = Brain(world, 1.0, random.Random(15))
    for _ in range(3):
        cat.pet()
        run(cat, renderer, 0.2, seen)
    run(cat, renderer, 1.0, seen)
    assert not cat.hunting and cat.state == "happy", cat.state

    # one click is still just petting
    hunter = Brain(world, 1.0, random.Random(13))
    hunter.pet()
    run(hunter, renderer, 1, seen)
    hunter.pet()
    assert hunter.state == "happy" and not hunter.hunting, hunter.state
    world.windows, world.has_tree = [(111, 500, 1100, 700)], True

    # a fright makes it jump back, then chase until it catches the pointer
    world.windows, world.has_tree = [], False
    scared = Brain(world, 1.0, random.Random(14))
    scared.platform, scared.x, scared.y = None, 900, 1032
    scared._enter_sit(60)
    scared.clock = 40.0
    world.mouse = (900, 950)
    scared.update(1 / 60)
    world.mouse = (980, 950)                  # a very fast flick right beside it
    scared.cursor_speed = 6000
    scared.update(1 / 60)
    assert scared.state == "air" and scared.data["then"] == "startled", scared.state
    world.mouse = (1500, 960)
    states = set()
    for _ in range(60 * 20):
        scared.update(1 / 60)
        states.add(scared.state)
        if "chase" in states and not scared.hunting and scared.state == "sit":
            break
    assert "chase" in states and scared.state == "sit" and not scared.hunting, (states, scared.state)
    world.windows, world.has_tree = [(111, 500, 1100, 700)], True

    # a still cat with a bubble hands back the same picture (so nothing is redrawn)
    still = Brain(world, 1.0, random.Random(16))
    still.pose, still.sx, still.sy = ("sit", 0), 1.0, 1.0
    still.say("prrr", 3)
    renderer.frame(still, 1.0)
    first = renderer.frame(still, 1.0)
    assert renderer.frame(still, 1.0) is first
    still.say("meow", 3)
    assert renderer.frame(still, 1.0) is not first

    # climbing lands on a shelf of the tree
    for ident, x1, x2, y in world.shelves:
        brain.platform, brain.x, brain.y = None, 1500, 1032
        brain.jump_to((x1 + x2) / 2, y, then=None)
        for _ in range(150):
            brain.update(1 / 60)
            if brain.state == "land":
                break
        assert brain.platform == ident and brain.y == y, (brain.platform, brain.y, ident)
    brain.get_down()
    run(brain, renderer, 3, seen)

    # hunting a high, far cursor: only sprinting and leaping, never walking
    brain.platform, brain.x, brain.y = None, 200, 1032
    world.windows, world.has_tree = [], False
    brain._enter_sit(5)
    brain.chase(8)
    poses, highest = set(), 1032
    for i in range(480):
        world.mouse = (500 + i * 2, 350)
        brain.update(1 / 60)
        poses.add(brain.pose[0])
        highest = min(highest, brain.y)
    assert "walk" not in poses, poses
    assert highest < 550, highest
    world.windows, world.has_tree = [(111, 500, 1100, 700)], True

    # someone working: pointer busy up high or far away must not start a hunt
    brain = Brain(world, 1.0, random.Random(7))
    brain.next["startle"] = float("inf")     # scares are tested separately below
    rng = random.Random(8)
    for i in range(60 * 60 * 20):
        if i % 20 == 0:
            world.mouse = (rng.randint(0, 1919), rng.randint(0, 600))
        brain.update(1 / 30) if i % 2 == 0 else None
        assert brain.state not in ("chase", "stalk"), (i, brain.state)

    # even with the pointer teasing right beside it, hunts stay rare
    brain = Brain(world, 1.0, random.Random(9))
    brain.next["startle"] = float("inf")
    hunts, last = 0, ""
    for i in range(30 * 60 * 20):                     # 20 minutes at 30 ticks/s
        world.mouse = (int(brain.x + 220 + 80 * ((i // 8) % 2)), 960)
        world.mouse = (max(0, min(1919, world.mouse[0])), 960)
        brain.update(1 / 30)
        hunts += brain.state in ("chase", "stalk") and last not in ("chase", "stalk", "air", "land")
        last = brain.state
    assert hunts <= 8, hunts
    print("hunts in 20 minutes of teasing:", hunts)

    # playing with the ball uses the new poses
    brain = Brain(world, 1.0, random.Random(4))
    poses = set()
    for _ in range(12):
        brain.platform, brain.x, brain.y = None, 900, 1032
        brain._enter_sit(5)
        brain.play()
        for _ in range(900):
            brain.update(1 / 60)
            if brain.state != "play":
                break
            poses.add(brain.pose[0])
            assert brain.pose in renderer.sprites, brain.pose
    assert {"pounce", "bat", "play"} <= poses, poses

    # every trick runs its course and leaves the cat sitting
    def settle(cat, limit=20):
        for _ in range(int(60 * limit)):
            cat.update(1 / 60)
            seen.add(cat.state)
            assert cat.pose in renderer.sprites, cat.pose
            assert 0.8 < cat.sx < 1.2 and 0.8 < cat.sy < 1.2, (cat.state, cat.sx, cat.sy)
            if cat.state == "sit":
                return
        raise AssertionError((cat.state, cat.data))

    world.windows, world.has_tree, world.mouse = [], False, (1500, 300)

    def fresh_cat(seed=21):
        cat = Brain(world, 1.0, random.Random(seed))
        cat.platform, cat.x, cat.y = None, 900, 1032
        cat._enter_sit(60)
        return cat

    for trick in ("spin", "huh", "roll", "gift", "knock_mug"):
        cat = fresh_cat()
        getattr(cat, trick)()
        for _ in range(30):
            cat.update(1 / 60)
        renderer.frame(cat, 0.1)
        if cat.item:
            renderer.item(cat.item["kind"], cat.item["facing"])
        settle(cat)
        if trick == "gift":
            assert cat.item["kind"] == "mouse", cat.item
        if trick == "knock_mug":
            assert cat.item["kind"] == "spill", cat.item
        for _ in range(60 * 25):
            cat.update(1 / 60)
        assert cat.item is None or cat.state == "mug", (trick, cat.item)

    # spin, a startled look, spin again; never a "huh?"
    cat = fresh_cat()
    cat.spin()
    story = []
    for _ in range(60 * 12):
        cat.update(1 / 60)
        step = (cat.state, "stare" if cat.pose[0] == "surprise" else "turn")
        if not story or story[-1] != step:
            story.append(step)
        if cat.state == "sit":
            break
    assert [s for s in story] == [("spin", "turn"), ("spin", "stare"), ("spin", "turn"),
                                  ("sit", "turn")], story

    # the turning is timed to the notes in the sound file
    with wave.open("sounds/spin.wav") as clip:
        rate = clip.getframerate()
        loud = np.abs(np.frombuffer(clip.readframes(clip.getnframes()), np.int16).astype(int))
    loud = loud.reshape(-1, 2).max(1) > 5000
    second = SPIN_TIME + SPIN_PAUSE
    for start, end in BEATS:
        for offset in (0, second):
            a, b = int((start + offset + .02) * rate), int((end + offset - .02) * rate)
            assert loud[a:b].mean() > .5, ("no note here", start + offset)
    assert not loud[int((SPIN_TIME + .05) * rate):int((second - .05) * rate)].any()
    cat = fresh_cat()
    cat.spin()
    views = []
    for _ in range(int(1000 * SPIN_TIME) - 1):
        cat.update(.001)
        view = (cat.pose, cat.facing)
        if not views or views[-1][1] != view:
            views.append((cat.t, view))
    onsets = [start for start, _ in BEATS[1:]]
    missed = [o for o in onsets if not any(o - .002 <= t <= o + .004 for t, _ in views)]
    assert not missed, missed
    assert cat.pose == ("spin", 0)

    # one nap lasts minutes
    cat = fresh_cat()
    cat.sleep()
    for _ in range(30 * 170):
        cat.update(1 / 30)
    assert cat.state == "sleep", cat.state

    # naps are curled up or belly up, about half each
    belly = 0
    for seed in range(200):
        cat = fresh_cat(seed)
        cat.sleep()
        for _ in range(60):
            cat.update(1 / 30)
        assert cat.pose[0] == ("roll" if cat.data["belly"] else "sleep"), cat.pose
        belly += cat.data["belly"]
    assert 70 < belly < 130, belly
    print(f"belly-up naps: {belly} of 200")

    # speech bubbles come only from clicking the cat
    for trick in ("spin", "huh", "roll", "gift", "knock_mug", "groom", "loaf",
                  "sleep", "wake", "stretch", "play", "chase", "zoomies", "come_here"):
        cat = fresh_cat()
        cat.bubble_t = 0.0
        getattr(cat, trick)()
        for _ in range(30 * 20):
            cat.update(1 / 30)
            assert cat.bubble_t == 0, (trick, cat.state, cat.bubble)
    cat = fresh_cat()
    cat.pet()
    assert cat.bubble_t > 0 and cat.bubble

    # a loaf can be moved about and stays a loaf, even after resting the pointer on it
    cat = fresh_cat()
    cat.clock = 30.0
    cat.loaf()
    world.mouse = (900, 1000)
    for _ in range(30 * 4):
        cat.update(1 / 30)
    assert cat.state == "loaf", cat.state
    cat.pick_up()
    for i in range(60):
        world.mouse = (900 - i * 8 + (50 if (i // 5) % 2 else 0), 600)     # even shaken
        cat.update(1 / 60)
        assert cat.state == "drag" and cat.pose == ("spin", 1), (cat.state, cat.pose)
    cat.drop()
    for _ in range(60 * 3):
        cat.update(1 / 60)
        assert cat.state in ("air", "loaf") and cat.pose == ("spin", 1), (cat.state, cat.pose)
    assert cat.state == "loaf" and cat.y == 1032 and abs(cat.x - world.mouse[0]) < 5, (cat.x, cat.y)
    world.mouse = (1500, 300)

    # a loaf never looks like a nap
    cat = fresh_cat()
    cat.loaf()
    cat.update(1 / 30)
    assert cat.pose[0] not in ("sleep", "roll"), cat.pose

    # from the cat tree: curl up there, or hop down to sleep belly up
    world.has_tree = True
    ident, x1, x2, y = world.shelves[0]
    down = 0
    for seed in range(100):
        cat = fresh_cat(seed)
        cat.platform, cat.x, cat.y = ident, (x1 + x2) / 2, y
        cat.sleep()
        for _ in range(30 * 6):
            cat.update(1 / 30)
        assert cat.state == "sleep", (seed, cat.state)
        if cat.pose[0] == "roll":
            assert cat.platform is None and cat.y == 1032, (cat.platform, cat.y)
            down += 1
        else:
            assert cat.platform == ident, cat.platform
    assert 30 < down < 70, down
    world.has_tree = False

    # on a window the mug goes over the edge and lands on the floor
    world.windows = [(111, 500, 1100, 700)]
    cat = fresh_cat()
    cat.platform, cat.x, cat.y = 111, 800, 700
    cat._enter_sit(60)
    cat.knock_mug()
    fell = False
    for _ in range(60 * 20):
        cat.update(1 / 60)
        fell = fell or bool(cat.item and cat.item["falling"])
        if cat.item and cat.item["kind"] == "spill":
            break
    assert fell and cat.item["y"] == 1032 and cat.platform == 111, (fell, cat.item, cat.platform)
    world.windows = []

    # circling the pointer round it makes it spin; moving to and fro does not
    for circling in (True, False):
        cat = fresh_cat()
        for i in range(60 * 5):
            a = i / 60 * math.tau * 0.9
            world.mouse = (int(900 + 150 * math.cos(a)),
                           int(962 + 150 * math.sin(a if circling else 0)))
            cat.update(1 / 60)
            if cat.state == "spin":
                break
        assert (cat.state == "spin") == circling, (circling, cat.state)

    # shaking it while held leaves it puzzled
    for shaking in (True, False):
        cat = fresh_cat()
        cat.pick_up()
        for i in range(90):
            world.mouse = (900 + (60 if shaking and (i // 6) % 2 else 0), 800)
            cat.update(1 / 60)
        cat.drop()
        states = set()
        for _ in range(180):
            cat.update(1 / 60)
            states.add(cat.state)
        assert ("huh" in states) == shaking, (shaking, states)

    # a pointer resting on it gets the belly
    cat = fresh_cat()
    cat.clock = 30.0
    world.mouse = (900, 960)
    for _ in range(60 * 4):
        cat.update(1 / 60)
        if cat.state == "roll":
            break
    assert cat.state == "roll", cat.state
    cat.pet()
    assert cat.state == "roll"
    world.windows, world.has_tree = [(111, 500, 1100, 700)], True

    # drag and drop onto the window, then close the window under the cat
    brain.pick_up()
    world.mouse = (800, 400)
    run(brain, renderer, 0.5, seen)
    brain.drop()
    run(brain, renderer, 0.9, seen)
    assert brain.platform == 111 and brain.y == 700, (brain.platform, brain.y)
    world.windows = []
    run(brain, renderer, 3, seen)
    assert brain.platform is None and brain.y == 1032, (brain.platform, brain.y)

    world.windows, world.has_tree, world.mouse = [], False, (1500, 300)

    # peeking: half behind the edge, then all the way out again
    cat = fresh_cat()
    cat.peek()
    leftmost = cat.x
    for _ in range(60 * 30):
        cat.update(1 / 60)
        seen.add(cat.state)
        leftmost = min(leftmost, cat.x)
        if cat.state == "sit":
            break
    assert leftmost == 0 and cat.x == 55 and cat.state == "sit", (leftmost, cat.x, cat.state)

    # a mouse turns up: she watches it tucked low, chases it, and catches it
    for start in (200, 960, 1850):
        cat = fresh_cat(start)
        cat.x = start
        cat.mouse_hunt()
        story, chasing = [], 0.0
        slid, last_pose = 0.0, None
        for _ in range(60 * 30):
            before = cat.x
            cat.update(1 / 60)
            if cat.data.get("phase") == "chase":        # never moving on a frozen frame
                slid = slid + abs(cat.x - before) if cat.pose == last_pose else 0.0
                last_pose = cat.pose
                assert slid < 45, (start, slid, cat.pose, cat.x)
            seen.add(cat.state)
            chasing += (cat.data.get("phase") == "chase") / 60
            assert cat.pose in renderer.sprites and 0 <= cat.x <= 1920, (cat.pose, cat.x)
            if cat.state != "mousing":
                break
            assert 0 <= cat.prey["x"] <= 1920, cat.prey
            if not story or story[-1] != cat.data["phase"]:
                story.append(cat.data["phase"])
            if cat.data["phase"] == "watch":
                assert cat.pose == ("pounce", 0) and cat.x == start, (cat.pose, cat.x)
        assert story == ["watch", "chase", "pounce"], (start, story)
        assert 7.9 < chasing < 20.5, (start, chasing)
        print(f"mouse chase from {start}: {chasing:.1f}s")
        assert cat.state == "sit" and cat.prey is None and cat.item["kind"] == "mouse", cat.state
    cat = fresh_cat()
    cat.mouse_hunt()
    cat.pet()                                    # interrupted: the mouse is gone
    assert cat.prey is None

    # it goes to the window in use, sits, then dozes there
    world.windows = [(111, 100, 500, 800), (222, 1000, 1600, 650)]
    world.active = 222
    cat = fresh_cat()
    cat.x = 200
    cat.visit()
    for _ in range(60 * 30):
        cat.update(1 / 60)
        if cat.state == "sleep":
            break
    assert cat.state == "sleep" and cat.platform == 222 and cat.y == 650, (cat.state, cat.platform)
    cat = fresh_cat()
    cat.explore = False
    cat.visit()
    assert cat.state == "sit" and cat.platform is None
    world.windows, world.active = [], None

    # an hour of work earns one reminder; a break or the setting prevents it
    for on, idle, expect in ((True, 0.0, 1), (False, 0.0, 0), (True, 400.0, 0)):
        world.idle = idle
        cat = fresh_cat()
        cat.break_reminder, cat.active = on, 3599.0
        cat._enter_sit(60)
        reminders, last = 0, 0.0
        for _ in range(60 * 20):
            cat.update(1 / 60)
            assert cat.bubble_t == 0                     # no pop-up text
            marks = sum(p["kind"] == "!" for p in cat.particles)
            reminders += marks > last
            last = marks
        assert reminders == expect, (on, idle, reminders)
    world.idle = 0.0

    # at night it naps far more
    def asleep(hour):
        world.time_of_day = hour
        total = 0
        for seed in range(40):
            cat = fresh_cat(seed)
            cat._enter_sit(1)
            for _ in range(10 * 120):
                cat.update(.1)
                total += cat.state == "sleep"
        return total / (40 * 10 * 120)

    day, night = asleep(14), asleep(2)
    assert night > day * 1.3, (day, night)
    print(f"time asleep: {day:.0%} by day, {night:.0%} at night")
    world.time_of_day = 12
    world.windows, world.has_tree = [(111, 500, 1100, 700)], True

    expected = {"mousing", "peek", "sit", "walk", "run", "crouch", "air", "land", "stretch", "sleep",
                "happy", "drag", "chase", "play", "loaf", "groom", "stalk",
                "spin", "huh", "roll", "mug"}
    assert expected <= seen, expected - seen
    print("all checks passed; states exercised:", ", ".join(sorted(seen)))


if __name__ == "__main__":
    main()
