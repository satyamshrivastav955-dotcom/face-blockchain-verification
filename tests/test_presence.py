"""The live check: a head that turns as asked passes; a flat picture, a stranger and a recording do not."""

from __future__ import annotations

import itertools
import math

import numpy as np
import pytest

from src.cases.presence import ATTEMPTS, NOD_TURN, ORDERS, STEPS, TURNS, YAW_TURN, LiveCheck, looks_ahead, pose
from src.vision.face_detector import Face

ME, OTHER = np.eye(8, dtype=np.float32)[0], np.eye(8, dtype=np.float32)[1]
# A generic head in millimetres, x to the image's right, y down, z towards the camera: eyes, nose, mouth corners.
HEAD = np.array([(-32, -34, 0), (32, -34, 0), (0, 0, 27), (-26, 32, 2), (26, 32, 2)], dtype=float)
ANGLES = {"": (0, 0), "left": (26, 0), "right": (-26, 0), "up": (0, 20), "down": (0, -20)}


def head(yaw=0.0, pitch=0.0, *, scale=2.0, at=(320, 240), roll=0.0):
    """The five points of a real head after turning, as a camera a metre away sees them."""
    a, b, c = np.radians([yaw, pitch, roll])
    turn = np.array([[math.cos(a), 0, math.sin(a)], [0, 1, 0], [-math.sin(a), 0, math.cos(a)]])
    tip = np.array([[1, 0, 0], [0, math.cos(b), -math.sin(b)], [0, math.sin(b), math.cos(b)]])
    lean = np.array([[math.cos(c), -math.sin(c), 0], [math.sin(c), math.cos(c), 0], [0, 0, 1]])
    p = HEAD @ (lean @ turn @ tip).T
    return p[:, :2] * scale * (1000 / (1000 - p[:, 2:3])) + np.asarray(at)


def flat(yaw=0.0, pitch=0.0, *, distance=350.0, scale=2.0, at=(320, 240)):
    """A printed photograph of the same head, turned in front of the camera."""
    a, b = np.radians([yaw, pitch])
    turn = np.array([[math.cos(a), 0, math.sin(a)], [0, 1, 0], [-math.sin(a), 0, math.cos(a)]])
    tip = np.array([[1, 0, 0], [0, math.cos(b), -math.sin(b)], [0, math.sin(b), math.cos(b)]])
    sheet = HEAD * [1, 1, 0]
    p = sheet @ (turn @ tip).T
    return p[:, :2] * scale * (distance / (distance - p[:, 2:3])) + np.asarray(at)


def face(points, who=ME):
    x, y = points.min(axis=0) - 40
    w, h = np.ptp(points, axis=0) + 80
    return Face((int(x), int(y), int(w), int(h)), 0.9, [tuple(p) for p in points], embedding=who)


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


def solid(*_views):
    """Stands in for the pixels, which these tests do not have: tests/test_sheet.py is about them."""
    return 0.6


def checker(**kw):
    clock = Clock()
    return LiveCheck(ME, threshold=0.4, clock=clock, **{"fit": solid, **kw}), clock


def show(check, clock, *faces, dt=0.15):
    clock.t += dt
    return check.see(list(faces), None)


def follow(check, clock, picture=head, who=ME, frames=400):
    """Someone who does what is asked."""
    out = check._now()
    for _ in range(frames):
        out = show(check, clock, face(picture(*ANGLES[out.ask if out.state == "turn" else ""]), who))
        if out.state in ("passed", "failed"):
            break
    return out


# -- measuring the turn ---------------------------------------------------------------------------


@pytest.mark.parametrize("turn", TURNS)
def test_a_head_moves_its_nose_out_of_the_plane(turn):
    rest, turned = pose(head()), pose(head(*ANGLES[turn]))
    yaw, nod = (turned.yaw - rest.yaw) / YAW_TURN, (turned.nod - rest.nod) / NOD_TURN
    strongest = max((yaw, "left"), (-yaw, "right"), (nod, "up"), (-nod, "down"))
    assert strongest[1] == turn and strongest[0] >= 1


