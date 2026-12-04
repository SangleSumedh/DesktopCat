"""The "Customise" window: pick the cat's coat, eyes and collar.

An ordinary window with a title bar, drawn with PIL like everything else.
Choices preview straight away; Apply puts them on the cat.
"""
import ctypes as C
import tempfile
import traceback
from pathlib import Path
from ctypes import wintypes as W

import numpy as np
from PIL import Image, ImageDraw

import coats

from render import _font

user32, gdi32 = C.WinDLL("user32", use_last_error=True), C.WinDLL("gdi32")
LRESULT = C.c_ssize_t
WNDPROC = C.WINFUNCTYPE(LRESULT, W.HWND, W.UINT, W.WPARAM, W.LPARAM)


class WNDCLASS(C.Structure):
    _fields_ = [("style", W.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", C.c_int),
                ("cbWndExtra", C.c_int), ("hInstance", W.HINSTANCE), ("hIcon", W.HICON),
                ("hCursor", W.HANDLE), ("hbrBackground", W.HBRUSH),
                ("lpszMenuName", W.LPCWSTR), ("lpszClassName", W.LPCWSTR)]


class PAINTSTRUCT(C.Structure):
    _fields_ = [("hdc", W.HDC), ("fErase", W.BOOL), ("rcPaint", W.RECT),
                ("fRestore", W.BOOL), ("fIncUpdate", W.BOOL), ("rgbReserved", C.c_byte * 32)]


class BITMAPINFOHEADER(C.Structure):
    _fields_ = [("biSize", W.DWORD), ("biWidth", W.LONG), ("biHeight", W.LONG),
                ("biPlanes", W.WORD), ("biBitCount", W.WORD), ("biCompression", W.DWORD),
                ("biSizeImage", W.DWORD), ("biXPelsPerMeter", W.LONG),
                ("biYPelsPerMeter", W.LONG), ("biClrUsed", W.DWORD), ("biClrImportant", W.DWORD)]


def api(dll, name, restype, *argtypes):
    fn = getattr(dll, name)
    fn.restype, fn.argtypes = restype, argtypes
    return fn


P = C.POINTER
DefWindowProc = api(user32, "DefWindowProcW", LRESULT, W.HWND, W.UINT, W.WPARAM, W.LPARAM)
RegisterClass = api(user32, "RegisterClassW", W.ATOM, P(WNDCLASS))
CreateWindowEx = api(user32, "CreateWindowExW", W.HWND, W.DWORD, W.LPCWSTR, W.LPCWSTR, W.DWORD,
                     C.c_int, C.c_int, C.c_int, C.c_int, W.HWND, W.HMENU, W.HINSTANCE, W.LPVOID)
DestroyWindow = api(user32, "DestroyWindow", W.BOOL, W.HWND)
ShowWindow = api(user32, "ShowWindow", W.BOOL, W.HWND, C.c_int)
SetForegroundWindow = api(user32, "SetForegroundWindow", W.BOOL, W.HWND)
InvalidateRect = api(user32, "InvalidateRect", W.BOOL, W.HWND, P(W.RECT), W.BOOL)
BeginPaint = api(user32, "BeginPaint", W.HDC, W.HWND, P(PAINTSTRUCT))
EndPaint = api(user32, "EndPaint", W.BOOL, W.HWND, P(PAINTSTRUCT))
SetDIBitsToDevice = api(gdi32, "SetDIBitsToDevice", C.c_int, W.HDC, C.c_int, C.c_int, W.DWORD,
                        W.DWORD, C.c_int, C.c_int, W.UINT, W.UINT, C.c_void_p,
                        P(BITMAPINFOHEADER), W.UINT)
LoadCursor = api(user32, "LoadCursorW", W.HANDLE, W.HINSTANCE, C.c_void_p)
SetCursor = api(user32, "SetCursor", W.HANDLE, W.HANDLE)
AdjustWindowRectEx = api(user32, "AdjustWindowRectEx", W.BOOL, P(W.RECT), W.DWORD, W.BOOL, W.DWORD)
GetSystemMetrics = api(user32, "GetSystemMetrics", C.c_int, C.c_int)
GetModuleHandle = api(C.WinDLL("kernel32"), "GetModuleHandleW", W.HMODULE, W.LPCWSTR)
LoadImage = api(user32, "LoadImageW", W.HANDLE, W.HINSTANCE, W.LPCWSTR, W.UINT, C.c_int, C.c_int,
                W.UINT)
SendMessage = api(user32, "SendMessageW", LRESULT, W.HWND, W.UINT, W.WPARAM, W.LPARAM)
DwmSetWindowAttribute = api(C.WinDLL("dwmapi"), "DwmSetWindowAttribute", C.c_long, W.HWND,
                            W.DWORD, C.c_void_p, W.DWORD)

STYLE = 0x00C00000 | 0x00080000 | 0x00020000      # caption, system menu, minimise box
W_BASE, H_BASE = 660, 440
SS = 2                                             # drawn at twice the size, then shrunk

INK, SOFT, PAPER, CARD = (58, 44, 38), (138, 122, 112), (251, 247, 242), (240, 231, 221)
ACCENT, LINE = (226, 132, 58), (224, 212, 200)
SECTIONS = (("coat", "Coat"), ("eyes", "Eyes"), ("collar", "Collar"))


@WNDPROC
def _dispatch(hwnd, msg, wparam, lparam):
    """One window procedure for the class, for the life of the app: it hands
    messages to whichever Wardrobe is open."""
    if Wardrobe.live is not None:
        return Wardrobe.live.wndproc(hwnd, msg, wparam, lparam)
    return DefWindowProc(hwnd, msg, wparam, lparam)


def face_icon(frames):
    """Sherry's face as an .ico (the app's own icon), made once per run."""
    path = Path(tempfile.gettempdir()) / "desktopcat_face.ico"
    if not path.exists():
        cat = Image.open(frames / "sit_0.png").convert("RGBA")
        cat = cat.crop(cat.getbbox())
        side = round(cat.width * 1.04)                  # square, from the ears down
        square = Image.new("RGBA", (side, side))
        square.alpha_composite(cat.crop((0, 0, cat.width, min(side, cat.height))),
                               ((side - cat.width) // 2, 0))
        square.resize((256, 256), Image.LANCZOS).save(
            path, sizes=[(n, n) for n in (16, 20, 24, 32, 40, 48, 64, 256)])
    return path


class Wardrobe:
    CLASS = "DesktopCatWardrobe"
    live = None                                     # the open one: there is only ever one
    registered = False

    def __init__(self, dpi, look, frames, on_apply, on_close, on_error):
        self.k = dpi
        self.looks = coats
        self.look = {key: look.get(key, self.looks.ORIGINAL[key]) for key in self.looks.OPTIONS}
        self.applied = dict(self.look)
        self.sit = np.array(Image.open(frames / "sit_0.png").convert("RGBA"))
        self.on_apply = on_apply
        self.on_close, self.on_error = on_close, on_error
        self.hover = None
        self.preview_key = self.preview = None
        self.targets = []                           # (box, action) in base units

        if not Wardrobe.registered:
            RegisterClass(C.byref(WNDCLASS(lpfnWndProc=_dispatch, hInstance=GetModuleHandle(None),
                                           hCursor=LoadCursor(None, 32512),
                                           lpszClassName=self.CLASS)))
            Wardrobe.registered = True
        Wardrobe.live = self
        self.w, self.h = round(W_BASE * dpi), round(H_BASE * dpi)
        rect = W.RECT(0, 0, self.w, self.h)
        AdjustWindowRectEx(C.byref(rect), STYLE, False, 0)
        ow, oh = rect.right - rect.left, rect.bottom - rect.top
        x, y = (GetSystemMetrics(0) - ow) // 2, (GetSystemMetrics(1) - oh) // 2
        self.hwnd = CreateWindowEx(0, self.CLASS, "Customise Sherry", STYLE,
                                   x, y, ow, oh, None, None, GetModuleHandle(None), None)
        if not self.hwnd:
            raise C.WinError(C.get_last_error())
        try:                                        # her face in the title bar and taskbar
            icon = str(face_icon(frames))
            for which, metric in ((0, 49), (1, 11)):    # small (SM_CXSMICON), big (SM_CXICON)
                size = GetSystemMetrics(metric)
                handle = LoadImage(None, icon, 1, size, size, 0x10)   # IMAGE_ICON, from file
                if handle:
                    SendMessage(self.hwnd, 0x0080, which, handle)     # WM_SETICON
        except OSError:
            pass                                    # the plain icon will do
        light = C.c_int(0)                          # a light title bar, matching the page
        DwmSetWindowAttribute(self.hwnd, 20, C.byref(light), 4)
        self.pixels = self.draw()
        ShowWindow(self.hwnd, 5)
        SetForegroundWindow(self.hwnd)

    # ------------------------------------------------------------ state
    def can_apply(self):
        return self.look != self.applied

    def set_applied(self, look):
        self.applied = dict(look)
        self.refresh()

    def refresh(self):
        self.pixels = self.draw()
        InvalidateRect(self.hwnd, None, False)

    def focus(self):
        ShowWindow(self.hwnd, 9)                    # restore if minimised
        SetForegroundWindow(self.hwnd)

    def close(self):
        DestroyWindow(self.hwnd)

    # ------------------------------------------------------------ drawing
    def _preview(self):
        key = tuple(sorted(self.look.items()))
        if key != self.preview_key:
            img = Image.fromarray(self.looks.recolor(self.sit, self.look, name="sit_0"))
            self.preview_key, self.preview = key, img.crop(img.getbbox())
        return self.preview

    def draw(self):
        s = SS * self.k
        img = Image.new("RGB", (round(W_BASE * s), round(H_BASE * s)), PAPER)
        d = ImageDraw.Draw(img)
        self.targets = []

        def box(x0, y0, x1, y1):
            return [round(v * s) for v in (x0, y0, x1, y1)]

        def text(x, y, words, size, colour=INK, bold=False, anchor="la"):
            d.text((x * s, y * s), words, fill=colour, font=_font(round(size * s), bold),
                   anchor=anchor)

        def button(x0, y0, x1, y1, label, action, primary=False, enabled=True):
            hot = enabled and self.hover == label
            fill = (ACCENT if enabled else (230, 214, 198)) if primary else \
                ((236, 226, 216) if hot else PAPER)
            if primary and hot:
                fill = (212, 118, 46)
            d.rounded_rectangle(box(x0, y0, x1, y1), radius=round(10 * s), fill=fill,
                                outline=None if primary else LINE, width=round(1.5 * s))
            colour = (255, 255, 255) if primary else (INK if enabled else SOFT)
            text((x0 + x1) / 2, (y0 + y1) / 2, label, 13, colour, True, "mm")
            if enabled:
                self.targets.append(((x0, y0, x1, y1), label, action))

        text(28, 22, "Customise Sherry", 22, bold=True)
        text(28, 52, "Pick a coat, eyes and a collar.", 13, SOFT)

        # the cat as she'd look
        d.rounded_rectangle(box(28, 84, 252, 364), radius=round(18 * s), fill=CARD)
        cat = self._preview()
        fit = min(200 * s / cat.width, 232 * s / cat.height)
        cat = cat.resize((round(cat.width * fit), round(cat.height * fit)), Image.LANCZOS)
        img.paste(cat, (round(140 * s - cat.width / 2), round(352 * s - cat.height)), cat)

        # the choices
        x0, top = 280, 84
        for kind, title in SECTIONS:
            names = self.looks.OPTIONS[kind]
            text(x0, top, title, 14, bold=True)
            text(x0 + 352, top + 1, self.look[kind], 13, SOFT, anchor="ra")
            step = 352 / max(6, len(names))
            for i, name in enumerate(names):
                cx, cy, r = x0 + step * i + step / 2, top + 46, 17
                self._swatch(img, d, s, kind, name, cx, cy, r)
                text(cx, cy + r + 9, name, 10.5,
                     INK if self.look[kind] == name else SOFT, anchor="ma")
                self.targets.append(((cx - step / 2, cy - r - 6, cx + step / 2, cy + r + 24),
                                     (kind, name), lambda k=kind, n=name: self.pick(k, n)))
            top += 94

        # the bottom bar
        d.line(box(28, 380, W_BASE - 28, 380), fill=LINE, width=round(1.2 * s))
        button(W_BASE - 184, 390, W_BASE - 110, 424, "Reset", self.reset,
               enabled=self.look != self.looks.ORIGINAL)
        button(W_BASE - 100, 390, W_BASE - 28, 424, "Apply", self.apply,
               primary=True, enabled=self.can_apply())

        img = img.resize((self.w, self.h), Image.LANCZOS)
        r, g, b = img.split()
        return np.array(Image.merge("RGBX", (b, g, r, r)))    # BGRX for Windows

    def _swatch(self, img, d, s, kind, name, cx, cy, r):
        fill, second = self.looks.SWATCH[kind][name]
        size = round(2 * r * s)
        disc = Image.new("RGB", (size, size), fill)
        dd = ImageDraw.Draw(disc)
        if second and kind == "coat":                       # a few tabby stripes
            for i in (-0.55, 0, 0.55):
                x = size / 2 + i * size
                dd.polygon([(x - size * .12, 0), (x + size * .02, 0),
                            (x + size * .2, size), (x + size * .06, size)], fill=second)
        elif second:                                        # odd eyes: half and half
            dd.rectangle((size / 2, 0, size, size), fill=second)
        if kind == "eyes":                                  # a slit pupil
            dd.ellipse((size * .42, size * .18, size * .58, size * .82), fill=(30, 26, 30))
        mask = Image.new("L", (size, size))
        ImageDraw.Draw(mask).ellipse((0, 0, size - 1, size - 1), fill=255)
        img.paste(disc, (round((cx - r) * s), round((cy - r) * s)), mask)
        ring = None
        if self.look[kind] == name:
            ring, width = ACCENT, 2.6
        elif self.hover == (kind, name):
            ring, width = LINE, 2.2
        if ring:
            g = r + 4.5
            d.ellipse([round(v * s) for v in (cx - g, cy - g, cx + g, cy + g)],
                      outline=ring, width=round(width * s))
        else:
            d.ellipse([round(v * s) for v in (cx - r, cy - r, cx + r, cy + r)],
                      outline=(0, 0, 0), width=1)

    # ------------------------------------------------------------ actions
    def pick(self, kind, name):
        self.look[kind] = name
        self.refresh()

    def reset(self):
        self.look = dict(self.looks.ORIGINAL)
        self.refresh()

    def apply(self):
        if self.can_apply():
            self.on_apply(dict(self.look))

    def hit(self, lparam):
        x = C.c_short(lparam & 0xFFFF).value / self.k
        y = C.c_short((lparam >> 16) & 0xFFFF).value / self.k
        for (x0, y0, x1, y1), name, action in self.targets:
            if x0 <= x <= x1 and y0 <= y <= y1:
                return name, action
        return None, None

    # ------------------------------------------------------------ messages
    def wndproc(self, hwnd, msg, wparam, lparam):
        try:
            if msg == 0x000F:                               # WM_PAINT
                ps = PAINTSTRUCT()
                dc = BeginPaint(hwnd, C.byref(ps))
                header = BITMAPINFOHEADER(C.sizeof(BITMAPINFOHEADER), self.w, -self.h, 1, 32, 0)
                SetDIBitsToDevice(dc, 0, 0, self.w, self.h, 0, 0, 0, self.h,
                                  self.pixels.ctypes.data, C.byref(header), 0)
                EndPaint(hwnd, C.byref(ps))
                return 0
            if msg == 0x0014:                               # WM_ERASEBKGND: we paint it all
                return 1
            if msg == 0x0200:                               # WM_MOUSEMOVE
                name, _ = self.hit(lparam)
                if name != self.hover:
                    self.hover = name
                    self.refresh()
                return 0
            if msg == 0x0020 and (lparam & 0xFFFF) == 1:    # WM_SETCURSOR over the page
                SetCursor(LoadCursor(None, 32649 if self.hover else 32512))
                return 1
            if msg == 0x0201:                               # left button down
                _, action = self.hit(lparam)
                if action:
                    action()
                return 0
            if msg == 0x0002:                               # WM_DESTROY
                Wardrobe.live = None
                self.on_close()
                return 0
        except Exception:
            self.on_error(traceback.format_exc())
        return DefWindowProc(hwnd, msg, wparam, lparam)
