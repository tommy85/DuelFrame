"""Alternate print and finish selection must agree with the game editor."""
from collections import Counter
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from duelframe.cards import Cards
from duelframe.live.decks import (
    EditorChanged, artwork, collection_motion, encode, grid_offset, grid_owner, print_counts, saved_prints, search_visible,
    CollectionTarget, scroll_observation, next_print, template_cells, verify_added,
)
from duelframe.windows.il2cpp import OwnedContext, SnapshotAddressError


class Prints(unittest.TestCase):
    def setUp(self):
        self.catalogue = Cards([(9,17,1,1,4,0,0), (20,17,1,1,4,0,0)], artworks=[(10,9)],
                               md=[(30,9), (61,9), (11,20), (70,10)], md_artworks=[(61,30)])

    def test_variants_even_if_their_game_ids_are_larger(self):
        c = self.catalogue
        original = encode([30,30,30], [])
        selected, missing = artwork(original, {61:1, 70:1, 30:3}, c)
        self.assertEqual(selected, encode([61,70,30], []))
        self.assertEqual(missing, {})
        self.assertEqual(c.md_key(original), c.md_key(selected))
        self.assertEqual(artwork(encode([61,61], []), {30:1}, c), (encode([30,61], []), {9:1}))
        self.assertEqual(artwork(encode([30], [61]), {61:1,30:1}, c), (encode([61],[30]),{}))

    def test_finish_is_chosen_within_each_printing(self):
        selected, _ = artwork(encode([30]*3, [11]), {61:1,30:4,11:2}, self.catalogue)
        have = {61:dict(tn=1,p_n=1), 30:dict(tn=4,n=2,p1n=1,p_p2n=1), 11:dict(tn=2,p_p1n=1,n=1)}
        self.assertEqual(print_counts(selected, have), {(61,1):1,(30,3):1,(30,2):1,(11,2):1})
        self.assertEqual(print_counts(encode([30]*3,[]), {30:dict(tn=1,p2n=1)}), {(30,3):1,(30,1):2})
        for row in (dict(n=1,tn=2), dict(tn=1,n=-1,p1n=2), dict(tn=2,n=1,p2n=True)):
            with self.assertRaises(ValueError):
                print_counts(encode([30],[]), {30:row})

    def test_basic_placeholders_can_share_the_last_exhausted_foil_cell(self):
        for fields, route in ((dict(p1n=1), [(2,2),(1,2),(1,2)]),
                              (dict(p_p2n=1), [(3,3),(1,3),(1,3)]),
                              (dict(p2n=1,p_p1n=1), [(3,3),(2,2),(1,2)]),
                              (dict(p1n=1,p_n=1), [(2,2),(1,1),(1,1)]),
                              (dict(), [(1,1)]*3)):
            owned = {30:dict(tn=sum(fields.values()), **fields)}
            goal = print_counts(encode([30]*3, []), owned)
            cells = template_cells(goal, owned)
            have = Counter()
            for expected, source in route:
                self.assertEqual(next_print(goal,have,cells,30), (expected,source))
                self.assertEqual(next_print(goal,have,{},30), (expected,expected))
                have[30,expected] += 1
            self.assertEqual(have,goal)
            with self.assertRaises(EditorChanged):
                next_print(goal,have,cells,30)

    def test_template_never_changes_artwork_or_accepts_an_unexpected_foil(self):
        owned = {61:dict(tn=1,p1n=1)}
        goal = print_counts(encode([61,30],[]), owned)
        self.assertEqual(template_cells(goal,owned),{})
        self.assertEqual(next_print(goal,Counter(),{},30),(1,1))
        with self.assertRaises(EditorChanged):
            next_print(goal,Counter({(61,3):1}),{},61)

    def test_exact_receipt_for_each_copy_before_any_further_edit(self):
        initial = Counter({(30,2):1, (77,3):1})
        click = (30,1,2)
        correct = initial + Counter({(30,1):1})
        verify_added(initial,correct,click)
        self.assertEqual(initial[(30,1)],0)
        for wrong in (initial, initial + Counter({(30,2):1}), initial + Counter({(30,1):2}),
                      initial + Counter({(61,1):1}), correct - Counter({(77,3):1})):
            with self.assertRaises(EditorChanged):
                verify_added(initial,wrong,click)
        with self.assertRaises(EditorChanged):
            verify_added(None,correct,click)

    def test_saved_r_array_has_the_same_shape_as_the_card_list(self):
        deck = dict(m=dict(ids=[30,61,30],r=[2,1,3]),e=dict(ids=[11],r=[3]))
        self.assertEqual(saved_prints(deck), Counter({(61,1):1,(30,2):1,(30,3):1,(11,3):1}))
        for array in ([1,2], [1,2,4], None, [1,False,3]):
            deck["m"]["r"] = array
            with self.assertRaises(EditorChanged):
                saved_prints(deck)

    def test_virtual_list_uses_index_not_search_text_or_scroll_time(self):
        self.assertEqual(grid_offset(2444,3293,6,[-1,*range(1524,1560)]),151)
        self.assertEqual(grid_offset(0,100,6,list(range(72,100))),-14)
        for values in ([], [-1], [31,32,34], [2,2], [3,100], [-2,2], [False]):
            with self.assertRaises(EditorChanged):
                grid_offset(12,100,6,values)

    def test_cell_refresh_is_never_a_scroll_instruction(self):
        self.assertIsNone(collection_motion(0,1,6,[-1,0],False,None))
        self.assertIsNone(collection_motion(0,1,6,[-1],False,None))
        self.assertIsNone(collection_motion(26,200,6,list(range(36)),False,None))
        self.assertIsNone(collection_motion(60,200,6,list(range(36)),False,8))
        self.assertEqual(collection_motion(60,200,6,list(range(36)),False,9),8)
        self.assertEqual(collection_motion(0,200,6,list(range(36)),True,3),-2)

    def test_keyword_and_list_must_both_arrive_before_moving(self):
        before = (19, 4800, 24183)
        ready = (19, 4804, 3)
        self.assertFalse(search_visible(before, "Hero", before, "Hero", 24183))
        self.assertFalse(search_visible(before, "Hero", (19,4800,3), "Hero", 3))
        self.assertFalse(search_visible(before, "Hero", ready, "old", 3))
        self.assertFalse(search_visible(before, "Hero", ready, "Hero", 24183))
        self.assertTrue(search_visible(before, "Hero", ready, "HERO", 3))
        self.assertTrue(search_visible(before, "光", (20, 2, 3), "光", 3))

    def test_unreadable_snapshot_cannot_reach_the_reader_or_leave_cached_bytes(self):
        ctx = OwnedContext.__new__(OwnedContext)
        ctx.memory,ctx.cache,ctx.used = Mock(),{},{}
        for address in (0,65535,0x7fffffffffff-15,1 << 63):
            with self.assertRaises(SnapshotAddressError):
                ctx.bytes(address,16)
        ctx.memory.read.assert_not_called()
        self.assertEqual((ctx.cache,ctx.used),({},{}))
        self.assertFalse(ctx.validate_snapshot())
        with self.assertRaises(SnapshotAddressError):
            ctx.require_addresses()
        ctx.begin_snapshot()
        ctx.require_addresses()
        with self.assertRaises(ValueError):
            ctx.bytes(0x10000,0)
        ctx.memory.read.return_value = bytes(16)
        self.assertEqual(ctx.bytes(0x7fffffffffff-16,16),bytes(16))
        ctx.memory.read.assert_called_once_with(0x7fffffffffff-16,16)
        ctx.remember_hot()
        self.assertEqual(ctx.hot,[(0x7fffffffffff-16,16)])
        ctx.memory.read_many.return_value = []
        self.assertFalse(ctx.validate_snapshot())
        ctx.memory.read_many.return_value = [bytes(16)]
        self.assertTrue(ctx.validate_snapshot())

    def test_scroll_target_pins_first_draft_until_the_actual_button(self):
        ctx = Mock()
        card = dict(CardID=301,PremiumID=2)
        array = Mock()
        array.at.return_value = card
        fields = dict(_version=3,_size=9,_items=array)
        collection = SimpleNamespace(c=ctx,a=91,get=fields.get)
        vc = SimpleNamespace(c=ctx,a=31,get={"m_CardCollection":collection,"m_DeckView":Mock()}.get)
        with patch("duelframe.live.decks.live_cards",return_value=([(11,2)],[(22,3)])) as read:
            target = CollectionTarget(vc,collection,(91,3,9),8,301,2)
            target.check(vc,301,2)
            for value in (([(11,1)],[(22,3)]), ([(11,2)],[(22,1)])):
                read.return_value = value
                with self.assertRaises(EditorChanged):
                    target.check(vc,301,2)
            read.return_value = ([(11,2)],[(22,3)])
            for obj,key in ((fields,"_version"),(fields,"_size"),(card,"PremiumID"),(card,"CardID")):
                obj[key] += 1
                with self.assertRaises(EditorChanged):
                    target.check(vc,301,2)
                obj[key] -= 1
            vc.a = 33
            with self.assertRaises(EditorChanged):
                target.check(vc,301,2)

    def test_a_recycled_collection_needs_a_new_observation_not_a_repeated_gesture(self):
        actions = []
        def wheel():
            actions.append("moved")
            raise SnapshotAddressError("stale")
        scroll_observation(wheel,lambda:actions.append("verified"),lambda:actions.append("checked"))
        self.assertEqual(actions,["moved","checked","verified","checked"])
        self.assertIsNone(collection_motion(2445,3293,6,list(range(36)),False,405))
        self.assertLess(collection_motion(2445,3293,6,list(range(1524,1560)),False,405),405)

    def test_a_repaint_can_span_multiple_reads_but_only_one_gesture(self):
        gesture = Mock(side_effect=SnapshotAddressError("recycled"))
        refresh = Mock(side_effect=[SnapshotAddressError("same frame"),
                                    SnapshotAddressError("painting"), None])
        check = Mock()
        with patch("duelframe.live.decks.time.sleep") as wait:
            scroll_observation(gesture,refresh,check)
        gesture.assert_called_once_with()
        self.assertEqual((refresh.call_count, wait.call_count, check.call_count), (3,2,4))

    def test_repaint_cannot_hide_a_changed_draft_or_stop(self):
        for error in (InterruptedError(), EditorChanged("draft")):
            gesture = Mock(side_effect=SnapshotAddressError("recycled"))
            refresh = Mock(side_effect=[SnapshotAddressError("painting"),error])
            check = Mock(side_effect=[None,error] if isinstance(error,InterruptedError) else None)
            with patch("duelframe.live.decks.time.sleep"), self.assertRaises(type(error)):
                scroll_observation(gesture,refresh,check)
            gesture.assert_called_once_with()
            self.assertEqual(refresh.call_count, 1 if isinstance(error,InterruptedError) else 2)

    def test_an_unreadable_grid_fails_without_replaying_input(self):
        gesture = Mock(side_effect=SnapshotAddressError("stale"))
        refresh = Mock(side_effect=SnapshotAddressError("unavailable"))
        with patch("duelframe.live.decks.time.monotonic", side_effect=[10,12]), \
                self.assertRaisesRegex(EditorChanged,"could not be verified"):
            scroll_observation(gesture,refresh,Mock())
        gesture.assert_called_once_with()
        refresh.assert_called_once_with()

    def test_a_late_wakeup_cannot_start_another_read(self):
        gesture = Mock(side_effect=SnapshotAddressError("stale"))
        refresh = Mock(side_effect=[SnapshotAddressError("painting"), None])
        with patch("duelframe.live.decks.time.monotonic", side_effect=[10,11.99,12]), \
                patch("duelframe.live.decks.time.sleep"), self.assertRaises(EditorChanged):
            scroll_observation(gesture, refresh, Mock())
        refresh.assert_called_once_with()

    def test_stop_changed_editor_and_reader_failures_never_restart_a_scroll(self):
        for error in (EditorChanged("slot"), RuntimeError("reader")):
            gesture,refresh = Mock(side_effect=SnapshotAddressError("stale")),Mock(side_effect=error)
            with self.assertRaises(type(error)):
                scroll_observation(gesture,refresh,Mock())
            gesture.assert_called_once_with()
            refresh.assert_called_once_with()
        for error in (InterruptedError(),EditorChanged(),RuntimeError()):
            refresh = Mock()
            with self.assertRaises(type(error)):
                scroll_observation(Mock(side_effect=error),refresh,Mock())
            refresh.assert_not_called()
        stopped,refresh = Mock(side_effect=InterruptedError()),Mock()
        with self.assertRaises(InterruptedError):
            scroll_observation(Mock(side_effect=SnapshotAddressError("stale")),refresh,stopped)
        refresh.assert_not_called()

    def test_new_snapshot_is_bound_to_the_whole_editor(self):
        listing = SimpleNamespace(c=object())
        window = SimpleNamespace(a=93, c=listing.c, get=Mock())
        draft = ([(301, 2)], [(93, 1)])
        with patch("duelframe.live.decks.live_cards", return_value=draft):
            grid_owner(window, 93, listing, draft)
            with self.assertRaises(EditorChanged):
                grid_owner(window, 96, listing, draft)
            with self.assertRaises(EditorChanged):
                grid_owner(window, 93, listing, ([(301,1)], [(93,1)]))
            with self.assertRaises(EditorChanged):
                grid_owner(window, 93, SimpleNamespace(c=object()), draft)
