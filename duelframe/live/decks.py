"""Preview, import and independently read back a local Master Duel deck via Extra Hand."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from contextlib import closing
import json
from pathlib import Path
import sys
import time
from uuid import uuid4

from ..cards import Cards
from .session import load_deck


def encode(main, extra):
    return {"m": {"ids": list(main)}, "e": {"ids": list(extra)}, "s": {"ids": []}}


def export(deck, cards):
    sections = [[cards.md[mid] for mid in deck[z]["ids"]] for z in "me"]
    return "\n".join(map(str, ["#main", *sections[0], "#extra", *sections[1], "!side", ""]))


def artwork(deck, owned, cards):
    """Fill each copy independently. Several artworks can share a passcode."""
    by_code = defaultdict(list)
    for mid, code in sorted(cards.md.items()):
        by_code[cards.art.get(code, code)].append(mid)
    left = Counter(owned)
    missing = Counter()
    selected = {"m": [], "e": []}
    for part in selected:
        for original in deck[part]["ids"]:
            code = cards.md[original]
            base = cards.art.get(code, code)
            mid = next((x for x in [original, *by_code[base]] if left[x] > 0), None)
            if mid is None:
                missing[base] += 1
                mid = original
            else:
                left[mid] -= 1
            selected[part].append(mid)
    return encode(selected["m"], selected["e"]), dict(missing)


def contents(state):
    main, extra = ([x.cid for x in group for _ in range(x.count)] for group in (state.main_cards, state.extra_cards))
    if (len(main), len(extra)) != (state.main_count, state.extra_count):
        raise ValueError("the editor has not finished loading this deck")
    return encode(main, extra)


def check_deck(deck, cards):
    m, e = (deck[k]["ids"] for k in "me")
    if not (40 <= len(m) <= 60 and len(e) <= 15):
        raise ValueError("a Master Duel deck needs 40 to 60 main cards and up to 15 Extra Deck cards")
    for zone in "me":
        for mid in deck[zone]["ids"]:
            code = cards.md[mid]
            kind = cards.stats[cards.art.get(code, code)][0]
            extra = bool(kind & (0x40 | 0x2000 | 0x800000 | 0x4000000))
            if extra != (zone == "e"):
                raise ValueError(f"passcode {code} is in the wrong deck section")


def deck_manager(reader, actuator, stopped, report):
    """Use Extra Hand's verified clicks. While editing one recipe, read the
    current deck after each change without reloading the entire collection."""
    from md_mcp.deck import DeckCardEntry, DeckEditorState, DeckManager, RegulationRules, _vp_center
    from md_mcp.screen import send_custom_input
    from .clicks import CheckedInput

    def check_stop():
        if stopped():
            raise InterruptedError("the user stopped the import")

    actuator.win = CheckedInput(actuator.win, check_stop)

    class BatchManager(DeckManager):
        batch = None

        def _act_sync_deck(self, *args, **kwargs):
            before = super().get_editor_state()
            if not before.in_editor:
                raise RuntimeError("open the deck editor first")
            self.batch = before.deck_id
            try:
                return super()._act_sync_deck(*args, **kwargs)
            finally:
                self.batch = None

        def _click_selection_btn(self, *args, **kwargs):
            check_stop()
            return super()._click_selection_btn(*args, **kwargs)

        def _act_add_card(self, *args, **kwargs):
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
            result = super()._act_search(*args, **kwargs)
            if self.batch is not None and result.ok:
                self.search_until = time.monotonic() + 2
                self.scrolling = True
            return result

        def _find_collection_card_button(self, ctx, vc, target_cid):
            visited = set()
            while True:
                button = super()._find_collection_card_button(ctx, vc, target_cid)
                if self.batch is None:
                    return button
                hwnd, error = self._require_window()
                if hwnd is None:
                    raise RuntimeError(error)
                _, _, _, height = self.actuator.win.get_client_geometry(hwnd)
                # The collection keeps a row above and below the viewport
                # mounted. Never click a card behind the search box.
                if button is not None and 0.05 <= _vp_center(button)[1] / height <= 0.70:
                    return button
                if not getattr(self, "scrolling", False):
                    return None
                if stopped():
                    raise InterruptedError("the user stopped the import")
                if time.monotonic() < self.search_until:
                    time.sleep(0.08)
                else:
                    rows = self._read_visible_collection(ctx, vc, RegulationRules(), {}, {}, {})
                    signature = tuple((x.cid, round(x.y / 10)) for x in rows)
                    if not rows or signature in visited:
                        return None
                    visited.add(signature)
                    # Common words in a card name can match dozens of
                    # descriptions. Traverse actual pages until the exact
                    # ID appears or the collection stops moving.
                    direction = 1 if button is not None and _vp_center(button)[1] / height > 0.70 else -1
                    check_stop()
                    send_custom_input(hwnd, "scroll", x=0.84, y=0.57, delta=direction * 2, steps=1, post_wait_ms=400)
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

    return BatchManager(reader, actuator)


class Editor:
    def __init__(self, manager, folder, report, stopped=lambda: False):
        self.m, self.folder, self.report, self.stopped = manager, Path(folder), report, stopped
        self.cards = Cards.load()

    def context(self):
        ctx, error = self.m._connect_ctx()
        if ctx is None:
            raise ConnectionError(error)
        return ctx, self.m._get_s_data(ctx)

    def plan(self, path):
        original = load_deck(path)
        check_deck(original, self.cards)
        ctx, data = self.context()
        owned = {i: v.get("tn", 0) for i, v in self.m._read_owned_details(ctx, data).items()}
        if not owned:
            raise RuntimeError("the collection is not available")
        deck, missing = artwork(original, owned, self.cards)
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

    def import_deck(self, path, name, replace=None, allow_missing=False):
        deck, missing = self.plan(path)
        if missing and not allow_missing:
            raise ValueError("missing copies, enable templates to save unowned cards")
        if not name.strip() or len(name) > 30 or any(ord(c) < 32 for c in name):
            raise ValueError("invalid deck name")
        summary = self.m.get_account_summary()
        if not summary.connected or summary.error:
            raise RuntimeError(summary.error or "could not read your decks")
        existing = {x.deck_id: x.name for x in summary.decks}
        requested = next((k for k, v in existing.items() if str(k) == replace or v == replace), None)
        if replace is not None:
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
            if sum((have - want).values()) > sum((have & want).values()):
                self.edit("reset_deck", confirm=True)
        self.edit("sync_deck", cards=spec, confirm=True, allow_unowned=allow_missing)
        after = self.m.get_editor_state()
        if (
            not after.in_editor
            or after.deck_id != active.deck_id
            or after.deck_name != name
            or self.cards.md_key(contents(after)) != self.cards.md_key(deck)
        ):
            raise RuntimeError("the editor contents differ from the YDK, save cancelled")
        self.edit("save")
        # Read the saved deck list, independently of the still-open editor.
        summary = self.m.get_account_summary()
        ids = [
            x.deck_id
            for x in summary.decks
            if x.name == name and (x.deck_id == requested if requested is not None else x.deck_id not in existing)
        ]
        _, data = self.context()
        cache = self.m._read_deck_list_cache(data)
        if len(ids) != 1 or ids[0] not in cache or self.cards.md_key(encode(*cache[ids[0]])) != self.cards.md_key(deck):
            raise RuntimeError("could not verify the saved deck in the client's deck list")
        self.folder.mkdir(parents=True, exist_ok=True)
        key = self.cards.md_key(deck)
        (self.folder / (key + ".json")).write_text(json.dumps(encode(*cache[ids[0]])), "utf8")
        self.report("verified", name=name, key=key, missing=missing, legal=bool(after.audit and after.audit.is_legal))
        return ids[0]


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--deck", type=Path, required=True)
    p.add_argument("--extra-hand", type=Path)
    p.add_argument("--out", type=Path, default=Path("decks"))
    p.add_argument("--save", action="store_true", help="apply the import, otherwise preview only")
    p.add_argument("--name")
    p.add_argument("--replace", help="exact deck name or numeric ID to replace after backup")
    p.add_argument("--allow-missing", action="store_true", help="save as a template even with missing copies")
    p.add_argument("--stop", type=Path)
    a = p.parse_args(argv)
    if a.extra_hand:
        sys.path.insert(0, str(a.extra_hand.resolve(strict=True)))
    from md_mcp.actuator import MasterDuelActuator
    from md_mcp.reader import MasterDuelReader

    def report(event, **details):
        print(json.dumps(dict(event=event, **details), ensure_ascii=False), flush=True)

    with closing(MasterDuelReader()) as reader:

        def stopped():
            return a.stop is not None and a.stop.exists()

        manager = deck_manager(reader, MasterDuelActuator(reader), stopped, report)
        editor = Editor(manager, a.out, report, stopped)
        if a.save:
            editor.import_deck(a.deck, a.name or a.deck.stem, a.replace, a.allow_missing)
        else:
            editor.plan(a.deck)


if __name__ == "__main__":
    main()
