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

import updater
from brain import AWAY, Brain
from music import Music
from render import Renderer
from version import VERSION

ROOT = Path(__file__).resolve().parent
FROZEN = getattr(sys, "frozen", False)           # running as DesktopCat.exe
# The .exe unpacks into a temporary folder, so keep user files somewhere lasting.
DATA = Path(os.environ["LOCALAPPDATA"]) / "DesktopCat" if FROZEN else ROOT
DATA.mkdir(parents=True, exist_ok=True)
SETTINGS = DATA / "settings.json"
LOG = DATA / "cat.log"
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
RegisterHotKey = api(user32, "RegisterHotKey", W.BOOL, W.HWND, C.c_int, W.UINT, W.UINT)
GetMessage = api(user32, "GetMessageW", W.BOOL, P(W.MSG), W.HWND, W.UINT, W.UINT)
TranslateMessage = api(user32, "TranslateMessage", W.BOOL, P(W.MSG))
DispatchMessage = api(user32, "DispatchMessageW", LRESULT, P(W.MSG))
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


class World:
    """What the cat can sense about the desktop."""

    def __init__(self):
        self._platforms = []
        self._next_scan = 0.0
        self.scale = 1.0
        self.tree_at = None                           # set by App when shown
        self.shelves = []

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
                         "easter_eggs": True, "check_updates": True, "sound": False,
                         "music": False, "night_mode": True, "break_reminder": True}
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
        self.renderer = Renderer(scale)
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
        self.layout = json.loads((ROOT / "frames" / "tree.json").read_text())
        self.hidden = False
        self.press = None
        self.menu_open = False
        self.last = time.monotonic()
        self.next_check = 0.0
        self.fullscreen = False
        self.apply_settings()

        for ident, key in ((1, "Q"), (2, "H"), (3, "G")):   # Ctrl+Alt+key, no repeat
            RegisterHotKey(self.cat.hwnd, ident, 0x1 | 0x2 | 0x4000, ord(key))
        self.interval = 15
        SetTimer(self.cat.hwnd, 1, self.interval, None)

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
        now = time.monotonic()
        if now - self.last >= AWAY:                   # the PC was asleep: that was a break
            self.brain.active = 0.0
        dt = min(now - self.last, 0.08)
        self.last = now
        self.update_tick(now)
        if now >= self.next_check:
            self.next_check = now + 1.0
            self.fullscreen = self.settings["hide_fullscreen"] and self.is_fullscreen()
            if not self.menu_open:                    # stay above other topmost windows
                self.tree.raise_()                    # bottom of our three
                self.yarn.raise_()
                self.item.raise_()
                self.cat.raise_()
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
                  and not (brain.item and brain.item["falling"]))
        if steady and brain.state in ("sit", "sleep", "stretch", "loaf", "groom",
                                      "huh", "roll"):
            interval = 45                              # idle cheaply
        elif steady and brain.state in ("walk", "peek"):
            interval = 30                              # slow enough to need fewer redraws
        else:
            interval = 15
        if interval != self.interval:
            self.interval = interval
            SetTimer(self.cat.hwnd, 1, interval, None)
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
            picture = self.renderer.item(thing["kind"], thing["facing"])
            h, w = picture.shape[:2]
            fade = 1.0 if thing["life"] is None else min(1.0, max(0.0, thing["life"] - thing["age"]))
            self.item.show(picture, round(thing["x"] - w / 2), round(thing["y"] - h),
                           round(255 * fade))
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
        pixels = self.renderer.prop("tree")
        h, w = pixels.shape[:2]
        right = self.world._monitor(0, 0).work.right
        floor = self.world.floor_at(right - w // 2, 0)
        s, middle = self.renderer.s, right - 2 - w / 2
        self.world.tree_at = (middle + self.layout["trunk"] * s, floor)

        brain = self.brain                    # it knows where the tree is even when unseen
        limit = (430 if self.world.shelves else 340) * s
        near = brain.on_tree() or abs(brain.x - middle) < limit
        self.world.shelves = [(-1 - i, middle + (x - 38) * s, middle + (x + 38) * s,
                               round(floor - y * s))
                              for i, (x, y) in enumerate(self.layout["shelves"])] if near else []
        step = dt * 4
        self.tree_alpha = min(1.0, self.tree_alpha + step) if near else max(0.0, self.tree_alpha - step)
        if self.tree_alpha > 0:
            self.tree.show(pixels, right - w - 2, floor - h, round(255 * self.tree_alpha))
        else:
            self.tree.hide()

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

        def line():
            AppendMenu(menu, 0x800, 0, None)

        def flip(name):
            st[name] = not st[name]
            self.apply_settings()

        def resize(name):
            st["size"] = name
            scale = SIZES[name] * self.dpi
            self.world.scale = brain.s = scale
            self.renderer.set_scale(scale)
            self.apply_settings()

        item("Pet", brain.pet)
        item("Play with the ball", brain.play)
        item("Come here", brain.come_here)
        if st["tree"]:
            item("Climb the cat tree", brain.climb)
        item("Zoomies!", brain.zoomies)
        item("Groom", brain.groom)
        item("Stretch", brain.stretch)
        if brain.state == "sleep":
            item("Wake up", brain.wake)
        else:
            item("Go to sleep", brain.sleep)
        tricks = CreatePopupMenu()
        for label, action in (("Spin!", brain.spin), ("Huh?", brain.huh),
                              ("Belly rub", brain.roll), ("Bring me a present", brain.gift),
                              ("Knock the mug over", brain.knock_mug),
                              ("Peekaboo", brain.peek),
                              ("Sit on my window", brain.visit),
                              ("Chase a mouse", brain.mouse_hunt)):
            item(label, action, into=tricks)
        AppendMenu(menu, 0x10, tricks, "Tricks")      # destroyed along with the menu
        line()
        item("Always chase my mouse", lambda: flip("chase"), st["chase"])
        item("Show cat tree", lambda: flip("tree"), st["tree"])
        item("Climb on windows", lambda: flip("explore"), st["explore"])
        item("Hide during full-screen apps", lambda: flip("hide_fullscreen"), st["hide_fullscreen"])
        item("Ghost mode: clicks pass through\tCtrl+Alt+G", lambda: flip("ghost"), st["ghost"])
        if STORE:        # packaged apps are switched on or off in Windows' own settings
            item("Start with Windows...", lambda: os.startfile("ms-settings:startupapps"))
        else:
            item("Start with Windows", self.toggle_startup, self.starts_with_windows())
        item("Sounds", lambda: flip("sound"), st["sound"])
        item("Background music", lambda: flip("music"), st["music"])
        item("Surprise me with easter eggs", lambda: flip("easter_eggs"), st["easter_eggs"])
        item("Sleepy at night", lambda: flip("night_mode"), st["night_mode"])
        item("Remind me to take breaks", lambda: flip("break_reminder"), st["break_reminder"])
        if not STORE:
            item("Check for updates automatically", lambda: flip("check_updates"),
                 st["check_updates"])
        line()
        for name in SIZES:
            item(f"Size: {name}", lambda n=name: resize(n), st["size"] == name)
        line()
        if STORE:
            pass
        elif self.update_info:
            item(f"Update to version {self.update_info['version']}...", self.offer_update)
        else:
            item(f"Check for updates (version {VERSION})", lambda: self.check_for_updates(True))
        item("Hide / show\tCtrl+Alt+H", self.toggle_hidden)
        item("Quit\tCtrl+Alt+Q", lambda: PostQuitMessage(0))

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
            if msg == 0x0113:                          # WM_TIMER
                self.tick()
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

    def run(self):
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
