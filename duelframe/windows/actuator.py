# Adapted from Master Duel Extra Hand. Copyright (c) 2026 Lloml. MIT, see LICENSE.
"""Read-only-memory-guided external Win32 actuator for Yu-Gi-Oh! Master Duel.

Zero memory writes, zero DLL injection:
- Reads live SelectionButton.viewPoints (exact Unity screen pixel quads) from memory.
- Maps Unity screen coordinates to DPI-aware Windows screen coordinates.
- Moves cursor via Win32 and verifies SelectorManager.currentPointedItem == target_button
  before issuing foreground SendInput clicks.
"""

from __future__ import annotations

import ctypes
import math
import sys
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

from .constants import (
    CMD_BITS,
    POS_DECK,
    POS_EMZ_LEFT,
    POS_EMZ_RIGHT,
    POS_FIELD,
    POS_HAND,
    POS_SZONE_START,
)
from .i18n import available_languages, load_catalog, tr
from .notices import ACKNOWLEDGEMENTS
from . import blind
from .il2cpp import OwnedContext, OwnedRef
from .reader import MasterDuelReader, selection_button as _extract_selection_button
from .state import DuelSnapshot, PendingPrompt, PromptOption
from .ui_tree import UISnapshot
from ..cards import NAME_SEARCHES, declaration_prints as _declaration_prints
from ..live.focus import Suspended

IS_WINDOWS = sys.platform == "win32"


if IS_WINDOWS:
    from ctypes import wintypes

    # Enable per-monitor DPI awareness so GetClientRect / SetCursorPos match Unity pixels 1:1
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass

    _user32 = ctypes.windll.user32
    _user32.GetForegroundWindow.restype = wintypes.HWND
    _user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
    _user32.GetClientRect.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.RECT))
    _user32.ClientToScreen.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.POINT))
    _user32.IsIconic.argtypes = _user32.IsWindowVisible.argtypes = (wintypes.HWND,)
    _user32.SetForegroundWindow.argtypes = (wintypes.HWND,)
    _user32.ShowWindow.argtypes = (wintypes.HWND, ctypes.c_int)
    _user32.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
    _user32.WindowFromPoint.argtypes = (wintypes.POINT,)
    _user32.WindowFromPoint.restype = wintypes.HWND
    _user32.GetAncestor.argtypes = (wintypes.HWND, wintypes.UINT)
    _user32.GetAncestor.restype = wintypes.HWND
    class _LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]

    _user32.GetLastInputInfo.argtypes = (ctypes.POINTER(_LASTINPUTINFO),)
    _user32.GetAsyncKeyState.argtypes = (ctypes.c_int,)
    _user32.GetAsyncKeyState.restype = ctypes.c_short
    _ticks = ctypes.windll.kernel32.GetTickCount
    _ticks.restype = wintypes.DWORD

    class _MOUSEINPUT(ctypes.Structure):
        _fields_ = [
            ("dx", wintypes.LONG),
            ("dy", wintypes.LONG),
            ("mouseData", wintypes.DWORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ctypes.c_size_t),
        ]

    class _KEYBDINPUT(ctypes.Structure):
        _fields_ = [
            ("wVk", wintypes.WORD),
            ("wScan", wintypes.WORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ctypes.c_size_t),
        ]

    class _INPUT(ctypes.Structure):
        class _U(ctypes.Union):
            _fields_ = [("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT)]

        _anonymous_ = ("u",)
        _fields_ = [("type", wintypes.DWORD), ("u", _U)]

    _MOUSEEVENTF_LEFTDOWN = 0x0002
    _MOUSEEVENTF_LEFTUP = 0x0004
    _MOUSEEVENTF_RIGHTDOWN = 0x0008
    _MOUSEEVENTF_RIGHTUP = 0x0010
    _MOUSEEVENTF_WHEEL = 0x0800
    _SW_RESTORE = 9


@dataclass
class ActionResult:
    ok: bool
    message: str
    prompt_kind: str = ""
    chosen_label: str = ""
    steps: List[str] = field(default_factory=list)
    snapshot: Optional[DuelSnapshot] = None
    advanced: bool = False  # verified a new prompt, not just a successful click

    def to_dict(self) -> Dict[str, Any]:
        return {
            "ok": self.ok,
            "message": self.message,
            "prompt_kind": self.prompt_kind,
            "chosen_label": self.chosen_label,
            "steps": self.steps,
        }


@dataclass
class UIActionResult:
    ok: bool
    message: str
    chosen_label: str = ""
    steps: List[str] = field(default_factory=list)
    ui_snapshot: Optional[UISnapshot] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "ok": self.ok,
            "message": self.message,
            "chosen_label": self.chosen_label,
            "steps": self.steps,
        }


def _vp_points(btn):
    if not isinstance(btn, OwnedRef):
        return []
    vp = btn.try_get("viewPoints")
    if not isinstance(vp, OwnedRef):
        return []
    arr = vp.as_array(8)
    if not arr:
        return []
    pts: List[Tuple[float, float]] = []
    for v in arr:
        if isinstance(v, OwnedRef):
            x = v.try_get("x")
            y = v.try_get("y")
            if isinstance(x, (int, float)) and isinstance(y, (int, float)):
                pts.append((float(x), float(y)))
    return pts


def _vp_center(btn: Any) -> Optional[Tuple[float, float]]:
    """Compute center (unity_x, unity_y) of a RectSelectionItem/SelectionButton's viewPoints."""
    pts = _vp_points(btn)
    if not pts or all(p == (0.0, 0.0) for p in pts):
        return None
    return (
        sum(p[0] for p in pts) / len(pts),
        sum(p[1] for p in pts) / len(pts),
    )


def _clip_edge(polygon, axis, edge, direction):
    clipped = []
    prev = polygon[-1]
    for curr in polygon:
        a, b = direction * (prev[axis] - edge), direction * (curr[axis] - edge)
        if (a < 0) != (b < 0):
            t = a / (a - b)
            clipped.append(tuple(p + t * (q - p) for p, q in zip(prev, curr)))
        if b >= 0:
            clipped.append(curr)
        prev = curr
    return clipped


def _hud_rectangles(hud):
    """Use the actual Unity bounds of controls drawn over the hand fan."""
    if not isinstance(hud, OwnedRef):
        return ()
    boxes = []
    for name, field in (("activateToggle", "button"), ("duellog", "m_DuelLogButton")):
        panel = hud.try_get(name)
        button = panel.try_get(field) if isinstance(panel, OwnedRef) else None
        if not isinstance(button, OwnedRef):
            continue
        quad = _vp_points(button)
        if len(quad) == 4 and all(math.isfinite(v) for p in quad for v in p):
            xs, ys = zip(*quad)
            if min(xs) < max(xs) and min(ys) < max(ys):
                boxes.append((min(xs), min(ys), max(xs), max(ys)))
    return tuple(boxes)


def _covered(boxes, x, y):
    return any(left <= x <= right and bottom <= y <= top for left, bottom, right, top in boxes)


def _hand_point(points, width, height, boxes=()):
    """Choose a pixel in the visible card, outside overlapping HUD controls."""
    if len(points) != 4 or not all(math.isfinite(v) for p in points for v in p):
        return None
    polygon = points
    for axis, edge, direction in ((0, 0, 1), (1, 0, 1), (0, width - 1, -1), (1, height - 1, -1)):
        polygon = _clip_edge(polygon, axis, edge, direction)
        if len(polygon) < 3:
            return None
    def interior(part):
        x, y = (round(sum(values) / len(part)) for values in zip(*part))
        if _inside_card(points, width, height, x, y) and not _covered(boxes, x, y):
            return x, y
        return None

    center = interior(polygon)
    if center is not None or not boxes:
        return center

    # The complement of each rectangle is the union of four half-planes.
    # Compare the clipped areas geometrically, without probing the screen.
    parts = [polygon]
    for left, bottom, right, top in boxes:
        edges = ((0, left, -1), (0, right, 1), (1, bottom, -1), (1, top, 1))
        pieces = []
        for part in parts:
            if any(all(direction * (p[axis] - edge) > 0 for p in part)
                   for axis, edge, direction in edges):
                pieces.append(part)
            else:
                for edge in edges:
                    clipped = _clip_edge(part, *edge)
                    if len(clipped) >= 3:
                        pieces.append(clipped)
        parts = pieces

    def area(part):
        return abs(sum(a[0] * b[1] - a[1] * b[0] for a, b in zip(part, part[1:] + part[:1])))

    for part in sorted(parts, key=area, reverse=True):
        point = interior(part)
        if point is not None:
            return point
    return None


def _inside_card(points, width, height, x, y):
    if len(points) != 4 or not (0 <= x < width and 0 <= y < height):
        return False
    sides = [(b[0] - a[0]) * (y - a[1]) - (b[1] - a[1]) * (x - a[0])
             for a, b in zip(points, (*points[1:], points[0]))]
    return all(s > 0 for s in sides) or all(s < 0 for s in sides)


class Win32Controller:
    """Zero-dependency foreground Win32 input driver for masterduel.exe."""

    def __init__(self):
        self.hwnd, self.pid = None, None

    def find_window(self, pid: int) -> Optional[int]:
        self.hwnd, self.pid = None, pid
        if not IS_WINDOWS:
            return None
        matches: List[Tuple[int, int, str]] = []

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def _cb(hwnd: int, _lparam: int) -> bool:
            wpid = wintypes.DWORD()
            _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(wpid))
            if wpid.value == pid and _user32.IsWindowVisible(hwnd):
                buf = ctypes.create_unicode_buffer(256)
                _user32.GetWindowTextW(hwnd, buf, 256)
                crect = wintypes.RECT()
                _user32.GetClientRect(hwnd, ctypes.byref(crect))
                area = max(0, crect.right) * max(0, crect.bottom)
                matches.append((area, hwnd, buf.value))
            return True

        _user32.EnumWindows(_cb, 0)
        if not matches:
            return None
        matches.sort(reverse=True)
        self.hwnd = next((hwnd for _, hwnd, title in matches if title.strip().lower() == "masterduel"), matches[0][1])
        return self.hwnd

    def get_client_geometry(self, hwnd: int) -> Tuple[int, int, int, int]:
        """Return (origin_x, origin_y, width, height) in physical screen pixels."""
        crect = wintypes.RECT()
        pt0 = wintypes.POINT(0, 0)
        if not _user32.GetClientRect(hwnd, ctypes.byref(crect)) or not _user32.ClientToScreen(hwnd, ctypes.byref(pt0)):
            raise Suspended("game window geometry unavailable")
        return int(pt0.x), int(pt0.y), int(crect.right), int(crect.bottom)

    def owns_window(self, hwnd: int) -> bool:
        if not IS_WINDOWS or not hwnd or hwnd != self.hwnd or not self.pid:
            return False
        pid = wintypes.DWORD()
        _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return pid.value == self.pid

    def ensure_foreground(self, hwnd: int) -> bool:
        if not self.owns_window(hwnd):
            return False
        if _user32.IsIconic(hwnd):
            _user32.ShowWindow(hwnd, _SW_RESTORE)
            time.sleep(0.15)
        if self.is_foreground(hwnd):
            return True
        if not self.owns_window(hwnd) or not _user32.SetForegroundWindow(hwnd):
            return False
        time.sleep(0.08)
        return self.is_foreground(hwnd)

    def is_foreground(self, hwnd: int) -> bool:
        """Test focus without restoring or activating any window."""
        return bool(self.owns_window(hwnd) and _user32.GetForegroundWindow() == hwnd and not _user32.IsIconic(hwnd))

    def require_foreground(self, hwnd=None, *, pointer=False):
        window = self.hwnd if hwnd is None else hwnd
        if not self.is_foreground(window):
            raise Suspended("game window lost focus")
        if pointer:
            at = wintypes.POINT()
            if not _user32.GetCursorPos(ctypes.byref(at)):
                raise Suspended("cursor unavailable")
            if not self.covers_point(window, (at.x, at.y)):
                raise Suspended("pointer is outside the game")

    def covers_point(self, window, position):
        target = _user32.WindowFromPoint(wintypes.POINT(*position))
        return bool(target and (target == window or _user32.GetAncestor(target, 2) == window))

    def input_available(self) -> bool:
        """False while Windows refuses cursor access (locked or disconnected desktop, sometimes a passing RDP glitch)."""
        return bool(_user32.GetCursorPos(ctypes.byref(wintypes.POINT())))

    def cursor_position(self):
        pt = wintypes.POINT()
        if not _user32.GetCursorPos(ctypes.byref(pt)):
            raise Suspended("cursor unavailable")
        return pt.x, pt.y

    def pointer_sample(self):
        """Desktop input age also catches motion that ended at the same pixel."""
        info = _LASTINPUTINFO(ctypes.sizeof(_LASTINPUTINFO), 0)
        if not _user32.GetLastInputInfo(ctypes.byref(info)):
            raise Suspended("input timestamp unavailable")
        elapsed = (_ticks() - info.dwTime) & 0xffffffff
        pressed = any(_user32.GetAsyncKeyState(k) & 0x8000 for k in (1, 2, 4, 5, 6))
        return self.cursor_position(), info.dwTime, elapsed if elapsed < 0x80000000 else 0, pressed

    def move_to(self, wx: int, wy: int) -> None:
        self.require_foreground()
        if not _user32.SetCursorPos(int(wx), int(wy)):
            raise Suspended("cursor movement was blocked")

    @staticmethod
    def send(event):
        if _user32.SendInput(1, ctypes.byref(event), ctypes.sizeof(_INPUT)) != 1:
            raise OSError("Windows did not accept the input event")

    def _click(self, press, release, hold_sec, check=None):
        down = _INPUT(type=0, mi=_MOUSEINPUT(0, 0, 0, press, 0, 0))
        up = _INPUT(type=0, mi=_MOUSEINPUT(0, 0, 0, release, 0, 0))
        if check:
            check()
        self.require_foreground(pointer=True)
        self.send(down)
        try:
            time.sleep(hold_sec)
        finally:
            self.send(up)

    def left_click(self, hold_sec: float = 0.05, *, check=None) -> None:
        self._click(_MOUSEEVENTF_LEFTDOWN, _MOUSEEVENTF_LEFTUP, hold_sec, check)

    def right_click(self, hold_sec: float = 0.05) -> None:
        self._click(_MOUSEEVENTF_RIGHTDOWN, _MOUSEEVENTF_RIGHTUP, hold_sec)

    def wheel(self, wx: int, wy: int, delta: int, steps: int = 1, step_delay: float = 0.04, *, check=None) -> None:
        self.move_to(wx, wy)
        time.sleep(0.03)
        wheel_amount = (int(delta) * 120) & 0xFFFFFFFF
        n = max(1, int(steps))
        for i in range(n):
            inp = _INPUT(type=0, mi=_MOUSEINPUT(0, 0, wheel_amount, _MOUSEEVENTF_WHEEL, 0, 0))
            if check:
                check()
            self.require_foreground(pointer=True)
            self.send(inp)
            if i + 1 < n:
                time.sleep(step_delay)


_POSITIONS = ("atk", "def", "set")


def _build_place_aliases() -> Dict[str, Tuple[int, bool]]:
    """Accepted zone spellings -> (pos_id, is_mine): plain English plus the labels of every catalog."""
    plain = {f"M{i}": i for i in range(5)}
    plain.update({f"S{i}": POS_SZONE_START + i for i in range(5)})
    spellings: List[Tuple[str, Tuple[int, bool]]] = [
        ("EMZLEFT", (POS_EMZ_LEFT, True)),
        ("EMZL", (POS_EMZ_LEFT, True)),
        ("EMZRIGHT", (POS_EMZ_RIGHT, True)),
        ("EMZR", (POS_EMZ_RIGHT, True)),
    ]
    sides = [("{zone}", True), ("MY{zone}", True), ("OPP{zone}", False)]
    fields = ["FIELD", "FZ"]
    for lang in available_languages():
        zone = load_catalog(lang).get("zone", {})
        spellings += [(zone.get("emz_left", ""), (POS_EMZ_LEFT, True)), (zone.get("emz_right", ""), (POS_EMZ_RIGHT, True))]
        sides += [(zone.get("mine", ""), True), (zone.get("opponent", ""), False)]
        fields.append(zone.get("field", ""))
    for pattern, is_mine in sides:
        if "{zone}" in pattern:
            spellings += [(pattern.replace("{zone}", name), (pos, is_mine)) for name, pos in plain.items()]
            spellings += [(pattern.replace("{zone}", name), (POS_FIELD, is_mine)) for name in fields if name]
    aliases: Dict[str, Tuple[int, bool]] = {}
    ambiguous = set()
    for spelling, place in spellings:
        key = "".join(spelling.split()).upper()
        if key and aliases.setdefault(key, place) != place:
            ambiguous.add(key)
    return {key: place for key, place in aliases.items() if key not in ambiguous}


