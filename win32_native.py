"""
CapturG — Capa nativa de Windows mediante ctypes (sin dependencias externas).

Proporciona:
- Soporte HiDPI (Per-Monitor V2) para capturas nítidas en monitores con escala 125%-200%.
- Métricas de escritorio virtual multi-monitor.
- Captura directa de región de pantalla con GDI32 (BitBlt + GetDIBits).
- Copiado real al portapapeles de Windows en formatos CF_DIB y PNG simultáneamente.
- Estética nativa Windows 11 (esquinas redondeadas y barra oscura vía DWM).
"""

from __future__ import annotations

import ctypes
import sys
import time
from ctypes import wintypes
from typing import Tuple

from capturg_engine import ImageBuffer

IS_WINDOWS = sys.platform == "win32"

# Constantes Win32
SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79

SRCCOPY = 0x00CC0020
CAPTUREBLT = 0x40000000
DIB_RGB_COLORS = 0

CF_DIB = 8
GMEM_MOVEABLE = 0x0002

DWMWA_USE_IMMERSIVE_DARK_MODE = 20
DWMWA_WINDOW_CORNER_PREFERENCE = 33
DWMWCP_ROUND = 2


if IS_WINDOWS:
    _user32 = ctypes.windll.user32
    _gdi32 = ctypes.windll.gdi32
    _kernel32 = ctypes.windll.kernel32

    # Tipos explícitos seguros para Windows 64-bit
    _user32.GetSystemMetrics.argtypes = [ctypes.c_int]
    _user32.GetSystemMetrics.restype = ctypes.c_int

    _user32.GetDC.argtypes = [wintypes.HWND]
    _user32.GetDC.restype = wintypes.HDC

    _user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    _user32.ReleaseDC.restype = ctypes.c_int

    _gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
    _gdi32.CreateCompatibleDC.restype = wintypes.HDC

    _gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
    _gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP

    _gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    _gdi32.SelectObject.restype = wintypes.HGDIOBJ

    _gdi32.BitBlt.argtypes = [
        wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        wintypes.HDC, ctypes.c_int, ctypes.c_int, wintypes.DWORD,
    ]
    _gdi32.BitBlt.restype = wintypes.BOOL

    _gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    _gdi32.DeleteObject.restype = wintypes.BOOL

    _gdi32.DeleteDC.argtypes = [wintypes.HDC]
    _gdi32.DeleteDC.restype = wintypes.BOOL

    _gdi32.GetDIBits.argtypes = [
        wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT,
        ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT,
    ]
    _gdi32.GetDIBits.restype = ctypes.c_int

    _user32.OpenClipboard.argtypes = [wintypes.HWND]
    _user32.OpenClipboard.restype = wintypes.BOOL

    _user32.CloseClipboard.argtypes = []
    _user32.CloseClipboard.restype = wintypes.BOOL

    _user32.EmptyClipboard.argtypes = []
    _user32.EmptyClipboard.restype = wintypes.BOOL

    _user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    _user32.SetClipboardData.restype = wintypes.HANDLE

    _user32.RegisterClipboardFormatW.argtypes = [wintypes.LPCWSTR]
    _user32.RegisterClipboardFormatW.restype = wintypes.UINT

    _kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    _kernel32.GlobalAlloc.restype = wintypes.HGLOBAL

    _kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    _kernel32.GlobalLock.restype = ctypes.c_void_p

    _kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    _kernel32.GlobalUnlock.restype = wintypes.BOOL

    _kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
    _kernel32.GlobalFree.restype = wintypes.HGLOBAL


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", ctypes.c_uint32),
        ("biWidth", ctypes.c_int32),
        ("biHeight", ctypes.c_int32),
        ("biPlanes", ctypes.c_uint16),
        ("biBitCount", ctypes.c_uint16),
        ("biCompression", ctypes.c_uint32),
        ("biSizeImage", ctypes.c_uint32),
        ("biXPelsPerMeter", ctypes.c_int32),
        ("biYPelsPerMeter", ctypes.c_int32),
        ("biClrUsed", ctypes.c_uint32),
        ("biClrImportant", ctypes.c_uint32),
    ]


def enable_dpi_awareness() -> None:
    """Activa Per-Monitor DPI Awareness V2 en Windows para coordenadas exactas 1:1."""
    if not IS_WINDOWS:
        return
    try:
        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4
        fn = _user32.SetProcessDpiAwarenessContext
        fn.argtypes = [ctypes.c_void_p]
        fn.restype = wintypes.BOOL
        if fn(ctypes.c_void_p(-4)):
            return
    except Exception:
        pass
    try:
        shcore = ctypes.windll.shcore
        shcore.SetProcessDpiAwareness(2)
        return
    except Exception:
        pass
    try:
        _user32.SetProcessDPIAware()
    except Exception:
        pass


def get_virtual_screen_rect() -> Tuple[int, int, int, int]:
    """Devuelve (left, top, width, height) del escritorio virtual completo en píxeles."""
    if not IS_WINDOWS:
        return (0, 0, 1280, 720)
    left = _user32.GetSystemMetrics(SM_XVIRTUALSCREEN)
    top = _user32.GetSystemMetrics(SM_YVIRTUALSCREEN)
    width = _user32.GetSystemMetrics(SM_CXVIRTUALSCREEN)
    height = _user32.GetSystemMetrics(SM_CYVIRTUALSCREEN)
    if width <= 0 or height <= 0:
        width = _user32.GetSystemMetrics(0)
        height = _user32.GetSystemMetrics(1)
        left, top = 0, 0
    return (left, top, width, height)


