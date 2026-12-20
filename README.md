# Hand Gesture Control (offline, Windows)

Control your PC with hand gestures you register yourself. Everything runs locally on your
computer - no internet, no account. The hand-tracking model is bundled inside the app.

## Get the installer (HandGestureControl-Setup.exe)

An installer can only be built on Windows, so pick one of these:

**A. Build it free on GitHub (no tools needed on your PC)**
1. Create a new GitHub repository and upload everything in this folder
   (use GitHub Desktop or `git push` so the hidden `.github` folder is included).
2. Open the repository's **Actions** tab -> **Build Windows installer** -> **Run workflow**.
3. After about 10 minutes, open the finished run and download the **HandGestureControl-Setup**
   artifact. Unzip it and you have `HandGestureControl-Setup.exe`.

**B. Build it on your own Windows PC**
1. Install Python 3.11 (64-bit) from python.org - tick "Add Python to PATH".
2. Install Inno Setup 6 from jrsoftware.org/isdl.php.
3. Double-click `build.bat`. The installer appears in `Output\HandGestureControl-Setup.exe`.

Windows SmartScreen may say "unknown publisher" because the installer is not code-signed.
Choose **More info -> Run anyway**.

## First run

On the first launch a setup wizard asks you to:
1. Pick the camera and which hand you use (Right / Left).
2. Calibrate your hand (open palm) so far-away hands are ignored.
3. Set the cursor area (two corners your index finger can comfortably reach).
4. Register gestures: name it, choose an action, show the pose to the camera.

After that the app opens straight to the main window. Add, re-record, edit or delete gestures
there, and tweak sensitivity in the **Settings** tab.

## Actions you can assign

Move the cursor (follows your index fingertip) - hold-and-drag - left / double / right click -
scroll up / down - minimize / maximize / close the current window - show desktop - Alt+Tab -
task view - volume up / down / mute - play / pause / next / previous - screenshot tool -
any keyboard shortcut (e.g. `ctrl+shift+s`) - open a program, file or website -
pause / resume gesture control.

Cursor movement works while the gesture is held; for a click, use a second gesture
(the cursor stays where it was).

## Handy things to know

- **Ctrl+Alt+G** pauses / resumes gesture control from anywhere.
- Minimize the window to keep it running in the background. Closing the window quits the app.
- Settings -> *Start with Windows* launches it minimized at login.
- Settings are stored in `%APPDATA%\HandGestureControl\config.json`; errors go to `app.log` there.
- Good, even lighting in front of the camera matters more than anything else.
- Pick poses that look clearly different from each other; the app warns you if two look alike.
- Windows blocks simulated input into programs running as Administrator, so gestures will not
  control those windows unless this app is also run as Administrator.
- Cursor control targets the main monitor.

## Project layout

```
app/        main.py, ui.py (windows), tracker.py (camera + MediaPipe), features.py (pose matching),
            actions.py (mouse / keyboard / window control), config.py
installer/  Inno Setup script
tools/      icon generator
build.bat   local build script        .github/workflows/build.yml   cloud build
```
