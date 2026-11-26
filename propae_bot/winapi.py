"""Thin ctypes wrappers: find the Roblox window, read keys, send real input (SendInput)."""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import time

user32 = ctypes.WinDLL("user32", use_last_error=True)

try:  # physical pixels everywhere, so screenshots and clicks agree at any Windows scaling
    ctypes.WinDLL("shcore").SetProcessDpiAwareness(2)
except Exception:  # noqa: BLE001 - older Windows
    try:
        user32.SetProcessDPIAware()
    except Exception:  # noqa: BLE001
        pass

# ----------------------------------------------------------------------------- window
EnumWindowsProc = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)


def find_roblox() -> int | None:
    found: list[int] = []

    def cb(hwnd, _):
        if not user32.IsWindowVisible(hwnd):
            return True
        buf = ctypes.create_unicode_buffer(256)
        user32.GetWindowTextW(hwnd, buf, 256)
        if buf.value == "Roblox":
            found.append(hwnd)
            return False
        return True

    user32.EnumWindows(EnumWindowsProc(cb), 0)
    return found[0] if found else None


def client_rect(hwnd: int) -> tuple[int, int, int, int] | None:
    """(left, top, width, height) of the window's client area in screen pixels."""
    r = wt.RECT()
    if not user32.GetClientRect(hwnd, ctypes.byref(r)):
        return None
    pt = wt.POINT(0, 0)
    user32.ClientToScreen(hwnd, ctypes.byref(pt))
    if r.right <= 0 or r.bottom <= 0:
        return None
    return pt.x, pt.y, r.right, r.bottom


def is_foreground(hwnd: int) -> bool:
    return user32.GetForegroundWindow() == hwnd


def is_minimized(hwnd: int) -> bool:
    return bool(user32.IsIconic(hwnd))


def key_down_now(vk: int) -> bool:
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


VK_F8 = 0x77

# ----------------------------------------------------------------------------- SendInput
ULONG_PTR = ctypes.c_size_t


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD),
                ("dwFlags", wt.DWORD), ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wt.DWORD), ("wParamL", wt.WORD), ("wParamH", wt.WORD)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wt.DWORD), ("u", _INPUTUNION)]


INPUT_MOUSE, INPUT_KEYBOARD = 0, 1
KEYEVENTF_KEYUP, KEYEVENTF_SCANCODE = 0x0002, 0x0008
MOUSEEVENTF_MOVE, MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP = 0x0001, 0x0002, 0x0004
MOUSEEVENTF_ABSOLUTE, MOUSEEVENTF_VIRTUALDESK = 0x8000, 0x4000

# Roblox reads hardware scan codes. Propae Pummel is played with the mouse; F starts a
# game at a machine (we don't use it: the player starts the first game themselves).
SCAN = {"f": 0x21}


def _send(*inputs: INPUT) -> None:
    arr = (INPUT * len(inputs))(*inputs)
    user32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT))


def key_event(direction: str, up: bool) -> None:
    flags = KEYEVENTF_SCANCODE | (KEYEVENTF_KEYUP if up else 0)
    _send(INPUT(INPUT_KEYBOARD, _INPUTUNION(ki=KEYBDINPUT(0, SCAN[direction], flags, 0, 0))))


def release_all_keys() -> None:
    for d in SCAN:
        key_event(d, up=True)
    if user32.GetAsyncKeyState(0x01) & 0x8000:  # never leave the mouse button held
        mouse_button(False)


SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN, SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN = 76, 77, 78, 79


def cursor_pos() -> tuple[int, int]:
    p = wt.POINT()
    user32.GetCursorPos(ctypes.byref(p))
    return p.x, p.y


def mouse_move(x: float, y: float) -> None:
    vx = user32.GetSystemMetrics(SM_XVIRTUALSCREEN)
    vy = user32.GetSystemMetrics(SM_YVIRTUALSCREEN)
    vw = user32.GetSystemMetrics(SM_CXVIRTUALSCREEN)
    vh = user32.GetSystemMetrics(SM_CYVIRTUALSCREEN)
    nx = int((x - vx) * 65535 / max(1, vw - 1))
    ny = int((y - vy) * 65535 / max(1, vh - 1))
    _send(INPUT(INPUT_MOUSE, _INPUTUNION(mi=MOUSEINPUT(
        nx, ny, 0, MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK, 0, 0))))


def mouse_button(down: bool) -> None:
    flag = MOUSEEVENTF_LEFTDOWN if down else MOUSEEVENTF_LEFTUP
    _send(INPUT(INPUT_MOUSE, _INPUTUNION(mi=MOUSEINPUT(0, 0, 0, flag, 0, 0))))


def precise_sleep_until(t_target: float) -> None:
    """time.sleep is ~1-15 ms coarse on Windows; spin the last 2 ms."""
    while True:
        rem = t_target - time.perf_counter()
        if rem <= 0:
            return
        if rem > 0.003:
            time.sleep(rem - 0.002)


try:  # 1 ms timer resolution for smoother sleeps while the app runs
    ctypes.WinDLL("winmm").timeBeginPeriod(1)
except Exception:  # noqa: BLE001
    pass


def mouse_move_rel(dx: int, dy: int) -> None:
    """Relative mouse movement (raw delta), like a physical mouse nudge."""
    _send(INPUT(INPUT_MOUSE, _INPUTUNION(mi=MOUSEINPUT(int(dx), int(dy), 0, MOUSEEVENTF_MOVE,
                                                        0, 0))))
