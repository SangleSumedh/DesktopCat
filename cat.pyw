"""Desktop Cat: run with  pythonw cat.pyw

Borderless, always-on-top, per-pixel-alpha Win32 windows (cat, toys, cat tree).
They never take keyboard focus, have no taskbar button, and the mouse passes
straight through their transparent pixels.
"""
import ctypes as C
import json
import os
import queue
import random
import sys
import threading
import time
import traceback
import wave
import winreg
import winsound
from ctypes import wintypes as W
from pathlib import Path

# numpy's maths library reserves ~30 MB per processor thread at import. We only
# blend pixels, so one thread will do. Must be set before numpy is loaded.
os.environ["OPENBLAS_NUM_THREADS"] = "1"

import numpy as np
from PIL import Image

import coats
import looks
import updater
from brain import AWAY, Brain
from music import Music
from render import Renderer, Splash
from version import VERSION
from wardrobe import Wardrobe

ROOT = Path(__file__).resolve().parent
FROZEN = getattr(sys, "frozen", False)           # running as DesktopCat.exe
# The .exe unpacks into a temporary folder, so keep user files somewhere lasting.
DATA = Path(os.environ["LOCALAPPDATA"]) / "DesktopCat" if FROZEN else ROOT
DATA.mkdir(parents=True, exist_ok=True)
SETTINGS = DATA / "settings.json"
LOG = DATA / "cat.log"
LOOKS = DATA / "looks"                           # the cat's frames in other coats
SOUNDS = {name: ROOT / "sounds" / f"{name}.wav" for name in ("spin", "huh")}
MEOWS = [ROOT / "sounds" / f"meow{n}.wav" for n in (1, 2, 3)]
PURR = ROOT / "sounds" / "purr.wav"

user32, gdi32 = C.WinDLL("user32", use_last_error=True), C.WinDLL("gdi32")
kernel32, dwmapi = C.WinDLL("kernel32", use_last_error=True), C.WinDLL("dwmapi")

LRESULT = C.c_ssize_t
WNDPROC = C.WINFUNCTYPE(LRESULT, W.HWND, W.UINT, W.WPARAM, W.LPARAM)
ENUMPROC = C.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)


