"""Advance from a verified outcome to the same lobby. Never start the first match."""

from __future__ import annotations

import time

from .clicks import CheckedInput
from .events import QUEUES, ROOM, RANKED, RANKED_MODES, RATING
from .focus import Suspended, active
from .press import press

REWARDS = {"DuelResultViewController", "ColosseumResultViewController", "DuelpassResultViewController",
           "ColosseumDuelResultViewController", "DuelResultViewController_Rank"}
RATING_RESULT = "ColosseumDuelResultViewController_Rate"
RATING_TITLES = {"rating duels", "rating duel", "rating match", "レート戦", "巅峰赛", "巔峰賽"}
STANDARD_TITLES = {"standard", "标准", "標準", "スタンダード"}
RATING_ENTRIES = {"enter rating duels", "进入巅峰赛", "進入巔峰賽", "レート戦へ", "レート戦に参加"}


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


def room_return_button(ui):
    """The room can have an extra score page after the end message."""
    if ui.top_view != "DuelResultViewController" or ui.in_duel or ui.dialog_stack:
        return None
    return unique([b for b in ui.buttons if b.group == "DuelResultGroup"
                   and b.go_path == "MenuButtons/BackButton" and b.btn_ptr])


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


def queue_kind(ui):
    """The matching view is shared with events. Contradictory evidence
    must not authorize a queue, even if the DUEL button looks identical."""
    kind = getattr(ui, "queue_kind", None)
    titles = {s.strip().casefold() for s in ui.dialog_texts}
    if kind == "other" or any(marker in t for t in titles for marker in
                             ("duelist cup", "决斗者杯", "決鬥者盃", "デュエリストカップ")):
        return "other"
    options = {kind} if kind else set()
    if titles & RATING_TITLES:
        options.add("rating")
    if titles & STANDARD_TITLES:
        options.add("ranked")
    return next(iter(options)) if len(options) == 1 else "other" if options else None


def ranked_lobby(ui):
    if not ui.dialog_stack and not ui.in_duel and not ui.duel_over and ui.top_view == "ColosseumInfoViewController":
        kind = queue_kind(ui)
        if kind in ("ranked", "rating"):
            return kind
    raise RuntimeError("请先进入标准排位或巅峰赛页面，无法识别队列时不启动连打。")


def other_queue(ui, mode=RANKED):
    kind = queue_kind(ui)
    return kind is not None and QUEUES.get(kind) != mode


def rating_score(ui):
    """The rating change is a dedicated result view, not a generic OK."""
    if (ui.top_view != RATING_RESULT or ui.dialog_stack and list(ui.dialog_stack) != [RATING_RESULT]
            or getattr(ui, "rating_changing", True)):
        return None
    target = getattr(ui, "rating_back", None)
    if target:
        return unique([b for b in ui.buttons if b.btn_ptr == target])
    return None


def rating_entry(ui):
    """Reopen Rating only when returning from a completed Rating duel."""
    if (ui.top_view != "ColosseumInfoViewController" or ui.dialog_stack or ui.in_duel or ui.duel_over
            or queue_kind(ui) != "ranked"):
        return None
    return unique([b for b in ui.buttons if b.group == "ColosseumInfo"
                   and b.go_path == "ButtonContent/HighlightButton" and words(b) & RATING_ENTRIES])


def next_button(ui, mode):
    """No navigation from Home or into any other room, queue or event."""
    if ui.dialog_stack or ui.in_duel or ui.duel_over:
        return None
    if mode == ROOM and ui.top_view == "RoomViewController":
        # ENTRY (sit down), Standing by and Begin Duel can all share the
        # same UI object. Require the seated player's actual start action.
        return unique([b for b in ui.buttons if b.group == "Room" and b.go_path == "EntryButtonGroup/ButtonEntry"
                       and words(b) & {"begin duel", "开始决斗", "開始決鬥", "决斗开始", "決鬥開始", "デュエル開始"}])
    if mode in RANKED_MODES and ui.top_view == "ColosseumInfoViewController":
        if QUEUES.get(queue_kind(ui)) != mode:
            return None
        return unique([b for b in ui.buttons if b.group == "ColosseumInfo"
                       and b.go_path in ("TemplateDeckButton/ButtonPlay", "ButtonDuel") and b.match_label.strip() == "DUEL"])
    return None


def opponent_chooses(ui):
    return getattr(ui, "toss", None) == "tails" or any(
        any(phrase in text for phrase in ("对手正在选择", "对方正在选择", "對手正在選擇", "對方正在選擇",
                                          "相手が選択中", "相手が選択してい", "相手が先攻・後攻を選択",
                                          "相手の選択を待ってい"))
        or "opponent is choosing" in text.casefold() or "opponent is deciding" in text.casefold()
        for text in ui.dialog_texts)