def capture_screen_region(x: int, y: int, width: int, height: int) -> ImageBuffer:
    """Captura una región rectangular de la pantalla de Windows vía GDI32 BitBlt."""
    if not IS_WINDOWS:
        raise RuntimeError(
            "La captura directa de pantalla requiere Windows. "
            "En otros sistemas puedes usar 'Abrir PNG' o ejecutar el script de pruebas."
        )
    w = max(1, int(width))
    h = max(1, int(height))

    hdc_screen = _user32.GetDC(0)
    if not hdc_screen:
        raise RuntimeError("No se pudo obtener el contexto gráfico de pantalla (GetDC).")

    hdc_mem = None
    hbmp = None
    old_obj = None
    try:
        hdc_mem = _gdi32.CreateCompatibleDC(hdc_screen)
        if not hdc_mem:
            raise RuntimeError("CreateCompatibleDC falló.")
        hbmp = _gdi32.CreateCompatibleBitmap(hdc_screen, w, h)
        if not hbmp:
            raise RuntimeError("CreateCompatibleBitmap falló.")
        old_obj = _gdi32.SelectObject(hdc_mem, hbmp)

        ok = _gdi32.BitBlt(hdc_mem, 0, 0, w, h, hdc_screen, int(x), int(y), SRCCOPY | CAPTUREBLT)
        if not ok:
            ok = _gdi32.BitBlt(hdc_mem, 0, 0, w, h, hdc_screen, int(x), int(y), SRCCOPY)
        if not ok:
            raise RuntimeError("BitBlt no pudo capturar la región de pantalla.")

        bmi = _BITMAPINFOHEADER()
        bmi.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
        bmi.biWidth = w
        bmi.biHeight = -h  # negativo = top-down BGRA
        bmi.biPlanes = 1
        bmi.biBitCount = 32
        bmi.biCompression = 0  # BI_RGB
        bmi.biSizeImage = w * h * 4

        buf = ctypes.create_string_buffer(w * h * 4)
        lines = _gdi32.GetDIBits(hdc_mem, hbmp, 0, h, buf, ctypes.byref(bmi), DIB_RGB_COLORS)
        if lines == 0:
            raise RuntimeError("GetDIBits no devolvió líneas válidas.")
        return ImageBuffer.from_bgra_topdown(w, h, buf.raw)
    finally:
        if hdc_mem and old_obj:
            _gdi32.SelectObject(hdc_mem, old_obj)
        if hbmp:
            _gdi32.DeleteObject(hbmp)
        if hdc_mem:
            _gdi32.DeleteDC(hdc_mem)
        _user32.ReleaseDC(0, hdc_screen)


def _put_clipboard_format(fmt: int, payload: bytes) -> bool:
    h_mem = _kernel32.GlobalAlloc(GMEM_MOVEABLE, len(payload))
    if not h_mem:
        return False
    ptr = _kernel32.GlobalLock(h_mem)
    if not ptr:
        _kernel32.GlobalFree(h_mem)
        return False
    try:
        ctypes.memmove(ptr, payload, len(payload))
    finally:
        _kernel32.GlobalUnlock(h_mem)
    if not _user32.SetClipboardData(fmt, h_mem):
        _kernel32.GlobalFree(h_mem)
        return False
    return True


def copy_image_to_clipboard(img: ImageBuffer) -> bool:
    """
    Copia `img` (con difuminados y letras ya renderizados) al portapapeles de Windows
    como CF_DIB (máxima compatibilidad) y PNG registrado.
    """
    if not IS_WINDOWS:
        raise RuntimeError("El portapapeles Win32 solo está disponible en Windows.")

    dib_bytes = img.to_dib_bytes()
    png_bytes = img.to_png_bytes()

    opened = False
    for _ in range(6):
        if _user32.OpenClipboard(0):
            opened = True
            break
        time.sleep(0.025)
    if not opened:
        raise RuntimeError("No se pudo abrir el portapapeles de Windows (ocupado por otra app).")

    try:
        _user32.EmptyClipboard()
        ok_dib = _put_clipboard_format(CF_DIB, dib_bytes)
        png_fmt = _user32.RegisterClipboardFormatW("PNG")
        if png_fmt:
            _put_clipboard_format(png_fmt, png_bytes)
        return ok_dib
    finally:
        _user32.CloseClipboard()


def style_windows_window(hwnd: int, rounded: bool = True, dark_titlebar: bool = True) -> None:
    """Aplica esquinas redondeadas y modo oscuro DWM en Windows 10/11 (si está disponible)."""
    if not IS_WINDOWS or not hwnd:
        return
    try:
        dwmapi = ctypes.windll.dwmapi
        if dark_titlebar:
            val = ctypes.c_int(1)
            dwmapi.DwmSetWindowAttribute(
                wintypes.HWND(hwnd),
                ctypes.c_uint(DWMWA_USE_IMMERSIVE_DARK_MODE),
                ctypes.byref(val),
                ctypes.sizeof(val),
            )
        if rounded:
            pref = ctypes.c_int(DWMWCP_ROUND)
            dwmapi.DwmSetWindowAttribute(
                wintypes.HWND(hwnd),
                ctypes.c_uint(DWMWA_WINDOW_CORNER_PREFERENCE),
                ctypes.byref(pref),
                ctypes.sizeof(pref),
            )
    except Exception:
        pass