_PLACE_ALIASES = _build_place_aliases()


def normalize_place(place: str) -> Optional[Tuple[int, bool]]:
    """Turn 'm2' / '我M2' / 'opp M2' / 'EMZ左' into (pos_id, is_mine); None if malformed."""
    return _PLACE_ALIASES.get("".join(str(place).split()).upper())


def _option_place(option: PromptOption) -> Tuple[int, bool]:
    shared = option.pos_id in (POS_EMZ_LEFT, POS_EMZ_RIGHT)
    return option.pos_id, shared or bool(option.meta.get("is_mine", True))


def match_followup(
    prompt: PendingPrompt, place: Optional[Tuple[int, bool]], position: Optional[str]
) -> List[PromptOption]:
    """Options of a SELECT_PLACE / SELECT_STAND prompt that match the pre-given answer."""
    if prompt.kind == "SELECT_PLACE":
        return [o for o in prompt.options if place and _option_place(o) == place]
    out: List[PromptOption] = []
    for o in prompt.options:
        low = (o.match_text or o.label).lower()
        down = "里侧" in low or "face-down" in low or "facedown" in low
        if "守备" in low or "defense" in low or "def" in low.split():
            got = "set" if down else "def"
        elif "攻击" in low or "attack" in low or "atk" in low.split():
            got = "" if down else "atk"
        else:
            got = ""
        if got and got == position:
            out.append(o)
    return out


# Final clicks that may be repeated when the prompt never reacted. Coin / dice / pulldown entries toggle, so
# they are left out. List entries qualify only when a click submits them (no confirm button).
_RETRY_CLICKS = (
    "ListItem[", "ListDecide", "ListClose", "TimingListClose", "HUDCancel", "CancelTarget", "DecisionButton", "DecideConfirm(",
    "Place(", "Stand(", "Confirm(", "OkDialog", "InfoDialogOk", "SelectDecide", "SelStandDecide", "Cmd(", "Phase[",
)
_RETRY_AFTER_SEC = 1.2
_NO_INPUT_MSG = tr("act.no_input")


