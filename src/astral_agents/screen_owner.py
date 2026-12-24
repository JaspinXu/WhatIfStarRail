"""Tell which program is actually showing pixels inside the capture region.

Screen capture copies whatever is on top. On a single monitor, switching to the
browser would make OCR read the web page and save it as story, so the worker asks
Windows which top-level window sits at a few probe points before every frame.
Process names come from a Toolhelp snapshot rather than OpenProcess, because
anti-cheat-protected games refuse handle requests from ordinary processes.
Windows excluded from screen capture (our own floating assistant sets
WDA_EXCLUDEFROMCAPTURE) cannot appear in a grab, so probing looks through them to
the window underneath instead of pausing for them.
Elsewhere, or if any call fails, the answer is "unknown" and capture proceeds.
"""
from __future__ import annotations

import sys
import threading
import time
from collections.abc import Callable, Iterable
from contextlib import contextmanager

DEFAULT_GAME_PROCESS = "StarRail.exe"

Region = dict[str, int]
_PROC_CACHE_TTL = 2.0
_WIN32_LOCK = threading.Lock()
_WIN32 = None
_PROC_LOCK = threading.Lock()
_PROC_CACHE: tuple[float, dict[int, str]] = (0.0, {})


def _win32():
    """Lazily bind Win32 DLL handles and function prototypes once per process."""
    global _WIN32
    if _WIN32 is not None:
        return _WIN32
    with _WIN32_LOCK:
        if _WIN32 is not None:
            return _WIN32
        import ctypes
        from ctypes import wintypes as w

        class PROCESSENTRY32W(ctypes.Structure):
            _fields_ = [("dwSize", w.DWORD), ("cntUsage", w.DWORD), ("th32ProcessID", w.DWORD),
                        ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", w.DWORD),
                        ("cntThreads", w.DWORD), ("th32ParentProcessID", w.DWORD),
                        ("pcPriClassBase", ctypes.c_long), ("dwFlags", w.DWORD),
                        ("szExeFile", ctypes.c_wchar * 260)]

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        dwmapi = ctypes.WinDLL("dwmapi")

        user32.GetCursorPos.argtypes = [ctypes.POINTER(w.POINT)]
        user32.GetCursorPos.restype = w.BOOL
        user32.WindowFromPoint.argtypes = [w.POINT]
        user32.WindowFromPoint.restype = w.HWND
        user32.GetAncestor.argtypes = [w.HWND, ctypes.c_uint]
        user32.GetAncestor.restype = w.HWND
        user32.GetWindowThreadProcessId.argtypes = [w.HWND, ctypes.POINTER(w.DWORD)]
        user32.GetWindowThreadProcessId.restype = w.DWORD
        user32.GetWindow.argtypes = [w.HWND, ctypes.c_uint]
        user32.GetWindow.restype = w.HWND
        user32.IsWindowVisible.argtypes = [w.HWND]
        user32.IsWindowVisible.restype = w.BOOL
        user32.IsIconic.argtypes = [w.HWND]
        user32.IsIconic.restype = w.BOOL
        user32.GetClientRect.argtypes = [w.HWND, ctypes.POINTER(w.RECT)]
        user32.GetClientRect.restype = w.BOOL
        user32.ClientToScreen.argtypes = [w.HWND, ctypes.POINTER(w.POINT)]
        user32.ClientToScreen.restype = w.BOOL
        user32.GetWindowRect.argtypes = [w.HWND, ctypes.POINTER(w.RECT)]
        user32.GetWindowRect.restype = w.BOOL
        user32.GetWindowDisplayAffinity.argtypes = [w.HWND, ctypes.POINTER(w.DWORD)]
        user32.GetWindowDisplayAffinity.restype = w.BOOL
        user32.GetWindowLongW.argtypes = [w.HWND, ctypes.c_int]
        user32.GetWindowLongW.restype = ctypes.c_long
        set_context = getattr(user32, "SetThreadDpiAwarenessContext", None)
        if set_context is not None:
            set_context.argtypes = [ctypes.c_void_p]
            set_context.restype = ctypes.c_void_p

        kernel32.CreateToolhelp32Snapshot.argtypes = [w.DWORD, w.DWORD]
        kernel32.CreateToolhelp32Snapshot.restype = w.HANDLE
        kernel32.Process32FirstW.argtypes = [w.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
        kernel32.Process32FirstW.restype = w.BOOL
        kernel32.Process32NextW.argtypes = [w.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
        kernel32.Process32NextW.restype = w.BOOL
        kernel32.CloseHandle.argtypes = [w.HANDLE]
        kernel32.CloseHandle.restype = w.BOOL

        dwmapi.DwmGetWindowAttribute.argtypes = [w.HWND, w.DWORD, ctypes.c_void_p, w.DWORD]
        dwmapi.DwmGetWindowAttribute.restype = ctypes.c_long

        _WIN32 = (user32, kernel32, dwmapi, PROCESSENTRY32W)
        return _WIN32


@contextmanager
def _per_monitor_dpi(user32=None):
    """Read coordinates in physical pixels (matching mss) on 125%/150% displays."""
    if sys.platform != "win32":
        yield
        return
    import ctypes

    user32 = user32 or _win32()[0]
    set_context = getattr(user32, "SetThreadDpiAwarenessContext", None)
    previous = set_context(ctypes.c_void_p(-4)) if set_context is not None else None  # PER_MONITOR_AWARE_V2
    try:
        yield
    finally:
        if previous:
            set_context(previous)


# Fractions of the region probed: a 5 x 3 grid that reaches close to the edges. Five
# points 10% in from the corners missed a launcher window covering only the region's top
# strip between them (and a tray menu in a corner); OCR read the ad text in that strip.
PROBE_X = (0.03, 0.25, 0.5, 0.75, 0.97)
PROBE_Y = (0.08, 0.5, 0.92)


def probe_points(region: Region) -> list[tuple[int, int]]:
    """The centre first, then a grid over the region up to 3% from its sides."""
    left, top, width, height = region["left"], region["top"], region["width"], region["height"]
    grid = [(min(left + int(width * fx), left + width - 1), min(top + int(height * fy), top + height - 1))
            for fy in PROBE_Y for fx in PROBE_X]
    centre = (left + width // 2, top + height // 2)
    return [centre] + [p for p in grid if p != centre]


def region_owners(region: Region) -> list[str] | None:
    """Executable names of the windows visible at the probe points, or None if unknown."""
    if sys.platform != "win32":
        return None
    try:
        return _windows_region_owners(region)
    except Exception:  # pragma: no cover - defensive: never let probing stop capture
        return None


_FRIENDLY = {
    "explorer.exe": "桌面或文件夹窗口", "windowsterminal.exe": "终端", "cmd.exe": "命令行窗口",
    "powershell.exe": "PowerShell", "pwsh.exe": "PowerShell", "chrome.exe": "Chrome 浏览器",
    "msedge.exe": "Edge 浏览器", "firefox.exe": "Firefox 浏览器", "code.exe": "VS Code",
    "weixin.exe": "微信", "wechat.exe": "微信", "qq.exe": "QQ", "discord.exe": "Discord",
    "steamwebhelper.exe": "Steam", "obs64.exe": "OBS", "taskmgr.exe": "任务管理器",
}


def pointer() -> tuple[int, int] | None:
    """Where the mouse pointer is (GetCursorPos: a read, not a hook or input), or None."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        user32 = _win32()[0]
        point = wintypes.POINT()
        with _per_monitor_dpi(user32):
            if user32.GetCursorPos(ctypes.byref(point)):
                return point.x, point.y
    except (AttributeError, OSError):
        pass
    return None


def friendly_name(program: str) -> str:
    """What a player calls the window covering the game: "终端", not WindowsTerminal.exe."""
    if not program:
        return ""
    return _FRIENDLY.get(program.casefold(), program[:-4] if program.casefold().endswith(".exe") else program)


def foreign_spots(region: Region, games: Iterable[str], step: int = 48, owners=None) -> list[tuple[int, int]]:
    """Points of the region, every ``step`` pixels, where another program's window shows (relative
    to its corner). A small chat window beside the middle is enough to put its words in a full
    read of the screen; empty when owners cannot be determined."""
    wanted = {name.casefold() for name in games if name}
    if not wanted:
        return []
    spots = [(x, y) for y in range(step // 2, region["height"], step) for x in range(step // 2, region["width"], step)]
    points = [(region["left"] + x, region["top"] + y) for x, y in spots]
    try:
        found = (owners or point_owners)(points)
    except Exception:  # pragma: no cover - defensive, like region_owners
        found = None
    return [spot for spot, name in zip(spots, found or [], strict=False) if name and name.casefold() not in wanted]


def covering_program(
    region: Region,
    games: Iterable[str],
    owners: Callable[[Region], list[str] | None] = region_owners,
) -> str | None:
    """Name of a program shown in the region instead of the game; None means go ahead.

    No configured game, or owners that cannot be determined, never block capture.
    """
    wanted = {name.casefold() for name in games if name}
    if not wanted:
        return None
    found = owners(region)
    if not found:
        return None
    others = [name for name in found if name and name.casefold() not in wanted]
    return others[0] if others else None


# Where the dialogue subtitles sit in Star Rail, as fractions of a 16:9 view of the game:
# the box the player framed by hand on 1920x1080 was (230, 756, 1459, 259). A wider
# window keeps the dialogue in its middle 16:9; height always counts in full.
SUBTITLE_BOX = (0.12, 0.70, 0.76, 0.24)
# Cut-scenes print their captions lower, across the bottom edge of that box: one line at rows
# 0.922-0.953, or two from 0.893 (20 screens of the second live playtest).
CAPTION_BOX = (0.12, 0.89, 0.76, 0.07)


def caption_region(window: Region) -> Region:
    """Where a cut-scene prints its captions."""
    return subtitle_region(window, CAPTION_BOX)


def subtitle_region(window: Region, box=SUBTITLE_BOX) -> Region:
    """The subtitle box inside the game's client area (physical pixels)."""
    width, height = window["width"], window["height"]
    view = min(width, round(height * 16 / 9))
    left = window["left"] + (width - view) // 2
    x, y, w, h = box
    return {"left": left + round(view * x), "top": window["top"] + round(height * y),
            "width": round(view * w), "height": round(height * h)}


def game_window(games: Iterable[str]) -> Region | None:
    """Client area of the game's largest visible window, or None (not running, minimised,
    not Windows). Read only: window rectangles and a Toolhelp process list."""
    wanted = {name.casefold() for name in games if name}
    if sys.platform != "win32" or not wanted:
        return None
    try:
        return _windows_game_window(wanted)
    except Exception:  # pragma: no cover - defensive: a failed lookup means "not found"
        return None


def running(programs: Iterable[str]) -> bool:
    """Whether a process with one of these names is running. Read only: a Toolhelp snapshot,
    no handle on the process (anti-cheat refuses OpenProcess anyway)."""
    wanted = {name.casefold() for name in programs if name}
    if sys.platform != "win32" or not wanted:
        return False
    try:
        _, kernel32, _, entry_cls = _win32()
        names = _process_names(kernel32, entry_cls).values()
        return any(name.casefold() in wanted for name in names)
    except Exception:  # pragma: no cover - defensive: a failed lookup means "not running"
        return False


def _process_names(kernel32, entry_cls) -> dict[int, str]:
    import ctypes
    from ctypes import wintypes as w

    names: dict[int, str] = {}
    snapshot = kernel32.CreateToolhelp32Snapshot(0x2, 0)  # TH32CS_SNAPPROCESS
    if snapshot in (None, w.HANDLE(-1).value):
        return names
    try:
        entry = entry_cls()
        entry.dwSize = ctypes.sizeof(entry_cls)
        more = kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
        while more:
            names[entry.th32ProcessID] = entry.szExeFile
            more = kernel32.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        kernel32.CloseHandle(snapshot)
    return names


def _cached_process_names(pids: Iterable[int] | None = None, *, max_age: float = _PROC_CACHE_TTL) -> dict[int, str]:
    """pid -> exe name, refreshing the Toolhelp snapshot only on an unknown pid or after ``max_age`` s."""
    global _PROC_CACHE
    now = time.monotonic()
    wanted = tuple(pids) if pids is not None else None
    with _PROC_LOCK:
        cached_at, cached = _PROC_CACHE
        if wanted is not None and now - cached_at < max_age and all(pid in cached for pid in wanted):
            return cached
        _, kernel32, _, entry_cls = _win32()
        fresh = _process_names(kernel32, entry_cls)
        _PROC_CACHE = (now, fresh)
        return fresh


def _windows_game_window(wanted: set[str]) -> Region | None:
    import ctypes
    from ctypes import wintypes as w

    user32, _, _, _ = _win32()
    pids = {pid for pid, name in _cached_process_names().items() if name.casefold() in wanted}
    if not pids:
        return None
    found: list[Region] = []

    @ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    def visit(hwnd, _):
        pid = w.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value in pids and user32.IsWindowVisible(hwnd) and not user32.IsIconic(hwnd):
            rect, corner = w.RECT(), w.POINT(0, 0)
            if user32.GetClientRect(hwnd, ctypes.byref(rect)) and user32.ClientToScreen(hwnd, ctypes.byref(corner)):
                found.append({"left": corner.x, "top": corner.y, "width": rect.right, "height": rect.bottom})
        return True

    # Capture regions are physical pixels (as mss uses them): read the rectangles the same way.
    with _per_monitor_dpi(user32):
        user32.EnumWindows(visit, 0)
    # Launch splash and helper windows are small; the game view is the big one.
    found = [r for r in found if r["width"] >= 640 and r["height"] >= 360]
    return max(found, key=lambda r: r["width"] * r["height"]) if found else None


def click_through(ex_style: int) -> bool:
    """A layered window that is also transparent to input (GPU/launcher overlays):
    WindowFromPoint's hit-testing skips it, and so must the manual z-order walk."""
    both = 0x80000 | 0x20  # WS_EX_LAYERED | WS_EX_TRANSPARENT
    return (ex_style & both) == both


def point_owners(points: list[tuple[int, int]]) -> list[str | None] | None:
    """The executable showing at each point of the screen, or None if that cannot be read."""
    return _windows_point_owners(points) if sys.platform == "win32" else None


def _windows_region_owners(region: Region) -> list[str] | None:
    return [name for name in _windows_point_owners(probe_points(region)) if name] or None


def _windows_point_owners(points) -> list[str | None]:
    import ctypes
    from ctypes import wintypes as w

    user32, _, dwmapi, _ = _win32()

    def invisible_to_capture(hwnd):
        affinity = w.DWORD()
        return bool(user32.GetWindowDisplayAffinity(hwnd, ctypes.byref(affinity))) and affinity.value == 0x11

    def shows_at(hwnd, x, y):
        if click_through(user32.GetWindowLongW(hwnd, -20)):  # GWL_EXSTYLE
            return False
        rect, cloaked = w.RECT(), w.DWORD()
        dwmapi.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(cloaked), ctypes.sizeof(cloaked))  # DWMWA_CLOAKED
        return (user32.IsWindowVisible(hwnd) and not user32.IsIconic(hwnd) and not cloaked.value
                and user32.GetWindowRect(hwnd, ctypes.byref(rect))
                and rect.left <= x < rect.right and rect.top <= y < rect.bottom)

    def visible_root(x, y):
        hwnd = user32.WindowFromPoint(w.POINT(x, y))
        root = user32.GetAncestor(hwnd, 2) if hwnd else None  # GA_ROOT
        # Look through capture-excluded windows to the next top-level window in z-order.
        for _ in range(64):
            if not root or not invisible_to_capture(root):
                return root
            root = user32.GetWindow(root, 2)  # GW_HWNDNEXT
            while root and not shows_at(root, x, y):
                root = user32.GetWindow(root, 2)
        return None

    # The points are physical pixels (as mss uses them); read them the same way.
    with _per_monitor_dpi(user32):
        pids = []
        for x, y in points:
            root, pid = visible_root(x, y), w.DWORD()
            if root:
                user32.GetWindowThreadProcessId(root, ctypes.byref(pid))
            pids.append(pid.value if root else None)
    known = [pid for pid in pids if pid is not None]
    names = _cached_process_names(known) if known else {}
    return [names.get(pid) for pid in pids]