def test_a_flat_picture_cannot_turn():
    """Every affine map leaves the measurement exactly where it was, and perspective barely moves it."""
    rng, sheet = np.random.default_rng(5), HEAD[:, :2]
    rest = pose(sheet)
    for _ in range(300):
        m = rng.normal(size=(2, 2))
        if abs(np.linalg.det(m)) > 0.1:
            seen = pose(sheet @ m.T * 60 + rng.normal(size=2) * 200)
            assert (seen.yaw, seen.nod) == pytest.approx((rest.yaw, rest.nod), abs=1e-6)
    for yaw, pitch in itertools.product((-50, -30, 0, 30, 50), (-40, 0, 40)):
        moved = pose(flat(yaw, pitch))
        assert abs(moved.yaw - rest.yaw) < YAW_TURN and abs(moved.nod - rest.nod) < NOD_TURN, (yaw, pitch)


def test_points_on_one_line_are_not_a_pose():
    assert pose([(0, 0), (10, 0), (5, 0), (3, 0), (7, 0)]) is None


# -- the check ------------------------------------------------------------------------------------


def test_a_person_who_follows_the_turns_passes():
    check, clock = checker()
    out = follow(check, clock)
    assert out.state == "passed" and check.done == STEPS and check.attempt == 1
    assert check._rest_view == (None, ())  # no camera picture is kept


def test_a_tilted_and_slightly_turned_head_still_passes():
    check, clock = checker()
    assert follow(check, clock, lambda y=0, p=0: head(y + 5, p, roll=9)).state == "passed"


def test_a_photograph_held_up_and_turned_never_passes():
    check, clock = checker()
    assert follow(check, clock, flat).state != "passed" and check.done == 0


def test_a_print_that_fools_the_detector_does_not_keep_its_shape():
    """The nose has moved as far as a real turn moves it, but the face shrank like a sheet of paper."""

    def fooled(yaw=0.0, pitch=0.0):
        points = flat(yaw * 2.2, pitch * 2.4)
        points[2] = points[2] + np.array([yaw, -pitch]) * 0.9
        return points

    check, clock = checker()
    assert follow(check, clock, fooled).state != "passed" and check.done == 0


def test_somebody_else_never_passes():
    check, clock = checker()
    out = follow(check, clock, who=OTHER)
    assert out.state == "failed" and "not the face on file" in out.hint


def test_somebody_else_taking_over_halfway_fails():
    check, clock = checker()
    while check.done < 2:
        follow(check, clock, frames=1)
    assert follow(check, clock, who=OTHER).state == "failed"


def test_the_order_is_random_and_always_has_a_turn_to_each_side():
    """Nods do not prove depth on their own, so no order may do without a turn to the left and one to the right."""
    orders = {tuple(checker()[0].turns) for _ in range(600)}
    assert len(ORDERS) == 62 and 50 < len(orders) and orders <= set(ORDERS)
    assert all(a != b for order in ORDERS for a, b in itertools.pairwise(order))
    assert all({"left", "right"} <= set(order) for order in ORDERS)


@pytest.mark.parametrize("fit", [0.97, 0.1, -1.0])
def test_a_turn_to_the_side_needs_the_pixels_to_agree(fit):
    """0.97 is a flat sheet; at 0.1 or -1 nothing lined up, which proves nothing either."""
    check, clock = checker(fit=lambda *_: fit, choose=lambda _orders: ("up", "left", "down", "right"))
    out = follow(check, clock)
    assert out.state == "failed" and out.hint.startswith("That took too long")


def test_a_check_does_not_start_from_a_tilted_photograph():
    assert looks_ahead(pose(head())) and looks_ahead(pose(head(yaw=5, roll=9)))
    assert (
        not looks_ahead(pose(flat(55, 0)))
        and not looks_ahead(pose(flat(0, 55)))
        and not looks_ahead(pose(flat(40, 40)))
    )


