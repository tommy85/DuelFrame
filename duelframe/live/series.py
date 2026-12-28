"""Advance from a verified outcome to the same lobby. Never start the first match."""

from __future__ import annotations

import time

from .clicks import CheckedInput
from .events import ONLINE, ROOM, RANKED
from .focus import Suspended, active
from .press import press

REWARDS = {"DuelResultViewController", "ColosseumResultViewController", "DuelpassResultViewController",
           "ColosseumDuelResultViewController", "DuelResultViewController_Rank"}


def words(button):
    return {s.strip().casefold() for s in (button.match_label, *button.texts) if s}


def unique(buttons):
    if len(buttons) > 1:
        raise ValueError("发现多个匹配按钮，自动连打已停止。")
    return buttons[0] if buttons else None


def result_button(ui):
    """Only the forward button on a completed duel. Never dismiss general dialogs."""
    if ui.dialog_stack or not ui.duel_over or not ui.in_duel or ui.top_view != "DuelClient":
        return None
    return unique([b for b in ui.buttons if b.group == "DuelEndMessage"
                   and b.go_path.endswith("/NextButton")])


def reward_button(ui):
    if ui.dialog_stack or ui.top_view not in REWARDS:
        return None
    if ui.top_view == "DuelResultViewController":
        back = unique([b for b in ui.buttons if b.group == "DuelResultGroup" and b.go_path == "MenuButtons/BackButton"])
        if back is not None:
            return back
    return unique([b for b in ui.buttons if
                   b.go_path.rsplit("/", 1)[-1] in {"ButtonNext", "NextButton", "ButtonOK", "ButtonOk",
                                                    "OKButton", "ButtonClose", "CloseButton", "ButtonResultNext"}
                   or words(b) & {"next", "ok", "confirm", "下一步", "下一个", "下一個", "确认", "确定", "次へ", "確認"}])


def other_queue(ui):
    """The matching view is shared by multiple queues, including events."""
    return any(text.strip().casefold() in {"rating duels", "rating match", "レート戦"}
               or any(marker in text.casefold() for marker in
                      ("duelist cup", "决斗者杯", "決鬥者盃", "デュエリストカップ"))
               for text in ui.dialog_texts)


def next_button(ui, mode):
    """No navigation from Home or into any other room, queue or event."""
    if ui.dialog_stack or ui.in_duel or ui.duel_over:
        return None
    if mode == ROOM and ui.top_view == "RoomViewController":
        # ENTRY (sit down), Standing by and Begin Duel can all share the
        # same UI object. Require the seated player's actual start action.
        return unique([b for b in ui.buttons if b.group == "Room" and b.go_path == "EntryButtonGroup/ButtonEntry"
                       and words(b) & {"begin duel", "开始决斗", "開始決鬥", "决斗开始", "決鬥開始", "デュエル開始"}])
    if mode == RANKED and ui.top_view == "ColosseumInfoViewController":
        if other_queue(ui) or not {s.strip().casefold() for s in ui.dialog_texts} & {
                "standard", "标准", "標準", "スタンダード"}:
            return None
        return unique([b for b in ui.buttons if b.group == "ColosseumInfo"
                       and b.go_path in ("TemplateDeckButton/ButtonPlay", "ButtonDuel") and b.match_label.strip() == "DUEL"])
    return None


def opponent_chooses(ui):
    return getattr(ui, "toss", None) == "tails" or any(
        "对手正在选择" in text or "对方正在选择" in text or "對手正在選擇" in text
        or "opponent is choosing" in text.casefold() or "opponent is deciding" in text.casefold()
        for text in ui.dialog_texts)


def turn_button(ui, mode, second, *, standard=False):
    if ui.dialog_stack or ui.in_duel or ui.duel_over or getattr(ui, "toss", None) == "conflict":
        return None
    if mode == RANKED and (not standard or other_queue(ui)):
        return None
    matching = "PvpMenuMatchingViewController" + ("_Room" if mode == ROOM else "")
    if mode not in ONLINE.values() or ui.top_view not in (matching, "DuelStartViewController"):
        return None
    if opponent_chooses(ui):
        return None
    firsts, seconds = [], []
    for b in ui.buttons:
        leaf = b.go_path.rsplit("/", 1)[-1]
        if leaf == "ButtonFirst" or words(b) & {"going first", "先攻"}:
            firsts.append(b)
        if leaf == "ButtonSecond" or words(b) & {"going second", "后攻", "後攻"}:
            seconds.append(b)
    if len(firsts) == len(seconds) == 1 and firsts[0] is not seconds[0]:
        return (seconds if second else firsts)[0]
    return None


def lobby(ui, mode):
    return (not ui.in_duel and not ui.dialog_stack and
            (mode == ROOM and ui.top_view == "RoomViewController" or
             mode == RANKED and ui.top_view == "ColosseumInfoViewController"))


