"""
SwaraChair - Gesture Controlled Smart Wheelchair (software product)

Gesture control + regional-language voice + early warning with auto-brake.

Run:
    python swarachair.py                 normal app (menu -> simulation -> report)
    python swarachair.py --autodemo      scripted demo, no webcam / keyboard needed
    python swarachair.py --no-menu       skip the menu, use config.json settings

Keys (menu):  L language | R room layout | M gesture/keyboard | ENTER start | ESC quit
Keys (sim):   Arrows/WASD move | SPACE stop | G gesture | K keyboard
              L language | R next room | H help | Q or ESC finish and see report
"""

import argparse
import os
import sys
import time

import core

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")
AUDIO_DIR = os.path.join(BASE_DIR, "audio_cache")
LOG_DIR = os.path.join(BASE_DIR, "logs")

COLORS = {
    "bg": (245, 246, 250),
    "ink": (30, 41, 59),
    "muted": (100, 116, 139),
    "panel": (255, 255, 255),
    "accent": (217, 119, 6),
    "safe": (22, 140, 70),
    "warning": (230, 160, 10),
    "brake": (200, 35, 35),
    "obstacle": (71, 85, 105),
}

# Scripted path used by --autodemo: (command, frames)
AUTODEMO_SCRIPT = [
    ("stop", 30), ("forward", 150), ("stop", 25), ("right", 70),
    ("forward", 90), ("stop", 20), ("left", 110), ("forward", 40), ("stop", 40),
]


# ---------------- optional gesture backend ----------------
def load_gesture_backend():
    """Return (cv2, mediapipe) or (None, None) if gestures are unavailable."""
    try:
        import cv2
        import mediapipe as mp
        mp.solutions.hands  # newer mediapipe builds removed this
        return cv2, mp
    except Exception as exc:  # noqa: BLE001
        print(f"[gesture] not available ({exc}).")
        print("[gesture] Using keyboard mode. Fix: pip install mediapipe==0.10.14 (Python 3.9-3.11)")
        return None, None


def finger_count(landmarks, hand_label):
    tips = [4, 8, 12, 16, 20]
    up = []
    if hand_label == "Right":
        up.append(1 if landmarks[4].x < landmarks[3].x else 0)
    else:
        up.append(1 if landmarks[4].x > landmarks[3].x else 0)
    for tip in tips[1:]:
        up.append(1 if landmarks[tip].y < landmarks[tip - 2].y else 0)
    return sum(up)


