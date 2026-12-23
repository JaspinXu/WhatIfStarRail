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
from collections.abc import Callable, Iterable

DEFAULT_GAME_PROCESS = "StarRail.exe"

Region = dict[str, int]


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

        point = wintypes.POINT()
        if ctypes.windll.user32.GetCursorPos(ctypes.byref(point)):
            return point.x, point.y
    except (AttributeError, OSError):
        pass
    return None


def friendly_name(program: str) -> str:
    """What a player calls the window covering the game: "终端", not WindowsTerminal.exe."""
    if not program:
        return ""
    return _FRIENDLY.get(program.casefold(), program[:-4] if program.casefold().endswith(".exe") else program)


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
        import ctypes
        from ctypes import wintypes as w

        names = _process_names(ctypes.WinDLL("kernel32", use_last_error=True), w).values()
        return any(name.casefold() in wanted for name in names)
    except Exception:  # pragma: no cover - defensive: a failed lookup means "not running"
        return False


def _process_names(kernel32, w) -> dict[int, str]:
    import ctypes

    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [("dwSize", w.DWORD), ("cntUsage", w.DWORD), ("th32ProcessID", w.DWORD),
                    ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", w.DWORD),
                    ("cntThreads", w.DWORD), ("th32ParentProcessID", w.DWORD),
                    ("pcPriClassBase", ctypes.c_long), ("dwFlags", w.DWORD),
                    ("szExeFile", ctypes.c_wchar * 260)]

    kernel32.CreateToolhelp32Snapshot.argtypes = [w.DWORD, w.DWORD]
    kernel32.CreateToolhelp32Snapshot.restype = w.HANDLE
    kernel32.Process32FirstW.argtypes = [w.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
    kernel32.Process32NextW.argtypes = [w.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
    kernel32.CloseHandle.argtypes = [w.HANDLE]
    names: dict[int, str] = {}
    snapshot = kernel32.CreateToolhelp32Snapshot(0x2, 0)  # TH32CS_SNAPPROCESS
    if snapshot in (None, w.HANDLE(-1).value):
        return names
    try:
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        more = kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
        while more:
            names[entry.th32ProcessID] = entry.szExeFile
            more = kernel32.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        kernel32.CloseHandle(snapshot)
    return names


def _windows_game_window(wanted: set[str]) -> Region | None:
    import ctypes
    from ctypes import wintypes as w

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    pids = {pid for pid, name in _process_names(kernel32, w).items() if name.casefold() in wanted}
    if not pids:
        return None
    user32.GetWindowThreadProcessId.argtypes = [w.HWND, ctypes.POINTER(w.DWORD)]
    user32.GetWindowThreadProcessId.restype = w.DWORD
    user32.IsWindowVisible.argtypes = [w.HWND]
    user32.IsIconic.argtypes = [w.HWND]
    user32.GetClientRect.argtypes = [w.HWND, ctypes.POINTER(w.RECT)]
    user32.ClientToScreen.argtypes = [w.HWND, ctypes.POINTER(w.POINT)]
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
    set_context = getattr(user32, "SetThreadDpiAwarenessContext", None)
    previous = None
    if set_context is not None:
        set_context.argtypes = [ctypes.c_void_p]
        set_context.restype = ctypes.c_void_p
        previous = set_context(ctypes.c_void_p(-4))  # PER_MONITOR_AWARE_V2
    try:
        user32.EnumWindows(visit, 0)
    finally:
        if previous:
            set_context(previous)
    # Launch splash and helper windows are small; the game view is the big one.
    found = [r for r in found if r["width"] >= 640 and r["height"] >= 360]
    return max(found, key=lambda r: r["width"] * r["height"]) if found else None


def click_through(ex_style: int) -> bool:
    """A layered window that is also transparent to input (GPU/launcher overlays):
    WindowFromPoint's hit-testing skips it, and so must the manual z-order walk."""
    both = 0x80000 | 0x20  # WS_EX_LAYERED | WS_EX_TRANSPARENT
    return (ex_style & both) == both


def _windows_region_owners(region: Region) -> list[str] | None:
    import ctypes
    from ctypes import wintypes as w

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    user32.WindowFromPoint.argtypes = [w.POINT]
    user32.WindowFromPoint.restype = w.HWND
    user32.GetAncestor.argtypes = [w.HWND, ctypes.c_uint]
    user32.GetAncestor.restype = w.HWND
    user32.GetWindowThreadProcessId.argtypes = [w.HWND, ctypes.POINTER(w.DWORD)]
    user32.GetWindowThreadProcessId.restype = w.DWORD
    user32.GetWindow.argtypes = [w.HWND, ctypes.c_uint]
    user32.GetWindow.restype = w.HWND
    user32.IsWindowVisible.argtypes = [w.HWND]
    user32.IsIconic.argtypes = [w.HWND]
    user32.GetWindowRect.argtypes = [w.HWND, ctypes.POINTER(w.RECT)]
    user32.GetWindowDisplayAffinity.argtypes = [w.HWND, ctypes.POINTER(w.DWORD)]
    dwmapi = ctypes.WinDLL("dwmapi")
    dwmapi.DwmGetWindowAttribute.argtypes = [w.HWND, w.DWORD, ctypes.c_void_p, w.DWORD]

    def invisible_to_capture(hwnd):
        affinity = w.DWORD()
        return bool(user32.GetWindowDisplayAffinity(hwnd, ctypes.byref(affinity))) and affinity.value == 0x11

    user32.GetWindowLongW.argtypes = [w.HWND, ctypes.c_int]
    user32.GetWindowLongW.restype = ctypes.c_long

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
    # Region coordinates are physical pixels (as mss uses them); read the points the same way.
    set_context = getattr(user32, "SetThreadDpiAwarenessContext", None)
    previous = None
    if set_context is not None:
        set_context.argtypes = [ctypes.c_void_p]
        set_context.restype = ctypes.c_void_p
        previous = set_context(ctypes.c_void_p(-4))  # PER_MONITOR_AWARE_V2
    try:
        pids = []
        for x, y in probe_points(region):
            root = visible_root(x, y)
            if not root:
                continue
            pid = w.DWORD()
            user32.GetWindowThreadProcessId(root, ctypes.byref(pid))
            pids.append(pid.value)
    finally:
        if previous:
            set_context(previous)
    if not pids:
        return None

    names = _process_names(kernel32, w)
    found = [names[pid] for pid in pids if pid in names]
    return found or None
