"""Hand Gesture Control - entry point."""
import os
import sys
import traceback

from config import config_dir

_mutex = None


def _redirect_streams():
    """A windowed (no console) build has no stdout/stderr; send them to a log file."""
    try:
        log = open(os.path.join(config_dir(), "app.log"), "a", encoding="utf-8", buffering=1)
    except OSError:
        log = open(os.devnull, "w")
    if sys.stdout is None:
        sys.stdout = log
    if sys.stderr is None:
        sys.stderr = log
    return log


def _single_instance():
    global _mutex
    if sys.platform != "win32":
        return True
    import ctypes

    kernel32 = ctypes.windll.kernel32
    _mutex = kernel32.CreateMutexW(None, False, "Local\\HandGestureControl_SingleInstance")
    return kernel32.GetLastError() != 183  # ERROR_ALREADY_EXISTS


def _dpi_aware():
    if sys.platform != "win32":
        return
    import ctypes

    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def main():
    log = _redirect_streams()
    _dpi_aware()
    if not _single_instance():
        import tkinter
        from tkinter import messagebox

        root = tkinter.Tk()
        root.withdraw()
        messagebox.showinfo("Hand Gesture Control", "The app is already running.")
        return
    try:
        from ui import App

        app = App(minimized="--minimized" in sys.argv)
        app.mainloop()
    except Exception:
        traceback.print_exc(file=log)
        try:
            from tkinter import messagebox

            messagebox.showerror(
                "Hand Gesture Control",
                "The app hit an unexpected error.\nDetails were saved to:\n"
                + os.path.join(config_dir(), "app.log"),
            )
        except Exception:
            pass


if __name__ == "__main__":
    main()
