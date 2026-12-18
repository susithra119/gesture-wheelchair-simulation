# SwaraChair - Gesture Controlled Smart Wheelchair (software product)

Hand-gesture control + regional-language voice (Tamil, English, Hindi, Telugu, Kannada)
+ early warning + auto-brake, with a safety log and session report.

## Setup (once)
1. Install **Python 3.10 or 3.11** (not 3.13).
2. Windows: double-click `setup_windows.bat`.
   Other: `python -m venv venv`, activate it, `pip install -r requirements.txt`.
3. Run once with **internet ON** so voice clips are created (cached afterwards, works offline).

## Run
- Windows: `run_windows.bat`   |   Other: `python swarachair.py`
- Menu keys: L language, R room, M gesture/keyboard, ENTER start.
- `python swarachair.py --autodemo` plays a scripted demo (no webcam needed). Good backup for the review.

## Controls
| Gesture (webcam) | Action |
|---|---|
| Hand on left of frame | Left |
| Hand on right of frame | Right |
| Hand in top part of frame | Forward |
| Closed fist / no hand | STOP (emergency) |

Keyboard: arrows/WASD move, SPACE stop, G gesture, K keyboard, R next room, L next language, H help, Q finish.

## Safety logic
- Within 90 cm of an obstacle: yellow warning + voice alert.
- Within 40 cm: red AUTO-BRAKE, chair will not move closer (it can still move away).
- Gesture smoothing: a steady majority of 5 frames is needed to move; STOP is instant.

 ## System Flow
 ![System flow](digram.jpeg,flowchart.1.jpeg,flowchart.jpeg,output.jpeg)

 ## Output
 Each session saves `logs/session_*_events.csv` and `logs/session_*_summary.txt`
(warnings, auto-brakes, closest approach, distance moved).

## Settings
Edit `config.json` (speed, warning/brake distance, gesture zones, smoothing).

## Tests
`python test_core.py` (15 tests, no extra packages).

## Notes
- Simulation only: distances are simulated "cm", not real sensors. Real hardware = future scope.
- Hindi/Telugu/Kannada phrases should be checked by a native speaker before external demos.
