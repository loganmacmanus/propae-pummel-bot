"""Fast screen capture at reduced size, using Windows GDI directly (no extra packages).

mss copies the full-resolution area out of Windows every frame (~20 ms for the board).
Here Windows shrinks the picture while copying (StretchBlt), so only a fraction of the
pixels are moved, into a buffer that numpy reads without copying. The vision code
works on every 2nd pixel anyway, so a half-size grab loses nothing it uses.
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt

import numpy as np

gdi32 = ctypes.WinDLL("gdi32")
user32 = ctypes.WinDLL("user32")

SRCCOPY = 0x00CC0020
CAPTUREBLT = 0x40000000
COLORONCOLOR = 3
DIB_RGB_COLORS = 0


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG),
                ("biPlanes", wt.WORD), ("biBitCount", wt.WORD), ("biCompression", wt.DWORD),
                ("biSizeImage", wt.DWORD), ("biXPelsPerMeter", wt.LONG),
                ("biYPelsPerMeter", wt.LONG), ("biClrUsed", wt.DWORD),
                ("biClrImportant", wt.DWORD)]


gdi32.CreateDIBSection.restype = wt.HBITMAP
gdi32.CreateDIBSection.argtypes = [wt.HDC, ctypes.c_void_p, wt.UINT,
                                   ctypes.POINTER(ctypes.c_void_p), wt.HANDLE, wt.DWORD]
gdi32.CreateCompatibleDC.restype = wt.HDC
gdi32.CreateCompatibleDC.argtypes = [wt.HDC]
gdi32.SetStretchBltMode.argtypes = [wt.HDC, ctypes.c_int]
user32.GetDC.argtypes = [wt.HWND]
gdi32.SelectObject.restype = wt.HGDIOBJ
gdi32.SelectObject.argtypes = [wt.HDC, wt.HGDIOBJ]
gdi32.DeleteObject.argtypes = [wt.HGDIOBJ]
gdi32.DeleteDC.argtypes = [wt.HDC]
gdi32.StretchBlt.argtypes = [wt.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                             wt.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                             wt.DWORD]
gdi32.BitBlt.argtypes = [wt.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                         wt.HDC, ctypes.c_int, ctypes.c_int, wt.DWORD]
user32.GetDC.restype = wt.HDC
user32.ReleaseDC.argtypes = [wt.HWND, wt.HDC]


class FastGrab:
    """Grab a fixed screen rectangle, scaled by 1/`scale`, as a BGRA numpy array.
    Create it in the thread that uses it; call close() when done."""

    def __init__(self, left: int, top: int, width: int, height: int, scale: int = 2):
        self.left, self.top, self.w, self.h = left, top, width, height
        self.dw, self.dh = max(1, width // scale), max(1, height // scale)
        self.scale = scale
        self.screen_dc = user32.GetDC(None)
        self.mem_dc = gdi32.CreateCompatibleDC(self.screen_dc)
        bmi = BITMAPINFOHEADER()
        bmi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.biWidth = self.dw
        bmi.biHeight = -self.dh       # top-down rows
        bmi.biPlanes = 1
        bmi.biBitCount = 32
        bits = ctypes.c_void_p()
        self.bmp = gdi32.CreateDIBSection(self.mem_dc, ctypes.byref(bmi), DIB_RGB_COLORS,
                                          ctypes.byref(bits), None, 0)
        self.old = gdi32.SelectObject(self.mem_dc, self.bmp)
        gdi32.SetStretchBltMode(self.mem_dc, COLORONCOLOR)  # pick pixels, don't blend
        buf = (ctypes.c_ubyte * (self.dw * self.dh * 4)).from_address(bits.value)
        self.arr = np.frombuffer(buf, dtype=np.uint8).reshape(self.dh, self.dw, 4)

    def grab(self) -> np.ndarray:
        """A fresh copy of the (scaled) area."""
        if self.scale == 1:
            gdi32.BitBlt(self.mem_dc, 0, 0, self.dw, self.dh, self.screen_dc,
                         self.left, self.top, SRCCOPY)
        else:
            gdi32.StretchBlt(self.mem_dc, 0, 0, self.dw, self.dh, self.screen_dc,
                             self.left, self.top, self.w, self.h, SRCCOPY)
        return self.arr.copy()

    def close(self) -> None:
        if self.mem_dc:
            gdi32.SelectObject(self.mem_dc, self.old)
            gdi32.DeleteObject(self.bmp)
            gdi32.DeleteDC(self.mem_dc)
            user32.ReleaseDC(None, self.screen_dc)
            self.mem_dc = None
