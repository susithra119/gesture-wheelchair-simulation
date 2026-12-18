"""Run with:  python test_core.py   (no extra packages needed)"""
import json
import os
import tempfile

import core as c

WARN, BRAKE, SPEED = 90, 40, 3


def test_free_movement():
    rects = c.LAYOUTS["Home"]
    x, y, level, blocked = c.step(450, 540, "forward", rects, SPEED, WARN, BRAKE)
    assert (x, y) == (450, 537) and level == "safe" and not blocked


def test_stop_does_not_move():
    x, y, *_ = c.step(450, 540, "stop", c.LAYOUTS["Home"], SPEED, WARN, BRAKE)
    assert (x, y) == (450, 540)


def test_auto_brake_all_layouts():
    for name, rects in c.LAYOUTS.items():
        for start_x in (150, 300, 450, 600, 750):
            x, y = start_x, 540
            if c.nearest_obstacle(x, y, rects)[0] < BRAKE:
                continue  # invalid start: already inside the brake zone
            for _ in range(600):
                x, y, level, blocked = c.step(x, y, "forward", rects, SPEED, WARN, BRAKE)
            d, _ = c.nearest_obstacle(x, y, rects)
            assert d >= BRAKE - SPEED, (name, start_x, d)


def test_can_move_away_after_brake():
    rects = [(350, 80, 150, 25)]
    x, y = 420, 300
    for _ in range(400):
        x, y, level, blocked = c.step(x, y, "forward", rects, SPEED, WARN, BRAKE)
    assert blocked
    # sideways away from obstacle edge must be allowed eventually
    moved = False
    for _ in range(200):
        nx, ny, level, blocked = c.step(x, y, "right", rects, SPEED, WARN, BRAKE)
        if (nx, ny) != (x, y):
            moved = True
        x, y = nx, ny
    assert moved


def test_start_position_is_safe_in_every_layout():
    for name, rects in c.LAYOUTS.items():
        d, _ = c.nearest_obstacle(*c.START_POS, rects)
        assert d >= WARN, (name, d)


def test_hospital_doorway_is_passable():
    rects = c.LAYOUTS["Hospital corridor"]
    x, y = 450, 540
    for _ in range(300):
        x, y, level, blocked = c.step(x, y, "forward", rects, SPEED, WARN, BRAKE)
    assert y < 250, "chair should pass through the doorway gap"


def test_close_obstacle_cannot_mask_another():
    """Chair 25 cm from a long wall must still stop 40 cm before obstacle B."""
    wall = (10, 0, 10, 600)        # long wall on the left, chair is 25 cm from it
    block = (30, 100, 100, 30)     # obstacle straight ahead
    rects = [wall, block]
    x, y = 45, 500
    for _ in range(400):
        x, y, level, blocked = c.step(x, y, "forward", rects, SPEED, WARN, BRAKE)
    d_block, _ = c.nearest_obstacle(x, y, [block])
    assert d_block >= BRAKE - SPEED, d_block


def test_auto_brake_reports_brake_level():
    rects = [(350, 80, 150, 25)]
    x, y = 420, 300
    seen_brake = False
    for _ in range(300):
        x, y, level, blocked = c.step(x, y, "forward", rects, SPEED, WARN, BRAKE)
        if blocked:
            assert level == "brake"
            seen_brake = True
    assert seen_brake


def test_safety_levels():
    assert c.safety_level(120, WARN, BRAKE) == "safe"
    assert c.safety_level(60, WARN, BRAKE) == "warning"
    assert c.safety_level(10, WARN, BRAKE) == "brake"


def test_walls_clamp():
    x, y, *_ = c.step(20, 300, "left", [], SPEED, WARN, BRAKE)
    assert x == 20


def test_smoother_majority_and_instant_stop():
    s = c.GestureSmoother(5)
    out = [s.update(g) for g in ["forward", "forward", "left", "forward", "forward"]]
    assert out[-1] == "forward"
    assert s.update("stop") == "stop"          # instant
    assert s.update("left") == "left"          # one frame is a clear majority of 1


def test_smoother_ambiguous_is_safe():
    s = c.GestureSmoother(4)
    for g in ["forward", "forward", "left", "left"]:
        out = s.update(g)
    assert out == "stop"                        # 2-2 tie -> stay safe


def test_all_languages_have_all_phrases():
    keys = set(c.PHRASES["en"])
    for lang in c.LANGUAGES:
        assert set(c.PHRASES[lang]) == keys, lang
        assert all(v.strip() for v in c.PHRASES[lang].values()), lang


def test_config_defaults_and_bad_values():
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "config.json")
        assert c.load_config(p) == c.DEFAULT_CONFIG           # missing file
        with open(p, "w") as f:
            json.dump({"language": "xx", "layout": "nope", "move_speed": 5}, f)
        cfg = c.load_config(p)
        assert cfg["language"] == "ta" and cfg["layout"] == "Home"
        assert cfg["move_speed"] == 5
        with open(p, "w") as f:
            f.write("{broken json")
        assert c.load_config(p) == c.DEFAULT_CONFIG


def test_logger_counts_and_files():
    log = c.SessionLogger("ta", "Home", "keyboard")
    seq = [  # command, level, blocked, dist
        ("forward", "safe", False, 200),
        ("forward", "warning", False, 80),
        ("forward", "warning", False, 60),
        ("forward", "warning", True, 41),
        ("stop", "warning", False, 41),
        ("forward", "safe", False, 150),
        ("forward", "warning", False, 70),
    ]
    for cmd, lvl, blk, dist in seq:
        log.record(cmd, lvl, blk, dist, 100, 100, 3)
    s = log.summary()
    assert s["warnings"] == 2 and s["auto_brakes"] == 1
    assert s["closest_approach_cm"] == 41
    assert s["distance_moved_cm"] == 21
    with tempfile.TemporaryDirectory() as d:
        events, summary = log.save(d)
        assert os.path.getsize(events) > 0 and os.path.getsize(summary) > 0


if __name__ == "__main__":
    tests = [(n, f) for n, f in sorted(globals().items()) if n.startswith("test_")]
    failed = 0
    for name, fn in tests:
        try:
            fn()
            print(f"PASS  {name}")
        except AssertionError as exc:
            failed += 1
            print(f"FAIL  {name}  {exc}")
    print(f"\n{len(tests) - failed}/{len(tests)} tests passed")
    raise SystemExit(1 if failed else 0)