class MasterDuelActuator:
    """High-level pointer-verified duel action executor."""

    def __init__(self, reader: MasterDuelReader) -> None:
        self.reader = reader
        self.db = reader.db
        self.win = Win32Controller()
        self._picked_cids: set[int] = set()  # cards picked since the last command / activation
        self._last_click: Optional[Tuple[OwnedRef, str, float]] = None  # button, label, time
        self._sent_draw: Optional[Tuple[int, int]] = None

    # ------------------------------------------------------------------
    # Low-level memory + pointer-verified click helpers
    # ------------------------------------------------------------------

    def _ctx(self) -> OwnedContext:
        assert self.reader._ctx is not None
        return self.reader._ctx

    def _get_live_roots(self) -> Tuple[OwnedRef, OwnedRef, OwnedRef, OwnedRef]:
        """Begin a fresh memory snapshot and return (dc, worker, hud, duel_field)."""
        ctx = self._ctx()
        ctx.begin_snapshot()
        dc = ctx.get_class("YgomGame.Duel.DuelClient").try_get("instance")
        if not isinstance(dc, OwnedRef):
            raise RuntimeError(tr("act.no_duel_client"))
        worker = dc.try_get("effectWorker")
        hud = dc.try_get("duelHUD")
        gom = worker.try_get("goManager") if isinstance(worker, OwnedRef) else None
        df = gom.try_get("duelField") if isinstance(gom, OwnedRef) else None
        if not isinstance(worker, OwnedRef) or not isinstance(hud, OwnedRef) or not isinstance(df, OwnedRef):
            raise RuntimeError(tr("act.no_duel_ui"))
        return dc, worker, hud, df

    def _get_pointed_addr(self) -> int:
        ctx = self._ctx()
        ctx.begin_snapshot()
        sm = ctx.get_class("YgomSystem.UI.SelectorManager").try_get("instance")
        if not isinstance(sm, OwnedRef):
            return 0
        pointed = sm.try_get("currentPointedItem")
        return pointed.a if isinstance(pointed, OwnedRef) else 0

    def _unity_to_screen(self, hwnd: int, ux: float, uy: float) -> Tuple[int, int, int, int]:
        ox, oy, cw, ch = self.win.get_client_geometry(hwnd)
        wx = int(round(ox + ux))
        wy = int(round(oy + (ch - 1 - uy)))
        return wx, wy, cw, ch

    def _click_button(
        self,
        hwnd: int,
        btn: OwnedRef,
        label: str,
        steps: List[str],
        strict_hover: bool = True,
        post_wait: float = 0.25,
        button: str = "left",
        check: Optional[Callable[[], None]] = None,
        hand: Optional[PromptOption] = None,
        card: bool = False,
    ) -> Tuple[bool, str]:
        """Move to btn.viewPoints center, verify SelectorManager.currentPointedItem, then click."""
        if not self.win.input_available():
            if check or hand is not None:
                raise Suspended(_NO_INPUT_MSG)
            return False, _NO_INPUT_MSG
        if not self.win.ensure_foreground(hwnd):
            raise Suspended("game window is not active")
        _, _, cw, ch = self.win.get_client_geometry(hwnd)

        sample = getattr(self, "card_offset", None) if (hand is not None or card) and strict_hover else None
        offset = sample() if sample else None
        hand_hud = self._get_live_roots()[2] if hand is not None else None

        def position():
            if hand is None and offset is None:
                return _vp_center(btn)
            points = _vp_points(btn)
            boxes = _hud_rectangles(hand_hud)
            point = _hand_point(points, cw, ch, boxes)
            if point is None or offset is None:
                return point
            # Reuse the same offset while following an animated button.
            # On a clipped or narrow card only a proven interior pixel is valid.
            x, y = round(point[0]), round(point[1])
            if (_inside_card(points, cw, ch, x + offset[0], y + offset[1])
                    and not _covered(boxes, x + offset[0], y + offset[1])):
                return x + offset[0], y + offset[1]
            return (x, y) if _inside_card(points, cw, ch, x, y) else None

        center = position()
        # Brief wait if the button is currently sliding in via UI tween animation
        if center is None or not (0 <= center[0] <= cw and 0 <= center[1] <= ch):
            anim_deadline = time.monotonic() + 0.85
            while time.monotonic() < anim_deadline:
                time.sleep(0.08)
                try:
                    self._ctx().begin_snapshot()
                    c2 = position()
                    if c2 is not None and 0 <= c2[0] <= cw and 0 <= c2[1] <= ch:
                        center = c2
                        break
                except Exception:
                    break

        if center is None:
            return False, tr("act.button_no_position", label=label)

        ux, uy = center
        wx, wy, cw, ch = self._unity_to_screen(hwnd, ux, uy)
        if not (0 <= ux <= cw and 0 <= uy <= ch):
            return False, tr("act.button_off_screen", label=label, ux=ux, uy=uy, cw=cw, ch=ch)

        # Try exact center first, then tiny micro-offsets in case of edge raycast overlap
        # (0, 0) again at the end: a passing overlay may have covered the button the first time
        offsets = [(0, 0)] if hand is not None or offset is not None else [(0, 0), (4, 0), (-4, 0), (0, -4), (0, 4), (0, 0)]
        matched = False
        pointed = 0
        used_xy = (wx, wy)
        follow_until = time.monotonic() + 1.5
        for dx, dy in offsets:
            tx, ty = wx + dx, wy + dy
            self.win.move_to(tx, ty)
            deadline = time.monotonic() + (0.28 if (dx, dy) == (0, 0) else 0.14)
            while time.monotonic() < deadline:
                time.sleep(0.04)
                pointed = self._get_pointed_addr()
                # Popups slide in: follow the button and only click once it has stopped moving
                now_c = position()
                if now_c is not None and 0 <= now_c[0] <= cw and 0 <= now_c[1] <= ch:
                    nx, ny, _, _ = self._unity_to_screen(hwnd, *now_c)
                    if abs(nx - wx) > 2 or abs(ny - wy) > 2:
                        wx, wy = nx, ny
                        tx, ty = wx + dx, wy + dy
                        self.win.move_to(tx, ty)
                        deadline = min(time.monotonic() + 0.28, follow_until)
                        continue
                if pointed == btn.a:
                    matched = True
                    used_xy = (tx, ty)
                    break
            if matched:
                break

        if not matched and strict_hover:
            return (
                False,
                tr("act.hover_miss", label=label, a=hex(btn.a), pointed=hex(pointed) if pointed else 'None', wx=wx, wy=wy),
            )

        if button == "right":
            self.win.right_click()
            act_name = "rclick"
        elif check or hand is not None or offset is not None:
            def still_targeted():
                if check:
                    check()
                current_hud = self._check_hand_card(hand, btn) if hand is not None else None
                if self._get_pointed_addr() != btn.a:
                    raise RuntimeError(tr("act.prompt_changed"))
                if hand is not None or offset is not None:
                    left, top, width, height = self.win.get_client_geometry(hwnd)
                    px, py = self.win.cursor_position()
                    x, y = px - left, height - 1 - (py - top)
                    if (not _inside_card(_vp_points(btn), width, height, x, y)
                            or _covered(_hud_rectangles(current_hud), x, y)):
                        raise Suspended(tr("act.prompt_changed"))
            self.win.left_click(check=still_targeted)
            act_name = "click"
        else:
            self.win.left_click()
            act_name = "click"
        self._last_click = None if check or hand is not None or offset is not None else (btn, label, time.monotonic())
        steps.append(
            f"{act_name}[{label}]@{used_xy[0]},{used_xy[1]}(hover={'ok' if matched else 'unverified'})"
        )
        # Start watching at once after a final click, so that a closing prompt is seen even if an identical one follows
        if label.startswith(_RETRY_CLICKS) and not label.startswith(("ListItem[", "DecideConfirm(")):
            post_wait = min(post_wait, 0.05)
        if post_wait > 0:
            time.sleep(post_wait)
        return True, ""

    def _reclick_if_lost(self, hwnd: int, steps: List[str]) -> bool:
        """Repeat the last click if its button is still there. The caller has checked that the prompt never moved."""
        if self._last_click is None:
            return False
        btn, label, at = self._last_click
        if not label.startswith(_RETRY_CLICKS) or time.monotonic() - at < _RETRY_AFTER_SEC:
            return False
        _, worker, hud, _ = self._get_live_roots()
        csl = hud.try_get("cardSelectionList")
        # inputAvailable is always False, and a command stays "submitted", while a list or dialog is up:
        # both only say something about clicks made on the free board
        if label.startswith(("Cmd(", "Phase[")) and (
            not bool(worker.try_get("inputAvailable", False)) or self._command_submitted()
        ):
            return False
        # An empty selection could confirm a second, identical list; a ticked entry would be unticked
        if label.startswith("ListDecide(0)"):
            return False
        if label.startswith("ListItem[") and (
            not isinstance(csl, OwnedRef) or bool(csl.try_get("m_UseDecideButton", False))
        ):
            return False
        if label.startswith("List") and (not isinstance(csl, OwnedRef) or bool(csl.try_get("m_Closing", False))):
            return False
        if (
            bool(worker.try_get("inputBlockActivated", False))
            or not self.reader._component_is_active(btn)
            or not bool(btn.try_get("_interactable", True))
        ):
            return False
        # Strict hover: a button that has closed or is covered is never clicked
        n = len(steps)
        ok, _ = self._click_button(hwnd, btn, label, steps, post_wait=0.1)
        if ok:
            steps[n] = tr("act.reclick", step=steps[n])
        return ok

    def _right_click_cancel(self, hwnd: int, steps: List[str], label: str = "right_cancel") -> None:
        if not self.win.ensure_foreground(hwnd):
            raise Suspended("game window is not active")
        ox, oy, cw, ch = self.win.get_client_geometry(hwnd)
        # Move to neutral upper-left area before right-clicking
        self.win.move_to(ox + int(cw * 0.18), oy + int(ch * 0.5))
        time.sleep(0.06)
        self.win.right_click()
        self._last_click = None
        steps.append(f"right_click[{label}]")
        time.sleep(0.25)

    def _find_zone_button(self, df: OwnedRef, is_mine: bool, pos_id: int) -> Optional[OwnedRef]:
        want_loc = 0 if is_mine else 1
        sil = df.try_get("selectionItemList")
        items = sil.as_list(64) if isinstance(sil, OwnedRef) else []
        for it in items:
            if not isinstance(it, OwnedRef):
                continue
            if it.try_get("location") == want_loc and it.try_get("position") == pos_id:
                blist_ref = it.try_get("item")
                blist = blist_ref.as_list(8) if isinstance(blist_ref, OwnedRef) else []
                for b in blist:
                    btn = _extract_selection_button(b)
                    if btn is not None and _vp_center(btn) is not None:
                        return btn
                if blist:
                    return _extract_selection_button(blist[0])
        return None

    def _find_hand_button(self, dc: OwnedRef, df: OwnedRef, slot_index: int) -> Optional[OwnedRef]:
        hcm = dc.try_get("handCardManager")
        nhl_ref = hcm.try_get("nearHandInfoList") if isinstance(hcm, OwnedRef) else None
        nhl = nhl_ref.as_list(64) if isinstance(nhl_ref, OwnedRef) else []
        if not (0 <= slot_index < len(nhl)):
            return None
        info = nhl[slot_index]
        view_idx = info.try_get("m_ViewIndex") if isinstance(info, OwnedRef) else None
        if not isinstance(view_idx, int):
            return None
        nhp = df.try_get("nearHandPlace")
        hitems_ref = nhp.try_get("selectionItems") if isinstance(nhp, OwnedRef) else None
        hitems = hitems_ref.as_list(64) if isinstance(hitems_ref, OwnedRef) else []
        if not (0 <= view_idx < len(hitems)):
            return None
        return _extract_selection_button(hitems[view_idx])

    def _find_card_button(
        self, dc: OwnedRef, df: OwnedRef, pos_id: int, slot_index: int, is_mine: bool
    ) -> Optional[OwnedRef]:
        if is_mine and pos_id == POS_HAND:
            return self._find_hand_button(dc, df, slot_index)
        return self._find_zone_button(df, is_mine=is_mine, pos_id=pos_id)

    def _check_hand_card(self, opt, button):
        """The fan can move while hovered. Require the original slot, card and live button."""
        snap = self.reader.read_snapshot()
        cards = [c for c in snap.boards[0].hand if c.index == opt.slot_index]
        if (not snap.in_duel or snap.duel_over or len(cards) != 1 or opt.uid <= 0 or opt.cid <= 0
                or (cards[0].uid, cards[0].cid) != (opt.uid, opt.cid)):
            raise RuntimeError(tr("act.prompt_changed"))
        dc, _, hud, df = self._get_live_roots()
        if getattr(self._find_hand_button(dc, df, opt.slot_index), "a", None) != button.a:
            raise RuntimeError(tr("act.prompt_changed"))
        return hud

    def _wait_input_ready(self, timeout_sec: float = 4.0) -> None:
        deadline = time.monotonic() + timeout_sec
        while time.monotonic() < deadline:
            try:
                _, worker, hud, _ = self._get_live_roots()
                cur_view = worker.try_get("currentViewType", 0)
                if cur_view in (26, 55, 56):
                    return
                draw_op = worker.try_get("drawOperation")
                if isinstance(draw_op, OwnedRef) and not bool(draw_op.try_get("finished", True)):
                    return
                csl = hud.try_get("cardSelectionList")
                if self.reader._is_csl_visible(csl):
                    return
                for dname in ("confirmDialog", "selectDialog", "okDialog", "infoDialog", "pullDownDialog", "diceDialog", "coinDialog"):
                    dobj = worker.try_get(dname)
                    if isinstance(dobj, OwnedRef) and bool(dobj.try_get("isShowing", False)):
                        return
                avail = bool(worker.try_get("inputAvailable", True))
                blocked = bool(worker.try_get("inputBlockActivated", False))
                busy_ref = worker.try_get("busyEffectList")
                busy_cnt = len(busy_ref.as_list(16)) if isinstance(busy_ref, OwnedRef) else 0
                if avail and not blocked and busy_cnt == 0:
                    return
            except Exception:
                return
            time.sleep(0.08)

    def _exit_field_viewing_if_needed(self, hwnd: int, steps: List[str]) -> None:
        """If a dialog or CardSelectionList is accidentally in fieldViewing mode, exit it."""
        try:
            _, worker, hud, _ = self._get_live_roots()
            fv = bool(worker.try_get("fieldViewing", False))
            csl = hud.try_get("cardSelectionList")
            csl_fv = isinstance(csl, OwnedRef) and bool(csl.try_get("m_FieldViewing", False))
            dlg_fv = False
            for dname in ("confirmDialog", "selectDialog", "okDialog", "infoDialog", "pullDownDialog", "diceDialog", "coinDialog"):
                dobj = worker.try_get(dname)
                if isinstance(dobj, OwnedRef) and bool(dobj.try_get("isShowing", False)) and bool(dobj.try_get("fieldViewing", False)):
                    dlg_fv = True
                    break
            if fv or csl_fv or dlg_fv:
                self._right_click_cancel(hwnd, steps, "exit_field_viewing")
                time.sleep(0.25)
        except Exception:
            pass

    def _draw_request(self) -> Optional[Tuple[int, int, int]]:
        """The local draw operation, its pending phase and its screen button."""
        _, worker, _, _ = self._get_live_roots()
        op = worker.try_get("drawOperation")
        if not isinstance(op, OwnedRef):
            return None
        finished = op.try_get("finished")
        if finished is None:
            return None
        if finished:
            if self._sent_draw and self._sent_draw[0] == op.a:
                self._sent_draw = None
            return None
        phase = op.try_get("phase", -1)
        if (op.try_get("step") != 4 or phase not in (1, 6)
                or op.try_get("isScreenOperated", True) or self._sent_draw == (op.a, phase)):
            return None
        selector = op.try_get("screenSelector")
        items = selector.try_get("items") if isinstance(selector, OwnedRef) else None
        buttons = items.as_list(8) if isinstance(items, OwnedRef) else []
        if buttons and isinstance(buttons[0], OwnedRef) and buttons[0].a:
            return op.a, phase, buttons[0].a
        return None

    def _draw_wait_phase(self) -> Optional[int]:
        request = self._draw_request()
        return request[1] if request else None

    def _exec_draw(self, hwnd: int, steps: List[str]) -> Tuple[bool, str]:
        """One foreground input per observed phase. Phase 6 moves the card into hand."""
        request = self._draw_request()
        if (not request or not hwnd or not self.win.input_available() or not self.win.is_foreground(hwnd)
                or not self.win.ensure_foreground(hwnd)):
            return False, tr("act.draw_not_ready")
        ox, oy, cw, ch = self.win.get_client_geometry(hwnd)
        if cw <= 0 or ch <= 0:
            return False, tr("act.draw_not_ready")
        cx, cy = ox + cw // 2, oy + ch // 2
        self.win.move_to(cx, cy)
        if (self._get_pointed_addr() != request[2] or self._draw_request() != request
                or self.win.get_client_geometry(hwnd) != (ox, oy, cw, ch)
                or not self.win.is_foreground(hwnd)):
            return False, tr("act.draw_not_ready")
        self.win.left_click()
        self._sent_draw = request[:2]
        steps.append(f"click[DrawFullScreen:{request[1]}]@{cx},{cy}(hover=ok)")
        return True, ""

    def _command_submitted(self) -> bool:
        """True while a chosen card command awaits the engine; the main/battle board is still the old one."""
        _, worker, _, _ = self._get_live_roots()
        op = worker.try_get("commandOperation")
        return (
            isinstance(op, OwnedRef)
            and not bool(op.try_get("activate", False))
            and bool(op.try_get("decideCommand", False))
        )

    def _exec_phase_change(self, hwnd: int, target_phase: int, steps: List[str]) -> Tuple[bool, str]:
        _, worker, hud, _ = self._get_live_roots()
        ps = worker.try_get("phaseSelect")
        pbtn = ps.try_get("m_Button") if isinstance(ps, OwnedRef) else None
        if not isinstance(pbtn, OwnedRef):
            return False, tr("act.no_phase_button")

        ok, err = self._click_button(hwnd, pbtn, "PhaseSelect3D", steps, post_wait=0.05)
        open_err = err  # the window may still be open from an earlier attempt and cover this button

        # Wait for PhaseSelectWindow buttons to become visible in screen bounds
        ox, oy, cw, ch = self.win.get_client_geometry(hwnd)
        target_btn: Optional[OwnedRef] = None
        deadline = time.monotonic() + (2.0 if ok else 0.2)
        reclick_at = time.monotonic() + 1.0 if ok else float("inf")
        while time.monotonic() < deadline:
            _, _, hud, _ = self._get_live_roots()
            pw = hud.try_get("phaseWindow")
            # A closed window parks its buttons at the bottom edge, still on screen: check the window itself
            shown = isinstance(pw, OwnedRef) and self.reader._component_is_active(pw)
            bp_ref = pw.try_get("m_ButtonPhases") if shown else None
            bp_arr = bp_ref.as_array(8) if isinstance(bp_ref, OwnedRef) else []
            if 0 <= target_phase < len(bp_arr) and isinstance(bp_arr[target_phase], OwnedRef):
                cand = bp_arr[target_phase]
                c = _vp_center(cand)
                if c is not None and 0 < c[0] < cw and 0 < c[1] < ch:
                    target_btn = cand
                    break
            if time.monotonic() >= reclick_at:
                reclick_at = float("inf")
                if self._click_button(hwnd, pbtn, tr("act.reclick", step="PhaseSelect3D"), steps, post_wait=0.05)[0]:
                    deadline = time.monotonic() + 2.0
            time.sleep(0.08)

        if target_btn is None:
            return False, open_err or tr("act.phase_not_visible", target_phase=target_phase)

        return self._click_button(hwnd, target_btn, f"Phase[{target_phase}]", steps, post_wait=0.1)

    def _exec_card_command(self, hwnd: int, opt: PromptOption, steps: List[str], *, retry: bool = True,
                           attack_check=None) -> Tuple[bool, str]:
        cmd_bit_name = str(opt.meta.get("cmd_bit", ""))
        cmd_val = CMD_BITS.index(cmd_bit_name) if cmd_bit_name in CMD_BITS else -1
        is_mine = bool(opt.meta.get("is_mine", True))

        def check_attack(button, popup=None):
            snapshot = self.reader.read_snapshot()
            if not snapshot.in_duel or snapshot.duel_over or attack_check(snapshot):
                raise RuntimeError(tr("act.prompt_changed"))
            client, busy, _, board = self._get_live_roots()
            op = busy.try_get("commandOperation")
            menu = op.try_get("cardCommand") if isinstance(op, OwnedRef) else None
            opened = isinstance(menu, OwnedRef) and menu.try_get("opening", False)
            if popup is None:
                target = self._find_card_button(client, board, pos_id=opt.pos_id, slot_index=0, is_mine=True)
                if opened or getattr(target, "a", None) != button.a:
                    raise RuntimeError(tr("act.prompt_changed"))
                return
            if not opened or menu.a != popup or menu.try_get("cmdPosition") != opt.pos_id:
                raise RuntimeError(tr("act.prompt_changed"))
            count, buttons = menu.try_get("cmdMax"), menu.try_get("buttons")
            if type(count) is not int or not 0 < count <= 8 or not isinstance(buttons, OwnedRef):
                raise RuntimeError(tr("act.prompt_changed"))
            items = buttons.as_array(8)[:count]
            if len(items) != count or not all(isinstance(c, OwnedRef) and type(c.try_get("command")) is int for c in items):
                raise RuntimeError(tr("act.prompt_changed"))
            active = [getattr(c.try_get("button"), "a", None) for c in items if c.try_get("command") == cmd_val]
            if active != [button.a]:
                raise RuntimeError(tr("act.prompt_changed"))

        dc, worker, _, df = self._get_live_roots()

        # Close stale CardCommand popup if open for another card
        co = worker.try_get("commandOperation")
        cc = co.try_get("cardCommand") if isinstance(co, OwnedRef) else None
        if isinstance(cc, OwnedRef) and bool(cc.try_get("opening", False)):
            cc_pos = cc.try_get("cmdPosition")
            cc_idx = cc.try_get("cmdIndex")
            if not (cc_pos == opt.pos_id and (opt.pos_id != POS_HAND or cc_idx == opt.slot_index)):
                if attack_check:
                    return False, tr("act.prompt_changed")
                self._right_click_cancel(hwnd, steps, "close_stale_menu")
                dc, worker, _, df = self._get_live_roots()
                co = worker.try_get("commandOperation")
                cc = co.try_get("cardCommand") if isinstance(co, OwnedRef) else None

        # If menu is not already open for this card, click the card / zone first
        already_open = (
            isinstance(cc, OwnedRef)
            and bool(cc.try_get("opening", False))
            and cc.try_get("cmdPosition") == opt.pos_id
            and (opt.pos_id != POS_HAND or cc.try_get("cmdIndex") == opt.slot_index)
        )
        card_btn: Optional[OwnedRef] = None
        if not already_open:
            pos_id = POS_DECK if opt.action_type == "draw" else opt.pos_id
            btn = self._find_card_button(dc, df, pos_id=pos_id, slot_index=opt.slot_index, is_mine=is_mine)
            if btn is None:
                return False, tr("act.no_card_button", pos_id=pos_id, slot_index=opt.slot_index, is_mine=is_mine)
            hand = opt if pos_id == POS_HAND and is_mine else None
            ok, err = self._click_button(hwnd, btn, f"Card({opt.label})", steps, post_wait=0.05, hand=hand, card=True,
                                         check=(lambda: check_attack(btn)) if attack_check else None)
            if not ok:
                return False, err

            # Draw phase or direct single-action click may immediately advance without CardCommand popup
            if opt.action_type == "draw":
                return True, ""
            card_btn = btn if hand is None else None

        # Wait for CardCommand popup to open (or state to transition into SELECT_LIST / SELECT_PLACE)
        cmd_btn: Optional[OwnedRef] = None
        deadline = time.monotonic() + 1.8
        reclick_at = time.monotonic() + 1.0
        while time.monotonic() < deadline:
            _, worker, hud, _ = self._get_live_roots()
            co = worker.try_get("commandOperation")
            cc = co.try_get("cardCommand") if isinstance(co, OwnedRef) else None
            if isinstance(cc, OwnedRef) and bool(cc.try_get("opening", False)):
                if attack_check and cc.try_get("cmdPosition") != opt.pos_id:
                    return False, tr("act.prompt_changed")
                cmax = cc.try_get("cmdMax", 0)
                cmax = cmax if isinstance(cmax, int) and cmax > 0 else 5
                btns_ref = cc.try_get("buttons")
                btns = btns_ref.as_array(8) if isinstance(btns_ref, OwnedRef) else []
                for cb in btns[:cmax]:
                    if not isinstance(cb, OwnedRef):
                        continue
                    if cb.try_get("command") == cmd_val:
                        cand = cb.try_get("button")
                        if isinstance(cand, OwnedRef) and _vp_center(cand) is not None:
                            cmd_btn = cand
                            break
                if cmd_btn is not None:
                    break
            # Check if clicking a pile (Extra/Grave/Removed) opened CardSelectionList directly
            csl = hud.try_get("cardSelectionList")
            if self.reader._is_csl_visible(csl):
                if attack_check:
                    return False, tr("act.prompt_changed")
                steps.append("opened_selection_list_directly")
                return True, ""
            if retry and not attack_check and card_btn is not None and time.monotonic() >= reclick_at:
                if (
                    not (isinstance(cc, OwnedRef) and bool(cc.try_get("opening", False)))
                    and bool(worker.try_get("inputAvailable", False))
                    and self._click_button(hwnd, card_btn, tr("act.reclick", step=f"Card({opt.label})"), steps,
                                           post_wait=0.05, hand=hand, card=True)[0]
                ):
                    deadline = time.monotonic() + 1.8
                card_btn = None
            time.sleep(0.08)

        if cmd_btn is None:
            return False, tr("act.no_command_button", cmd_bit_name=cmd_bit_name)

        return self._click_button(hwnd, cmd_btn, f"Cmd({cmd_bit_name})", steps, post_wait=0.1,
                                  check=(lambda: check_attack(cmd_btn, cc.a)) if attack_check else None)

    def _exec_select_place(self, hwnd: int, opt: PromptOption, steps: List[str], sequence_check=None) -> Tuple[bool, str]:
        _, _, _, df = self._get_live_roots()
        is_mine = bool(opt.meta.get("is_mine", True))
        btn = self._find_zone_button(df, is_mine=is_mine, pos_id=opt.pos_id)
        if btn is None:
            return False, tr("act.no_zone_button", pos_id=opt.pos_id, is_mine=is_mine)
        def still_valid():
            reason = sequence_check(self.reader.read_snapshot())
            if reason:
                raise Suspended(reason)
            field = self._get_live_roots()[3]
            current = self._find_zone_button(field, is_mine=is_mine, pos_id=opt.pos_id)
            if current is None or current.a != btn.a:
                raise Suspended(tr("act.prompt_changed"))

        return self._click_button(hwnd, btn, f"Place({opt.label})", steps, post_wait=0.1,
                                  check=still_valid if sequence_check else None)

    def _exec_select_stand(self, hwnd: int, opt: PromptOption, steps: List[str]) -> Tuple[bool, str]:
        _, worker, _, _ = self._get_live_roots()
        stand_op = worker.try_get("selectStandOperation")
        cce = stand_op.try_get("cardCommandEx") if isinstance(stand_op, OwnedRef) else None
        if not isinstance(cce, OwnedRef) or not bool(cce.try_get("opening", False)):
            return False, tr("act.position_dialog_closed")
        bi = int(opt.meta.get("stand_btn_idx", opt.index))
        btns_ref = cce.try_get("buttons")
        btns = btns_ref.as_array(8) if isinstance(btns_ref, OwnedRef) else []
        if not (0 <= bi < len(btns)) or not isinstance(btns[bi], OwnedRef):
            return False, tr("act.position_out_of_range", bi=bi)
        btn = btns[bi].try_get("button")
        if not isinstance(btn, OwnedRef):
            return False, tr("act.position_invalid", bi=bi)
        return self._click_button(hwnd, btn, f"Stand({opt.label})", steps, post_wait=0.1)

    def _check_target_button(self, opt, button, check, *, popup=None):
        """Validate the actual control again after moving to the button."""
        snap = self.reader.read_snapshot()
        if not snap.in_duel or snap.duel_over or check(snap):
            raise Suspended(tr("act.prompt_changed"))
        dc, worker, _, field = self._get_live_roots()
        op = worker.try_get("decideOperation")
        menu = op.try_get("cardCommand") if isinstance(op, OwnedRef) else None
        opened = isinstance(menu, OwnedRef) and bool(menu.try_get("opening", False))
        if worker.try_get("currentActType") != snap.current_act_type or snap.current_act_type not in (8,9):
            raise Suspended(tr("act.prompt_changed"))
        mine = opt.meta["is_mine"]
        if popup is None:
            live = self._find_card_button(dc,field,pos_id=opt.pos_id,slot_index=opt.slot_index,is_mine=mine)
            if opened or getattr(live,"a",None) != button.a:
                raise Suspended(tr("act.prompt_changed"))
            return
        player = snap.my_team if mine else 1-snap.my_team
        address = player,opt.pos_id,opt.slot_index
        if (not opened or menu.a != popup
                or tuple(op.try_get(k) for k in ("player","position","index")) != address
                or tuple(menu.try_get(k) for k in ("cmdPlayer","cmdPosition","cmdIndex")) != address):
            raise Suspended(tr("act.prompt_changed"))
        card = op.try_get("targetCard")
        if not isinstance(card,OwnedRef) or card.try_get("uniqueId") != opt.uid:
            raise Suspended(tr("act.prompt_changed"))
        count, buttons = menu.try_get("cmdMax"), menu.try_get("buttons")
        if type(count) is not int or not 0 < count <= 8 or not isinstance(buttons,OwnedRef):
            raise Suspended(tr("act.prompt_changed"))
        items = buttons.as_array(8)[:count]
        if len(items) != count or any(not isinstance(c,OwnedRef) or type(c.try_get("command")) is not int for c in items):
            raise Suspended(tr("act.prompt_changed"))
        controls = [getattr(c.try_get("button"),"a",None) for c in items if c.try_get("command") == CMD_BITS.index("Decide")]
        if controls != [button.a]:
            raise Suspended(tr("act.prompt_changed"))

    def _exec_select_target_one(self, hwnd: int, opt: PromptOption, steps: List[str], *, retry: bool = True,
                                target_check=None) -> Tuple[bool, str]:
        dc, worker, hud, df = self._get_live_roots()
        if opt.action_type == "cancel":
            cbtn = hud.try_get("cancelButton")
            if isinstance(cbtn, OwnedRef) and _vp_center(cbtn) is not None:
                return self._click_button(hwnd, cbtn, "CancelTarget", steps, post_wait=0.3)
            self._right_click_cancel(hwnd, steps, "cancel_target")
            return True, ""

        if opt.action_type == "confirm":
            dbtn = hud.try_get("decisionButton")
            if isinstance(dbtn, OwnedRef):
                c = _vp_center(dbtn)
                _, _, cw, ch = self.win.get_client_geometry(hwnd)
                if c is not None and 0 < c[0] < cw and 0 < c[1] < ch:
                    return self._click_button(hwnd, dbtn, "DecisionButton", steps, strict_hover=False, post_wait=0.1)
            return False, tr("act.confirm_unavailable")

        is_mine = bool(opt.meta.get("is_mine", True))
        # Close stale DecideOperation popup if already open for a different card
        dop = worker.try_get("decideOperation")
        dcc = dop.try_get("cardCommand") if isinstance(dop, OwnedRef) else None
        if isinstance(dcc, OwnedRef) and bool(dcc.try_get("opening", False)):
            dpos = dop.try_get("position")
            didx = dop.try_get("index")
            if not (dpos == opt.pos_id and (opt.pos_id != POS_HAND or didx == opt.slot_index)):
                if target_check:
                    return False, tr("act.prompt_changed")
                self._right_click_cancel(hwnd, steps, "close_stale_decide")
                dc, worker, hud, df = self._get_live_roots()
                dop = worker.try_get("decideOperation")
                dcc = dop.try_get("cardCommand") if isinstance(dop, OwnedRef) else None

        already_open = (
            isinstance(dcc, OwnedRef)
            and bool(dcc.try_get("opening", False))
            and dop.try_get("position") == opt.pos_id
            and (opt.pos_id != POS_HAND or dop.try_get("index") == opt.slot_index)
        )
        target_btn: Optional[OwnedRef] = None
        if not already_open:
            btn = self._find_card_button(dc, df, pos_id=opt.pos_id, slot_index=opt.slot_index, is_mine=is_mine)
            if btn is None:
                return False, tr("act.no_target_button", pos_id=opt.pos_id, slot_index=opt.slot_index, is_mine=is_mine)
            hand = opt if opt.pos_id == POS_HAND and is_mine else None
            verify = (lambda: self._check_target_button(opt,btn,target_check)) if target_check else None
            ok, err = self._click_button(hwnd, btn, f"Target({opt.label})", steps, post_wait=0.05,
                                         hand=hand, card=True, check=verify)
            if not ok:
                return False, err
            target_btn = btn if hand is None else None

        # Wait briefly for DecideOperation.cardCommand popup ("确认" cmd=12) and click it!
        confirm_btn: Optional[OwnedRef] = None
        deadline = time.monotonic() + 1.0
        while time.monotonic() < deadline:
            _, worker, _, _ = self._get_live_roots()
            dop = worker.try_get("decideOperation")
            dcc = dop.try_get("cardCommand") if isinstance(dop, OwnedRef) else None
            if isinstance(dcc, OwnedRef) and bool(dcc.try_get("opening", False)):
                cmax = dcc.try_get("cmdMax", 1)
                cmax = cmax if isinstance(cmax, int) and cmax > 0 else 1
                btns_ref = dcc.try_get("buttons")
                btns = btns_ref.as_array(8) if isinstance(btns_ref, OwnedRef) else []
                for cb in btns[:cmax]:
                    if not isinstance(cb, OwnedRef):
                        continue
                    if target_check and cb.try_get("command") != CMD_BITS.index("Decide"):
                        continue
                    cand = cb.try_get("button")
                    if isinstance(cand, OwnedRef) and _vp_center(cand) is not None:
                        confirm_btn = cand
                        break
                if confirm_btn is not None:
                    break
            # Stop waiting if selection already moved on (act left 8/9)
            cur_act = worker.try_get("currentActType", 0)
            if cur_act not in (8, 9):
                break
            # The popup always follows a click on a target, so none at all means the click was lost
            if retry and target_btn is not None and time.monotonic() > deadline - 0.2:
                if (
                    not (isinstance(dcc, OwnedRef) and bool(dcc.try_get("opening", False)))
                    and not bool(worker.try_get("inputBlockActivated", False))
                    and self._click_button(hwnd, target_btn, tr("act.reclick", step=f"Target({opt.label})"), steps,
                                           post_wait=0.05, hand=hand, card=True)[0]
                ):
                    deadline = time.monotonic() + 1.0
                target_btn = None
            time.sleep(0.06)

        if confirm_btn is not None:
            verify = (lambda: self._check_target_button(opt,confirm_btn,target_check,popup=dcc.a)) if target_check else None
            ok, err = self._click_button(hwnd, confirm_btn, f"DecideConfirm({opt.label})", steps,
                                         post_wait=0.35, check=verify)
            if not ok:
                return False, err
            # A lost confirm would silently drop this card from a multi-card selection
            for _ in range(20):
                _, worker, _, _ = self._get_live_roots()
                dop = worker.try_get("decideOperation")
                dcc = dop.try_get("cardCommand") if isinstance(dop, OwnedRef) else None
                if (
                    not isinstance(dcc, OwnedRef)
                    or not bool(dcc.try_get("opening", False))
                    or dop.try_get("position") != opt.pos_id
                    or worker.try_get("currentActType", 0) not in (8, 9)
                ):
                    break
                if retry and self._reclick_if_lost(hwnd, steps):
                    break
                time.sleep(0.08)
        return True, ""

    def _has_more_decide_targets(self, exclude_uids: set[int]) -> bool:
        """Return True if any unselected card in Engine.uidBases still has the Decide command bit."""
        try:
            ctx = self._ctx()
            eng = ctx.get_class("YgomGame.Duel.Engine").try_get("s_instance")
            work, _ = self.reader._get_engine_work(eng)
            ed = work.try_get("currentEngineData") if isinstance(work, OwnedRef) else None
            ub = ed.try_get("uidBases") if isinstance(ed, OwnedRef) else None
            if not isinstance(ub, OwnedRef):
                return False
            cn = ub.class_name()
            if "[" in cn:
                u_items = ub.as_array(400)
            elif "List" in cn:
                u_items = ub.as_list(400)
            else:
                u_items = list(ub.as_dict(400).values())
            decide_mask = 1 << 12  # CMD_BITS[12] == "Decide"
            for u in u_items:
                if not isinstance(u, OwnedRef):
                    continue
                wuid = u.try_get("wUid", 0)
                if not isinstance(wuid, int) or wuid <= 0 or wuid in exclude_uids:
                    continue
                ncom = u.try_get("nCom", 0)
                if isinstance(ncom, int) and (ncom & decide_mask):
                    return True
        except Exception:
            return False
        return False

    def _exec_select_target(
        self, hwnd: int, prompt: PendingPrompt, chosen_indices: List[int], steps: List[str], *,
        retry: bool = True, target_check=None
    ) -> Tuple[bool, str]:
        selected_uids: set[int] = set()
        selected_targets = 0
        for opt_idx in chosen_indices:
            if not (0 <= opt_idx < len(prompt.options)):
                return False, tr("act.target_out_of_range", opt_idx=opt_idx, options_count=len(prompt.options) - 1)
            opt = prompt.options[opt_idx]
            if target_check and (len(chosen_indices) != 1 or opt.action_type != "target"):
                return False, tr("act.prompt_changed")
            ok, err = self._exec_select_target_one(hwnd, opt, steps, retry=retry and not target_check,
                                                   target_check=target_check)
            if not ok:
                return False, err
            if opt.action_type in ("cancel", "confirm"):
                return True, ""
            selected_targets += 1
            if opt.uid > 0:
                selected_uids.add(opt.uid)

        if target_check:
            # The selected monster has its own Decide control. A stale
            # generic HUD confirmation cannot prove which UID was picked.
            return True, ""
        # Auto-click hud.decisionButton only when max_select is reached and not in a ritualDialog
        # where additional materials can still be chosen.
        max_sel = prompt.max_select if isinstance(prompt.max_select, int) and prompt.max_select > 0 else 1
        if selected_targets < max_sel:
            return True, ""

        time.sleep(0.1)
        _, worker, hud, _ = self._get_live_roots()
        if worker.try_get("currentActType", 0) not in (8, 9):
            return True, ""

        is_ritual = bool(prompt.raw_data.get("ritual_max"))
        rd = worker.try_get("ritualDialog")
        rd_showing = isinstance(rd, OwnedRef) and bool(rd.try_get("isShowing", False))
        rd_remain = rd.try_get("remainNum", 0) if rd_showing else 0
        if not isinstance(rd_remain, int):
            rd_remain = 0

        if (is_ritual or rd_showing) and (rd_remain > 0 or self._has_more_decide_targets(selected_uids)):
            steps.append("skip_auto_decision(ritual_can_select_more)")
            return True, ""

        dbtn = hud.try_get("decisionButton")
        if isinstance(dbtn, OwnedRef):
            c = _vp_center(dbtn)
            _, _, cw, ch = self.win.get_client_geometry(hwnd)
            if c is not None and 0 < c[0] < cw and 0 < c[1] < ch and bool(dbtn.try_get("_interactable", False)):
                self._click_button(hwnd, dbtn, "DecisionButton", steps, strict_hover=False, post_wait=0.3)
        return True, ""

    def _read_item_table_from_gsv(self, gsv: Any) -> Dict[int, OwnedRef]:
        if not isinstance(gsv, OwnedRef):
            return {}
        tbl = gsv.try_get("m_ItemDataIndexTable")
        if not isinstance(tbl, OwnedRef):
            return {}
        cnt = tbl.try_get("_count", 0)
        entries_ref = tbl.try_get("_entries")
        entries = entries_ref.as_array(cnt) if isinstance(entries_ref, OwnedRef) and isinstance(cnt, int) else []
        out: Dict[int, OwnedRef] = {}
        for e in entries:
            if not isinstance(e, OwnedRef):
                continue
            hc = e.try_get("hashCode")
            if not isinstance(hc, int) or hc < 0:
                continue
            btn = e.try_get("key")
            idx = e.try_get("value")
            if isinstance(btn, OwnedRef) and isinstance(idx, int) and idx >= 0:
                out[idx] = btn
        return out

    def _is_csl_vertical(self, csl: OwnedRef, prompt: Optional[PendingPrompt] = None) -> bool:
        if prompt is not None and bool(prompt.raw_data.get("is_vertical", False)):
            return True
        for fn in ("isVerticalScroll", "m_IsVerticalScroll", "m_IsVertical"):
            v = csl.try_get(fn)
            if isinstance(v, bool) and v:
                return True
        return False

    def _read_list_item_table(self, csl: OwnedRef, prefer_vertical: bool = False) -> Dict[int, OwnedRef]:
        """Return {ui_data_index: SelectionButton} for currently instantiated list items."""
        order = ("m_GsvV", "m_Gsv") if prefer_vertical else ("m_Gsv", "m_GsvV")
        for gname in order:
            out = self._read_item_table_from_gsv(csl.try_get(gname))
            if out:
                return out
        return {}

    def _read_client_lang(self) -> str:
        try:
            ctx = self._ctx()
            cw_cls = ctx.get_class("YgomSystem.Utility.ClientWork")
            sd = cw_cls.try_get("s_data")
            if not isinstance(sd, OwnedRef):
                return ""
            pers = sd.as_dict(200).get("Persistence")
            if isinstance(pers, OwnedRef):
                sysd = pers.as_dict(30).get("System")
                if isinstance(sysd, OwnedRef):
                    lang = sysd.as_dict(50).get("lang")
                    if isinstance(lang, str):
                        return lang
        except Exception:
            pass
        return ""

    @staticmethod
    def _declaration_index(panel, card_id, names=(), data=None):
        """A typed name must be unique. An enumerated name can have several copies."""
        if type(card_id) is not int or card_id <= 0:
            return None
        grouped = panel.try_get("m_GroupedDataList")
        if not isinstance(grouped, OwnedRef):
            return None
        count, items = grouped.try_get("_size"), grouped.try_get("_items")
        if type(count) is not int or not isinstance(items, OwnedRef) or not 0 < count <= items.array_len():
            return None
        entries = grouped.as_list(count)
        if len(entries) != count:
            return None
        # The reader's short preview is not evidence of uniqueness.
        rows = {}
        for item in entries:
            if not isinstance(item, OwnedRef):
                return None
            cid, pos = item.try_get("cardid"), item.try_get("dataindex")
            if type(cid) is not int or cid <= 0 or type(pos) is not int or pos < 0 or pos in rows:
                return None
            rows[pos] = cid
        if not names:
            # A typed search returns the client's display illustration.
            # Only a unique name is selectable, even across artworks.
            prints = _declaration_prints()
            code = prints.get(card_id)
            matches = [pos for pos, cid in rows.items()
                       if cid == card_id or code and prints.get(cid) == code]
            return matches[0] if len(matches) == 1 else None
        # The HUD can show the owned artwork while the engine offers
        # another printing. Bind each displayed row to its own engine
        # index and keep the original number used for the response.
        indices = [item.try_get("listIndexForEngine", -1) for item in entries]
        if any(i != -1 for i in indices):
            if (not isinstance(data, OwnedRef) or len(names) != count
                    or any(type(i) is not int for i in indices) or sorted(indices) != list(range(count))):
                return None
            ids = data.try_get("itemIds")
            if not isinstance(ids, OwnedRef) or ids.array_len() < count:
                return None
            engine = ids.as_array(count)
            if len(engine) != count or any(type(cid) is not int or cid <= 0 for cid in engine):
                return None
            for pos, i in zip(rows, indices):
                if rows[pos] != engine[i]:
                    printed = _declaration_prints()
                    if not printed.get(engine[i]) or printed[engine[i]] != printed.get(rows[pos]):
                        return None
                    rows[pos] = engine[i]
        matches = [pos for pos, cid in rows.items() if cid == card_id]
        return min(matches) if matches and tuple(sorted(rows.values())) == names else None

    def _declaration_panel(self, source, *, typing=False):
        """Bind the window and engine request across changes to the search results."""
        _, worker, hud, _ = self._get_live_roots()
        panel = hud.try_get("cardSelectionList")
        engine = self._ctx().get_class("YgomGame.Duel.Engine").try_get("s_instance")
        work, _ = self.reader._get_engine_work(engine)
        data = work and work.try_get("currentListData")
        if (not source or MasterDuelReader.declaration_source(panel, data) != source
                or (typing or not source[5]) and source[2] not in NAME_SEARCHES
                or worker.try_get("duelOver", False)):
            raise RuntimeError(tr("act.prompt_changed"))
        status = self.reader.declaration_status(worker, panel, data)
        if not MasterDuelReader.declaration_ready(source, status):
            raise RuntimeError(tr("act.prompt_changed"))
        inp = panel.try_any("m_InputFiled", "m_InputField")
        if typing:
            tmp = inp and inp.try_get("m_TMPInputFieldCache")
            if (not isinstance(tmp, OwnedRef) or not tmp.try_get("m_AllowInput", False)
                    or not self.reader._component_is_active(inp, False)):
                raise RuntimeError(tr("act.declare_no_input"))
        return panel, data

    @staticmethod
    def _declared_selection(panel):
        selected = panel.try_get("m_SelectedList")
        if not isinstance(selected, OwnedRef):
            return None if panel.try_get("m_UseDecideButton", False) else []
        count = selected.try_get("_size")
        if type(count) is not int or count not in (0, 1):
            return None
        rows = selected.as_list(count)
        if len(rows) == count and all(type(v) is int for v in rows):
            return rows
        return None

    def _check_declaration(self, source, card_id, index, selected):
        panel, data = self._declaration_panel(source)
        if (self._declaration_index(panel, card_id, source[5], data) != index
                or self._declared_selection(panel) != selected):
            raise RuntimeError(tr("act.prompt_changed"))
        return panel

    def _search_declaration(self, hwnd, prompt, card_id, steps):
        from .screen import replace_text

        source = prompt.raw_data.get("declaration_source")
        panel, data = self._declaration_panel(source)
        selected = self._declared_selection(panel)
        group = panel.try_get("m_GroupedDataList")
        count = group and group.try_get("_size")
        if source[5] or selected or count == len(prompt.options):
            index = self._declaration_index(panel, card_id, source[5], data)
            if index is not None:
                return index
        if source[5] or selected != []:
            raise RuntimeError(tr("act.prompt_changed"))
        text = self._game_name(card_id)
        if not text:
            raise RuntimeError(tr("act.declare_no_match", effective_text=str(card_id)))
        inp = panel.try_any("m_InputFiled", "m_InputField")
        button = self._find_csl_input_button(panel, inp) if isinstance(inp, OwnedRef) else None
        if (button is None or not self.reader._component_is_active(inp, False)
                or not self.reader._btn_visible_on_screen(button)):
            raise RuntimeError(tr("act.declare_no_input"))
        # A name panel can open directly into text entry. In this state
        # the selector still points at the previous button and cannot
        # hover over the text field. Verify both controls before typing.
        tmp = inp.try_get("m_TMPInputFieldCache")
        def focused(field):
            edit = field.try_get("m_TMPInputFieldCache")
            return (isinstance(tmp, OwnedRef) and isinstance(edit, OwnedRef) and tmp.a == edit.a
                    and field.try_get("m_inputFieldActivated") is True
                    and edit.try_get("m_AllowInput") is True
                    and self.reader._component_is_active(edit, False))

        already_focused = focused(inp)

        def check_input(typing=False):
            current, _ = self._declaration_panel(source, typing=typing)
            field = current.try_any("m_InputFiled", "m_InputField")
            active = self._find_csl_input_button(current, field) if isinstance(field, OwnedRef) else None
            if (self._declared_selection(current) != [] or not self.reader._component_is_active(field, False)
                    or (not typing or already_focused) and getattr(active, "a", None) != button.a
                    or typing and already_focused and (not focused(field) or not self.reader._btn_visible_on_screen(active))):
                raise RuntimeError(tr("act.prompt_changed"))

        if already_focused:
            check_input(True)
            steps.append("declare_input_focused")
        else:
            ok, error = self._click_button(hwnd, button, "DeclareInput", steps, check=check_input)
            if not ok:
                raise RuntimeError(error)
        replace_text(self.win, hwnd, text, entered=0.15, submitted=0.55, check=lambda: check_input(True))
        steps.append(f"declare_search[{card_id}]")
        current, _ = self._declaration_panel(source)
        index = self._declaration_index(current, card_id)
        if index is None:
            raise RuntimeError(tr("act.declare_no_match", effective_text=text))
        return index

    def _confirm_declaration(self, hwnd, source, card_id, index, steps):
        """Only confirm this exact tick on the original declaration."""
        panel = self._check_declaration(source, card_id, index, [index])
        for key in ("m_DecideButton", "m_DecisionButton"):
            button = panel.try_get(key)
            if not isinstance(button, OwnedRef) or _vp_center(button) is None:
                continue

            def check():
                current = self._check_declaration(source, card_id, index, [index])
                if (not current.try_get("m_UseDecideButton", False)
                        or getattr(current.try_get(key), "a", None) != button.a
                        or not button.try_get("_interactable", False) or not self.reader._component_is_active(button)):
                    raise RuntimeError(tr("act.prompt_changed"))

            check()
            return self._click_button(hwnd, button, "ListDecide", steps, post_wait=0.1, check=check)
        return False, tr("act.list_confirm_failed")

    def _game_name(self, card_id):
        from .deck import DeckManager

        if not hasattr(self, "_content"):
            self._content = DeckManager(self.reader, self)
        # The in-game catalogue has the name in the current UI language.
        return self._content._ensure_game_names(self._ctx(), self._read_client_lang()).get(card_id, "")

    def _find_csl_input_button(self, csl: OwnedRef, inp: OwnedRef) -> Optional[OwnedRef]:
        if _vp_center(inp) is not None:
            return inp
        for fn in (
            "m_InputButtonCache",
            "m_SelectionButton",
            "selectionButton",
            "m_Button",
            "button",
            "selectionItem",
            "item",
        ):
            cand = inp.try_get(fn)
            if isinstance(cand, OwnedRef) and _vp_center(cand) is not None:
                return cand
        for fn in ("m_InputButton", "m_SearchButton", "m_InputFieldButton"):
            cand = csl.try_get(fn)
            if isinstance(cand, OwnedRef) and _vp_center(cand) is not None:
                return cand
        return None

    def _map_engine_to_ui_list_index(self, csl: OwnedRef, engine_idx: int) -> int:
        gdl_ref = csl.try_get("m_GroupedDataList")
        gdl = gdl_ref.as_list(128) if isinstance(gdl_ref, OwnedRef) else []
        for i, gd in enumerate(gdl):
            if not isinstance(gd, OwnedRef):
                continue
            if gd.try_get("listIndexForEngine") == engine_idx:
                di = gd.try_get("dataindex")
                return di if isinstance(di, int) else i
        return engine_idx

    def _list_item_ticked(self, ui_idx: int) -> Optional[bool]:
        """Whether an entry is ticked; None if the list has closed or does not use a confirm button."""
        _, worker, hud, _ = self._get_live_roots()
        csl = hud.try_get("cardSelectionList")
        # With nothing ticked a compact list does not count as visible; view 56 (list input) covers that
        if (
            not isinstance(csl, OwnedRef)
            or bool(csl.try_get("m_Closing", False))
            or not (worker.try_get("currentViewType", 0) == 56 or self.reader._is_csl_visible(csl))
            or not bool(csl.try_get("m_UseDecideButton", False))
        ):
            return None
        sel = csl.try_get("m_SelectedList")
        return ui_idx in (sel.as_list(64) if isinstance(sel, OwnedRef) else [])

    def _exec_select_list(
        self,
        hwnd: int,
        prompt: PendingPrompt,
        chosen_indices: List[int],
        cancel: bool,
        steps: List[str],
        declare_cid: int = 0,
        *, retry: bool = True,
    ) -> Tuple[bool, str]:
        _, _, hud, _ = self._get_live_roots()
        csl = hud.try_get("cardSelectionList")
        if not isinstance(csl, OwnedRef):
            return False, tr("act.no_card_list")

        binding = prompt.raw_data.get("list_binding") if not declare_cid and not cancel else None
        expected = ()
        desired = ()
        if binding:
            desired = tuple(prompt.options[i].meta.get("ui_idx") for i in chosen_indices)
            if any(type(i) is not int for i in desired):
                desired = tuple(self._map_engine_to_ui_list_index(csl, i) for i in chosen_indices)
            expected = binding[2]
            if (len(set(desired)) != len(desired) or expected != desired[:len(expected)]
                    or binding[0] != csl.a):
                raise RuntimeError(tr("act.prompt_changed"))

        def verify_list():
            current = self.reader.read_snapshot().prompt
            other = current and current.raw_data.get("list_binding")
            if (not other or other[:2] != binding[:2] or other[3:] != binding[3:]
                    or other[2] != expected):
                raise RuntimeError(tr("act.prompt_changed"))
            _, _, current_hud, _ = self._get_live_roots()
            panel = current_hud.try_get("cardSelectionList")
            if (not isinstance(panel, OwnedRef) or panel.a != binding[0] or panel.try_get("m_Closing", False)):
                raise RuntimeError(tr("act.prompt_changed"))
            return panel

        def confirm_check(name, button):
            if not binding:
                return None
            def guard():
                panel = verify_list()
                if (expected != desired or not panel.try_get("m_UseDecideButton", False)
                        or getattr(panel.try_get(name), "a", None) != button.a
                        or not button.try_get("_interactable", False) or not self.reader._component_is_active(button)):
                    raise RuntimeError(tr("act.prompt_changed"))
            return guard

        if getattr(prompt,"list_type",None) == "BlindSelect" and (cancel or not chosen_indices):
            count = len(prompt.options)
            bounds = prompt.min_select,prompt.max_select
            if (prompt.min_select or bool(cancel) != prompt.cancelable or chosen_indices
                    or not prompt.raw_data.get("blind_source") or prompt.raw_data["blind_source"][0] != csl.a
                    or not blind.ready(self,prompt,count,bounds)):
                return False,tr("act.prompt_changed")
            button = blind.empty_button(self.reader,csl,prompt.cancelable)
            if button is None:
                return False,tr("act.prompt_changed")
            def bound_empty():
                if not blind.ready(self,prompt,count,bounds):
                    raise RuntimeError(tr("act.prompt_changed"))
                _,_,hud,_ = self._get_live_roots()
                current = hud.try_get("cardSelectionList")
                control = blind.empty_button(self.reader,current,prompt.cancelable)
                if not current or current.a != csl.a or not control or control.a != button.a:
                    raise RuntimeError(tr("act.prompt_changed"))
            return self._click_button(hwnd,button,"ListClose" if cancel else "ListDecide(0)",
                                      steps,post_wait=0.1,check=bound_empty)

        if cancel:
            close_btn = csl.try_get("m_CloseButton")
            if isinstance(close_btn, OwnedRef) and _vp_center(close_btn) is not None:
                return self._click_button(hwnd, close_btn, "ListClose", steps, post_wait=0.1)
            self._right_click_cancel(hwnd, steps, "list_cancel")
            return True, ""

        _, _, cw, ch = self.win.get_client_geometry(hwnd)

        # min_select == 0 (SelUpTo): explicit empty selection -> directly click DecideButton
        if not declare_cid and len(chosen_indices) == 0 and prompt.min_select == 0:
            for bname in ("m_DecideButton", "m_DecisionButton"):
                dbtn = csl.try_get(bname)
                if isinstance(dbtn, OwnedRef):
                    c = _vp_center(dbtn)
                    if c is not None and 0 < c[0] < cw and 0 < c[1] < ch:
                        return self._click_button(hwnd, dbtn, "ListDecide(0)", steps, post_wait=0.35,
                                                  check=confirm_check(bname, dbtn))
            return False, tr("act.list_confirm_failed")

        scroll_check = verify_list if binding else None
        if declare_cid:
            if not prompt.raw_data.get("is_card_declare"):
                return False, tr("act.list_no_search")
            source = prompt.raw_data.get("declaration_source")
            declared_index = self._search_declaration(hwnd, prompt, declare_cid, steps)
            chosen_indices = [declared_index]

            def scroll_check():
                return self._check_declaration(source, declare_cid, declared_index, [])

        def _safe_x_bounds(csl_obj: OwnedRef) -> Tuple[float, float]:
            al = _vp_center(csl_obj.try_get("m_ArrowLeft"))
            ar = _vp_center(csl_obj.try_get("m_ArrowRight"))
            if al is not None and ar is not None and 0 < al[0] < ar[0] < cw:
                return al[0], ar[0]
            return cw * 0.22, cw * 0.78

        for opt_idx in chosen_indices:
            _, _, hud, _ = self._get_live_roots()
            csl = hud.try_get("cardSelectionList")
            if not isinstance(csl, OwnedRef):
                return False, tr("act.list_closed")

            if declare_cid:
                ui_idx, item_label = opt_idx, str(declare_cid)
                csl, _ = self._declaration_panel(source)
                confirm = bool(csl.try_get("m_UseDecideButton", False))
                if confirm and self._declared_selection(csl) == [ui_idx]:
                    return self._confirm_declaration(hwnd, source, declare_cid, ui_idx, steps)
                scroll_check()
            else:
                if not (0 <= opt_idx < len(prompt.options)):
                    return False, tr("act.list_out_of_range", opt_idx=opt_idx, options_count=len(prompt.options) - 1)
                opt = prompt.options[opt_idx]
                item_label = opt.label
                if "ui_idx" in opt.meta and isinstance(opt.meta["ui_idx"], int):
                    ui_idx = opt.meta["ui_idx"]
                else:
                    ui_idx = self._map_engine_to_ui_list_index(csl, opt.index)

            # Skip if already selected
            sel_ref = csl.try_get("m_SelectedList")
            sel_list = sel_ref.as_list(64) if isinstance(sel_ref, OwnedRef) else []
            if not declare_cid and ui_idx in sel_list:
                steps.append(f"list_item[{ui_idx}]_already_selected")
                continue

            is_vertical = self._is_csl_vertical(csl, prompt)
            # Locate item button; scroll horizontally via arrows or vertically via mouse wheel
            target_btn: Optional[OwnedRef] = None
            prev_scroll_sig: Optional[Tuple[Any, ...]] = None
            stalled_scrolls = 0
            for _ in range(24):
                _, _, hud, _ = self._get_live_roots()
                csl = hud.try_get("cardSelectionList")
                if not isinstance(csl, OwnedRef):
                    break
                table = self._read_list_item_table(csl, prefer_vertical=is_vertical)
                cand = table.get(ui_idx)
                c = _vp_center(cand) if cand is not None else None

                if is_vertical:
                    min_y, max_y = ch * 0.16, ch * 0.84
                    if cand is not None and c is not None and 0 < c[0] < cw and min_y <= c[1] <= max_y:
                        last_y = c[1]
                        settled_btn = cand
                        for _w in range(8):
                            time.sleep(0.07)
                            _, _, hud2, _ = self._get_live_roots()
                            csl2 = hud2.try_get("cardSelectionList")
                            cand2 = (
                                self._read_list_item_table(csl2, prefer_vertical=True).get(ui_idx)
                                if isinstance(csl2, OwnedRef)
                                else None
                            )
                            c2 = _vp_center(cand2) if cand2 is not None else None
                            if cand2 is not None and c2 is not None:
                                settled_btn = cand2
                                if abs(c2[1] - last_y) < 2.0:
                                    last_y = c2[1]
                                    break
                                last_y = c2[1]
                        if min_y <= last_y <= max_y:
                            target_btn = settled_btn
                            break
                        continue

                    cur_scroll_sig = tuple(
                        (k, int(round(vc[0])), int(round(vc[1])))
                        for k, b in sorted(table.items())
                        if (vc := _vp_center(b)) is not None
                    )
                    if prev_scroll_sig is not None and cur_scroll_sig == prev_scroll_sig:
                        stalled_scrolls += 1
                        if stalled_scrolls >= 2:
                            if cand is not None and _vp_center(cand) is not None:
                                target_btn = cand
                            break
                    else:
                        stalled_scrolls = 0
                    prev_scroll_sig = cur_scroll_sig

                    if c is not None:
                        # Unity y increases upward: y < min_y means below viewport -> scroll down (negative wheel)
                        wheel_delta = -4 if c[1] < min_y else 4
                    else:
                        vis_indices = [
                            k
                            for k, b in table.items()
                            if (vc := _vp_center(b)) is not None and min_y <= vc[1] <= max_y
                        ]
                        if not vis_indices:
                            vis_indices = list(table.keys())
                        if not vis_indices or ui_idx > max(vis_indices):
                            wheel_delta = -5
                        elif ui_idx < min(vis_indices):
                            wheel_delta = 5
                        else:
                            wheel_delta = -3

                    vis_pts = [vc for b in table.values() if (vc := _vp_center(b)) is not None and 0 < vc[0] < cw and min_y <= vc[1] <= max_y]
                    if vis_pts:
                        su_x = sum(p[0] for p in vis_pts) / len(vis_pts)
                        su_y = sum(p[1] for p in vis_pts) / len(vis_pts)
                    else:
                        su_x, su_y = cw * 0.5, ch * 0.5
                    wx, wy, _, _ = self._unity_to_screen(hwnd, su_x, su_y)
                    self.win.require_foreground(hwnd)
                    self.win.wheel(wx, wy, delta=wheel_delta, steps=2, check=scroll_check)
                    steps.append(f"list_vscroll(delta={wheel_delta})")
                    time.sleep(0.28)
                    continue

                left_safe, right_safe = _safe_x_bounds(csl)
                if cand is not None and c is not None and left_safe <= c[0] <= right_safe and 0 < c[1] < ch:
                    # Item is already in the visible viewport: wait for scroll inertia to settle, do NOT re-click arrows!
                    last_x = c[0]
                    settled_btn = cand
                    for _w in range(10):
                        time.sleep(0.08)
                        _, _, hud2, _ = self._get_live_roots()
                        csl2 = hud2.try_get("cardSelectionList")
                        cand2 = self._read_list_item_table(csl2).get(ui_idx) if isinstance(csl2, OwnedRef) else None
                        c2 = _vp_center(cand2) if cand2 is not None else None
                        if cand2 is not None and c2 is not None:
                            settled_btn = cand2
                            if abs(c2[0] - last_x) < 2.0:
                                last_x = c2[0]
                                break
                            last_x = c2[0]
                    if left_safe <= last_x <= right_safe:
                        target_btn = settled_btn
                        break
                    # If inertia carried it just past bounds, re-evaluate on next loop iteration
                    continue

                # Detect scroll stall (reached left/right end of ScrollRect)
                cur_scroll_sig = tuple(
                    (k, int(round(vc[0])))
                    for k, b in sorted(table.items())
                    if (vc := _vp_center(b)) is not None
                )
                if prev_scroll_sig is not None and cur_scroll_sig == prev_scroll_sig:
                    stalled_scrolls += 1
                    if stalled_scrolls >= 2:
                        if cand is not None and _vp_center(cand) is not None:
                            target_btn = cand
                        break
                else:
                    stalled_scrolls = 0
                prev_scroll_sig = cur_scroll_sig

                # One wheel notch moves the strip by ~2.56% of the viewport width; cards are ~7.7% apart
                shown = {k: vc for k, b in table.items() if (vc := _vp_center(b)) is not None}
                if not shown:
                    break
                near = min(shown, key=lambda k: abs(k - ui_idx))
                gap = c[0] - cw * 0.5 if c is not None else shown[near][0] - cw * 0.5 + (ui_idx - near) * cw * 0.077
                notches = max(1, min(60, round(abs(gap) / (cw * 0.0256))))
                wx, wy, _, _ = self._unity_to_screen(hwnd, (left_safe + right_safe) / 2, shown[near][1])
                self.win.require_foreground(hwnd)
                self.win.wheel(wx, wy, delta=-1 if gap > 0 else 1, steps=notches, step_delay=0.02, check=scroll_check)
                steps.append(f"list_hscroll({notches if gap > 0 else -notches})")
                time.sleep(0.25)

            if target_btn is None:
                return False, tr("act.list_item_not_found", ui_idx=ui_idx, item_label=item_label)

            if declare_cid:
                def check_row():
                    current = scroll_check()
                    table = self._read_list_item_table(current, prefer_vertical=is_vertical)
                    if (bool(current.try_get("m_UseDecideButton", False)) != confirm
                            or getattr(table.get(ui_idx), "a", None) != target_btn.a):
                        raise RuntimeError(tr("act.prompt_changed"))

                check_row()
                result = self._click_button(hwnd, target_btn, f"ListItem[{ui_idx}:{item_label}]", steps,
                                            post_wait=0.3, check=check_row, card=True)
                if not result[0] or not confirm:
                    return result
                return self._confirm_declaration(hwnd, source, declare_cid, ui_idx, steps)
            def same_item():
                current = verify_list()
                table = self._read_list_item_table(current, prefer_vertical=is_vertical)
                if (len(expected) >= len(desired) or desired[len(expected)] != ui_idx
                        or getattr(table.get(ui_idx), "a", None) != target_btn.a):
                    raise RuntimeError(tr("act.prompt_changed"))

            ok, err = self._click_button(hwnd, target_btn, f"ListItem[{ui_idx}:{item_label}]", steps, post_wait=0.3,
                                         card=True, check=same_item if binding else None)
            if not ok:
                return False, err
            # Every entry must be ticked before confirming, else a shorter selection could be submitted
            state = self._list_item_ticked(ui_idx)
            if state is False:
                time.sleep(0.4)
                state = self._list_item_ticked(ui_idx)
            if state is False:
                if not retry:
                    return False, tr("act.list_item_not_ticked", item_label=item_label)
                ok, err = self._click_button(
                    hwnd, target_btn, tr("act.reclick", step=f"ListItem[{ui_idx}:{item_label}]"), steps,
                    post_wait=0.5, card=True, check=same_item if binding else None
                )
                if not ok:
                    return False, err
                if self._list_item_ticked(ui_idx) is False:
                    return False, tr("act.list_item_not_ticked", item_label=item_label)
            if binding:
                expected += (ui_idx,)

        # Click m_DecideButton or m_DecisionButton if the list uses a confirm button and is still awaiting decision
        time.sleep(0.15)
        _, _, hud, _ = self._get_live_roots()
        csl = hud.try_get("cardSelectionList")
        if isinstance(csl, OwnedRef) and not bool(csl.try_get("m_Closing", False)):
            use_decide = bool(csl.try_get("m_UseDecideButton", False))
            sel_ref = csl.try_get("m_SelectedList")
            sel_list = sel_ref.as_list(64) if isinstance(sel_ref, OwnedRef) else []
            for bname in ("m_DecideButton", "m_DecisionButton"):
                dbtn = csl.try_get(bname)
                if use_decide and (sel_list or prompt.min_select == 0) and isinstance(dbtn, OwnedRef):
                    c = _vp_center(dbtn)
                    if (
                        c is not None
                        and 0 < c[0] < cw
                        and 0 < c[1] < ch
                        and bool(dbtn.try_get("_interactable", False))
                        and self.reader._component_is_active(dbtn)
                    ):
                        ok, err = self._click_button(hwnd, dbtn, "ListDecide", steps, post_wait=0.1,
                                                     check=confirm_check(bname, dbtn))
                        if not ok:
                            return False, err
                        break
            else:
                if binding and use_decide and csl.a == binding[0]:
                    return False, tr("act.list_confirm_failed")

        return True, ""

    def _find_dialog_confirm_buttons(
        self, dlg: OwnedRef
    ) -> Tuple[Optional[OwnedRef], Optional[OwnedRef]]:
        """Return (left_no_btn, right_yes_btn) for DuelConfirmDialog."""
        right_btn = dlg.try_get("rightButton")
        right_btn = right_btn if isinstance(right_btn, OwnedRef) else None
        left_btn: Optional[OwnedRef] = None
        sel = dlg.try_get("selector")
        items = sel.try_get("items").as_list(16) if isinstance(sel, OwnedRef) and isinstance(sel.try_get("items"), OwnedRef) else []
        candidates: List[Tuple[float, OwnedRef]] = []
        for it in items:
            btn = _extract_selection_button(it)
            if btn is None:
                continue
            c = _vp_center(btn)
            if c is None:
                continue
            if right_btn is not None and btn.a == right_btn.a:
                continue
            candidates.append((c[0], btn))
        if candidates:
            candidates.sort(key=lambda pair: pair[0])
            left_btn = candidates[0][1]
        return left_btn, right_btn

    def _extract_dialog_decide_button(self, dlg: OwnedRef) -> Optional[OwnedRef]:
        for fn in ("decideButton", "okButton", "m_DecideButton", "m_OkButton"):
            btn = dlg.try_get(fn)
            if isinstance(btn, OwnedRef):
                return btn
        return None

    def _collect_dialog_selector_buttons(
        self, dlg: OwnedRef, exclude_addrs: set[int], prefer_scroll: bool = False
    ) -> List[Tuple[Tuple[float, float], OwnedRef]]:
        sel = dlg.try_get("scrollSelector") if prefer_scroll else dlg.try_get("selector")
        if not isinstance(sel, OwnedRef):
            sel = dlg.try_get("selector") if prefer_scroll else dlg.try_get("scrollSelector")
        items = (
            sel.try_get("items").as_list(64)
            if isinstance(sel, OwnedRef) and isinstance(sel.try_get("items"), OwnedRef)
            else []
        )
        pairs: List[Tuple[Tuple[int, float], Tuple[float, float], OwnedRef]] = []
        for it in items:
            btn = _extract_selection_button(it)
            if btn is None or "SelectionButton" not in btn.class_name() or btn.a in exclude_addrs:
                continue
            c = _vp_center(btn)
            if c is not None:
                pairs.append(((-int(round(c[1] / 25.0)), c[0]), c, btn))
        pairs.sort(key=lambda p: p[0])
        return [(p[1], p[2]) for p in pairs]

    def _read_btn_text_hint(self, obj: OwnedRef) -> str:
        for fn in ("text", "m_Text", "label", "title", "message"):
            v = obj.try_get(fn)
            if isinstance(v, str) and v.strip():
                return v.strip()
            if isinstance(v, OwnedRef):
                t = v.try_any("m_text", "text", default="")
                if isinstance(t, str) and t.strip():
                    return t.strip()
        try:
            from .ui_tree import collect_go_texts, go_from_component
            go = go_from_component(obj.c, obj)
            if go:
                txts = collect_go_texts(obj.c, go, max_depth=3, max_texts=3)
                if txts:
                    return " ".join(txts).strip()
        except Exception:
            pass
        return ""

    def _exec_pulldown_dialog(
        self, hwnd: int, chosen_opts: List[PromptOption], steps: List[str], all_opts: Optional[List[PromptOption]] = None
    ) -> Tuple[bool, str]:
        all_low = {(o.match_text or o.label or "").strip().lower() for o in (all_opts or chosen_opts)}
        _, _, cw, ch = self.win.get_client_geometry(hwnd)
        # PullDownScroll visible mask sits in ~38%..72% of viewport height;
        # items outside this band are clipped by the ScrollRect mask.
        min_y, max_y = ch * 0.38, ch * 0.72

        for opt in chosen_opts:
            raw_idx = int(opt.meta.get("raw_idx", opt.index))
            want_lbl = (opt.label or "").strip()
            want_low = (opt.match_text or want_lbl).lower()
            clicked_ok = False
            prev_sig: Optional[Tuple[Any, ...]] = None
            stalled = 0
            scroll_dir = -4  # Start scrolling down (negative wheel)

            for _step in range(18):
                _, worker, _, _ = self._get_live_roots()
                pdd = worker.try_get("pullDownDialog")
                if not isinstance(pdd, OwnedRef) or not bool(pdd.try_get("isShowing", False)):
                    clicked_ok = True
                    break
                dbtn = self._extract_dialog_decide_button(pdd)
                exclude_addrs = {dbtn.a} if isinstance(dbtn, OwnedRef) else set()

                # Collect visible scroll buttons first (used for both matching and wheel center)
                sel_btns = self._collect_dialog_selector_buttons(pdd, exclude_addrs, prefer_scroll=True)
                cand: Optional[OwnedRef] = None

                # 1. Match by child TMP_Text label (exact first, then substring) — works reliably on virtualized PullDownScroll
                if want_low and sel_btns:
                    for _c, b in sel_btns:
                        txt = self._read_btn_text_hint(b).lower()
                        if txt and txt == want_low:
                            cand = b
                            break
                    if cand is None:
                        for _c, b in sel_btns:
                            txt = self._read_btn_text_hint(b).lower()
                            if txt and txt not in all_low and (want_low in txt or txt in want_low):
                                cand = b
                                break

                # 2. Check virtualized InfinityScrollView table if present
                if cand is None:
                    for gname in ("m_Gsv", "gsv", "scrollView", "m_ScrollView", "isv"):
                        tbl = self._read_item_table_from_gsv(pdd.try_get(gname))
                        if tbl and raw_idx in tbl:
                            cand = tbl[raw_idx]
                            break

                # 3. Check selectionList / itemList entries directly (only when non-virtualized)
                if cand is None and not want_low:
                    for lname in ("selectionList", "itemList", "buttonList"):
                        slist = pdd.try_get(lname)
                        if not isinstance(slist, OwnedRef):
                            continue
                        pitems = slist.as_list(64) if "List" in slist.class_name() else slist.as_array(64)
                        if 0 <= raw_idx < len(pitems):
                            b = _extract_selection_button(pitems[raw_idx])
                            if b is not None and b.a not in exclude_addrs:
                                cand = b
                                break

                # 4. Fallback to dataIndex or sorted position only if no label match was possible
                if cand is None and sel_btns:
                    for _c, b in sel_btns:
                        didx = b.try_any("dataIndex", "dataindex", "m_Index", default=None)
                        if isinstance(didx, int) and didx == raw_idx:
                            cand = b
                            break
                    if cand is None and not want_low and 0 <= raw_idx < len(sel_btns):
                        cand = sel_btns[raw_idx][1]

                c = _vp_center(cand) if cand is not None else None
                in_band = (cand is not None and c is not None and 0 < c[0] < cw and min_y <= c[1] <= max_y)
                if in_band or (_step >= 17 and cand is not None and c is not None and 0 < c[0] < cw and 0 < c[1] < ch):
                    ok, err = self._click_button(
                        hwnd,
                        cand,
                        f"pullDownDialog[{raw_idx}:{want_lbl}]",
                        steps,
                        strict_hover=(_step < 17),
                        post_wait=0.22,
                    )
                    if ok:
                        clicked_ok = True
                        break
                    # Hover missed (still clipped by ScrollRect mask) -> keep scrolling!

                # Determine wheel direction & scroll center
                cur_sig = tuple(
                    (self._read_btn_text_hint(b), int(round(pt[1])))
                    for pt, b in sel_btns
                )
                if prev_sig is not None and cur_sig == prev_sig:
                    stalled += 1
                    if stalled >= 2:
                        scroll_dir = -scroll_dir
                        stalled = 0
                else:
                    stalled = 0
                prev_sig = cur_sig

                if c is not None:
                    wheel_delta = -3 if c[1] < ch * 0.5 else 3
                else:
                    wheel_delta = scroll_dir

                vis_pts = [pt for pt, _ in sel_btns if 0 < pt[0] < cw and min_y <= pt[1] <= max_y]
                if vis_pts:
                    su_x = sum(p[0] for p in vis_pts) / len(vis_pts)
                    su_y = sum(p[1] for p in vis_pts) / len(vis_pts)
                else:
                    su_x, su_y = cw * 0.5, ch * 0.5
                wx, wy, _, _ = self._unity_to_screen(hwnd, su_x, su_y)
                self.win.require_foreground(hwnd)
                self.win.wheel(wx, wy, delta=wheel_delta, steps=2)
                steps.append(f"pulldown_scroll(delta={wheel_delta})")
                time.sleep(0.24)

            if not clicked_ok:
                return False, tr("act.pulldown_failed", raw_idx=raw_idx, want_lbl=want_lbl)

        # Click decideButton / okButton if still showing and interactable
        time.sleep(0.12)
        _, worker, _, _ = self._get_live_roots()
        pdd = worker.try_get("pullDownDialog")
        if isinstance(pdd, OwnedRef) and bool(pdd.try_get("isShowing", False)):
            dbtn = self._extract_dialog_decide_button(pdd)
            if isinstance(dbtn, OwnedRef):
                c = _vp_center(dbtn)
                if c is not None and 0 < c[0] < cw and 0 < c[1] < ch and bool(dbtn.try_get("_interactable", True)):
                    return self._click_button(hwnd, dbtn, "pullDownDialogDecide", steps, strict_hover=False, post_wait=0.35)
        return True, ""

    def _exec_coin_or_dice_dialog(
        self, hwnd: int, dname: str, chosen_opts: List[PromptOption], steps: List[str]
    ) -> Tuple[bool, str]:
        _, _, cw, ch = self.win.get_client_geometry(hwnd)
        list_fields = (
            ("coinList", "coins", "buttons", "buttonList", "m_CoinList")
            if dname == "coinDialog"
            else ("diceList", "dices", "buttons", "buttonList", "m_DiceList")
        )

        for opt in chosen_opts:
            raw_idx = int(opt.meta.get("raw_idx", opt.index))
            _, worker, _, _ = self._get_live_roots()
            gdlg = worker.try_get(dname)
            if not isinstance(gdlg, OwnedRef) or not bool(gdlg.try_get("isShowing", False)):
                return True, ""
            dbtn = self._extract_dialog_decide_button(gdlg)
            exclude_addrs = {dbtn.a} if isinstance(dbtn, OwnedRef) else set()

            cand_btns: List[OwnedRef] = []
            for lname in list_fields:
                lref = gdlg.try_get(lname)
                if not isinstance(lref, OwnedRef):
                    continue
                entries = lref.as_list(24) if "List" in lref.class_name() else lref.as_array(24)
                for entry in entries:
                    btn = _extract_selection_button(entry)
                    if btn is not None and btn.a not in exclude_addrs and _vp_center(btn) is not None:
                        cand_btns.append(btn)
                if cand_btns:
                    break

            if not cand_btns:
                sel_btns = self._collect_dialog_selector_buttons(gdlg, exclude_addrs, prefer_scroll=False)
                cand_btns = [b for _, b in sel_btns]

            if not (0 <= raw_idx < len(cand_btns)):
                return False, tr("act.dialog_item_not_found", dname=dname, raw_idx=raw_idx, cand_btns_count=len(cand_btns))
            ok, err = self._click_button(
                hwnd, cand_btns[raw_idx], f"{dname}[{raw_idx}]", steps, strict_hover=False, post_wait=0.25
            )
            if not ok:
                return False, err

        time.sleep(0.12)
        _, worker, _, _ = self._get_live_roots()
        gdlg = worker.try_get(dname)
        if isinstance(gdlg, OwnedRef) and bool(gdlg.try_get("isShowing", False)):
            dbtn = self._extract_dialog_decide_button(gdlg)
            if isinstance(dbtn, OwnedRef):
                c = _vp_center(dbtn)
                if c is not None and 0 < c[0] < cw and 0 < c[1] < ch and bool(dbtn.try_get("_interactable", True)):
                    return self._click_button(hwnd, dbtn, f"{dname}Decide", steps, strict_hover=False, post_wait=0.35)
        return True, ""

    def _exec_dialog(
        self,
        hwnd: int,
        opt: PromptOption,
        steps: List[str],
        opts: Optional[List[PromptOption]] = None,
        prompt: Optional[PendingPrompt] = None,
    ) -> Tuple[bool, str]:
        chosen_opts = list(opts) if opts else [opt]
        primary = chosen_opts[0]
        _, worker, _, _ = self._get_live_roots()
        if prompt is not None and prompt.kind == "DIALOG" and prompt.dialog_type in ("Info","Ok","Final"):
            # This branch must not fall through to Yes/No if the Ok
            # panel disappeared since reading the request.
            source = ACKNOWLEDGEMENTS.get(prompt.dialog_type)
            expected = prompt.raw_data.get("notice_identity")
            if (not source or prompt.raw_data.get("dialog_source") != source or not expected
                    or len(prompt.options) != 1 or len(chosen_opts) != 1 or primary.index != 0
                    or primary.action_type != "dialog"):
                return False, tr("act.prompt_changed")
            def current(w):
                control = self.reader.notice_button(w,source)
                if not control or (control[0].a,control[1].a) != expected:
                    return None
                return control[1]
            original = current(worker)
            if original is None:
                return False, tr("act.prompt_changed")
            def check_notice():
                snapshot = self.reader.read_snapshot()
                live = snapshot.prompt
                if (not snapshot.in_duel or snapshot.duel_over or not snapshot.needs_action or not live
                        or live.signature != prompt.signature or live.summary != prompt.summary
                        or live.raw_data.get("notice_identity") != expected
                        or live.raw_data.get("dialog_source") != source or current(self._get_live_roots()[1]) is None):
                    raise RuntimeError(tr("act.prompt_changed"))
            return self._click_button(hwnd,original,source,steps,post_wait=0.35,check=check_notice)

        # 1. Confirm / YesNo Dialog
        cdlg = worker.try_get("confirmDialog")
        if isinstance(cdlg, OwnedRef) and bool(cdlg.try_get("isShowing", False)):
            left_btn, right_btn = self._find_dialog_confirm_buttons(cdlg)
            # In reader.py: index 0 = right (Yes/Confirm), index 1 = left (No/Cancel)
            want_yes = primary.index == 0 and primary.action_type != "pass"
            target = right_btn if want_yes else left_btn
            if target is not None and _vp_center(target) is not None:
                return self._click_button(
                    hwnd, target, f"Confirm({'Yes' if want_yes else 'No'})", steps, post_wait=0.35
                )
            if not want_yes:
                self._right_click_cancel(hwnd, steps, "confirm_no_fallback")
                return True, ""
            return False, tr("act.no_confirm_button")

        # 2. Ok Dialog
        odlg = worker.try_get("okDialog")
        if isinstance(odlg, OwnedRef) and bool(odlg.try_get("isShowing", False)):
            for bname in ("okButton", "button", "decideButton"):
                btn = _extract_selection_button(odlg.try_get(bname))
                if btn is not None and _vp_center(btn) is not None:
                    return self._click_button(hwnd, btn, "OkDialog", steps, post_wait=0.35)
            sel = odlg.try_get("selector")
            items = sel.try_get("items").as_list(8) if isinstance(sel, OwnedRef) and isinstance(sel.try_get("items"), OwnedRef) else []
            for it in items:
                btn = _extract_selection_button(it)
                if btn is not None and _vp_center(btn) is not None:
                    return self._click_button(hwnd, btn, "OkDialog", steps, post_wait=0.35)
            return False, tr("act.no_ok_button")

        # 3. Info Dialog
        idlg = worker.try_get("infoDialog")
        if isinstance(idlg, OwnedRef) and bool(idlg.try_get("isShowing", False)):
            for bname in ("okButton", "button", "decideButton", "closeButton"):
                btn = _extract_selection_button(idlg.try_get(bname))
                if btn is not None and _vp_center(btn) is not None:
                    return self._click_button(hwnd, btn, "InfoDialogOk", steps, post_wait=0.35)
            sel = idlg.try_get("selector")
            items = sel.try_get("items").as_list(8) if isinstance(sel, OwnedRef) and isinstance(sel.try_get("items"), OwnedRef) else []
            for it in items:
                btn = _extract_selection_button(it)
                if btn is not None and _vp_center(btn) is not None:
                    return self._click_button(hwnd, btn, "InfoDialogOk", steps, post_wait=0.35)
            return False, tr("act.no_info_button")

        # 4. Select Dialog (multi-choice effect tabs + decideButton)
        sdlg = worker.try_get("selectDialog")
        if isinstance(sdlg, OwnedRef) and bool(sdlg.try_get("isShowing", False)):
            raw_idx = int(primary.meta.get("raw_idx", primary.index))
            dbtn = sdlg.try_get("decideButton")
            dbtn_a = dbtn.a if isinstance(dbtn, OwnedRef) else 0
            # Extract actual SelectionButton tabs from selector.items (excluding decideButton and RectSelectionItem scrollbox),
            # sorted top-to-bottom, left-to-right so index strictly matches tabList/infoList order!
            sel = sdlg.try_get("selector")
            items = sel.try_get("items").as_list(24) if isinstance(sel, OwnedRef) and isinstance(sel.try_get("items"), OwnedRef) else []
            tab_pairs: List[Tuple[Tuple[int, float], OwnedRef]] = []
            for it in items:
                if not isinstance(it, OwnedRef):
                    continue
                if "SelectionButton" not in it.class_name():
                    continue
                if it.a == dbtn_a:
                    continue
                c = _vp_center(it)
                if c is None:
                    continue
                tab_pairs.append(((-int(round(c[1] / 40.0)), c[0]), it))
            tab_pairs.sort(key=lambda p: p[0])
            tab_btns = [p[1] for p in tab_pairs]
            if not (0 <= raw_idx < len(tab_btns)):
                return False, tr("act.no_select_tab", raw_idx=raw_idx, tab_btns_count=len(tab_btns))
            ok, err = self._click_button(hwnd, tab_btns[raw_idx], f"SelectTab[{raw_idx}]", steps, post_wait=0.25)
            if not ok:
                return False, err
            if isinstance(dbtn, OwnedRef) and _vp_center(dbtn) is not None:
                return self._click_button(hwnd, dbtn, "SelectDecide", steps, post_wait=0.35)
            return True, ""

        # 5. PullDown Dialog (SelType / SelAttr / SelNum) with scroll + multi-select
        pdd = worker.try_get("pullDownDialog")
        if isinstance(pdd, OwnedRef) and bool(pdd.try_get("isShowing", False)):
            return self._exec_pulldown_dialog(hwnd, chosen_opts, steps, prompt.options if prompt else None)

        # 6. Coin / Dice Dialogs with multi-select
        for dname in ("coinDialog", "diceDialog"):
            gdlg = worker.try_get(dname)
            if isinstance(gdlg, OwnedRef) and bool(gdlg.try_get("isShowing", False)):
                return self._exec_coin_or_dice_dialog(hwnd, dname, chosen_opts, steps)

        # 7. SelStand Dialog / SelectStandOperation branch
        is_selstand = (
            (prompt is not None and (prompt.dialog_type == "SelStand" or prompt.raw_data.get("dialog_kind") == "selstand"))
            or primary.action_type == "position"
        )
        if is_selstand:
            stand_op = worker.try_get("selectStandOperation")
            cce = stand_op.try_get("cardCommandEx") if isinstance(stand_op, OwnedRef) else None
            if isinstance(cce, OwnedRef) and bool(cce.try_get("opening", False)):
                return self._exec_select_stand(hwnd, primary, steps)
            for sd_name in ("selectStandDialog", "standDialog", "battlePositionDialog"):
                sd = worker.try_get(sd_name)
                if not isinstance(sd, OwnedRef) or not bool(sd.try_get("isShowing", True)):
                    continue
                raw_idx = int(primary.meta.get("stand_btn_idx", primary.meta.get("raw_idx", primary.index)))
                dbtn = self._extract_dialog_decide_button(sd)
                exclude_addrs = {dbtn.a} if isinstance(dbtn, OwnedRef) else set()
                named_btns: List[OwnedRef] = []
                for bfn in ("attackButton", "defenseButton", "faceDownDefenseButton", "atkButton", "defButton", "setButton"):
                    b = _extract_selection_button(sd.try_get(bfn))
                    if b is not None and b.a not in exclude_addrs and _vp_center(b) is not None:
                        named_btns.append(b)
                if not named_btns:
                    for lfn in ("buttons", "buttonList"):
                        lref = sd.try_get(lfn)
                        if not isinstance(lref, OwnedRef):
                            continue
                        arr = lref.as_list(8) if "List" in lref.class_name() else lref.as_array(8)
                        for entry in arr:
                            b = _extract_selection_button(entry)
                            if b is not None and b.a not in exclude_addrs and _vp_center(b) is not None:
                                named_btns.append(b)
                        if named_btns:
                            break
                if not named_btns:
                    sel_btns = self._collect_dialog_selector_buttons(sd, exclude_addrs, prefer_scroll=False)
                    named_btns = [b for _, b in sel_btns]
                if 0 <= raw_idx < len(named_btns):
                    ok, err = self._click_button(
                        hwnd, named_btns[raw_idx], f"SelStand[{raw_idx}:{primary.label}]", steps, post_wait=0.3
                    )
                    if not ok:
                        return False, err
                    if isinstance(dbtn, OwnedRef) and _vp_center(dbtn) is not None and bool(dbtn.try_get("_interactable", True)):
                        return self._click_button(hwnd, dbtn, "SelStandDecide", steps, strict_hover=False, post_wait=0.35)
                    return True, ""

        return False, tr("act.no_dialog")

    def _exec_timing_or_chain(
        self, hwnd: int, prompt: PendingPrompt, opt: PromptOption, steps: List[str]
    ) -> Tuple[bool, str]:
        _, worker, hud, _ = self._get_live_roots()
        cdlg = worker.try_get("confirmDialog")
        cdlg_showing = isinstance(cdlg, OwnedRef) and bool(cdlg.try_get("isShowing", False))
        csl = hud.try_get("cardSelectionList")
        csl_visible = self.reader._is_csl_visible(csl)

        if opt.action_type == "pass":
            if cdlg_showing:
                return self._exec_dialog(hwnd, opt, steps)
            if isinstance(csl, OwnedRef) and csl_visible:
                cbtn = csl.try_get("m_CloseButton")
                if isinstance(cbtn, OwnedRef) and _vp_center(cbtn) is not None:
                    return self._click_button(hwnd, cbtn, "TimingListClose", steps, post_wait=0.3)
            cancel_btn = hud.try_get("cancelButton")
            if isinstance(cancel_btn, OwnedRef):
                c = _vp_center(cancel_btn)
                _, _, cw, ch = self.win.get_client_geometry(hwnd)
                if c is not None and 0 < c[0] < cw and 0 < c[1] < ch:
                    return self._click_button(hwnd, cancel_btn, "HUDCancel", steps, post_wait=0.3)
            self._right_click_cancel(hwnd, steps, "timing_pass")
            return True, ""

        # Activating / summoning during timing window
        if cdlg_showing:
            # First click "Yes" on confirmDialog; if multiple cards exist it opens a list/card menu next
            return self._exec_dialog(hwnd, PromptOption(index=0, action_type="dialog", label=tr("act.yes")), steps)
        if csl_visible and isinstance(csl, OwnedRef):
            # Prefer matching by uid via listIndexForEngine -> currentListData.itemUids; fallback to cardid
            lst_uids: List[Any] = []
            try:
                eng = self._ctx().get_class("YgomGame.Duel.Engine").try_get("s_instance")
                work, _ = self.reader._get_engine_work(eng)
                lst_data = work.try_get("currentListData") if isinstance(work, OwnedRef) else None
                if isinstance(lst_data, OwnedRef):
                    imax = lst_data.try_get("itemMax", 0)
                    cap = min(imax, 128) if isinstance(imax, int) and imax > 0 else 64
                    uids_ref = lst_data.try_get("itemUids")
                    if isinstance(uids_ref, OwnedRef):
                        lst_uids = uids_ref.as_array(cap)
            except Exception:
                lst_uids = []

            gdl_ref = csl.try_get("m_GroupedDataList")
            gdl = gdl_ref.as_list(64) if isinstance(gdl_ref, OwnedRef) else []
            matched_pair: Optional[Tuple[int, int]] = None
            if opt.uid > 0 and lst_uids:
                for gi, gd in enumerate(gdl):
                    if not isinstance(gd, OwnedRef):
                        continue
                    eng_i = gd.try_get("listIndexForEngine", -1)
                    if isinstance(eng_i, int) and 0 <= eng_i < len(lst_uids) and lst_uids[eng_i] == opt.uid:
                        di = gd.try_get("dataindex", gi)
                        di = di if isinstance(di, int) else gi
                        matched_pair = (di, eng_i)
                        break
            if matched_pair is None and opt.cid > 0:
                for gi, gd in enumerate(gdl):
                    if isinstance(gd, OwnedRef) and gd.try_get("cardid") == opt.cid:
                        di = gd.try_get("dataindex", gi)
                        di = di if isinstance(di, int) else gi
                        eng_i = gd.try_get("listIndexForEngine", -1)
                        eng_i = eng_i if isinstance(eng_i, int) else -1
                        matched_pair = (di, eng_i)
                        break
            if matched_pair is not None:
                di, eng_i = matched_pair
                fake_prompt = PendingPrompt(
                    signature=prompt.signature,
                    kind="SELECT_LIST",
                    act_type=prompt.act_type,
                    act_type_name=prompt.act_type_name,
                    summary=prompt.summary,
                    options=[
                        PromptOption(
                            index=0,
                            action_type="select",
                            label=opt.label,
                            cid=opt.cid,
                            uid=opt.uid,
                            meta={"ui_idx": di, "eng_idx": eng_i},
                        )
                    ],
                )
                return self._exec_select_list(hwnd, fake_prompt, [0], False, steps)
        # Default: direct card click + CardCommand menu
        return self._exec_card_command(hwnd, opt, steps)

    def set_chain_mode(self, mode: str) -> ActionResult:
        """Switch the duel chain confirmation toggle (auto / on / off) if interactive."""
        if not IS_WINDOWS:
            return ActionResult(ok=False, message=tr("act.windows_only_native"))
        # Verified live on YgomGame.Duel.ActivateConfirmToggle:
        #   0 -> autoIconImage, 1 -> offIconImage, 2 -> onIconImage
        target_map = {"auto": 0, "off": 1, "on": 2}
        key = mode.strip().lower()
        if key not in target_map:
            return ActionResult(ok=False, message=tr("act.bad_mode", mode=mode))
        want = target_map[key]

        ok, err = self.reader.ensure_connected()
        if not ok or self.reader._pid is None:
            return ActionResult(ok=False, message=err or tr("act.not_connected"))
        hwnd = self.win.find_window(self.reader._pid)
        if not hwnd:
            return ActionResult(ok=False, message=tr("act.no_visible_window"))

        steps: List[str] = []
        mode_names = {0: "AUTO", 1: "OFF", 2: "ON"}
        for _ in range(4):
            try:
                _, _, hud, _ = self._get_live_roots()
            except RuntimeError as exc:
                return ActionResult(ok=False, message=str(exc), steps=steps)
            at = hud.try_get("activateToggle")
            if not isinstance(at, OwnedRef):
                return ActionResult(ok=False, message=tr("act.no_chain_toggle"))
            cur = at.try_get("buttonMode", 0)
            if cur == want:
                return ActionResult(
                    ok=True,
                    message=tr("act.chain_mode_already", mode_names=mode_names[want]),
                    chosen_label=mode_names[want],
                    steps=steps,
                )
            btn = at.try_get("button")
            if not isinstance(btn, OwnedRef):
                return ActionResult(ok=False, message=tr("act.chain_toggle_unavailable"))
            if not bool(btn.try_get("_interactable", False)):
                return ActionResult(
                    ok=False,
                    message=tr("act.chain_toggle_not_clickable"),
                    steps=steps,
                )
            c_ok, c_err = self._click_button(hwnd, btn, f"ChainToggle({mode_names.get(cur, cur)})", steps, post_wait=0.3)
            if not c_ok:
                return ActionResult(ok=False, message=c_err, steps=steps)

        return ActionResult(ok=False, message=tr("act.chain_mode_failed"), steps=steps)

    # ------------------------------------------------------------------
    # Public entrypoint
    # ------------------------------------------------------------------

    def execute(
        self,
        index: Optional[int] = None,
        indices: Optional[List[int]] = None,
        cancel: bool = False,
        wait_next: bool = True,
        timeout_sec: float = 12.0,
        declare_cid: int = 0,
        expect_signature: str = "",
        sequence_check: Optional[Callable[[DuelSnapshot], str]] = None,
    ) -> ActionResult:
        if not IS_WINDOWS:
            return ActionResult(ok=False, message=tr("act.act_windows_only"))

        ok, err = self.reader.ensure_connected()
        if not ok or self.reader._pid is None:
            return ActionResult(ok=False, message=err or tr("act.not_connected"))

        hwnd = self.win.find_window(self.reader._pid)
        if not hwnd:
            return ActionResult(ok=False, message=tr("act.no_visible_window"))

        if not self.win.input_available():
            if declare_cid:
                raise Suspended(_NO_INPUT_MSG)
            return ActionResult(ok=False, message=_NO_INPUT_MSG, snapshot=self.reader.read_snapshot())

        self._wait_input_ready(timeout_sec=3.0)
        snap = self.reader.read_snapshot()
        if not snap.in_duel:
            return ActionResult(ok=False, message=tr("act.not_in_duel"), snapshot=snap)
        if snap.duel_over and (snap.prompt is None or snap.prompt.kind != "DUEL_END"):
            return ActionResult(ok=False, message=tr("act.duel_over"), snapshot=snap)
        if snap.prompt is None:
            return ActionResult(ok=False, message=tr("act.nothing_pending"), snapshot=snap)

        prompt = snap.prompt
        before_sig = prompt.signature
        if expect_signature and before_sig != expect_signature:
            return ActionResult(ok=False, message=tr("act.prompt_changed"), prompt_kind=prompt.kind, snapshot=snap)
        if sequence_check is not None:
            reason = sequence_check(snap)
            if reason:
                return ActionResult(ok=False, message=reason, snapshot=snap)
        picked = indices if indices is not None else ([index] if index is not None else [])
        cids = {prompt.options[i].cid for i in picked if 0 <= i < len(prompt.options)} - {0}
        if cids and prompt.kind in ("IDLE", "BATTLE", "CHECK_TIMING", "CHECK_CHAIN", "SUMMON_CHANCE"):
            self._picked_cids = cids
        else:
            self._picked_cids |= cids
        steps: List[str] = []
        chosen_label = ""
        self._last_click = None
        self._exit_field_viewing_if_needed(hwnd, steps)

        try:
            if prompt.kind == "SELECT_LIST":
                if cancel or index == -1:
                    chosen_label = tr("act.label_cancel_list")
                    act_ok, act_err = self._exec_select_list(hwnd, prompt, [], True, steps)
                else:
                    chosen = list(indices) if indices is not None else ([index] if index is not None else [])
                    allow_empty = (indices is not None and len(indices) == 0 and prompt.min_select == 0)
                    if not chosen and not allow_empty and not declare_cid:
                        return ActionResult(
                            ok=False,
                            message=tr("act.list_needs_index"),
                            prompt_kind=prompt.kind,
                            snapshot=snap,
                        )
                    if declare_cid:
                        chosen_label = tr("act.label_declare", search_q=str(declare_cid))
                    elif allow_empty:
                        chosen_label = tr("act.label_select_none")
                    else:
                        chosen_label = ", ".join(
                            prompt.options[i].label if 0 <= i < len(prompt.options) else f"#{i}" for i in chosen
                        )
                    act_ok, act_err = self._exec_select_list(
                        hwnd, prompt, chosen, False, steps, declare_cid=declare_cid, retry=sequence_check is None
                    )
            elif prompt.kind == "SELECT_TARGET" and indices is not None and not cancel:
                chosen = list(indices)
                chosen_label = ", ".join(
                    prompt.options[i].label if 0 <= i < len(prompt.options) else f"#{i}" for i in chosen
                )
                act_ok, act_err = self._exec_select_target(hwnd, prompt, chosen, steps, target_check=sequence_check)
            elif prompt.kind == "DIALOG" and indices is not None and not cancel:
                chosen = list(indices)
                if not chosen:
                    return ActionResult(
                        ok=False,
                        message=tr("act.dialog_needs_indices"),
                        prompt_kind=prompt.kind,
                        snapshot=snap,
                    )
                for ci in chosen:
                    if not (0 <= ci < len(prompt.options)):
                        return ActionResult(
                            ok=False,
                            message=tr("act.option_out_of_range", ci=ci, options_count=len(prompt.options) - 1),
                            prompt_kind=prompt.kind,
                            snapshot=snap,
                        )
                chosen_opts = [prompt.options[ci] for ci in chosen]
                chosen_label = ", ".join(o.label for o in chosen_opts)
                act_ok, act_err = self._exec_dialog(
                    hwnd, chosen_opts[0], steps, opts=chosen_opts, prompt=prompt
                )
            else:
                if cancel or index == -1:
                    pass_opt = next((o for o in prompt.options if o.action_type in ("pass", "cancel")), None)
                    if pass_opt is None and prompt.kind == "DIALOG" and len(prompt.options) >= 2:
                        pass_opt = prompt.options[1]
                    if pass_opt is None:
                        self._right_click_cancel(hwnd, steps, "generic_cancel")
                        act_ok, act_err = True, ""
                        chosen_label = tr("act.label_cancel")
                    else:
                        index = pass_opt.index
                        opt = pass_opt
                        chosen_label = opt.label
                        if prompt.kind in ("CHECK_TIMING", "CHECK_CHAIN", "SUMMON_CHANCE"):
                            act_ok, act_err = self._exec_timing_or_chain(hwnd, prompt, opt, steps)
                        elif prompt.kind == "DIALOG":
                            act_ok, act_err = self._exec_dialog(hwnd, opt, steps, prompt=prompt)
                        elif prompt.kind == "SELECT_TARGET":
                            act_ok, act_err = self._exec_select_target(hwnd, prompt, [opt.index], steps, target_check=sequence_check)
                        else:
                            self._right_click_cancel(hwnd, steps, "generic_cancel")
                            act_ok, act_err = True, ""
                else:
                    if index is None:
                        return ActionResult(
                            ok=False,
                            message=tr("act.needs_index", options_count=len(prompt.options) - 1),
                            prompt_kind=prompt.kind,
                            snapshot=snap,
                        )
                    if not (0 <= index < len(prompt.options)):
                        return ActionResult(
                            ok=False,
                            message=tr("act.option_out_of_range", ci=index, options_count=len(prompt.options) - 1),
                            prompt_kind=prompt.kind,
                            snapshot=snap,
                        )
                    opt = prompt.options[index]
                    chosen_label = opt.label
                    if prompt.kind == "DUEL_END":
                        act_ok, act_err = self._exec_duel_end(hwnd, opt, steps)
                    elif prompt.kind == "DRAW_PHASE" or opt.action_type == "draw":
                        act_ok, act_err = self._exec_draw(hwnd, steps)
                    elif prompt.kind in ("IDLE", "BATTLE"):
                        if opt.action_type == "phase":
                            act_ok, act_err = self._exec_phase_change(
                                hwnd, int(opt.meta["target_phase"]), steps
                            )
                        else:
                            if sequence_check and opt.action_type == "attack":
                                act_ok, act_err = self._exec_card_command(hwnd, opt, steps, retry=False,
                                                                         attack_check=sequence_check)
                            else:
                                act_ok, act_err = self._exec_card_command(hwnd, opt, steps, retry=sequence_check is None)
                    elif prompt.kind == "SELECT_PLACE":
                        act_ok, act_err = self._exec_select_place(hwnd, opt, steps, sequence_check)
                    elif prompt.kind == "SELECT_STAND":
                        act_ok, act_err = self._exec_select_stand(hwnd, opt, steps)
                    elif prompt.kind == "SELECT_TARGET":
                        act_ok, act_err = self._exec_select_target(hwnd, prompt, [opt.index], steps, target_check=sequence_check)
                    elif prompt.kind == "DIALOG":
                        act_ok, act_err = self._exec_dialog(hwnd, opt, steps, prompt=prompt)
                    elif prompt.kind in ("CHECK_TIMING", "CHECK_CHAIN", "SUMMON_CHANCE"):
                        act_ok, act_err = self._exec_timing_or_chain(hwnd, prompt, opt, steps)
                    else:
                        act_ok, act_err = False, tr("act.unsupported_kind", kind=prompt.kind)
        except Exception as exc:
            if declare_cid and isinstance(exc, Suspended):
                raise
            return ActionResult(
                ok=False,
                message=tr("act.exception", exc=exc),
                prompt_kind=prompt.kind,
                chosen_label=chosen_label,
                steps=steps,
                snapshot=snap,
            )

        if not act_ok:
            return ActionResult(
                ok=False,
                message=act_err or tr("act.failed"),
                prompt_kind=prompt.kind,
                chosen_label=chosen_label,
                steps=steps,
                snapshot=snap,
            )

        # Wait for state to advance to the next actionable prompt (or duel end)
        if wait_next:
            deadline = time.monotonic() + max(0.5, min(timeout_sec, 60.0))
            last_snap = snap
            was_duel_end = prompt.kind == "DUEL_END"
            stale_until = time.monotonic() + 2.5
            untouched, reclicks = True, 0  # untouched: every read since the click showed the very same prompt
            while time.monotonic() < deadline:
                time.sleep(0.05)
                cur = self.reader.read_snapshot()
                last_snap = cur
                if was_duel_end:
                    if not cur.in_duel:
                        return ActionResult(
                            ok=True,
                            message=tr("act.left_result"),
                            prompt_kind=prompt.kind,
                            chosen_label=chosen_label,
                            steps=steps,
                            snapshot=cur,
                        )
                    if not cur.duel_over and cur.needs_action and cur.prompt is not None:
                        return ActionResult(
                            ok=True,
                            message=tr("act.retried"),
                            prompt_kind=prompt.kind,
                            chosen_label=chosen_label,
                            steps=steps,
                            snapshot=cur,
                        )
                    continue
                if not cur.in_duel:
                    return ActionResult(
                        ok=True,
                        message=tr("act.done_left_duel"),
                        prompt_kind=prompt.kind,
                        chosen_label=chosen_label,
                        steps=steps,
                        snapshot=cur,
                    )
                if cur.duel_over:
                    if cur.prompt is not None and cur.prompt.kind == "DUEL_END":
                        return ActionResult(
                            ok=True,
                            message=tr("act.done_duel_over"),
                            prompt_kind=prompt.kind,
                            chosen_label=chosen_label,
                            steps=steps,
                            snapshot=cur,
                        )
                    # Wait briefly for DuelEndOperation step==8 to become clickable
                    continue
                if (
                    not cur.needs_action
                    or cur.prompt is None
                    or cur.prompt.signature != before_sig
                    or cur.log_size != snap.log_size
                ):
                    untouched = False
                elif sequence_check is None and untouched and reclicks < 2 and self._reclick_if_lost(hwnd, steps):
                    reclicks += 1
                    continue
                if cur.needs_action and cur.prompt is not None and cur.prompt.signature != before_sig:
                    # Never trust a single read: the old board lingers after an answer, and input opens
                    # ~50 ms before a list is shown (which then reads as a field target selection)
                    on_board = cur.prompt.kind in ("IDLE", "BATTLE")
                    if on_board and time.monotonic() < stale_until and self._command_submitted():
                        continue
                    time.sleep(0.2 if on_board else 0.12)
                    again = self.reader.read_snapshot()
                    if again.prompt is None or again.prompt.signature != cur.prompt.signature:
                        continue
                    cur = again
                    return ActionResult(
                        ok=True,
                        message=tr("act.done_next"),
                        advanced=True,
                        prompt_kind=prompt.kind,
                        chosen_label=chosen_label,
                        steps=steps,
                        snapshot=cur,
                    )
            return ActionResult(
                ok=True,
                message=(
                    tr("act.no_change")
                    if untouched and not was_duel_end
                    else tr("act.sent_timeout")
                ),
                prompt_kind=prompt.kind,
                chosen_label=chosen_label,
                steps=steps,
                snapshot=last_snap,
            )

        return ActionResult(
            ok=True,
            message=tr("act.done"),
            prompt_kind=prompt.kind,
            chosen_label=chosen_label,
            steps=steps,
            snapshot=self.reader.read_snapshot(),
        )

    def _exec_duel_end(self, hwnd: int, opt: PromptOption, steps: List[str]) -> Tuple[bool, str]:
        """Click nextButton ('确认') or retryButton ('重试') on DuelEndOperation."""
        want_retry = opt.action_type == "duel_end_retry" or opt.meta.get("duel_end") == "retry"
        deadline = time.monotonic() + 3.0
        target_btn: Optional[OwnedRef] = None
        while time.monotonic() < deadline:
            ctx = self._ctx()
            ctx.begin_snapshot()
            dc = ctx.get_class("YgomGame.Duel.DuelClient").try_get("instance")
            deo = dc.try_get("duelEndOperation") if isinstance(dc, OwnedRef) else None
            if isinstance(deo, OwnedRef) and deo.try_get("step") == 8:
                mobj = deo.try_get("msgObj")
                if isinstance(mobj, OwnedRef):
                    cand = mobj.try_get("retryButton" if want_retry else "nextButton")
                    if isinstance(cand, OwnedRef) and _vp_center(cand) is not None:
                        target_btn = cand
                        break
            time.sleep(0.1)
        if target_btn is None:
            return False, tr("act.no_end_button")
        return self._click_button(
            hwnd,
            target_btn,
            "DuelEndRetry" if want_retry else "DuelEndNext",
            steps,
            post_wait=0.8,
        )

    def read_ui(self, include_duel_field: bool = False) -> UISnapshot:
        """Read zero-OCR UI snapshot using exact current Master Duel client viewport."""
        ok, err = self.reader.ensure_connected()
        if not ok or self.reader._pid is None:
            return UISnapshot(connected=False, error=err)
        viewport = (3200.0, 1800.0)
        if IS_WINDOWS:
            hwnd = self.win.find_window(self.reader._pid)
            if hwnd:
                _, _, cw, ch = self.win.get_client_geometry(hwnd)
                if cw > 0 and ch > 0:
                    viewport = (float(cw), float(ch))
        return self.reader.read_ui_snapshot(
            pid=self.reader._pid, viewport=viewport, include_duel_field=include_duel_field
        )