def test_a_wrong_turn_starts_over_with_a_new_order():
    drawn = iter([("left", "up", "left", "right"), ("down", "right", "down", "left")])
    check, clock = checker(choose=lambda _orders: next(drawn))
    while check.state != "turn":
        show(check, clock, face(head()))
    outs = [show(check, clock, face(head(*ANGLES["right"]))) for _ in range(3)]
    assert any(o.restarted for o in outs) and check.attempt == 2 and check.turns[0] == "down"


def test_a_recording_that_turns_every_way_runs_out_of_attempts():
    """It shows each turn in a fixed order for as long as it is allowed to."""
    passed = 0
    for _ in range(60):
        check, clock = checker()
        for turn in itertools.cycle(TURNS):
            for pic in [turn] * 3 + [""] * 3:
                out = show(check, clock, face(head(*ANGLES[pic])))
                if out.state in ("passed", "failed"):
                    break
            if out.state in ("passed", "failed"):
                break
        passed += out.state == "passed"
    assert passed <= 15  # about 4 of 60 are expected


@pytest.mark.parametrize(
    ("interrupt", "hint"),
    [
        (lambda c, k: show(c, k, face(head()), face(head(at=(90, 90)))), "Only you"),
        (lambda c, k: show(c, k, face(head()), dt=3.0), "jumped"),
        (lambda c, k: show(c, k, face(head(at=(900, 700)))), "jumped"),
        (lambda c, k: show(c, k, dt=3.0), "out of view"),
    ],
)
def test_anything_that_could_hide_a_swap_starts_over(interrupt, hint):
    check, clock = checker()
    while check.done < 1:
        follow(check, clock, frames=1)
    out = interrupt(check, clock)
    assert hint in out.hint and out.restarted and check.done == 0


def test_dawdling_runs_out():
    check, clock = checker()
    outs = [show(check, clock, face(head())) for _ in range(1000)]
    assert outs[-1].state == "failed" and check.attempt == ATTEMPTS


def test_nobody_in_the_picture_yet_costs_no_attempt():
    check, clock = checker()
    for _ in range(100):
        show(check, clock)
    assert check.attempt == 1 and follow(check, clock).state == "passed"


# -- from a terminal ------------------------------------------------------------------------------


class FakeCamera:
    """Shows whatever the check asks for: a person who follows, or a photograph of them."""

    def __init__(self, opened=True, frames=10_000):
        self.opened, self.frames, self.released = opened, frames, False

    def isOpened(self):  # noqa: N802 - OpenCV's name
        return self.opened

    def read(self):
        self.frames -= 1
        return self.frames >= 0, np.zeros((8, 8, 3), np.uint8)

    def release(self):
        self.released = True


@pytest.mark.parametrize(
    ("camera", "picture", "expected"),
    [
        (FakeCamera(), head, ""),
        (FakeCamera(), flat, "did not pass"),
        (FakeCamera(opened=False), head, "no camera"),
        (FakeCamera(frames=5), head, "camera stopped"),
    ],
)
def test_the_terminal_version_gives_the_same_answers(monkeypatch, camera, picture, expected):
    from src.cases import camera as module
    from src.ui import Console

    clock, made = Clock(), []

    def make(on_file, *, threshold):
        made.append(LiveCheck(on_file, threshold=threshold, clock=clock, fit=solid))
        return made[-1]

    class Engine:
        def analyze(self, _frame):
            clock.t += 0.15
            check = made[-1]
            return [face(picture(*ANGLES[check.turns[check.done] if check.state == "turn" else ""]))]

    monkeypatch.setattr(module, "LiveCheck", make)
    reason = module.check_at_camera(Engine(), ME, 0.4, ui=Console(force_ascii=True), open_camera=lambda: camera)
    assert (expected in reason) if expected else reason == ""
    assert camera.released