class Series:
    """Each instance can issue at most one start, one toss choice and one result click.

    A new instance is created with the next reader only after a complete terminal
    observation and a return to the selected lobby. Waiting never repeats a click.
    """

    def __init__(self, hand, say, second=False):
        from ..windows.actuator import MasterDuelActuator

        self.mode, self.pid = hand.mode, hand.reader._pid
        self.check, self.say, self.second = hand.net.check, say, second
        self.focus = hand.focus
        self.driver = MasterDuelActuator(hand.reader)
        self.driver.win = CheckedInput(self.driver.win, self.check, self.focus)
        self.started = self.chosen = self.dismissed = False
        self.matched = self.standard = False
        self.room_transition = False
        self.next_poll = 0.0
        self.previous_match = None
        self.coin = None
        self.coin_conflict = False
        self.room_matched = False

    def read(self):
        self.check()
        ui = self.driver.read_ui()
        if not ui.connected or self.driver.reader._pid != self.pid:
            raise ConnectionError("游戏进程已改变，自动连打已停止。")
        return ui

    def click(self, button, action):
        self.check()
        window = self.driver.win.find_window(self.pid)
        if not window or button.btn_ref is None:
            raise ConnectionError("游戏窗口或按钮已消失。")
        # Use the exact object we just validated. An index from an earlier
        # snapshot could now belong to another button in a new window.
        win = self.driver.win
        win.delivery = lambda: press(self.driver, button.btn_ref, win.before_button, lambda: False, self.say)
        try:
            ok, error = self.driver._click_button(window, button.btn_ref, action, [], strict_hover=True)
        except Suspended:
            return False
        finally:
            win.delivery = None
        if not ok:
            # A score animation can remove its own Close button while
            # the pointer is approaching it. Strict hover sent no click.
            # Discard that stale object and inspect the new screen.
            self.check()
            if not active(self):
                return False
            current = self.read()
            if not any((b.group, b.go_path, b.btn_ptr) == (button.group, button.go_path, button.btn_ptr)
                       for b in current.buttons):
                self.say("control retired", button.group, button.go_path, current.top_view)
                return False
            raise RuntimeError(f"{action}未提交，自动连打已停止。{error}")
        self.say("对局操作", action)
        return True

    def start_next(self):
        if self.started:
            raise RuntimeError("已有匹配请求")
        while True:
            if not active(self):
                time.sleep(0.1)
                continue
            ui = self.read()
            if ui.dialog_stack or not lobby(ui, self.mode):
                raise RuntimeError("已离开原对局页面，自动连打已停止。")
            button = next_button(ui, self.mode)
            if button is not None:
                if self.click(button, "开始下一局"):
                    self.started = True
                    self.standard = self.mode == RANKED
                    return
                continue
            if self.mode == RANKED and any(b.group == "ColosseumInfo" and b.match_label.strip() == "DUEL" for b in ui.buttons):
                raise RuntimeError("无法确认标准排位，自动连打已停止。")
            time.sleep(0.25)

    def toss(self):
        """The user owns the first queue click. Either entrant can win the toss."""
        if time.monotonic() < self.next_poll or not active(self):
            return
        self.next_poll = time.monotonic() + 0.23
        ui = self.read()
        # Record UI changes only, without text from profiles, chat or
        # player names. A late button and an opponent's toss look alike
        # to the server, but require different treatment on this client.
        if hasattr(self, "previous_match"):
            state = (ui.top_view, ui.in_duel, ui.duel_over, self.matched,
                     tuple(ui.content_stack), tuple(ui.dialog_stack),
                     tuple((b.group, b.go_path) for b in ui.buttons))
            if state != self.previous_match:
                self.previous_match = state
                self.say("match screen", dict(view=ui.top_view, active=ui.in_duel, over=ui.duel_over,
                                               matched=self.matched, content=state[4], dialogs=state[5],
                                               buttons=state[6]))
        if ui.in_duel or ui.duel_over or ui.top_view == "DuelClient":
            return
        matching = "PvpMenuMatchingViewController" + ("_Room" if self.mode == ROOM else "")
        if (ui.dialog_stack or ui.top_view not in (matching, "DuelStartViewController", "", "Unknown")
                and (self.chosen or getattr(self, "coin", None) or getattr(self, "coin_conflict", False))):
            # An attempt can end before the first duel packet. Only
            # a fresh matching screen can authorize another choice.
            self.coin, self.coin_conflict, self.chosen = None, False, False
            self.room_matched = self.matched = self.room_transition = False
        if ui.dialog_stack:
            self.matched = self.standard = False
            self.room_matched = False
            if self.started:
                raise RuntimeError("匹配期间出现弹窗，已停止自动操作。")
            return
        if self.chosen:
            return
        if self.mode == RANKED:
            # The first start is manual. Bind even its toss to an observed
            # Standard lobby. The matching view alone does not identify it.
            if (ui.in_duel or ui.duel_over or other_queue(ui) or "RoomViewController" in ui.content_stack
                    or ui.top_view not in ("ColosseumInfoViewController", matching, "DuelStartViewController")):
                self.matched = self.standard = False
                return
            if ui.top_view == "ColosseumInfoViewController":
                if ui.buttons or ui.dialog_texts:
                    self.standard = next_button(ui, self.mode) is not None
                    self.matched = False
                return
            if not getattr(self, "standard", False):
                return
        if ui.top_view == matching:
            if self.mode == ROOM:
                self.room_matched = True
            self.matched = True
            self.room_transition = False
        elif ui.top_view == "DuelStartViewController":
            # A private room pops the matching controller, briefly shows
            # its table, then pushes the turn selector. If the table has
            # already reappeared, require the Room as the actual parent.
            parents = ui.content_stack[:-1]
            if (self.mode == RANKED and "RoomViewController" in parents
                    or self.mode == ROOM and "ColosseumInfoViewController" in parents
                    or getattr(self, "room_transition", False)
                    and (not parents or parents[-1] != "RoomViewController")):
                self.matched = self.standard = False
                return
            # Some builds briefly re-render the complete table before
            # opening the selector. Require both the Room parent and a
            # positive selector signal to resume after that transition.
            same_table = (self.mode == ROOM and getattr(self, "room_matched", False)
                          and parents and parents[-1] == "RoomViewController"
                          and getattr(ui, "toss", None) in ("heads", "tails"))
            if not self.matched and matching not in ui.content_stack and not same_table:
                return
        else:
            parent = "RoomViewController" if self.mode == ROOM else "ColosseumInfoViewController"
            if self.mode == ROOM and self.matched and ui.top_view == parent and ui.buttons:
                # The seated table (both Entry and Leave) can render
                # before the rest of the lobby. A complete lobby offers
                # the deck and navigation controls again.
                paths = {b.go_path for b in ui.buttons}
                self.room_transition = (
                    {"EntryButtonGroup/ButtonEntry", "EntryButtonGroup/ButtonLeave"} <= paths
                    and not paths & {"ButtonExit/Button", "ButtonDeck/ButtonDeck", "SafeArea/BackButton"}
                )
                self.matched = self.room_transition
            elif ui.top_view not in ("", "Unknown") and (ui.top_view != parent or ui.buttons):
                self.matched = False
                if ui.top_view != parent:
                    self.room_matched = False
            return
        button = turn_button(ui, self.mode, self.second, standard=getattr(self, "standard", False))
        # This is the opening toss only. The player who can choose may
        # deliberately go second. Never derive the toss from turn order.
        other = opponent_chooses(ui)
        own = button is not None or getattr(ui, "toss", None) == "heads"
        observed = "heads" if own else "tails" if other else None
        if (getattr(ui, "toss", None) == "conflict" or own and other
                or observed and getattr(self, "coin", None) not in (None, observed)):
            self.coin, self.coin_conflict = None, True
        if getattr(self, "coin_conflict", False):
            return
        if observed and getattr(self, "coin", None) is None:
            self.coin = observed
            if hasattr(self, "say"):
                self.say("toss", observed)
        if button is not None:
            self.chosen = bool(self.click(button, "后攻" if self.second else "先攻"))

    def leave_result(self, result):
        if not result["shadow"].get("through_end") or result["changed"] or result["unforeseen"]:
            raise RuntimeError("未核对到终局，不能继续连打。")
        self.say("终局已核对，等待返回当前模式。")
        handled = set()
        last = None
        while True:
            if not active(self):
                time.sleep(0.1)
                continue
            ui = self.read()
            if ui.dialog_stack:
                raise RuntimeError("结算时出现弹窗，请手动处理。")
            if lobby(ui, self.mode):
                return
            if ui.top_view in ("HomeViewController", "RoomViewController", "ColosseumInfoViewController") and not ui.in_duel:
                raise RuntimeError("离开当前模式，自动连打已停止。")
            roles = ui.top_view, tuple((b.group, b.go_path) for b in ui.buttons)
            if roles != last:
                self.say("等待结算", *roles)
                last = roles
            if not self.dismissed:
                button = result_button(ui)
                if button is not None:
                    self.dismissed = bool(self.click(button, "确认本局结果"))
            if self.mode == RANKED and (button := reward_button(ui)) is not None:
                key = ui.top_view, button.btn_ptr, button.go_path, button.match_label
                if key not in handled and self.click(button, "确认结算页面"):
                    handled.add(key)
            time.sleep(0.25)