class WNDCLASS(C.Structure):
    _fields_ = [("style", W.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", C.c_int),
                ("cbWndExtra", C.c_int), ("hInstance", W.HINSTANCE), ("hIcon", W.HICON),
                ("hCursor", W.HANDLE), ("hbrBackground", W.HBRUSH),
                ("lpszMenuName", W.LPCWSTR), ("lpszClassName", W.LPCWSTR)]


class BLEND(C.Structure):
    _fields_ = [("op", C.c_ubyte), ("flags", C.c_ubyte), ("alpha", C.c_ubyte),
                ("format", C.c_ubyte)]


class BITMAPINFOHEADER(C.Structure):
    _fields_ = [("size", W.DWORD), ("width", W.LONG), ("height", W.LONG), ("planes", W.WORD),
                ("bits", W.WORD), ("compression", W.DWORD), ("image", W.DWORD),
                ("xppm", W.LONG), ("yppm", W.LONG), ("used", W.DWORD), ("important", W.DWORD)]


class MONITORINFO(C.Structure):
    _fields_ = [("size", W.DWORD), ("monitor", W.RECT), ("work", W.RECT), ("flags", W.DWORD)]


class DEVMODE(C.Structure):
    _fields_ = [("dmDeviceName", W.WCHAR * 32), ("dmSpecVersion", W.WORD),
                ("dmDriverVersion", W.WORD), ("dmSize", W.WORD), ("dmDriverExtra", W.WORD),
                ("dmFields", W.DWORD), ("dmPositionX", C.c_long), ("dmPositionY", C.c_long),
                ("dmDisplayOrientation", W.DWORD), ("dmDisplayFixedOutput", W.DWORD),
                ("dmColor", C.c_short), ("dmDuplex", C.c_short), ("dmYResolution", C.c_short),
                ("dmTTOption", C.c_short), ("dmCollate", C.c_short), ("dmFormName", W.WCHAR * 32),
                ("dmLogPixels", W.WORD), ("dmBitsPerPel", W.DWORD), ("dmPelsWidth", W.DWORD),
                ("dmPelsHeight", W.DWORD), ("dmDisplayFlags", W.DWORD),
                ("dmDisplayFrequency", W.DWORD)]


class LASTINPUT(C.Structure):
    _fields_ = [("size", W.UINT), ("time", W.DWORD)]


def api(dll, name, restype, *argtypes):
    fn = getattr(dll, name)
    fn.restype, fn.argtypes = restype, argtypes
    return fn


P = C.POINTER
DefWindowProc = api(user32, "DefWindowProcW", LRESULT, W.HWND, W.UINT, W.WPARAM, W.LPARAM)
RegisterClass = api(user32, "RegisterClassW", W.ATOM, P(WNDCLASS))
CreateWindowEx = api(user32, "CreateWindowExW", W.HWND, W.DWORD, W.LPCWSTR, W.LPCWSTR, W.DWORD,
                     C.c_int, C.c_int, C.c_int, C.c_int, W.HWND, W.HMENU, W.HINSTANCE, W.LPVOID)
UpdateLayeredWindow = api(user32, "UpdateLayeredWindow", W.BOOL, W.HWND, W.HDC, P(W.POINT),
                          P(W.SIZE), W.HDC, P(W.POINT), W.COLORREF, P(BLEND), W.DWORD)
ShowWindow = api(user32, "ShowWindow", W.BOOL, W.HWND, C.c_int)
SetWindowPos = api(user32, "SetWindowPos", W.BOOL, W.HWND, W.HWND, C.c_int, C.c_int, C.c_int,
                   C.c_int, W.UINT)
GetWindowLong = api(user32, "GetWindowLongW", W.LONG, W.HWND, C.c_int)
SetWindowLong = api(user32, "SetWindowLongW", W.LONG, W.HWND, C.c_int, W.LONG)
GetDC = api(user32, "GetDC", W.HDC, W.HWND)
CreateCompatibleDC = api(gdi32, "CreateCompatibleDC", W.HDC, W.HDC)
CreateDIBSection = api(gdi32, "CreateDIBSection", W.HBITMAP, W.HDC, P(BITMAPINFOHEADER), W.UINT,
                       P(C.c_void_p), W.HANDLE, W.DWORD)
SelectObject = api(gdi32, "SelectObject", W.HGDIOBJ, W.HDC, W.HGDIOBJ)
DeleteObject = api(gdi32, "DeleteObject", W.BOOL, W.HGDIOBJ)
DeleteDC = api(gdi32, "DeleteDC", W.BOOL, W.HDC)
FindWindow = api(user32, "FindWindowW", W.HWND, W.LPCWSTR, W.LPCWSTR)
GetCursorPos = api(user32, "GetCursorPos", W.BOOL, P(W.POINT))
SetCapture = api(user32, "SetCapture", W.HWND, W.HWND)
ReleaseCapture = api(user32, "ReleaseCapture", W.BOOL)
LoadCursor = api(user32, "LoadCursorW", W.HANDLE, W.HINSTANCE, C.c_void_p)
MonitorFromPoint = api(user32, "MonitorFromPoint", W.HANDLE, W.POINT, W.DWORD)
MonitorFromWindow = api(user32, "MonitorFromWindow", W.HANDLE, W.HWND, W.DWORD)
GetMonitorInfo = api(user32, "GetMonitorInfoW", W.BOOL, W.HANDLE, P(MONITORINFO))
GetSystemMetrics = api(user32, "GetSystemMetrics", C.c_int, C.c_int)
GetLastInputInfo = api(user32, "GetLastInputInfo", W.BOOL, P(LASTINPUT))
GetTickCount = api(kernel32, "GetTickCount", W.DWORD)
EnumWindows = api(user32, "EnumWindows", W.BOOL, ENUMPROC, W.LPARAM)
IsWindowVisible = api(user32, "IsWindowVisible", W.BOOL, W.HWND)
IsIconic = api(user32, "IsIconic", W.BOOL, W.HWND)
IsZoomed = api(user32, "IsZoomed", W.BOOL, W.HWND)
GetWindowRect = api(user32, "GetWindowRect", W.BOOL, W.HWND, P(W.RECT))
GetWindowTextLength = api(user32, "GetWindowTextLengthW", C.c_int, W.HWND)
GetClassName = api(user32, "GetClassNameW", C.c_int, W.HWND, W.LPWSTR, C.c_int)
GetForegroundWindow = api(user32, "GetForegroundWindow", W.HWND)
SetForegroundWindow = api(user32, "SetForegroundWindow", W.BOOL, W.HWND)
GetWindowThreadProcessId = api(user32, "GetWindowThreadProcessId", W.DWORD, W.HWND, P(W.DWORD))
DwmGetAttr = api(dwmapi, "DwmGetWindowAttribute", C.c_long, W.HWND, W.DWORD, C.c_void_p, W.DWORD)
CreatePopupMenu = api(user32, "CreatePopupMenu", W.HMENU)
AppendMenu = api(user32, "AppendMenuW", W.BOOL, W.HMENU, W.UINT, C.c_size_t, W.LPCWSTR)
TrackPopupMenu = api(user32, "TrackPopupMenu", C.c_int, W.HMENU, W.UINT, C.c_int, C.c_int,
                     C.c_int, W.HWND, C.c_void_p)
DestroyMenu = api(user32, "DestroyMenu", W.BOOL, W.HMENU)
SetTimer = api(user32, "SetTimer", C.c_size_t, W.HWND, C.c_size_t, W.UINT, C.c_void_p)
CreateWaitableTimerEx = api(kernel32, "CreateWaitableTimerExW", W.HANDLE, C.c_void_p,
                            W.LPCWSTR, W.DWORD, W.DWORD)
SetWaitableTimer = api(kernel32, "SetWaitableTimer", W.BOOL, W.HANDLE, P(C.c_longlong),
                       C.c_long, C.c_void_p, C.c_void_p, W.BOOL)
MsgWaitForMultipleObjectsEx = api(user32, "MsgWaitForMultipleObjectsEx", W.DWORD, W.DWORD,
                                  P(W.HANDLE), W.DWORD, W.DWORD, W.DWORD)
DwmFlush = api(dwmapi, "DwmFlush", C.c_long)
BeginDeferWindowPos = api(user32, "BeginDeferWindowPos", W.HANDLE, C.c_int)
DeferWindowPos = api(user32, "DeferWindowPos", W.HANDLE, W.HANDLE, W.HWND, W.HWND, C.c_int,
                     C.c_int, C.c_int, C.c_int, W.UINT)
EndDeferWindowPos = api(user32, "EndDeferWindowPos", W.BOOL, W.HANDLE)
RegisterHotKey = api(user32, "RegisterHotKey", W.BOOL, W.HWND, C.c_int, W.UINT, W.UINT)
GetMessage = api(user32, "GetMessageW", W.BOOL, P(W.MSG), W.HWND, W.UINT, W.UINT)
TranslateMessage = api(user32, "TranslateMessage", W.BOOL, P(W.MSG))
DispatchMessage = api(user32, "DispatchMessageW", LRESULT, P(W.MSG))
PeekMessage = api(user32, "PeekMessageW", W.BOOL, P(W.MSG), W.HWND, W.UINT, W.UINT, W.UINT)
DestroyWindow = api(user32, "DestroyWindow", W.BOOL, W.HWND)
PostQuitMessage = api(user32, "PostQuitMessage", None, C.c_int)
GetModuleHandle = api(kernel32, "GetModuleHandleW", W.HMODULE, W.LPCWSTR)
CreateMutex = api(kernel32, "CreateMutexW", W.HANDLE, C.c_void_p, W.BOOL, W.LPCWSTR)
CloseHandle = api(kernel32, "CloseHandle", W.BOOL, W.HANDLE)
MessageBox = api(user32, "MessageBoxW", C.c_int, W.HWND, W.LPCWSTR, W.LPCWSTR, W.UINT)

EX_TOPMOST, EX_TRANSPARENT, EX_TOOL, EX_LAYERED, EX_NOACTIVATE = 0x8, 0x20, 0x80, 0x80000, 0x08000000
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
SIZES = {"Small": 0.65, "Medium": 0.85, "Large": 1.15}


def in_store_package():
    """True for the Microsoft Store build, which Windows runs as a packaged app."""
    length = W.UINT(0)
    # 15700 is APPMODEL_ERROR_NO_PACKAGE: an ordinary program
    return kernel32.GetCurrentPackageFullName(C.byref(length), None) != 15700


STORE = in_store_package()
# the Store updates its own apps, so only the downloaded .exe updates itself
SELF_UPDATING = FROZEN and not STORE


class Layer:
    """One transparent window that shows a premultiplied BGRA array."""

    def __init__(self, class_name, click_through=False):
        style = EX_TOPMOST | EX_TOOL | EX_LAYERED | EX_NOACTIVATE
        if click_through:
            style |= EX_TRANSPARENT
        self.hwnd = CreateWindowEx(style, class_name, "Desktop Cat", 0x80000000,
                                   0, 0, 1, 1, None, None, GetModuleHandle(None), None)
        if not self.hwnd:
            raise C.WinError(C.get_last_error())
        self.dc = CreateCompatibleDC(None)
        self.bitmap, self.bits, self.size = None, C.c_void_p(), None
        self.visible = False
        self.last = None

    def show(self, pixels, x, y, alpha=255):
        h, w = pixels.shape[:2]
        if self.visible and self.last and self.last[0] is pixels and self.last[1:] == (x, y, alpha):
            return                                    # nothing changed: stay idle
        data = pixels.tobytes()
        if self.size != (w, h):
            header = BITMAPINFOHEADER(C.sizeof(BITMAPINFOHEADER), w, -h, 1, 32, 0)
            bitmap = CreateDIBSection(self.dc, C.byref(header), 0, C.byref(self.bits), None, 0)
            SelectObject(self.dc, bitmap)
            if self.bitmap:
                DeleteObject(self.bitmap)
            self.bitmap, self.size = bitmap, (w, h)
        C.memmove(self.bits, data, len(data))
        UpdateLayeredWindow(self.hwnd, None, C.byref(W.POINT(x, y)), C.byref(W.SIZE(w, h)),
                            self.dc, C.byref(W.POINT(0, 0)), 0, C.byref(BLEND(0, 0, alpha, 1)), 2)
        if not self.visible:
            ShowWindow(self.hwnd, 4)                  # show without activating
            self.visible = True
        self.last = (pixels, x, y, alpha)

    def hide(self):
        if self.visible:
            ShowWindow(self.hwnd, 0)
            self.visible = False

    def raise_(self):
        SetWindowPos(self.hwnd, W.HWND(-1), 0, 0, 0, 0, 0x1 | 0x2 | 0x10)


class LoadingScreen:
    """A card in the middle of the screen while the frames load (a few seconds).

    Its own window class, so App.wndproc never sees it before App is ready.
    """
    CLASS = "DesktopCatSplash"
    proc = None                                       # registered once, kept alive

    def __init__(self, dpi, sit=None):
        if LoadingScreen.proc is None:
            LoadingScreen.proc = WNDPROC(lambda *a: DefWindowProc(*a))
            RegisterClass(C.byref(WNDCLASS(lpfnWndProc=LoadingScreen.proc,
                                           hInstance=GetModuleHandle(None),
                                           lpszClassName=self.CLASS)))
        self.layer = Layer(self.CLASS, click_through=True)
        self.card = Splash(dpi, sit)
        self.drawn = -1
        self.update(0.0)

    def update(self, progress):
        step = round(progress * 100)
        if step != self.drawn:                        # redraw only when the bar moves
            self.drawn = step
            pixels = self.card.picture(progress)
            h, w = pixels.shape[:2]
            self.layer.show(pixels, (GetSystemMetrics(0) - w) // 2,
                            (GetSystemMetrics(1) - h) // 2)
        message = W.MSG()                             # stay responsive while loading
        while PeekMessage(C.byref(message), None, 0, 0, 1):
            if message.message == 0x0012:             # WM_QUIT: leave it for the main loop
                PostQuitMessage(message.wParam)
                break
            TranslateMessage(C.byref(message))
            DispatchMessage(C.byref(message))

    def close(self):
        pixels, x, y, _ = self.layer.last
        for alpha in (190, 120, 60):                  # a quick fade out
            self.layer.show(pixels, x, y, alpha)
            time.sleep(0.03)
        self.layer.hide()
        DestroyWindow(self.layer.hwnd)
        DeleteDC(self.layer.dc)
        DeleteObject(self.layer.bitmap)


class World:
    """What the cat can sense about the desktop."""

    def __init__(self):
        self._platforms = []
        self._next_scan = 0.0
        self.scale = 1.0
        self.tree_at = None                           # set by App when shown
        self.shelves = []
        self.boards = {}                              # shelf id: its board's two ends

    def tree(self):
        return self.tree_at

    @staticmethod
    def _monitor(x, y):
        info = MONITORINFO(size=C.sizeof(MONITORINFO))
        GetMonitorInfo(MonitorFromPoint(W.POINT(int(x), int(y)), 2), C.byref(info))
        return info

    def floor_at(self, x, y):
        info = self._monitor(x, y)
        floor = info.work.bottom                      # i.e. the top of the taskbar
        # An auto-hiding taskbar isn't part of the work area: stand on it when up.
        bar, rect, screen = FindWindow("Shell_TrayWnd", None), W.RECT(), info.monitor
        if bar and GetWindowRect(bar, C.byref(rect)):
            middle = (screen.top + screen.bottom) / 2
            if (screen.left <= x < screen.right and middle < rect.top < screen.bottom - 8
                    and rect.right - rect.left > rect.bottom - rect.top):
                floor = min(floor, rect.top)
        return floor

    def top_at(self, x, y):
        return self._monitor(x, y).work.top

    def x_range(self):
        left = GetSystemMetrics(76)
        return left, left + GetSystemMetrics(78)

    def cursor(self):
        point = W.POINT()
        if not GetCursorPos(C.byref(point)):          # e.g. lock screen
            return getattr(self, "_cursor", (0, 0))
        self._cursor = (point.x, point.y)
        return self._cursor

    def idle_seconds(self):
        info = LASTINPUT(C.sizeof(LASTINPUT), 0)
        GetLastInputInfo(C.byref(info))
        return ((GetTickCount() - info.time) & 0xFFFFFFFF) / 1000

    def active_window(self):
        return GetForegroundWindow()

    def hour(self):
        return time.localtime().tm_hour

    def platforms(self):
        if time.monotonic() >= self._next_scan:
            self._next_scan = time.monotonic() + 0.1
            self._platforms = self._scan()
        return self._platforms + self.shelves

    def _scan(self):
        """Visible stretches of window title bars: (hwnd, x1, x2, y)."""
        found, above = [], []
        own = kernel32.GetCurrentProcessId()

        def visit(hwnd, _):
            if not IsWindowVisible(hwnd) or IsIconic(hwnd):
                return True
            pid, cloaked, rect = W.DWORD(), W.DWORD(), W.RECT()
            GetWindowThreadProcessId(hwnd, C.byref(pid))
            DwmGetAttr(hwnd, 14, C.byref(cloaked), 4)
            ex = GetWindowLong(hwnd, -20)
            if pid.value == own or cloaked.value or ex & EX_TRANSPARENT:
                return True
            if DwmGetAttr(hwnd, 9, C.byref(rect), C.sizeof(rect)) != 0:
                GetWindowRect(hwnd, C.byref(rect))
            name = C.create_unicode_buffer(64)
            GetClassName(hwnd, name, 64)
            if name.value in ("Progman", "WorkerW"):
                return True
            box = (rect.left, rect.top, rect.right, rect.bottom)
            ordinary = (not ex & EX_TOOL and not IsZoomed(hwnd) and GetWindowTextLength(hwnd)
                        and name.value != "Shell_TrayWnd" and box[2] - box[0] > 200
                        and box[3] - box[1] > 100)
            if ordinary:
                y = box[1]
                monitor = self._monitor((box[0] + box[2]) / 2, y + 5)
                if monitor.work.top + 130 * self.scale < y < monitor.work.bottom - 60 * self.scale:
                    spans = [(box[0] + 8, box[2] - 8)]
                    for left, top, right, bottom in above:     # cut out covered parts
                        if top <= y <= bottom:
                            spans = [piece for a, b in spans
                                     for piece in ((a, min(b, left)), (max(a, right), b))
                                     if piece[1] - piece[0] > 60]
                    found.extend((hwnd, a, b, y) for a, b in spans)
            above.append(box)
            return True

        EnumWindows(ENUMPROC(visit), 0)
        # current_platform() matches by hwnd and span, so duplicates are fine.
        return found


class App:
    def __init__(self):
        self.settings = {"size": "Medium", "explore": True, "chase": False,
                         "hide_fullscreen": True, "ghost": False, "tree": True,
                         "tree_style": "classic",
                         "easter_eggs": True, "check_updates": True, "sound": False,
                         "music": False, "night_mode": True, "break_reminder": True,
                         "look": None, "smooth": False}
        try:
            self.settings.update(json.loads(SETTINGS.read_text()))
        except (OSError, ValueError):
            pass
        dpi = user32.GetDpiForSystem() / 96
        self.dpi = dpi
        scale = SIZES.get(self.settings["size"], 0.85) * dpi

        self.proc = WNDPROC(self.wndproc)             # keep a reference alive
        cls = WNDCLASS(lpfnWndProc=self.proc, hInstance=GetModuleHandle(None),
                       hCursor=LoadCursor(None, 32649), lpszClassName="DesktopCatWindow")
        RegisterClass(C.byref(cls))
        self.world = World()
        self.world.scale = scale
        self.wardrobe = None
        self.busy = False                             # changing looks: the cat holds still
        splash = LoadingScreen(dpi, self.look_face())
        try:
            folder, loading = self.look_folder(splash.update)
            self.renderer = Renderer(scale, progress=loading, look=folder)
        finally:
            splash.close()
        self.brain = Brain(self.world, scale)
        self.cat = Layer("DesktopCatWindow")
        self.yarn = Layer("DesktopCatWindow", click_through=True)
        self.tree = Layer("DesktopCatWindow", click_through=True)
        self.item = Layer("DesktopCatWindow", click_through=True)    # mug, toy mouse
        self.news = queue.SimpleQueue()               # results from the update threads
        self.update_info = None
        self.updating = self.asking = False
        self.restart_to = None
        self.sounding = None                          # what is playing now
        self.meowing_until, self.meows = 0.0, 0
        self.music = Music(ROOT / "sounds" / "music.mp3")
        self.next_update_check = time.monotonic() + 30
        if SELF_UPDATING:
            updater.cleanup(sys.executable)
        self.tree_alpha = 0.0
        self.trees = json.loads((ROOT / "frames" / "tree.json").read_text())
        self.hidden = False
        self.press = None
        self.menu_open = False
        self.last = time.monotonic()
        self.next_check = 0.0
        self.fullscreen = False
        self.chores = []
        self.apply_settings()

        for ident, key in ((1, "Q"), (2, "H"), (3, "G")):   # Ctrl+Alt+key, no repeat
            RegisterHotKey(self.cat.hwnd, ident, 0x1 | 0x2 | 0x4000, ord(key))
        # Frames are paced by a high-resolution waitable timer: on time, unlike
        # WM_TIMER, which lands on Windows' ~15.6 ms ticks and slips a step
        # when anything else is going on, so animation stutters (worst on
        # battery). WM_TIMER stays as a backup, because menus and message
        # boxes run their own message loops, and the cat should keep moving.
        self.frame_timer = CreateWaitableTimerEx(None, None, 0x2, 0x1F0003)   # high resolution
        self.last_tick = 0.0
        self.loop_seen = 0.0                          # when run()'s loop last went round
        self.interval = 0
        # moving frames: about one per screen refresh (17 ms at 60 Hz); a rate
        # near it but off (15 ms is 67 a second) skips a refresh every few
        self.fast = max(15, round(1000 * self.refreshes_per_frame() / self.refresh_hz()))
        self.set_interval(self.fast)

    # ------------------------------------------------------------ looks
    def chosen_look(self):
        """The coat, eyes and collar in settings, or None for the cat as drawn."""
        look = self.settings.get("look") or {}
        choice = {k: look[k] if look.get(k) in coats.OPTIONS[k] else v
                  for k, v in coats.ORIGINAL.items()}
        return None if looks.is_original(choice) else choice

    def look_face(self, choice=None):
        """The sit frame in the chosen look, for the loading ring."""
        choice = choice or self.chosen_look()
        if not choice or looks.is_original(choice):
            return None
        sit = np.array(Image.open(ROOT / "frames" / "sit_0.png").convert("RGBA"))
        return coats.recolor(sit, choice, name="sit_0")

    def look_folder(self, progress):
        """The chosen look's frames (made first if need be) for the Renderer,
        and a progress function for loading them that continues where making
        them left off."""
        choice = self.chosen_look()
        if not choice:
            return None, progress
        made = []

        def making(f):
            made.append(f)
            progress(0.6 * f)

        path = looks.build_look(choice, ROOT / "frames", LOOKS, making)
        looks.tidy(LOOKS, path.name)
        start = 0.6 if made else 0.0
        return looks.load_look(path), lambda f: progress(start + (1 - start) * f)

    def wear(self, choice):
        """Change into a look from the customise window."""
        self.settings["look"] = dict(choice)
        self.apply_settings()
        splash = LoadingScreen(self.dpi, self.look_face(choice))
        self.busy = True
        try:
            folder, loading = self.look_folder(splash.update)
            self.renderer.set_scale(self.renderer.s, loading, look=folder)
        finally:
            self.busy = False
            self.last = time.monotonic()              # don't count the wait as a long frame
            splash.close()
        if self.wardrobe:
            self.wardrobe.set_applied(choice)
        self.brain.say("new look!", 3.0)

    def open_wardrobe(self):
        if self.wardrobe:
            self.wardrobe.focus()
            return
        self.wardrobe = Wardrobe(
            self.dpi, self.chosen_look() or {}, ROOT / "frames",
            on_apply=self.wear,
            on_close=self.wardrobe_closed,
            on_error=self.log_error)

    def wardrobe_closed(self):
        self.wardrobe = None

    def log_error(self, text):
        with LOG.open("a") as log:
            log.write(text)

    def apply_settings(self):
        self.brain.explore = self.settings["explore"]
        self.brain.chase_always = self.settings["chase"]
        self.brain.easter_eggs = self.settings["easter_eggs"]
        self.brain.night_mode = self.settings["night_mode"]
        self.brain.break_reminder = self.settings["break_reminder"]
        style = GetWindowLong(self.cat.hwnd, -20)
        style = style | EX_TRANSPARENT if self.settings["ghost"] else style & ~EX_TRANSPARENT
        SetWindowLong(self.cat.hwnd, -20, style)
        try:
            SETTINGS.write_text(json.dumps(self.settings, indent=2))
        except OSError:
            pass

    def restack(self):
        """Put our windows back above other always-on-top ones, in one go:
        the cat on top, then the toy, the ball and the tree, each just under
        the one before. One at a time, each would briefly sit on top, and
        the cat would flicker behind the tree."""
        batch = BeginDeferWindowPos(4)
        above = W.HWND(-1)                            # HWND_TOPMOST
        for layer in (self.cat, self.item, self.yarn, self.tree):
            if batch:
                batch = DeferWindowPos(batch, layer.hwnd, above, 0, 0, 0, 0, 0x1 | 0x2 | 0x10)
            above = layer.hwnd
        if batch:
            EndDeferWindowPos(batch)

    def check_fullscreen(self):
        self.fullscreen = self.settings["hide_fullscreen"] and self.is_fullscreen()

    def is_fullscreen(self):
        hwnd = GetForegroundWindow()
        if not hwnd or hwnd in (self.cat.hwnd, self.yarn.hwnd, self.tree.hwnd, self.item.hwnd):
            return False
        name = C.create_unicode_buffer(64)
        GetClassName(hwnd, name, 64)
        if name.value in ("Progman", "WorkerW", "Shell_TrayWnd", "XamlExplorerHostIslandWindow"):
            return False
        # A maximised window with a title bar is ordinary work, even though it
        # covers the whole monitor when the taskbar auto-hides.
        if IsZoomed(hwnd) and GetWindowLong(hwnd, -16) & 0x00C00000 == 0x00C00000:
            return False
        rect, info = W.RECT(), MONITORINFO(size=C.sizeof(MONITORINFO))
        GetWindowRect(hwnd, C.byref(rect))
        GetMonitorInfo(MonitorFromWindow(hwnd, 2), C.byref(info))
        m = info.monitor
        # Only matters when the full-screen app is on the cat's own monitor.
        here = m.left <= self.brain.x < m.right
        return (here and rect.left <= m.left and rect.top <= m.top
                and rect.right >= m.right and rect.bottom >= m.bottom)

    def play_sounds(self, audible):
        """One sound at a time: a trick's own, else a meow, else purring while
        it loafs or sleeps. Anything interrupted is cut off."""
        brain, now = self.brain, time.monotonic()
        meow, brain.meow = brain.meow, False
        audible = audible and self.settings["sound"]
        wanted = path = None
        if audible and meow:
            path = random.choice(MEOWS)
            with wave.open(str(path)) as clip:
                self.meowing_until = now + clip.getnframes() / clip.getframerate()
            self.meows += 1
        loafing = brain.data.get("loafed") or brain.data.get("then") == "loafed"    # being moved
        if not audible:
            self.meowing_until = 0.0
        elif brain.state in SOUNDS and brain.pose != ("huh", 0):     # "huh?" waits for the mouth
            wanted, path = (brain.state, id(brain.data)), SOUNDS[brain.state]
        elif now < self.meowing_until:
            wanted = ("meow", self.meows)
        elif brain.state in ("loaf", "sleep") or loafing:
            wanted, path = ("purr",), PURR
        if wanted == self.sounding:
            return
        if wanted is None:
            winsound.PlaySound(None, 0)
        else:
            flags = winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT
            winsound.PlaySound(str(path), flags | (winsound.SND_LOOP if wanted == ("purr",) else 0))
        self.sounding = wanted

    def tick(self):
        if self.busy:
            return
        now = time.monotonic()
        if now - self.last >= AWAY:                   # the PC was asleep: that was a break
            self.brain.active = 0.0
        dt = min(now - self.last, 0.08)
        self.last = now
        self.update_tick(now)
        if now >= self.next_check:
            self.next_check = now + 1.0
            # once a second, one job a tick: together they'd overrun a frame
            self.chores = [self.check_fullscreen]
            if not self.menu_open:                    # stay above other topmost windows
                self.chores.append(self.restack)
        if self.chores:
            self.chores.pop(0)()
        if self.hidden or self.fullscreen:
            self.cat.hide()
            self.yarn.hide()
            self.tree.hide()
            self.item.hide()
            self.brain.watch_activity(dt)             # still working, cat or no cat
            self.play_sounds(False)
            self.music.set(False)
            return

        if self.press and self.brain.state != "drag":
            x, y = self.world.cursor()
            if abs(x - self.press[0]) + abs(y - self.press[1]) > 8:
                self.brain.pick_up()
        brain = self.brain
        brain.update(dt)
        self.play_sounds(True)
        self.music.set(self.settings["music"])
        self.place_tree(dt)
        steady = (not self.press and self.tree_alpha in (0.0, 1.0)
                  and not (brain.item and (brain.item["falling"] or brain.item.get("drops")
                                           or brain.item.get("goal") is not None)))
        if steady and brain.state in ("sit", "sleep", "stretch", "loaf", "groom",
                                      "huh", "roll"):
            interval = 45                              # idle cheaply
        elif steady and brain.state in ("walk", "peek") and not self.settings["smooth"]:
            interval = 30                              # slow enough to need fewer redraws
        else:
            interval = self.fast
        if interval != self.interval:
            self.set_interval(interval)
        pixels = self.renderer.frame(brain, dt)
        h, w = pixels.shape[:2]
        self.cat.show(pixels, round(brain.x - w / 2), round(brain.y - brain.lift - h))
        if brain.yarn:
            ball = self.renderer.yarn(brain.yarn["spin"])
            side = ball.shape[0]
            radius = self.renderer.sprites["yarn", 0].height / 2
            self.yarn.show(ball, round(brain.yarn["x"] - side / 2),
                           round(brain.yarn["y"] - radius - side / 2))
        else:
            self.yarn.hide()
        thing = brain.prey or brain.item
        if thing:
            picture, left, top = self.renderer.item_scene(thing)
            fade = 1.0 if thing["life"] is None else min(1.0, max(0.0, thing["life"] - thing["age"]))
            self.item.show(picture, left, top, round(255 * fade))
        else:
            self.item.hide()

    # ----------------------------------------------------------- updates
    def in_background(self, kind, work, *extra):
        def run():
            try:
                result, error = work(), None
            except Exception as problem:             # offline, rate limit, bad file...
                result, error = None, str(problem)
            self.news.put((kind, result, error, *extra))

        threading.Thread(target=run, daemon=True).start()

    def check_for_updates(self, by_hand):
        self.in_background("checked", updater.check, by_hand)

    def update_tick(self, now):
        if SELF_UPDATING and self.settings["check_updates"] and now >= self.next_update_check:
            self.next_update_check = now + 6 * 3600
            self.check_for_updates(False)
        if self.asking or self.news.empty():         # a message box is already open
            return
        kind, result, error, *extra = self.news.get()
        if kind == "checked":
            by_hand = extra[0]
            if result:
                if by_hand:
                    self.update_info = result
                    self.offer_update()
                elif result != self.update_info:     # mention each version once
                    self.update_info = result
                    self.brain.say("update ready!", 5.0)
                    self.brain.emit("!", 45, 125, 3.0)
            elif by_hand:
                self.tell("Couldn't check for updates.\n\n" + error if error
                          else f"You have the latest version ({VERSION}).")
        else:                                        # "downloaded"
            self.updating = False
            if error:
                self.tell("The update could not be downloaded.\n\n" + error)
                return
            try:
                updater.install(result, sys.executable)
            except OSError:                          # e.g. a folder we can't write to
                self.tell("The update could not replace the app here. "
                          "Opening the download page instead.")
                os.startfile(updater.PAGE)
                return
            self.restart_to = sys.executable
            PostQuitMessage(0)

    def tell(self, text, buttons=0x40):
        """A message box; returns the button pressed."""
        self.asking = True
        try:
            return MessageBox(None, text, "Desktop Cat", buttons | 0x40000)    # on top
        finally:
            self.asking = False

    def offer_update(self):
        info = self.update_info
        if self.updating:
            return
        if not FROZEN or not info["url"]:
            os.startfile(updater.PAGE)
            return
        question = (f"Version {info['version']} is available (you have {VERSION}).\n\n"
                    f"Download it ({info['size'] / 1e6:.0f} MB) and restart the cat?")
        if self.tell(question, 0x4 | 0x20) == 6:     # Yes
            self.updating = True
            self.brain.say("fetching...", 4.0)
            self.in_background("downloaded",
                               lambda: updater.download(info, DATA / "update.exe"))

    def place_tree(self, dt):
        """The cat tree lives in the far right corner, but only shows up when
        the cat is close by; it fades in and out."""
        if not self.settings["tree"]:
            self.world.tree_at, self.world.shelves = None, []
            self.tree_alpha = 0.0
            self.tree.hide()
            return
        n = self.tree_number()
        layout = self.trees[n]
        pixels = self.renderer.prop("tree", n)
        h, w = pixels.shape[:2]
        right = self.world._monitor(0, 0).work.right
        floor = self.world.floor_at(right - w // 2, 0)
        s, middle = self.renderer.s, right - 2 - w / 2
        self.world.tree_at = (middle + layout["trunk"] * s, floor)

        brain = self.brain                    # it knows where the tree is even when unseen
        limit = (430 if self.world.shelves else 340) * s
        near = brain.on_tree() or abs(brain.x - middle) < limit
        self.world.shelves = [(-1 - i, middle + (x - half) * s, middle + (x + half) * s,
                               round(floor - y * s))
                              for i, (x, y, half, *_) in enumerate(layout["shelves"])] if near else []
        self.world.boards = {-1 - i: (middle + left * s, middle + right * s)    # the wood itself
                             for i, (*_, left, right) in enumerate(layout["shelves"])}
        step = dt * 4
        self.tree_alpha = min(1.0, self.tree_alpha + step) if near else max(0.0, self.tree_alpha - step)
        if self.tree_alpha > 0:
            self.tree.show(pixels, right - w - 2, floor - h, round(255 * self.tree_alpha))
        else:
            self.tree.hide()

    def tree_number(self):
        ids = [t["id"] for t in self.trees]
        return ids.index(self.settings["tree_style"]) if self.settings["tree_style"] in ids else 0

    def choose_tree(self, ident):
        """None hides the tree."""
        if self.brain.on_tree():                  # her shelf is about to move
            self.brain.fall()
        if ident is None:
            self.settings["tree"] = False
        else:
            self.settings["tree"], self.settings["tree_style"] = True, ident
            self.tree_alpha = 0.0                 # fade the new one in
        self.world.shelves = []
        self.apply_settings()

    # ------------------------------------------------------------- menu
    def starts_with_windows(self):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
                winreg.QueryValueEx(key, "DesktopCat")
            return True
        except OSError:
            return False

    def toggle_startup(self):
        enabled = self.starts_with_windows()
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            if enabled:
                winreg.DeleteValue(key, "DesktopCat")
            else:
                if FROZEN:
                    command = f'"{sys.executable}"'
                else:
                    pythonw = Path(sys.executable).with_name("pythonw.exe")
                    command = f'"{pythonw}" "{ROOT / "cat.pyw"}"'
                winreg.SetValueEx(key, "DesktopCat", 0, winreg.REG_SZ, command)

    def menu(self):
        brain, st = self.brain, self.settings
        actions = {}
        menu = CreatePopupMenu()

        def item(label, action, checked=False, into=menu):
            ident = len(actions) + 1
            actions[ident] = action
            AppendMenu(into, 0x8 if checked else 0, ident, label)

        def line(into=menu):
            AppendMenu(into, 0x800, 0, None)

        def submenu(title):
            sub = CreatePopupMenu()
            AppendMenu(menu, 0x10, sub, title)        # destroyed along with the menu
            return sub

        def flip(name):
            st[name] = not st[name]
            self.apply_settings()

        def resize(name):
            st["size"] = name
            scale = SIZES[name] * self.dpi
            self.world.scale = brain.s = scale
            self.renderer.set_scale(scale)
            self.apply_settings()

        # the everyday things up front ...
        item("Pet", brain.pet)
        item("Come here", brain.come_here)
        play = submenu("Play")
        item("Ball of yarn", brain.play, into=play)
        item("Chase a mouse", brain.mouse_hunt, into=play)
        item("Zoomies!", brain.zoomies, into=play)
        if st["tree"]:
            item("Climb the cat tree", brain.climb, into=play)
        tricks = submenu("Tricks")
        for label, action in (("Spin!", brain.spin), ("Huh?", brain.huh),
                              ("Belly rub", brain.roll), ("Groom", brain.groom),
                              ("Stretch", brain.stretch), ("Bring me a present", brain.gift),
                              ("Knock the mug over", brain.knock_mug),
                              ("Peekaboo", brain.peek), ("Sit on my window", brain.visit)):
            item(label, action, into=tricks)
        if brain.state == "sleep":
            item("Wake up", brain.wake)
        else:
            item("Go to sleep", brain.sleep)
        line()

        # ... how she looks and behaves tucked away
        item("Customise Sherry...", self.open_wardrobe)
        trees = submenu("Cat tree")
        for n, tree in enumerate(self.trees):
            item(tree["name"], lambda i=tree["id"]: self.choose_tree(i),
                 st["tree"] and self.tree_number() == n, into=trees)
        line(trees)
        item("No tree", lambda: self.choose_tree(None), not st["tree"], into=trees)
        size = submenu("Size")
        for name in SIZES:
            item(name, lambda n=name: resize(n), st["size"] == name, into=size)
        options = submenu("Settings")
        for label, name in (("Always chase my mouse", "chase"),
                            ("Climb on windows", "explore"),
                            ("Surprise me with easter eggs", "easter_eggs"),
                            ("Sleepy at night", "night_mode"),
                            ("Remind me to take breaks", "break_reminder")):
            item(label, lambda n=name: flip(n), st[name], into=options)
        line(options)
        item("Smooth animation (uses more battery)", lambda: flip("smooth"), st["smooth"],
             into=options)
        line(options)
        item("Sounds", lambda: flip("sound"), st["sound"], into=options)
        item("Background music", lambda: flip("music"), st["music"], into=options)
        line(options)
        item("Hide during full-screen apps", lambda: flip("hide_fullscreen"),
             st["hide_fullscreen"], into=options)
        item("Ghost mode: clicks pass through	Ctrl+Alt+G", lambda: flip("ghost"), st["ghost"],
             into=options)
        if STORE:        # packaged apps are switched on or off in Windows' own settings
            item("Start with Windows...", lambda: os.startfile("ms-settings:startupapps"),
                 into=options)
        else:
            item("Start with Windows", self.toggle_startup, self.starts_with_windows(),
                 into=options)
            line(options)
            item("Check for updates automatically", lambda: flip("check_updates"),
                 st["check_updates"], into=options)
            item(f"Check for updates now (version {VERSION})",
                 lambda: self.check_for_updates(True), into=options)
        line()
        if not STORE and self.update_info:            # only when there is one to get
            item(f"Update to version {self.update_info['version']}...", self.offer_update)
        item("Hide	Ctrl+Alt+H", self.toggle_hidden)
        item("Quit	Ctrl+Alt+Q", lambda: PostQuitMessage(0))

        x, y = self.world.cursor()
        previous = GetForegroundWindow()
        SetForegroundWindow(self.cat.hwnd)            # so the menu closes on outside click
        self.menu_open = True
        chosen = TrackPopupMenu(menu, 0x100 | 0x20 | 0x2, x, y, 0, self.cat.hwnd, None)
        self.menu_open = False
        DestroyMenu(menu)
        if previous:
            SetForegroundWindow(previous)             # hand focus straight back
        if chosen in actions:
            actions[chosen]()

    def toggle_hidden(self):
        self.hidden = not self.hidden

    # ---------------------------------------------------------- messages
    def wndproc(self, hwnd, msg, wparam, lparam):
        try:
            if msg == 0x0113:                          # WM_TIMER: the backup, used
                if time.monotonic() - self.loop_seen > 0.06:   # only when a menu or
                    self.timed_tick()                  # message box holds the loop
                return 0
            if msg == 0x0021:                          # WM_MOUSEACTIVATE
                return 3                               # never activate on click
            if msg == 0x0201:                          # left button down
                self.press = self.world.cursor()
                SetCapture(hwnd)
                return 0
            if msg == 0x0202:                          # left button up
                if self.press:
                    self.press = None
                    ReleaseCapture()
                    if self.brain.state == "drag":
                        self.brain.drop()
                    else:
                        self.brain.pet()
                return 0
            if msg == 0x0215 and self.press:           # capture lost mid-drag
                self.press = None
                self.brain.drop()
                return 0
            if msg == 0x0205:                          # right button up
                self.menu()
                return 0
            if msg == 0x0312:                          # hotkey
                if wparam == 1:
                    PostQuitMessage(0)
                elif wparam == 2:
                    self.toggle_hidden()
                else:
                    self.settings["ghost"] = not self.settings["ghost"]
                    self.apply_settings()
                return 0
        except Exception:
            with LOG.open("a") as log:
                log.write(traceback.format_exc())
            PostQuitMessage(1)
        return DefWindowProc(hwnd, msg, wparam, lparam)

    def set_interval(self, ms):
        self.interval = ms
        if self.frame_timer:
            due = C.c_longlong(-ms * 10_000)                  # relative, in 100 ns units
            SetWaitableTimer(self.frame_timer, C.byref(due), ms, None, None, False)
            SetTimer(self.cat.hwnd, 1, ms, None)              # backup, for modal loops
        else:                                             # older Windows: WM_TIMER only
            SetTimer(self.cat.hwnd, 1, ms, None)

    def refresh_hz(self):
        mode = DEVMODE(dmSize=C.sizeof(DEVMODE))
        if user32.EnumDisplaySettingsW(None, -1, C.byref(mode)) and mode.dmDisplayFrequency > 1:
            return mode.dmDisplayFrequency
        return 60

    def refreshes_per_frame(self):
        """Screen refreshes per moving frame: 1 at 60 Hz, 2 at 120 Hz..., so
        the cat moves ~60 times a second on any display and no faster."""
        return max(1, round(self.refresh_hz() / 66))

    def timed_tick(self):
        """A tick, unless one ran very recently (the two timers overlap)."""
        now = time.monotonic()
        if now - self.last_tick >= self.interval * 0.0006:
            self.last_tick = now
            self.tick()

    def run(self):
        """With "Smooth animation" on, frames while the cat moves are timed by
        the screen itself: each waits for the compositor's next refresh
        (DwmFlush), so every update is shown, evenly spaced; a timer that
        merely runs near the refresh rate (15 ms against 60 Hz's 16.7) drops
        a frame every few, a judder. It's off by default: it keeps the CPU
        busier, which a laptop on battery feels. Off, and when idle, the
        waitable timer paces the frames."""
        if not self.frame_timer:
            return self.run_plain()
        message, handles = W.MSG(), (W.HANDLE * 1)(self.frame_timer)
        vsync, per_frame, checked = True, self.refreshes_per_frame(), time.monotonic()
        while True:
            self.loop_seen = time.monotonic()
            moving = (vsync and self.settings["smooth"] and self.interval <= self.fast
                      and not self.hidden and not self.fullscreen)
            if moving or MsgWaitForMultipleObjectsEx(1, handles, 0xFFFFFFFF, 0x4FF, 0x4) == 0:
                try:
                    self.timed_tick()
                except Exception:
                    with LOG.open("a") as log:
                        log.write(traceback.format_exc())
                    return 1
            while PeekMessage(C.byref(message), None, 0, 0, 1):
                if message.message == 0x0012:             # WM_QUIT
                    return message.wParam
                TranslateMessage(C.byref(message))
                DispatchMessage(C.byref(message))
            if moving:
                for _ in range(per_frame):
                    if DwmFlush() != 0:                   # no compositor: back to the timer
                        vsync = False
                        break
                if time.monotonic() - checked > 5:        # a monitor change, say
                    per_frame, checked = self.refreshes_per_frame(), time.monotonic()

    def run_plain(self):
        message = W.MSG()
        while GetMessage(C.byref(message), None, 0, 0) > 0:
            TranslateMessage(C.byref(message))
            DispatchMessage(C.byref(message))
        return message.wParam


def main():
    user32.SetProcessDpiAwarenessContext(C.c_void_p(-4))     # real pixels
    mutex = CreateMutex(None, False, "DesktopCat.single")
    if C.get_last_error() == 183:                            # already running
        return 0
    app = None
    try:
        app = App()
        return app.run()
    except Exception:
        with LOG.open("a") as log:
            log.write(traceback.format_exc())
        raise
    finally:
        if app:
            app.music.close()
        CloseHandle(mutex)                  # let the next cat (or the update) start
        if app and app.restart_to:
            updater.restart(app.restart_to)


if __name__ == "__main__":
    sys.exit(main())
