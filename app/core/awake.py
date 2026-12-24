"""While something is being made or downloaded the computer does not fall asleep by itself. The screen may still turn off,
closing the lid or choosing Sleep still works, and on a laptop with little battery left Windows still protects itself."""
import subprocess  # nosec B404 - one fixed system program (caffeinate, part of macOS), no shell
import sys
import time


def _windows(on):
    import ctypes
    # ES_CONTINUOUS | ES_SYSTEM_REQUIRED: holds until this same thread takes it back, or the app ends
    return bool(ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | (0x00000001 if on else 0)))


class _Mac:
    """caffeinate -i keeps the Mac awake for as long as it runs. -w: it ends by itself when GrabHawk ends."""
    p = None

    def __call__(self, on):
        import os
        if on:
            self.p = subprocess.Popen(["/usr/bin/caffeinate", "-i", "-w", str(os.getpid())])  # nosec B603
        elif self.p:
            self.p.terminate()
            self.p.wait(5)
            self.p = None
        return True


def switch():
    return _windows if sys.platform == "win32" else _Mac() if sys.platform == "darwin" else None


def step(state, busy, want, now, set_):
    """One look: turns it on at once, and off only after a quiet minute (between two jobs nothing changes). state = [on, last busy]"""
    on = bool(busy and want)
    if on:
        state[1] = now
    if on != state[0] and (on or not want or now - state[1] > 60):
        set_(on)
        state[0] = on


def watch(working, wanted, log):
    set_ = switch()
    if not set_:
        return
    state = [False, 0.0]
    while True:
        try:
            step(state, working(), wanted(), time.monotonic(), set_)
        except Exception as e:  # noqa: BLE001 - never worth stopping for
            log(f"awake: {type(e).__name__}: {e}")
            return
        time.sleep(5)