def turn_button(ui, mode, second, *, standard=False):
    if ui.dialog_stack or ui.in_duel or ui.duel_over or getattr(ui, "toss", None) == "conflict":
        return None
    if mode in RANKED_MODES and (not standard or other_queue(ui, mode)):
        return None
    matching = "PvpMenuMatchingViewController" + ("_Room" if mode == ROOM else "")
    if mode not in QUEUES.values() or ui.top_view not in (matching, "DuelStartViewController"):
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
             mode in RANKED_MODES and ui.top_view == "ColosseumInfoViewController"
             and QUEUES.get(queue_kind(ui)) == mode))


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
        self.room_visible = self.room_finished = False
        self.coin = None
        self.coin_conflict = False
        self.room_matched = False
        self.verify_deck = None

    def read(self):
        self.check()
        ui = self.driver.read_ui()
        if not ui.connected or self.driver.reader._pid != self.pid:
            raise ConnectionError("游戏进程已改变，自动连打已停止。")
        return ui

    def current_turn_button(self, ui):
        if (not self.matched or not self.standard or self.chosen or self.coin_conflict or self.coin != "heads"
                or "RoomViewController" in ui.content_stack or other_queue(ui, self.mode)):
            return None
        if (ui.top_view == "PvpMenuMatchingViewController"
                or ui.top_view == "DuelStartViewController" and "PvpMenuMatchingViewController" in ui.content_stack):
            if QUEUES.get(queue_kind(ui)) != self.mode:
                return None
        return turn_button(ui, self.mode, self.second, standard=True)

    def click(self, button, action):
        self.check()
        window = self.driver.win.find_window(self.pid)
        if not window or button.btn_ref is None:
            raise ConnectionError("游戏窗口或按钮已消失。")
        # Use the exact object we just validated. An index from an earlier
        # snapshot could now belong to another button in a new window.
        win = self.driver.win
        delivering = False
        def pressed():
            nonlocal delivering
            delivering = True

        def deliver():
            nonlocal delivering
            if getattr(self, "mode", None) == ROOM and action in ("先攻", "后攻"):
                # The same buttons can outlive our turn selector. Check
                # its parent and the acting player after the pointer moves.
                ui = self.read()
                current = turn_button(ui, ROOM, self.second)
                if (self.coin != "heads" or self.coin_conflict or self.chosen
                        or getattr(self, "turn_context", None) != (ui.top_view, tuple(ui.content_stack))
                        or current is None or not current.btn_ptr or current.btn_ptr != button.btn_ptr
                        or (current.group, current.go_path) != (button.group, button.go_path)):
                    raise Suspended("room turn selection changed before dispatch")
                return press(self.driver, button.btn_ref, win.before_button, lambda: False, self.say,
                             on_down=pressed)
            if getattr(self,"mode",None) == ROOM and action == "确认结算页面":
                # The button may disappear or yield to a dialog on hover.
                current = room_return_button(self.read())
                if not current or current.btn_ptr != button.btn_ptr:
                    raise Suspended("room result page changed before dispatch")
                return press(self.driver, button.btn_ref, win.before_button, lambda: False, self.say,
                             on_down=pressed)
            # Both ranked lobbies reuse the same Play object. Refuse a
            # changed binding after hovering, before starting the press.
            if getattr(self, "mode", None) in RANKED_MODES:
                if action == "开始下一局":
                    if self.verify_deck is None:
                        raise RuntimeError("尚未核对牌表，自动连打已停止。")
                    self.verify_deck()
                verify = {"开始下一局": lambda ui: next_button(ui, self.mode),
                          "确认巅峰赛分数": rating_score, "返回巅峰赛": rating_entry,
                          "先攻": self.current_turn_button, "后攻": self.current_turn_button}.get(action)
                if verify:
                    current = verify(self.read())
                    if (not current or not current.btn_ptr or current.btn_ptr != button.btn_ptr
                            or (current.group, current.go_path) != (button.group, button.go_path)):
                        raise RuntimeError("排位页面或操作控件已改变，自动连打已停止。")
                delivering = True
            return press(self.driver, button.btn_ref, win.before_button, lambda: False, self.say)
        win.delivery = deliver
        try:
            ok, error = self.driver._click_button(window, button.btn_ref, action, [], strict_hover=True)
        except Suspended:
            if delivering:
                if self.mode == ROOM:
                    if action in ("先攻", "后攻"):
                        raise RuntimeError("先后攻按钮已按下，未确认游戏回执，已停止自动操作。")
                    raise RuntimeError("房间结算按钮已按下，未确认返回，自动连打已停止。")
                raise RuntimeError("排位操作已开始但未能确认回执，为避免重复操作已停止连打。")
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
                    self.standard = self.mode in RANKED_MODES
                    return
                continue
            if self.mode in RANKED_MODES and any(b.group == "ColosseumInfo" and b.match_label.strip() == "DUEL" for b in ui.buttons):
                raise RuntimeError("无法确认原排位队列，自动连打已停止。")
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
        in_room = (self.mode == ROOM and ui.top_view == "DuelClient" and "RoomViewController" in ui.content_stack
                   and getattr(self, "room_matched", False))
        if not in_room and self.mode == ROOM:
            self.room_visible = self.room_finished = False
        if ui.in_duel or ui.duel_over or ui.top_view == "DuelClient":
            if in_room:
                if ui.in_duel and not ui.duel_over:
                    self.room_visible = True
                elif ui.duel_over and getattr(self,"room_visible",False) and result_button(ui) is not None:
                    self.room_finished = True
            return
        matching = "PvpMenuMatchingViewController" + ("_Room" if self.mode == ROOM else "")
        if (self.mode in RANKED_MODES and ui.top_view in ("ColosseumInfoViewController", matching)
                and queue_kind(ui) in ("ranked", "rating") and other_queue(ui, self.mode)):
            raise RuntimeError("排位队列已改变，自动连打已停止。")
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
        if self.mode in RANKED_MODES:
            # The first start is manual. Bind even its toss to an observed
            # lobby. The matching view alone does not identify it.
            if (ui.in_duel or ui.duel_over or other_queue(ui, self.mode) or "RoomViewController" in ui.content_stack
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
            if ui.top_view == matching and QUEUES.get(queue_kind(ui)) != self.mode:
                self.matched = False
                return
            if ui.top_view == "DuelStartViewController" and not self.matched:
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
            if (self.mode in RANKED_MODES and "RoomViewController" in parents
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
            self.turn_context = ui.top_view, tuple(ui.content_stack)
            try:
                self.chosen = bool(self.click(button, "后攻" if self.second else "先攻"))
            finally:
                self.turn_context = None

    def leave_result(self, result):
        if not result["shadow"].get("through_end") or result["changed"] or result["unforeseen"]:
            raise RuntimeError("未核对到终局，不能继续连打。")
        self.say("终局已核对，等待返回当前模式。")
        handled = set()
        score_done = returned = False
        last = None
        while True:
            if not active(self):
                time.sleep(0.1)
                continue
            ui = self.read()
            if self.mode == RATING and ui.top_view == RATING_RESULT:
                if ui.dialog_stack and list(ui.dialog_stack) != [RATING_RESULT]:
                    raise RuntimeError("分数页出现额外弹窗，自动连打已停止。")
                if not score_done and (button := rating_score(ui)):
                    score_done = self.click(button, "确认巅峰赛分数")
                elif not score_done and ui.buttons and not getattr(ui, "rating_changing", True):
                    raise RuntimeError("未能确认巅峰赛分数控件，自动连打已停止。")
                time.sleep(0.25)
                continue
            if ui.dialog_stack:
                raise RuntimeError("结算时出现弹窗，请手动处理。")
            if lobby(ui, self.mode):
                return
            if self.mode == RATING and ui.top_view == "ColosseumInfoViewController" and not ui.in_duel:
                if queue_kind(ui) == "ranked":
                    if not returned and (button := rating_entry(ui)):
                        returned = self.click(button, "返回巅峰赛")
                    elif not returned and ui.buttons:
                        raise RuntimeError("未找到巅峰赛入口，自动连打已停止。")
                    time.sleep(0.25)
                    continue
                if queue_kind(ui) is None and not ui.buttons:
                    time.sleep(0.25)
                    continue
            if ui.top_view in ("HomeViewController", "RoomViewController", "ColosseumInfoViewController") and not ui.in_duel:
                raise RuntimeError("离开当前模式，自动连打已停止。")
            roles = ui.top_view, tuple((b.group, b.go_path) for b in ui.buttons)
            if roles != last:
                self.say("等待结算", *roles)
                last = roles
            if not self.dismissed and not (self.mode == ROOM and returned):
                button = result_button(ui)
                if button is not None:
                    self.dismissed = bool(self.click(button, "确认本局结果"))
            if self.mode == ROOM and not returned and (button := room_return_button(ui)) is not None:
                returned = self.click(button, "确认结算页面")
            elif self.mode in RANKED_MODES and (button := reward_button(ui)) is not None:
                key = ui.top_view, button.btn_ptr, button.go_path, button.match_label
                if key not in handled and self.click(button, "确认结算页面"):
                    handled.add(key)
            time.sleep(0.25)