def read_gesture(cv2, mp, hands, frame, cfg):
    """Return the raw command for one webcam frame and draw hints on it."""
    h, w, _ = frame.shape
    result = hands.process(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
    command = "stop"
    if result.multi_hand_landmarks and result.multi_handedness:
        hand = result.multi_hand_landmarks[0]
        label = result.multi_handedness[0].classification[0].label
        mp.solutions.drawing_utils.draw_landmarks(frame, hand, mp.solutions.hands.HAND_CONNECTIONS)
        wrist = hand.landmark[0]
        if finger_count(hand.landmark, label) == 0:
            command = "stop"                      # closed fist = emergency stop
        elif wrist.x < cfg["left_zone"]:
            command = "left"
        elif wrist.x > cfg["right_zone"]:
            command = "right"
        elif wrist.y < cfg["forward_zone"]:
            command = "forward"
    # zone guides
    cv2.line(frame, (int(w * cfg["left_zone"]), 0), (int(w * cfg["left_zone"]), h), (255, 200, 0), 1)
    cv2.line(frame, (int(w * cfg["right_zone"]), 0), (int(w * cfg["right_zone"]), h), (255, 200, 0), 1)
    cv2.line(frame, (0, int(h * cfg["forward_zone"])), (w, int(h * cfg["forward_zone"])), (255, 200, 0), 1)
    cv2.putText(frame, f"Gesture: {command.upper()}", (15, 35), cv2.FONT_HERSHEY_SIMPLEX, 1, (0, 255, 0), 2)
    return command


# ---------------- voice ----------------
class Voice:
    """Regional-language voice alerts. Clips are generated once, then cached."""

    def __init__(self, pygame):
        self.pygame = pygame
        self.ok = False
        self.lang = None
        self.last_key, self.last_time = None, 0.0
        try:
            pygame.mixer.init()
            self.mixer_ok = True
        except Exception:  # noqa: BLE001
            self.mixer_ok = False

    def prepare(self, lang):
        """Generate any missing clips for this language. Returns True if voice works."""
        self.lang, self.ok = lang, False
        if not self.mixer_ok:
            return False
        try:
            from gtts import gTTS
        except Exception:  # noqa: BLE001
            print("[voice] gTTS not installed, voice disabled")
            return False
        folder = os.path.join(AUDIO_DIR, lang)
        os.makedirs(folder, exist_ok=True)
        for key, text in core.PHRASES[lang].items():
            path = os.path.join(folder, f"{key}.mp3")
            if not os.path.exists(path):
                try:
                    gTTS(text=text, lang=lang).save(path)
                except Exception as exc:  # noqa: BLE001
                    print(f"[voice] could not create '{key}' ({exc}). Connect to internet once.")
                    return False
        self.ok = True
        return True

    def speak(self, key, repeat_after=3.0):
        if not self.ok:
            return
        now = time.time()
        if key == self.last_key and now - self.last_time < repeat_after:
            return
        path = os.path.join(AUDIO_DIR, self.lang, f"{key}.mp3")
        if os.path.exists(path):
            try:
                self.pygame.mixer.music.load(path)
                self.pygame.mixer.music.play()
            except Exception:  # noqa: BLE001
                return
        self.last_key, self.last_time = key, now


# ---------------- drawing helpers ----------------
class UI:
    def __init__(self, pygame, screen):
        self.pg = pygame
        self.screen = screen
        self.title = pygame.font.SysFont("Arial", 40, bold=True)
        self.big = pygame.font.SysFont("Arial", 26, bold=True)
        self.font = pygame.font.SysFont("Arial", 21)
        self.small = pygame.font.SysFont("Arial", 16)

    def text(self, msg, pos, font=None, color=None, center=False):
        surf = (font or self.font).render(msg, True, color or COLORS["ink"])
        rect = surf.get_rect()
        if center:
            rect.center = pos
        else:
            rect.topleft = pos
        self.screen.blit(surf, rect)

    def card(self, rect, border=None):
        pg = self.pg
        pg.draw.rect(self.screen, COLORS["panel"], rect, border_radius=14)
        pg.draw.rect(self.screen, border or (203, 213, 225), rect, width=2, border_radius=14)


# ---------------- screens ----------------
def run_menu(ui, clock, cfg, gesture_available):
    pg = ui.pg
    langs, layouts = list(core.LANGUAGES), list(core.LAYOUTS)
    li, yi = langs.index(cfg["language"]), layouts.index(cfg["layout"])
    mode = cfg["mode"] if gesture_available else "keyboard"

    while True:
        for e in pg.event.get():
            if e.type == pg.QUIT:
                return None
            if e.type == pg.KEYDOWN:
                if e.key == pg.K_ESCAPE:
                    return None
                if e.key == pg.K_l:
                    li = (li + 1) % len(langs)
                elif e.key == pg.K_r:
                    yi = (yi + 1) % len(layouts)
                elif e.key == pg.K_m and gesture_available:
                    mode = "keyboard" if mode == "gesture" else "gesture"
                elif e.key in (pg.K_RETURN, pg.K_KP_ENTER):
                    cfg.update(language=langs[li], layout=layouts[yi], mode=mode)
                    return cfg

        ui.screen.fill(COLORS["bg"])
        ui.text("SwaraChair", (core.WIDTH // 2, 90), ui.title, COLORS["accent"], center=True)
        ui.text("Gesture-Controlled Smart Wheelchair", (core.WIDTH // 2, 140), ui.big, center=True)
        ui.text("Regional language voice  |  Early warning  |  Auto-brake",
                (core.WIDTH // 2, 175), ui.font, COLORS["muted"], center=True)

        card = pg.Rect(200, 215, 500, 215)
        ui.card(card, COLORS["accent"])
        ui.text(f"[L]  Voice language :  {core.LANGUAGES[langs[li]]}", (235, 235), ui.big)
        ui.text(f"[R]  Room layout     :  {layouts[yi]}", (235, 285), ui.big)
        ui.text(f"[M]  Control mode   :  {mode.capitalize()}", (235, 335), ui.big)
        ui.text("Press ENTER to start", (core.WIDTH // 2, 395), ui.font, COLORS["safe"], center=True)
        if not gesture_available:
            ui.text("Gesture mode unavailable (webcam or MediaPipe not found) - using keyboard.",
                    (core.WIDTH // 2, 452), ui.small, COLORS["brake"], center=True)

        ui.text("Tip: closed fist = emergency STOP.  Press ESC to quit.",
                (core.WIDTH // 2, 480), ui.font, COLORS["muted"], center=True)
        pg.display.flip()
        clock.tick(30)


def autodemo_commands():
    for command, frames in AUTODEMO_SCRIPT:
        for _ in range(frames):
            yield command


def run_session(ui, clock, cfg, voice, cv2, mp, args):
    pg = ui.pg
    layout = cfg["layout"]
    layout_names = list(core.LAYOUTS)
    rects_data = core.LAYOUTS[layout]
    x, y = core.START_POS
    warn, brake, speed = cfg["warn_distance"], cfg["brake_distance"], cfg["move_speed"]

    cap, hands = None, None
    mode = cfg["mode"]
    if mode == "gesture" and cv2 is not None and not args.autodemo:
        cap = cv2.VideoCapture(cfg["camera_index"])
        if cap.isOpened():
            hands = mp.solutions.hands.Hands(max_num_hands=1, min_detection_confidence=0.7)
        else:
            print("[camera] could not open webcam, using keyboard mode")
            cap, mode = None, "keyboard"
    elif mode == "gesture":
        mode = "keyboard"

    smoother = core.GestureSmoother(cfg["smoothing_frames"])
    logger = core.SessionLogger(cfg["language"], layout, "autodemo" if args.autodemo else mode)
    script = autodemo_commands() if args.autodemo else None

    show_help = False
    prev_cmd = None
    running = True
    while running:
        for e in pg.event.get():
            if e.type == pg.QUIT:
                running = False
            elif e.type == pg.KEYDOWN:
                if e.key in (pg.K_q, pg.K_ESCAPE):
                    running = False
                elif e.key == pg.K_h:
                    show_help = not show_help
                elif e.key == pg.K_k:
                    mode = "keyboard"
                elif e.key == pg.K_g and hands is not None:
                    mode = "gesture"
                elif e.key == pg.K_r:
                    layout = layout_names[(layout_names.index(layout) + 1) % len(layout_names)]
                    rects_data, (x, y) = core.LAYOUTS[layout], core.START_POS
                elif e.key == pg.K_l:
                    langs = list(core.LANGUAGES)
                    cfg["language"] = langs[(langs.index(cfg["language"]) + 1) % len(langs)]
                    voice.prepare(cfg["language"])
                    logger.language = cfg["language"]

        # ---- decide command ----
        command = "stop"
        if script is not None:
            command = next(script, None)
            if command is None:
                break
        elif mode == "gesture" and cap is not None:
            ok, frame = cap.read()
            if ok:
                frame = cv2.flip(frame, 1)
                command = smoother.update(read_gesture(cv2, mp, hands, frame, cfg))
                cv2.imshow("SwaraChair - webcam", frame)
                cv2.waitKey(1)
        else:
            keys = pg.key.get_pressed()
            if keys[pg.K_SPACE]:
                command = "stop"
            elif keys[pg.K_UP] or keys[pg.K_w]:
                command = "forward"
            elif keys[pg.K_LEFT] or keys[pg.K_a]:
                command = "left"
            elif keys[pg.K_RIGHT] or keys[pg.K_d]:
                command = "right"

        # ---- move + safety ----
        ox, oy = x, y
        x, y, level, blocked = core.step(x, y, command, rects_data, speed, warn, brake)
        dist, near_pt = core.nearest_obstacle(x, y, rects_data)
        moved = ((x - ox) ** 2 + (y - oy) ** 2) ** 0.5
        logger.record(command, level, blocked, dist, x, y, moved)

        # ---- voice: safety first, movement only when it changes ----
        if blocked or level == "brake":
            voice.speak("brake")
        elif level == "warning":
            voice.speak("warning")
        elif command != prev_cmd:
            voice.speak(command)
        prev_cmd = command

        # ---- draw ----
        draw_session(ui, rects_data, x, y, level, blocked, dist, near_pt, command,
                     mode, layout, cfg, warn, show_help, voice.ok)
        pg.display.flip()
        clock.tick(30)

    if cap is not None:
        cap.release()
        cv2.destroyAllWindows()
    return logger


def draw_session(ui, rects_data, x, y, level, blocked, dist, near_pt, command,
                 mode, layout, cfg, warn, show_help, voice_ok):
    pg, screen = ui.pg, ui.screen
    color = COLORS[level]
    screen.fill(COLORS["bg"])
    for r in rects_data:
        pg.draw.rect(screen, COLORS["obstacle"], pg.Rect(*r), border_radius=4)
    pg.draw.circle(screen, color, (int(x), int(y)), warn, 1)
    if dist < warn * 1.5:
        pg.draw.line(screen, color, (int(x), int(y)), (int(near_pt[0]), int(near_pt[1])), 2)
    pg.draw.rect(screen, color, pg.Rect(int(x) - 15, int(y) - 15, 30, 30), border_radius=7)

    # HUD
    ui.card(pg.Rect(12, 10, 330, 118))
    ui.text(f"{mode.upper()}  |  {layout}", (24, 16), ui.small, COLORS["muted"])
    ui.text(f"Command: {command.upper()}", (24, 38), ui.font)
    ui.text(f"Obstacle: {int(dist)} cm", (24, 66), ui.font)
    ui.text(f"Safety: {level.upper()}", (24, 94), ui.font, color)
    if level != "safe":
        banner = "AUTO-BRAKE ACTIVE" if blocked else "WARNING: OBSTACLE NEAR"
        ui.text(banner, (core.WIDTH // 2, 30), ui.big, color, center=True)
    voice_txt = core.LANGUAGES[cfg["language"]] + ("" if voice_ok else " (voice off)")
    ui.text(f"Voice: {voice_txt}   [H] help", (12, core.HEIGHT - 26), ui.small, COLORS["muted"])

    if show_help:
        panel = pg.Rect(250, 150, 400, 290)
        ui.card(panel, COLORS["accent"])
        lines = ["Arrows / WASD  move", "SPACE  stop", "G / K  gesture / keyboard",
                 "R  next room      L  next language", "Closed fist  = emergency stop",
                 "Q or ESC  finish and see report"]
        ui.text("Controls", (panel.centerx, 175), ui.big, COLORS["accent"], center=True)
        for i, line in enumerate(lines):
            ui.text(line, (275, 215 + i * 33), ui.font)


def run_summary(ui, clock, logger, saved_paths, wait=True):
    pg = ui.pg
    summary = logger.summary()
    rows = [
        ("Session time", f"{summary['duration_s']} s"),
        ("Mode / Room", f"{summary['mode']} / {summary['layout']}"),
        ("Voice language", summary["language"]),
        ("Distance moved", f"{summary['distance_moved_cm']} cm"),
        ("Early warnings", summary["warnings"]),
        ("Auto-brakes", summary["auto_brakes"]),
        ("Closest approach", f"{summary['closest_approach_cm']} cm"),
    ]
    while True:
        for e in pg.event.get():
            if e.type == pg.QUIT or (e.type == pg.KEYDOWN):
                return
        ui.screen.fill(COLORS["bg"])
        ui.text("Session Report", (core.WIDTH // 2, 70), ui.title, COLORS["accent"], center=True)
        card = pg.Rect(200, 120, 500, 330)
        ui.card(card)
        for i, (label, value) in enumerate(rows):
            ui.text(label, (235, 145 + i * 42), ui.font, COLORS["muted"])
            ui.text(str(value), (470, 145 + i * 42), ui.font)
        ui.text("Saved to the logs folder", (core.WIDTH // 2, 480), ui.small, COLORS["muted"], center=True)
        ui.text("Press any key to exit", (core.WIDTH // 2, 520), ui.font, COLORS["safe"], center=True)
        pg.display.flip()
        clock.tick(30)
        if not wait:
            return


# ---------------- main ----------------
def main():
    parser = argparse.ArgumentParser(description="SwaraChair gesture wheelchair software")
    parser.add_argument("--autodemo", action="store_true", help="scripted demo, no input needed")
    parser.add_argument("--no-menu", action="store_true", help="skip menu, use config.json")
    parser.add_argument("--no-summary-wait", action="store_true", help="exit right after the report (for tests)")
    args = parser.parse_args()

    import pygame
    cfg = core.load_config(CONFIG_PATH)
    cv2, mp = (None, None) if args.autodemo else load_gesture_backend()

    pygame.init()
    screen = pygame.display.set_mode((core.WIDTH, core.HEIGHT))
    pygame.display.set_caption("SwaraChair - Gesture Controlled Smart Wheelchair")
    clock = pygame.time.Clock()
    ui = UI(pygame, screen)
    voice = Voice(pygame)

    if not (args.no_menu or args.autodemo):
        cfg = run_menu(ui, clock, cfg, cv2 is not None)
        if cfg is None:
            pygame.quit()
            return 0
        core.save_config(CONFIG_PATH, cfg)

    ui.screen.fill(COLORS["bg"])
    ui.text("Preparing voice files...", (core.WIDTH // 2, core.HEIGHT // 2), ui.big, center=True)
    pygame.display.flip()
    voice.prepare(cfg["language"])

    logger = run_session(ui, clock, cfg, voice, cv2, mp, args)
    paths = logger.save(LOG_DIR)
    print("Session saved:", *paths, sep="\n  ")
    print("Summary:", logger.summary())
    run_summary(ui, clock, logger, paths, wait=not args.no_summary_wait)
    pygame.quit()
    return 0


if __name__ == "__main__":
    sys.exit(main())
