"""Headless checks: python test_cat.py  (no windows are opened)."""
import random

from brain import Brain
from render import Renderer


class FakeWorld:
    def __init__(self):
        self.mouse, self.idle = (900, 500), 0.0
        self.windows = [(111, 500, 1100, 700)]
        self.has_tree = True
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

    expected = {"sit", "walk", "run", "crouch", "air", "land", "stretch", "sleep",
                "happy", "drag", "chase", "play", "loaf", "groom", "stalk"}
    assert expected <= seen, expected - seen
    print("all checks passed; states exercised:", ", ".join(sorted(seen)))


if __name__ == "__main__":
    main()
