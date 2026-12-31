"""Preview, import and independently read back a local Master Duel deck."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from contextlib import closing
import hashlib
import json
from pathlib import Path
import re
import time
import unicodedata
from uuid import uuid4

from ..cards import Cards, check_md_sections
from .session import load_deck


class EditorChanged(RuntimeError):
    """The requested editor or its contents can no longer be confirmed."""


def sections(deck):
    return tuple(tuple(sorted(deck[k]["ids"])) for k in ("m", "e"))


def live_cards(view, *, with_finish=False):
    """Both lists and every ID must be readable, including on an empty draft."""
    from ..windows.il2cpp import OwnedRef
    if not isinstance(view, OwnedRef) or view.try_get("isLoading", False):
        raise EditorChanged("editor view unavailable")
    result = []
    for key, limit in (("mainCardDataList", 100), ("extraCardDataList", 50)):
        group = view.try_get(key)
        length = group.try_get("_size") if isinstance(group, OwnedRef) else None
        if (type(length) is not int or not 0 <= length <= limit
                or not isinstance(group.try_get("_items"), OwnedRef)):
            raise EditorChanged("editor section unavailable")
        cards = group.as_list(limit)
        values = [x.try_get("CardID") for x in cards if isinstance(x, OwnedRef)]
        if len(values) != length or any(type(cid) is not int or cid <= 0 for cid in values):
            raise EditorChanged("incomplete section of the editor")
        if with_finish:
            finishes = [x.try_get("PremiumID") for x in cards]
            if any(type(p) is not int or p not in (1, 2, 3) for p in finishes):
                raise EditorChanged("unreadable finish in the editor")
            values = list(zip(values, finishes))
        result.append(values)
    return tuple(result)


def wording(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


# Both the warning and the exact pair of buttons are required. A
# template never authorizes generation, dismantling or an exchange.
TEMPLATE_SAVE = {
    "save deck this deck cannot be used for duels because it contains cards you do not own": ("save", "cancel"),
    "保存卡组此卡组包含未拥有的卡片,无法在决斗中使用": ("保存", "取消"),
    "保存卡組此卡組包含未擁有的卡片,無法在決鬥中使用": ("保存", "取消"),
    "デッキを保存しますこのデッキは未所持カードが投入されているためデュエルで使用できません": ("保存", "キャンセル"),
}


def editor_choice(ui, action, *, template=False):
    """Only a single positive button on a recognizable deck dialog."""
    if not ui.connected or len(ui.dialog_stack) != 1 or ui.in_duel:
        return None
    buttons = {wording(b.match_label) for b in ui.buttons}
    if any(wording(t) not in ("", wording(b.match_label)) for b in ui.buttons for t in b.texts):
        return None
    headers = {"confirm", "confirmation", "确认", "確認", "提示", "notice", "お知らせ"}
    text = " ".join(wording(t) for t in ui.dialog_texts if wording(t) not in buttons | headers)
    text = " ".join(text.split()).rstrip("?!。.？！")
    if re.search(r"[\u3040-\u30ff\u3400-\u9fff]", text):
        text = text.replace(" ", "")
    # The official Chinese editor uses 牌组. Other translations use
    # 卡组. Only normalise the noun, never a command or its negation.
    text = text.replace("牌组", "卡组").replace("牌組", "卡組")
    if re.fullmatch(r"(?:重置|清空|保存|储存|儲存)卡[组組]", text):
        return None  # The title can render before the confirmation body.
    prefix = r"(?:do you want to |would you like to |are you sure you want to )?"
    if action == "save" and template is True and text in TEMPLATE_SAVE:
        positive, negative = TEMPLATE_SAVE[text]
        if (len(ui.buttons) != 2 or buttons != {positive, negative}
                or not all(type(b.btn_ptr) is int and b.btn_ptr > 0 for b in ui.buttons)
                or ui.buttons[0].btn_ptr == ui.buttons[1].btn_ptr):
            return None
        return next(b for b in ui.buttons if wording(b.match_label) == positive)
    if action == "reset_deck":
        pattern = (prefix + r"(?:(?:remove|clear|delete|reset) all (?:the )?cards (?:in|from) (?:this|the|your) deck"
                   r"|(?:clear|reset) (?:this|the|your) deck)"
                   r"|deck reset all cards in the main and extra deck will be removed\. do you wish to proceed"
                   r"|(?:是否|确定要|確定要)?(?:清空|重置)(?:当前|目前|當前)?卡[组組][吗嗎]?"
                   r"|(?:是否|确定要|確定要)?(?:清空|移除|删除|刪除)(?:当前|目前|當前)?卡[组組]中?的?(?:所有|全部)卡片?[吗嗎]?"
                   r"|(?:卡[组組]重置)?(?:将|將)?(?:清空|移除|刪除|删除)主卡[组組](?:和|与|與|及)[额額]外卡[组組]中?的?(?:所有|全部)卡片?[。,，]?(?:是否|确定|確定)(?:要)?(?:继续|繼續)[吗嗎]?"
                   r"|重置卡组即将移除主卡组、额外卡组中的全部卡片。是否执行"
                   r"|重置卡組即將移除主卡組、額外卡組中的全部卡片。是否執行"
                   r"|(?:この)?デッキを(?:リセット|クリア)しますか"
                   r"|デッキのリセットメインデッキ、exデッキに入っているカードを全て取り除きます。よろしいですか"
                   r"|(?:デッキリセット)?(?:メインデッキ(?:・|と|、)エクストラデッキ|デッキ)(?:内)?のカードを"
                   r"(?:全て|すべて)(?:外|削除)します(?:か|。よろしいですか)")
        allowed = {"yes", "ok", "remove all", "clear", "reset", "是", "确定", "確定", "確認", "确认",
                   "清空", "はい", "リセット", "リセットする", "すべて外す", "全て外す"}
    elif action == "save":
        pattern = (prefix + r"save (?:this|the|your) deck|deck (?:was |has been )?saved|saved (?:this|the|your) deck"
                   r"|(?:是否|确定要|確定要|已)?(?:保存|储存|儲存)(?:当前|目前|當前)?卡[组組][吗嗎]?"
                   r"|卡[组組]已(?:保存|储存|儲存)|(?:この)?デッキを保存しま(?:すか|した)")
        allowed = {"ok", "yes", "save", "是", "确认", "確認", "确定", "確定", "保存", "储存", "儲存", "はい", "保存する"}
    else:
        return None
    if not re.fullmatch(pattern, text):
        return None
    matches = [b for b in ui.buttons if wording(b.match_label) in allowed]
    return matches[0] if len(matches) == 1 and matches[0].btn_ptr else None


def confirm_button(ui, action, pointer, *, template=False):
    selected = editor_choice(ui, action, template=template)
    return bool(selected and selected.btn_ptr == pointer)


def confirmed_notice(ui):
    """Distinguish a success receipt from the request to save."""
    return any(re.fullmatch(r"deck (?:was |has been )?saved|saved (?:your|this|the) deck|"
                            r"[卡牌][组組]已(?:保存|储存|儲存)|已(?:保存|储存|儲存)(?:当前|目前|當前)?[卡牌][组組]|"
                            r"(?:この)?デッキを保存しました", wording(t).rstrip("!。."))
               for t in ui.dialog_texts)


def accept_dialog(manager, hwnd, ui, action, sent, steps):
    """One verified press per operation. A slow unchanged dialog waits
    for its receipt. No unknown button or click failure counts as success."""
    button = editor_choice(ui, action, template=getattr(manager,"template",False))
    if not button or button.btn_ref is None:
        raise EditorChanged("unrecognized or ambiguous deck confirmation")
    kind = "saved" if action == "save" and confirmed_notice(ui) else action
    if kind in sent:
        if sent[kind] != button.btn_ptr or kind != next(reversed(sent)):
            raise EditorChanged("different deck dialog after submission")
        return
    if sent and not (kind == "saved" and list(sent) == ["save"]):
        raise EditorChanged("unexpected dialog after deck confirmation")
    action_name = "SaveDialog" if action == "save" else "ConfirmReset"
    sent[kind] = button.btn_ptr
    ok, message = manager._click_selection_btn(hwnd, button.btn_ref, f"{action_name}({button.label})",
                                                steps, post_wait=0.5)
    if not ok:
        raise EditorChanged("deck confirmation failed: " + message)


class Draft:
    """Identity and allowed changes at each stage of a confirmed import."""
    def __init__(self, pid, state, name, deck):
        self.pid, self.slot, self.rule = pid, state.deck_id, state.regulation_id
        self.before, self.after = state.deck_name, name
        self.start, self.goal = sections(contents(state)), sections(deck)
        self.action = "preview"

    def check(self, pid, slot, rule, name, cards):
        names = (self.before, self.after) if self.action == "rename_deck" else (
            self.before if self.action == "preview" else self.after,)
        if (pid, slot, rule) != (self.pid, self.slot, self.rule) or name not in names:
            raise EditorChanged("active game, slot, rules or deck name changed")
        if self.action == "sync_deck":
            for original, now, goal in zip(self.start, cards, self.goal, strict=True):
                a, b, c = map(Counter, (original, now, goal))
                if not (a & c) <= b <= (a | c):
                    raise EditorChanged("unexpected card change during import")
        elif self.action == "save":
            if cards != self.goal:
                raise EditorChanged("the deck changed before the save click")
        elif cards != self.start:
            raise EditorChanged("the initial draft changed")


def encode(main, extra):
    return {"m": {"ids": list(main)}, "e": {"ids": list(extra)}, "s": {"ids": []}}


def export(deck, cards):
    sections = [[cards.md[mid] for mid in deck[z]["ids"]] for z in "me"]
    return "\n".join(map(str, ["#main", *sections[0], "#extra", *sections[1], "!side", ""]))


def artwork(deck, owned, cards):
    """Prefer an owned alternate print, then the requested or ordinary
    print. All copies of the same artwork draw from one inventory."""
    by_code = defaultdict(list)
    for mid in sorted(cards.md):
        by_code[cards.name_code(mid)].append(mid)
    left = Counter(owned)
    missing = Counter()
    selected = {"m": [], "e": []}
    for part in selected:
        for original in deck[part]["ids"]:
            base = cards.name_code(original)
            def order(x):
                alternate = x in cards.md_artworks or cards.md[x] in cards.art
                return not alternate, x != original, x
            mid = min((x for x in by_code[base] if left[x] > 0), key=order, default=None)
            if mid is None:
                missing[base] += 1
                mid = original
            else:
                left[mid] -= 1
            selected[part].append(mid)
    return encode(selected["m"], selected["e"]), dict(missing)


def print_counts(deck, owned):
    """MD PremiumID 3, 2 and 1. Count protected and regular copies
    separately from rarity. Missing copies in a template use normal foil."""
    goal = Counter()
    for mid, need in Counter(i for section in sections(deck) for i in section).items():
        row = owned.get(mid, {})
        supply = {}
        for premium, key in ((3, "p2n"), (2, "p1n"), (1, "n")):
            fields = row.get(key, 0), row.get("p_"+key, 0)
            if any(type(n) is not int or n < 0 for n in fields):
                raise ValueError("invalid finish count")
            supply[premium] = sum(fields)
        if sum(supply.values()) != row.get("tn", 0):
            raise ValueError("incomplete finish information for the selected card")
        for premium, count in supply.items():
            take = min(count, need)
            if take:
                goal[mid, premium] = take
                need -= take
        if need:
            goal[mid, 1] += need
    return goal


def template_cells(goal, owned):
    """Only a missing basic copy may lack a cell of its own. If every
    owned copy is glossy or royal, MD accepts the same artwork's last
    owned cell and inserts a basic placeholder after those copies."""
    result = {}
    for (card, premium), count in goal.items():
        if premium != 1 or not count:
            continue
        row = owned.get(card, {})
        if (row.get("tn", 0) > 0 and not row.get("n") and not row.get("p_n")
                and row["tn"] == goal.get((card, 2), 0) + goal.get((card, 3), 0)):
            result[card] = 2 if goal.get((card, 2)) else 3
    return result


def next_print(goal, have, cells, card):
    """Return the expected draft finish and the cell to press."""
    for premium in (3, 2, 1):
        remaining = goal[card, premium] - have[card, premium]
        if remaining < 0:
            raise EditorChanged("an unexpected printing is in the draft")
        if remaining:
            return premium, cells.get(card, 1) if premium == 1 else premium
    raise EditorChanged("the requested printing is already complete")


def verify_added(before, current, pending):
    """Only one new copy with the planned finish acknowledges this click."""
    if before is None or not pending:
        raise EditorChanged("no checked printing before the click")
    card, expected, _ = pending
    after = before.copy()
    after[card, expected] += 1
    if after != current:
        raise EditorChanged("the editor added a different printing or quantity")


def saved_prints(deck):
    """Read the parallel card and finish lists in a saved deck."""
    from .session import _fields

    counts = Counter()
    for section in ("m", "e"):
        part = _fields(deck.get(section), 10)
        def column(key):
            values = part.get(key)
            if hasattr(values, "as_list"):
                length = values.try_get("_size")
                values = values.as_list(100)
                if length != len(values):
                    raise EditorChanged("partial saved deck")
            if not isinstance(values, list) or any(type(x) is not int for x in values):
                raise EditorChanged("missing saved print data")
            return values
        ids, finishes = column("ids"), column("r")
        if len(ids) != len(finishes) or any(n not in (1, 2, 3) for n in finishes):
            raise EditorChanged("inconsistent saved print data")
        counts.update(zip(ids, finishes))
    return counts


def saved_slot(data, slot, name):
    """Capture the persisted version independently of the draft widget."""
    from .session import _fields

    root = _fields(data.get("Deck"), 50)
    items = _fields(root.get("list"), 100)
    entries = {int(n): _fields(pair, 40) for n,pair in items.items() if str(n).isdecimal()}
    if not slot and type(root.get("num")) is int and root["num"] == 0 and not items:
        return {}
    if (not entries or len(entries) != len(items) or root.get("num") not in (None, len(entries))
            or any(row.get("deck_id", key) != key for key, row in entries.items())):
        raise EditorChanged("incomplete list of saved decks")
    cache = _fields(data.get("DeckList"), 100)
    result = {}
    for key, row in entries.items():
        versions = None
        if slot == key or not slot and row.get("name") == name:
            record = _fields(cache.get(str(key)), 20)
            if record:
                versions = saved_prints(record)
        result[key] = (row.get("name"), row.get("et"), versions)
    return result


def save_received(before, after, slot, name, goal):
    """The same stored value before and after is not a new receipt."""
    if not slot:
        if not before.keys() < after.keys() or len(after) != len(before)+1:
            return False
        slot, = after.keys()-before.keys()
    elif slot not in before or before.keys() != after.keys():
        return False
    current, old = after[slot], before.get(slot)
    if not current[2] or current[0] != name or goal is not None and current[2] != goal:
        return False
    renamed = old is not None and isinstance(old[0], str) and bool(old[0].strip()) and current[0] != old[0]
    if old is None or renamed or old[2] is not None and current[2] != old[2]:
        return True
    return type(old[1]) is int and type(current[1]) is int and current[1] > old[1]


def grid_offset(index, size, columns, displayed):
    """Positive means down. Unity leaves retired rows at index -1."""
    if (any(type(v) is not int for v in (index, size, columns)) or columns <= 0 or not 0 <= index < size
            or any(type(v) is not int or not -1 <= v < size for v in displayed)):
        raise EditorChanged("invalid collection indices")
    positions = sorted(v for v in displayed if v >= 0)
    if not positions or positions != list(range(positions[0], positions[-1]+1)):
        raise EditorChanged("the collection is still changing")
    mid = (positions[0] // columns + positions[-1] // columns) // 2
    return index // columns - mid


def collection_motion(index, size, columns, displayed, mounted, previous):
    """Only scroll a coherent grid toward an off-screen print.
    A position can precede both its card strip and its button by a frame."""
    current = [k for k in displayed if type(k) is int and k >= 0]
    if not current or index in current and not mounted:
        return None
    delta = grid_offset(index, size, columns, displayed)
    if not delta or previous is not None and abs(delta) >= previous:
        return None
    return delta


def collection_version(vc):
    rows = vc.get("m_CardCollection")
    return rows.a, rows.get("_version"), rows.get("_size")


COLLECTION_READY = 2.0
COLLECTION_POLL = 0.08


def scroll_observation(gesture, refresh, check_stop):
    """Stop the gesture at the first torn read. A repaint can outlast
    two consecutive reads. Wait for a new, validated editor snapshot
    without sending input. The caller measures the remaining distance
    from the new grid and never repeats the original gesture."""
    from ..windows.il2cpp import SnapshotAddressError
    try:
        gesture()
    except SnapshotAddressError:
        ready_by = time.monotonic() + COLLECTION_READY
        while True:
            check_stop()
            try:
                refresh()
                break
            except SnapshotAddressError as error:
                remaining = ready_by - time.monotonic()
                if remaining > 0:
                    time.sleep(min(remaining, COLLECTION_POLL))
                if remaining <= 0 or time.monotonic() >= ready_by:
                    raise EditorChanged("the collection view could not be verified") from error
        check_stop()


def search_visible(previous, keyword, current, query, displayed):
    """A new string in the input can precede publication of its grid."""
    return (current[:2] != previous[:2] and current[2] > 0 and current[2] == displayed
            and bool(keyword) and wording(keyword) == wording(query))


def grid_owner(vc, window, cards, expected):
    """A recycled collection cell is fine. A replaced editor or a
    changed draft is not. Compare both lists, including the finishes."""
    if (vc.a != window or vc.c is not cards.c
            or live_cards(vc.get("m_DeckView"), with_finish=True) != expected):
        raise EditorChanged("the draft or the active editor changed while scrolling")


class CollectionTarget:
    """Pin one draft, collection and printing until the card is pressed."""
    def __init__(self, vc, collection, stamp, index, card, finish):
        self.window, self.collection = vc.a, collection
        self.prints = live_cards(vc.get("m_DeckView"), with_finish=True)
        self.stamp, self.index, self.printing = stamp, index, (card,finish)
        vc.c.require_addresses()

    def check(self, vc, card, finish):
        grid_owner(vc, self.window, self.collection, self.prints)
        listing = vc.get("m_CardCollection")
        if ((listing.a,listing.get("_version"),listing.get("_size")) != self.stamp
                or (card,finish) != self.printing):
            raise EditorChanged("search results changed while scrolling")
        expected = listing.get("_items").at(self.index)
        if (expected.get("CardID"),expected.get("PremiumID")) != self.printing:
            raise EditorChanged("the target changed while scrolling")
        vc.c.require_addresses()


def contents(state):
    main, extra = ([x.cid for x in group for _ in range(x.count)] for group in (state.main_cards, state.extra_cards))
    if (len(main), len(extra)) != (state.main_count, state.extra_count):
        raise ValueError("the editor has not finished loading this deck")
    return encode(main, extra)


def check_deck(deck, cards):
    m, e = (deck[k]["ids"] for k in "me")
    if not (40 <= len(m) <= 60 and len(e) <= 15):
        raise ValueError("a Master Duel deck needs 40 to 60 main cards and up to 15 Extra Deck cards")
    check_md_sections(cards,deck)


def deck_manager(reader, actuator, stopped, report):
    """Use verified clicks. While editing one recipe, read the
    current deck after each change without reloading the entire collection."""
    from ..windows.deck import DeckCardEntry, DeckEditorState, DeckManager, _vp_center
    from ..windows.il2cpp import OwnedRef
    from ..windows.screen import scroll
    from .clicks import CheckedInput

    def check_stop():
        if stopped():
            raise InterruptedError("the user stopped the import")

    class EditorInput(CheckedInput):
        def wheel(self, wx, wy, delta, steps=1, step_delay=0.04, *, check=None):
            def bound_step():
                if check:
                    check()
                if manager.scroll_guard:
                    manager.scroll_guard()
                    check_stop()
            return super().wheel(wx, wy, delta, steps, step_delay, check=bound_step)

        def before_button(self):
            super().before_button()
            manager.check_selected()
            manager.check_print()
            if manager.bound is not None and (self.controller.pid != manager.bound.pid
                    or not manager.button or actuator._get_pointed_addr() != manager.button):
                raise EditorChanged("the selected window or button changed")
            check_stop()

        def require_foreground(self, hwnd=None, *, pointer=False):
            if manager.bound is not None:
                manager.check_selected()
                if self.controller.pid != manager.bound.pid:
                    raise EditorChanged("the selected window changed")
            super().require_foreground(hwnd, pointer=pointer)

    actuator.win = EditorInput(actuator.win, check_stop)

    class BatchManager(DeckManager):
        batch = None
        strict = False
        bound = None
        button = None
        confirming = False
        goal = None
        template = False
        cells = None
        pending_print = None
        before_add = None
        adding = False
        saving = False
        save_slot = None
        scroll_guard = None
        scroll_target = None
        pending_search = None
        active_search = None

        def _read_live_deck_cids(self, vc):
            return live_cards(vc.try_get("m_DeckView")) if self.strict else super()._read_live_deck_cids(vc)

        def check_selected(self):
            if self.bound is None:
                return
            ctx, _ = self._connect_ctx(self.bound.pid)
            if ctx is None:
                raise EditorChanged("the game is no longer available")
            manager = ctx.get_class("YgomGame.Menu.ContentViewControllerManager").get("Instance")
            stack = manager.get("viewStack") if isinstance(manager, OwnedRef) else None
            depth = stack.get("_size") if isinstance(stack, OwnedRef) else 0
            if type(depth) is not int or not 0 < depth <= 25:
                raise EditorChanged("no open editor in the current view stack")
            vc = stack.get("_items").at(depth-1)
            if not isinstance(vc, OwnedRef):
                raise EditorChanged("the active editor surface was not readable")
            if vc.class_name().split(".")[-1] not in ("DeckEditViewController", "DeckEditViewController2"):
                raise EditorChanged("the active view changed during import: " + vc.class_name().split(".")[-1])
            ids = live_cards(vc.try_get("m_DeckView"))
            self.bound.check(self.reader._pid, vc.try_get("m_DeckID"), vc.try_get("m_RegulationID"),
                             vc.try_get("m_DeckName"), sections(encode(*ids)))
            dialogs = ctx.get_class("YgomGame.Menu.DialogViewControllerManager").try_get("Instance")
            stack = dialogs.try_get("viewStack") if isinstance(dialogs, OwnedRef) else None
            size = stack.try_get("_size") if isinstance(stack, OwnedRef) else None
            ctx.require_addresses()
            if size != 0 or self.confirming:
                ui = self.actuator.read_ui()
                if (not self.confirming or size != 1 or ui.pid != self.bound.pid
                        or not confirm_button(ui, self.bound.action, self.button, template=self.template)):
                    raise EditorChanged("unexpected dialog in the editor")
            return vc

        def _require_window(self):
            result = super()._require_window()
            if self.bound is not None and (not result[0] or self.actuator.win.pid != self.bound.pid):
                raise EditorChanged("the window does not belong to the selected game")
            self.check_selected()
            return result

        def _act_sync_deck(self, *args, **kwargs):
            before = super().get_editor_state()
            if not before.in_editor:
                raise RuntimeError("open the deck editor first")
            if self.bound is not None and before.deck_id != self.bound.slot:
                raise EditorChanged("the selected editor changed before synchronising")
            self.batch = before.deck_id
            try:
                return super()._act_sync_deck(*args, **kwargs)
            finally:
                self.batch = None

        def _click_selection_btn(self, hwnd, btn, label, *args, **kwargs):
            check_stop()
            self.button = btn.a
            self.before_add = None
            self.adding = label.startswith(("AddCard(", "SelectForAdd("))
            self.saving = label == "SaveDeck" or label.startswith("SaveDialog(")
            self.confirming = label.startswith(("ConfirmReset(", "SaveDialog("))
            try:
                self.check_selected()
                result = super()._click_selection_btn(hwnd, btn, label, *args, **kwargs)
                if result[0] and label.startswith("AddCard(") and self.goal is not None:
                    verify_added(self.before_add, self.active_prints(self.batch), self.pending_print)
                return result
            finally:
                self.before_add = None
                if self.adding:
                    self.active_search = None
                    self.scrolling = False
                    self.scroll_target = None
                self.button, self.confirming, self.adding, self.saving = None, False, False, False

        def verify_search(self, vc):
            if self.active_search is not None:
                keyword, stamp = self.active_search
                if (wording(self._read_search_keyword(vc)) != keyword or collection_version(vc) != stamp
                        or vc.get("m_CollectionView").get("m_CardListArea").get("entityPoolController").get("m_DataCount") != stamp[2]):
                    raise EditorChanged("the search was replaced before selecting the card")

        def active_prints(self, slot):
            ctx, error = self._connect_ctx()
            if not ctx:
                raise EditorChanged(error)
            vc = self._find_deck_editor_vc(ctx)
            if not vc or vc.try_get("m_DeckID") != slot:
                raise EditorChanged("the editor slot changed")
            return self.read_prints(vc)

        @staticmethod
        def read_prints(vc):
            main, extra = live_cards(vc.try_get("m_DeckView"), with_finish=True)
            return Counter(main + extra)

        def check_print(self):
            if self.saving and self.goal is not None:
                if (self.save_slot is None or self.active_prints(self.save_slot) != self.goal
                        or self.actuator._get_pointed_addr() != self.button):
                    raise EditorChanged("deck printings changed before save")
            if not self.adding or self.goal is None:
                return
            ctx, _ = self._connect_ctx()
            vc = self._find_deck_editor_vc(ctx) if ctx else None
            if not vc or vc.try_get("m_DeckID") != self.batch or not self.pending_print:
                raise EditorChanged("the editor changed before adding a card")
            self.verify_search(vc)
            card, expected, premium = self.pending_print
            if self.scroll_target is not None:
                self.scroll_target.check(vc,card,premium)
            btn = super()._find_collection_card_button(ctx, vc, card, premium)
            have = self.read_prints(vc)
            ctx.require_addresses()
            if (not btn or btn.a != self.button or self.actuator._get_pointed_addr() != self.button
                    or next_print(self.goal, have, self.cells if self.template else {}, card)
                    != (expected, premium)):
                raise EditorChanged("the selected card or finish changed")
            self.before_add = have

        def _act_add_card(self, *args, **kwargs):
            self.active_search = self.pending_search = None
            self.scroll_target = None
            self.search_until = 0
            self.scrolling = False
            result = super()._act_add_card(*args, **kwargs)
            self.search_until = 0
            report(
                "added",
                card=result.details.get("cid"),
                count=result.details.get("added", 0),
                ok=result.ok,
                message=result.message if not result.ok else "",
            )
            if not result.ok:
                raise RuntimeError(f"card not added, leaving the editor open: {result.message}")
            return result

        def _act_search(self, *args, **kwargs):
            if self.batch is not None:
                self.check_selected()
                ctx, _ = self._connect_ctx(self.bound.pid)
                vc = self._find_deck_editor_vc(ctx) if ctx else None
                if not vc or vc.get("m_DeckID") != self.batch:
                    raise EditorChanged("collection editor changed before search")
                before = collection_version(vc)
            result = super()._act_search(*args, **kwargs)
            if self.batch is not None and result.ok:
                self.search_until = time.monotonic() + COLLECTION_READY
                self.scrolling = True
                self.pending_search = before, result.details["search_text"]
            return result

        def _find_collection_card_button(self, ctx, vc, target_cid):
            if self.batch is None or self.goal is None:
                return super()._find_collection_card_button(ctx, vc, target_cid)
            have = self.read_prints(vc)
            expected, premium = next_print(self.goal, have, self.cells if self.template else {}, target_cid)
            self.pending_print = target_cid, expected, premium
            remaining = None
            # A failed UI read must never authorize a wheel or a click.
            # End an unresponsive observation at the editor's search deadline.
            ready_by = max(self.search_until, time.monotonic() + COLLECTION_READY)
            while True:
                if self.pending_search:
                    previous, keyword = self.pending_search
                    area = vc.get("m_CollectionView").get("m_CardListArea")
                    pool = area.get("entityPoolController")
                    if not search_visible(previous, keyword, collection_version(vc),
                                          self._read_search_keyword(vc), pool.get("m_DataCount")):
                        check_stop()
                        if time.monotonic() >= ready_by:
                            raise EditorChanged("the new search results are not available")
                        time.sleep(COLLECTION_POLL)
                        self.check_selected()
                        ctx = self.reader._ctx
                        vc = self._find_deck_editor_vc(ctx)
                        if not vc or vc.get("m_DeckID") != self.batch:
                            raise EditorChanged("the editor changed while loading search results")
                        continue
                    self.pending_search = None
                    self.active_search = wording(keyword), collection_version(vc)
                self.verify_search(vc)
                if self.scroll_target is not None:
                    self.scroll_target.check(vc,target_cid,premium)
                button = super()._find_collection_card_button(ctx, vc, target_cid, premium)
                ctx.require_addresses()
                hwnd, error = self._require_window()
                if hwnd is None:
                    raise RuntimeError(error)
                _, _, _, height = self.actuator.win.get_client_geometry(hwnd)
                # The collection keeps a row above and below the viewport
                # mounted. Never click a card behind the search box.
                center = _vp_center(button) if button is not None else None
                if center is not None and 0.05 <= center[1] / height <= 0.70:
                    return button
                if not getattr(self, "scrolling", False):
                    # Resuming a verified draft must not reset a large
                    # search to the first page if it is already active.
                    active = self._read_search_keyword(vc)
                    if not active or wording(active) != wording(self._game_names.get(target_cid, "")):
                        return None
                    self.active_search = wording(active), collection_version(vc)
                    self.scrolling = True
                if stopped():
                    raise InterruptedError("the user stopped the import")
                # Search can match descriptions, sometimes thousands of
                # results. Use the game's filtered list and its virtual
                # grid indices, not names or the order of recycled cells.
                area = vc.get("m_CollectionView").get("m_CardListArea")
                pool = area.get("entityPoolController")
                ordered = vc.get("m_CardCollection")
                size = pool.get("m_DataCount")
                if not isinstance(ordered, OwnedRef) or type(size) is not int or not 0 <= size <= 100000:
                    raise EditorChanged("invalid collection")
                index = None
                if ordered.get("_size") == size:
                    stamp = (ordered.a, ordered.get("_version"), size)
                    if self.scroll_target is not None:
                        if stamp != self.scroll_target.stamp:
                            raise EditorChanged("collection order changed while scrolling")
                        index = self.scroll_target.index
                    else:
                        index = next((i for i, item in enumerate(ordered.as_list(size)) if isinstance(item, OwnedRef)
                                      and item.try_get("CardID") == target_cid and item.try_get("PremiumID") == premium), None)
                delta = None
                if index is not None:
                    cells = pool.get("m_EntityDataIndexTable").as_dict(200)
                    delta = collection_motion(index, size, pool.get("m_ConstraintCount"), list(cells.values()),
                                              center is not None, remaining)
                if delta is None:
                    if time.monotonic() >= ready_by:
                        raise EditorChanged("the selected printing was not bound to an actionable collection cell")
                    time.sleep(COLLECTION_POLL)
                else:
                    remaining = abs(delta)
                    check_stop()
                    report("collection", card=target_cid, finish=premium, total=size, index=index, distance=delta)
                    if self.scroll_target is None:
                        self.scroll_target = CollectionTarget(vc,ordered,stamp,index,target_cid,premium)
                    goal = self.scroll_target
                    validated = None
                    def confirm_grid(*, fresh=False):
                        nonlocal validated
                        if (not self.actuator.win.is_foreground(hwnd) or self.bound is None
                                or self.actuator.win.pid != self.bound.pid or self.reader._ctx is not ctx):
                            raise EditorChanged("the active deck window changed while scrolling")
                        # A repaint can replace view data without changing
                        # the actual selection. If the cached proof expires,
                        # establish a fresh one before sending any input.
                        if not fresh and validated is not None and validated.validate_snapshot():
                            return
                        current = self.check_selected()
                        if self.reader._ctx is not ctx:
                            raise EditorChanged("the editor reader changed during scroll")
                        self.verify_search(current)
                        goal.check(current,target_cid,premium)
                        if not ctx.validate_snapshot():
                            raise EditorChanged("the editor was changing when the scroll started")
                        validated = ctx
                    self.scroll_guard = confirm_grid
                    try:
                        scroll_observation(
                            lambda: scroll(self.actuator.win, hwnd, 0.84, 0.57, -2 if delta > 0 else 2,
                                           steps=max(1, abs(delta)-1), after=0.55),
                            lambda: confirm_grid(fresh=True), check_stop)
                    finally:
                        self.scroll_guard = None
                    ready_by = time.monotonic() + COLLECTION_READY
                ctx, error = self._connect_ctx()
                if ctx is None:
                    raise ConnectionError(error)
                vc = self._find_deck_editor_vc(ctx)
                if vc is None or vc.try_get("m_DeckID", 0) != self.batch:
                    raise RuntimeError("the editor changed during search")

        def get_editor_state(self, pid=None):
            if self.batch is None:
                return super().get_editor_state(pid)
            ctx, error = self._connect_ctx(pid)
            if ctx is None:
                raise ConnectionError(error)
            vc = self._find_deck_editor_vc(ctx)
            if vc is None or vc.try_get("m_DeckID", 0) != self.batch:
                raise RuntimeError("the active deck changed during import")
            main, extra = self._read_live_deck_cids(vc)

            def group(ids, section):
                return [DeckCardEntry(mid, n, self.db.name_by_cid(mid), section=section) for mid, n in Counter(ids).items()]

            return DeckEditorState(
                ok=True,
                in_editor=True,
                deck_id=self.batch,
                deck_name=vc.get("m_DeckName"),
                regulation_id=vc.get("m_RegulationID"),
                main_count=len(main),
                extra_count=len(extra),
                main_cards=group(main, "main"),
                extra_cards=group(extra, "extra"),
                show_unowned=self._read_show_unowned(ctx, vc),
            )

    manager = BatchManager(reader, actuator)
    return manager


class Editor:
    def __init__(self, manager, folder, report, stopped=lambda: False):
        self.m, self.folder, self.report, self.stopped = manager, Path(folder), report, stopped
        self.cards = Cards.load()
        self.draft = None
        self.goal = None

    def context(self):
        ctx, error = self.m._connect_ctx()
        if ctx is None:
            raise ConnectionError(error)
        return ctx, self.m._get_s_data(ctx)

    def plan(self, path):
        original = load_deck(path)
        check_deck(original, self.cards)
        ctx, data = self.context()
        details = self.m._read_owned_details(ctx, data)
        owned = {i: v.get("tn", 0) for i, v in details.items()}
        if not owned:
            raise RuntimeError("the collection is not available")
        deck, missing = artwork(original, owned, self.cards)
        self.goal = self.m.goal = print_counts(deck, details)
        self.m.cells = template_cells(self.goal, details)
        if self.cards.md_key(deck) != self.cards.md_key(original):
            raise ValueError("the chosen artwork changed the deck")
        self.report(
            "preview",
            file=Path(path).name,
            main=len(deck["m"]["ids"]),
            extra=len(deck["e"]["ids"]),
            missing=missing,
            key=self.cards.md_key(deck),
        )
        return deck, missing

    def edit(self, action, **kwargs):
        if self.stopped():
            raise InterruptedError("the user stopped the import")
        if self.draft is not None:
            self.draft.action = action
            self.m.check_selected()
        result = self.m.edit_action(action, **kwargs)
        if not result.ok or result.dry_run:
            raise RuntimeError(f"{action}: {result.message}")
        return result

    def backup(self, state):
        target = self.folder / "backups" / (time.strftime("%Y%m%d-%H%M%S-") + uuid4().hex[:8])
        target.mkdir(parents=True)
        before = contents(state)
        (target / "original.json").write_text(
            json.dumps(dict(before, name=state.deck_name, regulation=state.regulation_id), ensure_ascii=False), encoding="utf8"
        )
        (target / "original.ydk").write_text(export(before, self.cards), encoding="utf8")
        self.report("backup", path=str(target))
        return target

    def current(self, deck, expected=None, *, announce=False):
        """Bind confirmation to this draft and the proposed YDK, including printings."""
        self.m.strict = True
        ui = self.m.actuator.read_ui()
        if (not ui.connected or not ui.pid or ui.top_view not in ("DeckEditViewController", "DeckEditViewController2")
                or ui.dialog_stack or ui.in_duel):
            raise EditorChanged("the deck editor is not the active screen")
        self.m.reader.editor_pid = ui.pid
        state = self.m.get_editor_state(pid=ui.pid)
        if (not state.ok or not state.in_editor or type(state.deck_id) is not int
                or not isinstance(state.deck_name, str)):
            raise EditorChanged("open the intended deck in the editor first")
        before = contents(state)
        data = [ui.pid, state.deck_id, state.deck_name, state.regulation_id, sections(before), sections(deck)]
        if self.goal is not None:
            data += [sorted(self.m.active_prints(state.deck_id).items()), sorted(self.goal.items())]
        stamp = hashlib.sha256(json.dumps(data, separators=(",", ":")).encode()).hexdigest()
        if expected is not None and expected != stamp:
            raise EditorChanged("the editor or YDK changed since the preview")
        if announce:
            self.report("target", name=state.deck_name, slot=state.deck_id, main=state.main_count,
                        extra=state.extra_count, stamp=stamp)
        self.pid = ui.pid
        return state, stamp

    @staticmethod
    def _matches_slot(data, active):
        from .session import _fields
        entries = _fields(_fields(data.get("Deck"), 50).get("list"), 100)
        meta = _fields(entries.get(str(active.deck_id)), 40)
        slot, rule = meta.get("deck_id", active.deck_id), meta.get("regulation_id")
        return (type(slot) is int and slot == active.deck_id and meta.get("name") == active.deck_name
                and type(active.regulation_id) is type(rule) is int and rule == active.regulation_id)

    def _already_stored(self, active, name, deck, existing):
        """A template can become playable after crafting without any deck changes."""
        if (not active.deck_id or not self.goal or active.deck_name != name
                or existing.get(active.deck_id) != name or sections(contents(active)) != sections(deck)
                or self.m.active_prints(active.deck_id) != self.goal):
            return False
        from .session import _fields
        _, data = self.context()
        if not self._matches_slot(data, active):
            return False
        saved = self.m._read_deck_list_cache(data).get(active.deck_id)
        if saved is None or sections(encode(*saved)) != sections(deck):
            return False
        record = _fields(_fields(data.get("DeckList"), 100).get(str(active.deck_id)), 20)
        return saved_prints(record) == self.goal

    def import_deck(self, path, name, replace=None, allow_missing=False, *, current=False, expected=None):
        if (current and replace is not None) or (not current and expected is not None):
            raise ValueError("choose one import target")
        deck, missing = self.plan(path)
        self.m.template = bool(missing and allow_missing)
        if missing and not allow_missing:
            raise ValueError("missing copies, enable templates to save unowned cards")
        if not name.strip() or len(name) > 30 or any(ord(c) < 32 for c in name):
            raise ValueError("invalid deck name")
        if current:
            active, stamp = self.current(deck, expected)
        summary = self.m.get_account_summary(pid=self.pid) if current else self.m.get_account_summary()
        if not summary.connected or summary.error:
            raise RuntimeError(summary.error or "could not read your decks")
        existing = {x.deck_id: x.name for x in summary.decks}
        requested = next((k for k, v in existing.items() if str(k) == replace or v == replace), None)
        if current:
            # An unsaved new draft may have no persistent slot yet.
            if (summary.pid != self.pid or len(existing) != len(summary.decks) or len(existing) != summary.deck_count
                    or active.deck_id != 0 and active.deck_id not in existing):
                raise EditorChanged("the list of saved decks is incomplete")
            requested = active.deck_id or None
            if requested is None and summary.deck_max and summary.deck_count >= summary.deck_max:
                raise EditorChanged("the draft has no available deck slot")
            self.draft = self.m.bound = Draft(self.pid, active, name, deck)
            self.m.check_selected()
            backup = self.backup(active)
            if requested is not None:
                _, data = self.context()
                saved = self.m._read_deck_list_cache(data).get(requested)
                if saved is not None:
                    cached = encode(*saved)
                    (backup / "saved.ydk").write_text(export(cached, self.cards), encoding="utf8")
                    (backup / "saved.json").write_text(json.dumps(dict(cached, name=existing[requested]),
                                                                  ensure_ascii=False), encoding="utf8")
            self.current(deck, stamp)
        elif replace is not None:
            if requested is None or sum(str(k) == replace or v == replace for k, v in existing.items()) != 1:
                raise ValueError("specify the exact name or ID of a single deck to replace")
            active = self.m.get_editor_state()
            if not active.in_editor:
                self.edit("open_deck", deck_query=str(requested))
            active = self.m.get_editor_state()
            if (
                not active.in_editor
                or active.deck_id != requested
                or (active.deck_name != existing[requested] and not (str(requested) == replace and active.deck_name == name))
            ):
                raise RuntimeError("the editor opened a different deck")
            self.backup(active)
        else:
            if summary.deck_max and summary.deck_count >= summary.deck_max:
                raise RuntimeError("no free deck slots, select a deck to replace")
            self.edit("create_deck", name=name)
            active = self.m.get_editor_state()
            if not active.in_editor or active.deck_id in existing or active.main_count or active.extra_count:
                raise RuntimeError("expected a new empty deck")
        if not current and self.goal is not None:
            # A name or slot request must also remain bound to its
            # original editor through the final save confirmation.
            self.pid = summary.pid
            if not self.pid or self.m.reader._pid != self.pid:
                raise EditorChanged("the game changed while opening the selected deck")
            self.m.strict = True
            self.m.reader.editor_pid = self.pid
            self.draft = self.m.bound = Draft(self.pid, active, name, deck)
            self.m.check_selected()
        if self.stopped():
            raise InterruptedError("the user stopped the import")
        unchanged = requested is not None and self._already_stored(active, name, deck, existing)
        if unchanged:
            self.m.check_selected()
        else:
            self._sync(active, name, deck, allow_missing)
        after = self.m.get_editor_state()
        if (
            not after.in_editor
            or after.deck_id != active.deck_id
            or after.deck_name != name
            or sections(contents(after)) != sections(deck)
            or self.goal is not None and self.m.active_prints(active.deck_id) != self.goal
        ):
            raise RuntimeError("the editor contents differ from the YDK, save cancelled")
        if not unchanged:
            self.m.save_slot = active.deck_id
            try:
                self.edit("save")
            finally:
                self.m.save_slot = None
        return self._verify(after, name, deck, existing, requested, current, missing, unchanged)

    def _sync(self, active, name, deck, allow_missing):
        if active.deck_name != name:
            self.edit("rename_deck", name=name)
        # Pass MD IDs explicitly. Passwords with leading zeroes otherwise
        # collide with the numeric IDs accepted by the editor.
        spec = [
            dict(cid=mid, count=n, section=section)
            for zone, section in (("m", "main"), ("e", "extra"))
            for mid, n in Counter(deck[zone]["ids"]).items()
        ]
        self.report("editing", name=name, distinct=len(spec))
        if active.main_count + active.extra_count:
            have = Counter(x for part in "me" for x in contents(active)[part]["ids"])
            want = Counter(x for part in "me" for x in deck[part]["ids"])
            different_foil = self.goal is not None and any(
                want[mid] for mid, _ in self.m.active_prints(active.deck_id) - self.goal)
            if different_foil or sum((have - want).values()) > sum((have & want).values()):
                self.edit("reset_deck", confirm=True)
                if self.draft is not None:
                    self.draft.start = ((), ())
        if self.draft is not None:
            self.draft.action = "ready"
            self.m.check_selected()
        self.edit("sync_deck", cards=spec, confirm=True, allow_unowned=allow_missing)

    def _verify(self, after, name, deck, existing, requested, current, missing, unchanged):
        # Read the saved deck list, independently of the still-open editor.
        summary = self.m.get_account_summary(pid=self.pid) if current else self.m.get_account_summary()
        if current or unchanged:
            latest = {x.deck_id for x in summary.decks}
            if (not summary.connected or summary.error or summary.pid != self.pid or len(latest) != len(summary.decks)
                    or len(latest) != summary.deck_count or not set(existing) <= latest
                    or len(latest - set(existing)) != int(requested is None)):
                raise EditorChanged("the saved deck list changed unexpectedly")
        ids = [
            x.deck_id
            for x in summary.decks
            if x.name == name and (x.deck_id == requested if requested is not None else x.deck_id not in existing)
        ]
        _, data = self.context()
        if unchanged and not self._matches_slot(data, after):
            raise EditorChanged("the saved deck changed during verification")
        cache = self.m._read_deck_list_cache(data)
        if len(ids) != 1 or ids[0] not in cache or sections(encode(*cache[ids[0]])) != sections(deck):
            raise RuntimeError("could not verify the saved deck in the client's deck list")
        if self.goal is not None:
            from .session import _fields
            record = _fields(data.get("DeckList"), 100).get(str(ids[0]))
            if saved_prints(_fields(record, 20)) != self.goal:
                raise EditorChanged("saved artwork or finish differs from the import")
        if unchanged:
            self.m.check_selected()
            if self.m.active_prints(after.deck_id) != self.goal:
                raise EditorChanged("the draft finish changed during verification")
        self.folder.mkdir(parents=True, exist_ok=True)
        key = self.cards.md_key(deck)
        (self.folder / (key + ".json")).write_text(json.dumps(encode(*cache[ids[0]])), "utf8")
        self.report("verified", name=name, key=key, missing=missing, unchanged=unchanged,
                    legal=bool(after.audit and after.audit.is_legal))
        return ids[0]


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--deck", type=Path, required=True)
    p.add_argument("--out", type=Path, default=Path("decks"))
    p.add_argument("--save", action="store_true", help="apply the import, otherwise preview only")
    p.add_argument("--name")
    target = p.add_mutually_exclusive_group()
    target.add_argument("--replace", help="exact deck name or numeric ID to replace after backup")
    target.add_argument("--current", action="store_true", help="use only the current in-game editor, including unsaved changes")
    p.add_argument("--expect-current", help="require the draft and YDK confirmed by a --current preview")
    p.add_argument("--allow-missing", action="store_true", help="save as a template even with missing copies")
    p.add_argument("--stop", type=Path)
    a = p.parse_args(argv)
    if a.expect_current is not None and not (a.current and a.save):
        p.error("--expect-current requires --current --save")
    from ..windows.actuator import MasterDuelActuator
    from ..windows.reader import MasterDuelReader

    def report(event, **details):
        print(json.dumps(dict(event=event, **details), ensure_ascii=False), flush=True)

    with closing(MasterDuelReader()) as reader:

        def stopped():
            return a.stop is not None and a.stop.exists()

        manager = deck_manager(reader, MasterDuelActuator(reader), stopped, report)
        editor = Editor(manager, a.out, report, stopped)
        if a.save:
            editor.import_deck(a.deck, a.name or a.deck.stem, a.replace, a.allow_missing,
                               current=a.current, expected=a.expect_current)
        else:
            proposed, _ = editor.plan(a.deck)
            if a.current:
                editor.current(proposed, announce=True)


if __name__ == "__main__":
    main()
