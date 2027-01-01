"""Single-seat follower tests using synthetic states and local callbacks."""

import collections
import ctypes
import struct
import subprocess
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from duelframe.shadow import Follower, base, engine, pending, visible_board
from duelframe.shadow.learn import bare
from duelframe.shadow.ledger import Ledger, repeated_marks
from duelframe.shadow.shadow import Shadow, hand_state
from duelframe.cards import Cards

ROOT = Path(__file__).resolve().parents[2]


class Parts(unittest.TestCase):
    def test_auto_reply_requires_a_new_callback_state_or_observation(self):
        s = Shadow.__new__(Shadow)
        for kind in (2, 4, 5):
            def point(n=0):
                return SimpleNamespace(cursor=2, next=1, waiting=("RunDialog", kind, 1, 4, 0),
                                       high=b"high", low=bytearray(base.LOW), why="confirmed", n=n,
                                       ways=[[("DuelDlgSetResult", 0)]])
            s.stack = [point(1)]
            duplicate = point()
            duplicate.low[15636] = 3
            self.assertEqual(s.automatic(duplicate), 0)
            self.assertEqual(len(s.stack), 1)
            updated = point()
            updated.low[200] = 1
            self.assertEqual(s.automatic(updated), 1)
            same_new_request = point()
            same_new_request.next += 1
            self.assertEqual(s.automatic(same_new_request), 1)

    def test_payment_size_is_bound_only_in_an_empty_private_number_selector(self):
        prompt = ("RunDialog", 13, 97, 1 << 20 | 331, 1)
        work = bytearray(base.LOW)
        for at, value in ((pending.OPERATION, 1), (pending.STAGE, 10),
                          (pending.DIALOG_KIND, 13), (pending.DIALOG_PLAYER, 1)):
            struct.pack_into("<I", work, at, value)
        before = bytes(work)
        for ask, side, number in ((prompt, 1, 0), (prompt, 1, 16), (prompt, 0, 2),
                                  (("RunDialog", 13, 97, 0x0212014B, 1), 1, 2)):
            self.assertFalse(pending.payment(work, ask, side, number))
            self.assertEqual(bytes(work), before)
        self.assertTrue(pending.payment(work, prompt, 1, 2))
        self.assertEqual(pending.word(work, pending.COST_MASK), 4)
        self.assertFalse(pending.payment(work, prompt, 1, 3))
        self.assertEqual(sum(a != b for a, b in zip(before, work)), 1)

    def test_grave_cost_preserves_the_only_summoned_copy_for_a_revival(self):
        card = next(iter(base.EXTRA_MONSTERS))
        grave = base.GRAVE << 1 | 1
        top = grave | 1 << 6
        s = Shadow.__new__(Shadow)
        s.pile = lambda p, z: [5, 9]
        s.card = lambda uid: card
        s.next, s.cursor, s.stats = 0, 3, collections.Counter()
        s.want = [["CardMove", 0, base.EXTRA << 1 | 1, grave, card],
                  ["RunSpSummon", 5, 0, 0, card], ["CardMove", 0, 5, top, card],
                  ["CardHappen", top, card, 11 << 16, card],
                  ["CardMove", 1 << 24, top, base.OUT << 1 | 1, card],
                  ["CardLockon", 1, base.GRAVE, 0, 0], ["CardMove", 3 << 16, grave, 3, card]]
        s.uids = [5, 9, 9]
        s.asked = [dict(end=7, said=[dict(frame=dict(board=dict(cards=[])))])]
        self.assertEqual(s.activated_copy(1, base.GRAVE, card, 0, 9), 5)
        s.asked[0]["end"] = 6
        self.assertEqual(s.activated_copy(1, base.GRAVE, card, 0, 9), 9)
        s.asked[0]["end"] = 7
        s.want[1] = ["CardMove", 0, 6, 5, card]
        self.assertEqual(s.activated_copy(1, base.GRAVE, card, 0, 9), 9)

    def test_append_after_pile_payment_preserves_order_of_survivors(self):
        s = Shadow.__new__(Shadow)
        s.next = s.cursor = 0
        grave = base.GRAVE << 1
        s.want = [["CardLockon", 0, 2 << 8 | base.GRAVE, 1, 0],
                  ["CardMove", 0, 2 << 6 | grave, base.EXTRA << 1, 77],
                  ["CardMove", 12 << 16, 14, 2 << 6 | grave, 44]]
        cards = [dict(player=0, locate=base.GRAVE, index=i, card_id=cid) for i, cid in enumerate((55, 77, 44))]
        s.asked = [dict(end=3, said=[dict(frame=dict(board=dict(cards=cards)))])]
        self.assertEqual(s.departed_copy(0, base.GRAVE, 77, [77, 55, 77]), 0)
        cards[-1]["card_id"] = 22
        self.assertIsNone(s.departed_copy(0, base.GRAVE, 77, [77, 55, 77]))

    def test_field_shuffle_respects_individual_targets_without_revealing_names(self):
        s = Shadow.__new__(Shadow)
        book = s.book = Ledger(lambda *_: True)
        before = [book.new(0) for _ in range(4)]
        after = book.mix(1, before)
        s.owner = {1: 9, 2: 11, 3: 13, 4: 15}.__getitem__
        s.stats, s.next = collections.Counter(), 0
        s.want = [["Idle", 0, 0, 0, 0], ["MonstShuffle", 1, 23, 0, 0], ["DeckShuffle", 1, 0, 0, 0]]
        link = dict(number=1, player=0, card=11, zone=5)
        s.public = SimpleNamespace(chain=[dict(link, targets=[dict(slot=(1, 1, 0), uid=11), dict(slot=(1, 2, 0), uid=13)])])
        s.asked = [dict(end=3, said=[dict(facts=dict(chain=[dict(link, targets=[[1, 1, 0]])]))])]
        out = s.shuffled_targets(0, 1, [0, 1, 2, 4], after, [9, 11, 13, 15])
        self.assertEqual(sorted(out), [9, 11, 13, 15])
        self.assertEqual(out[1], 11)
        self.assertNotEqual(out[2], 13)
        self.assertFalse(book.sound([before[2], after[2]]))
        self.assertFalse(any(book.name))
        original = list(book.of)
        self.assertFalse(book.retain_targets(0, {after[0]: {1, 2, 3, 4}}))
        self.assertEqual(book.of, original)

    def test_private_forfeit_requires_both_public_rows_and_preserves_the_winner_lp(self):
        for result in (1, 2):
            for reason in (3, 4, 101):
                p = 2 - result
                rows = [["LifeSet", p, 0, 1, 0], ["DuelEnd", result, reason, 0, 0]]
                before = [6100, 4400]
                after = before.copy()
                after[p] = 0
                work = bytearray(base.LOW)
                for actual, outcome, kind, lp in (
                    (rows[1:], result, reason, after), (rows, 3-result, reason, after),
                    (rows, result, 1, after), (rows, result, reason, [0, 0]),
                    (rows, result, reason, before), (rows, result, 4 if reason == 3 else 3, after),
                    (rows, result, reason, [0, 4000] if p == 0 else [4000, 0]),
                ):
                    self.assertFalse(pending.forfeit(work, actual, outcome, kind, before, lp))
                    self.assertFalse(any(work))
                self.assertTrue(pending.forfeit(work, rows, result, reason, before, after))
                self.assertEqual(pending.word(work, pending.QUEUE), 0x22 + (p << 15) + (reason << 16))
                self.assertEqual(pending.word(work, pending.LENGTH), 1)
                committed = bytes(work)
                self.assertFalse(pending.forfeit(work, rows, result, reason, before, after))
                self.assertEqual(bytes(work), committed)

    def test_external_end_rejects_error_and_no_contest_even_with_zero_lp(self):
        for reason in (1, 100, 102):
            rows = [["LifeSet", 0, 0, 1, 0], ["DuelEnd", 2, reason, 0, 0]]
            work = bytearray(base.LOW)
            self.assertFalse(pending.forfeit(work, rows, 2, reason, [8000, 8000], [0, 8000]))
            self.assertFalse(any(work))

    def test_branch_counts_track_distinct_responses_within_each_checkpoint(self):
        stats = collections.Counter()
        p = base.Point()
        for answer in (0, 0, 1, 0, 2, 1):
            p.count_response([("DuelDlgSetResult", answer)], stats)
        base.Point().count_response([("DuelDlgSetResult", 1)], stats)
        self.assertEqual(stats, dict(decision_points=2, branched_points=1, alternate_responses=2))

    def test_blind_order_matches_only_disclosed_instances_without_probing(self):
        work = bytearray(base.LOW)
        struct.pack_into("<IIH3H", work, pending.OPERATION, pending.BLIND_GROUP, 2, 0, 40, 8, 22)
        disclosed = {8: 55, 22: 55, 40: 77}
        before = bytes(work)
        self.assertEqual(pending.blind_index(work, 3, disclosed, 77), 0)
        self.assertEqual(pending.blind_index(work, 3, disclosed, 55), 1)
        self.assertIsNone(pending.blind_index(work, 3, disclosed, 99))
        self.assertIsNone(pending.blind_index(work, 3, {8: 55, 22: 55, 44: 77}, 55))
        self.assertIsNone(pending.blind_index(work, 4, disclosed, 55))
        self.assertEqual(bytes(work), before)
        struct.pack_into("<H", work, pending.BLIND_UIDS, 8)
        self.assertIsNone(pending.blind_index(work, 3, disclosed, 55))
        struct.pack_into("<H", work, pending.BLIND_UIDS, 40)
        struct.pack_into("<I", work, pending.STAGE, 1)
        self.assertIsNone(pending.blind_index(work, 3, disclosed, 77))

    def test_other_players_blind_pick_is_a_single_public_exit(self):
        s = Shadow.__new__(Shadow)
        s.cursor, s.me, s.him, s.stats = 0, 0, 1, collections.Counter()
        s.waiting = ("RunList", 1, 138, 0, 1)
        s.e = SimpleNamespace(work=bytearray(base.LOW), list=lambda: dict(min=1, max=1, multi=False))
        struct.pack_into("<IIH3H", s.e.work, pending.OPERATION, pending.BLIND_GROUP, 2, 123, 18, 4, 22)
        s.public = SimpleNamespace(shown={base.DECK: ({4: 0, 22: 1, 18: 2}, {})})
        s.card = {4: 66, 18: 77, 22: 55}.__getitem__
        s.items = lambda: [[0, 0, base.DECK, 0, 0, 0]] * 3
        s.whose = lambda _: 0
        s.want = [["CardMove", 0, base.DECK << 1, base.HAND << 1, 55]]
        with patch.object(engine, "after", side_effect=AssertionError("unnecessary blind probe")):
            self.assertEqual(s.ways(), [[("DuelDlgSetResult", 1), ("DuelListSetIndex", 2)]])
            s.want[0][-1] = 0
            self.assertEqual(s.ways(), [])

    def test_extra_deck_disclosure_uses_the_current_batch_and_earlier_display_indices(self):
        work = bytearray(base.LOW)
        struct.pack_into("<I", work, pending.LENGTH, 1)
        struct.pack_into("<IHH", work, pending.QUEUE, pending.SHOW_GROUP, 3, 0xFFFD)
        struct.pack_into("<3H", work, pending.SHOW_UIDS, 7, 9, 11)
        cards = {7: 31, 9: 42, 11: 33, 13: 42, 15: 22}
        names = [(1, 42), (2, 42), (0, 31)]
        original = work.copy()
        for group in (names[:2], [(1, 42), (2, 42), (0, 33)], [(1, 42), (3, 22), (0, 31)],
                      [(1, 42), (1, 42), (0, 31)], [(1, 0), (2, 33), (0, 31)]):
            self.assertFalse(pending.displayed(work, group, cards, {7: 0}))
            self.assertEqual(work, original)
        self.assertTrue(pending.displayed(work, names, cards, {7: 0}))
        struct.pack_into("<3H", original, pending.SHOW_UIDS, 9, 13, 7)
        self.assertEqual(work, original)
        self.assertFalse(pending.displayed(work, names, cards, {7: 0}))
        struct.pack_into("<I", work, pending.QUEUE, 0)
        self.assertEqual(pending.reveal_count(work), 0)

    def test_extra_group_uses_current_cursor_and_not_retired_display_slots(self):
        for owner in (0,1):
            for start in (0,5,29):
                work = bytearray(base.LOW)
                struct.pack_into("<I",work,pending.LENGTH,1)
                struct.pack_into("<IHH",work,pending.QUEUE,pending.SHOW_GROUP,3,0xfffd)
                struct.pack_into("<I",work,pending.SHOW_CURSOR,start)
                a,b,c,d = (n+owner for n in (82,84,86,88))
                names = {a:21,b:22,c:23,d:24}
                if start:
                    struct.pack_into("<3H",work,pending.SHOW_UIDS,d,b,a)
                offset = pending.SHOW_UIDS + 2*start
                struct.pack_into("<3H",work,offset,b,c,a)
                expected = work.copy()
                struct.pack_into("<3H",expected,offset,a,c,d)
                self.assertTrue(pending.displayed(work,[(0,21),(1,23),(2,24)],names,{a:0}))
                self.assertEqual(work,expected)
                for cursor in (0xffff,0xffffffff,(pending.COST_MASK-pending.SHOW_UIDS)//2-2):
                    struct.pack_into("<I",work,pending.SHOW_CURSOR,cursor)
                    invalid = work.copy()
                    self.assertFalse(pending.displayed(work,[(0,22),(1,21),(2,24)],names,{}))
                    self.assertEqual(work,invalid)

    def test_group_callback_must_confirm_the_same_count_owner_and_first_member(self):
        for player in (0,1):
            for change in ("ok","owner","another","length","count","prompt","event","ended"):
                work = ctypes.create_string_buffer(base.LOW)
                struct.pack_into("<I",work,pending.LENGTH,1)
                struct.pack_into("<IHH",work,pending.QUEUE,pending.SHOW_GROUP,3,0xfffd)
                struct.pack_into("<I",work,pending.SHOW_CURSOR,5)
                struct.pack_into("<3H",work,pending.SHOW_UIDS+10,82+player,84+player,86+player)
                original = work.raw
                def step():
                    e.busy["probe"] = True
                    struct.pack_into("<I",work,pending.SHOW_CURSOR,7 if change=="count" else 8)
                    struct.pack_into("<I",work,pending.LENGTH,2 if change=="length" else 1)
                    p = 1-player if change=="owner" else player
                    struct.pack_into("<II",work,pending.QUEUE, (base.EXTRA*2+p)<<15 | pending.SHOW_MEMBER,
                                     (84 if change=="another" else 82)+player)
                    if change=="prompt":
                        e.waiting = ("RunDialog",3)
                    if change=="event":
                        e.events.append((1,))
                    return int(change=="ended")
                e = SimpleNamespace(work=work,events=[],busy={},waiting=None,step=step)
                self.assertEqual(pending.queued_reveal(e,player,3),change=="ok")
                self.assertEqual((work.raw,e.events,e.busy,e.waiting),(original,[],{},None))

    def test_complete_group_precedes_one_private_callback(self):
        from duelframe.shadow.extra import displays
        work = ctypes.create_string_buffer(base.LOW)
        struct.pack_into("<I",work,pending.LENGTH,1)
        struct.pack_into("<IHH",work,pending.QUEUE,pending.SHOW_GROUP,2,0xfffd)
        struct.pack_into("<I5H",work,pending.SHOW_CURSOR,3,84,80,82,84,82)
        seen = []
        class Game:
            def __call__(self,*args):
                return 0
            def step(self):
                seen.append(1)
                struct.pack_into("<I",work,pending.SHOW_CURSOR,5)
                struct.pack_into("<II",work,pending.QUEUE,base.EXTRA<<16 | pending.SHOW_MEMBER,84)
                return 0
        game = Game()
        game.work,game.waiting,game.events,game.busy = work,None,[],{}
        link = dict(number=1,player=1,zone=10,state=1,card=100)
        cards = {80:24,82:24,84:26}
        rows = [["ChainStep",257,10,0,100],["CardLockon",0,base.EXTRA,2,24],
                ["CardLockon",0,base.EXTRA|256,2,26]]
        s = SimpleNamespace(e=game,want=rows,cursor=1,asked=[dict(end=2)],next=0,
                            public=SimpleNamespace(chain=[link],resolving=1,shown={base.EXTRA:[{80:0},{}]}),
                            card=cards.__getitem__,pile=lambda p,z:list(cards),seat=SimpleNamespace(stays={}))
        expected = bytearray(work.raw)
        self.assertFalse(displays(s,1))
        s.asked[0]["end"] = 3
        with patch.dict(link,{"zone":7}):
            self.assertFalse(displays(s,1))
        self.assertEqual((work.raw,seen),(expected,[]))
        self.assertTrue(displays(s,1))
        struct.pack_into("<2H",expected,pending.SHOW_UIDS+6,80,84)
        self.assertEqual((work.raw,seen),(expected,[1]))

    def test_extra_series_binds_the_first_animation_and_the_subsequent_selection(self):
        for player in (0,1):
            work = bytearray(base.LOW)
            u,v,w,x = (n+player for n in (82,86,100,110))
            cards = {u:21, v:24, w:27, x:24}
            command = ((base.EXTRA*2+player)<<15) | pending.SHOW_MEMBER
            struct.pack_into("<I",work,pending.LENGTH,1)
            struct.pack_into("<II",work,pending.QUEUE,command,w)
            struct.pack_into("<3H",work,pending.MEMBER_COUNT,2,w,u)
            shown = {u:0,v:1,w:2}
            before = work.copy()
            self.assertEqual(pending.member_count(work,player),2)
            self.assertFalse(pending.member_count(work,1-player))
            for rows in ([(1,24)],[(1,24),(2,21)],[(2,27),(2,27)],[(0,21),(4,24)]):
                self.assertFalse(pending.displayed(work,rows,cards,shown,player=player))
                self.assertEqual(work,before)
            self.assertTrue(pending.displayed(work,[(1,24),(3,24)],cards,shown,player=player))
            struct.pack_into("<2H",before,pending.MEMBER_UIDS,v,x)
            struct.pack_into("<I",before,pending.QUEUE+4,v)
            self.assertEqual(work,before)
            self.assertEqual(shown,{u:0,v:1,w:2})
            self.assertFalse(pending.displayed(work,[(1,24),(3,24)],cards,shown,player=player))
            # The second animation is not the start of a new group.
            struct.pack_into("<I",work,pending.QUEUE+4,x)
            self.assertFalse(pending.member_count(work,player))

    def test_sequential_reveal_needs_its_link_and_complete_current_interval(self):
        from duelframe.shadow.extra import displays
        for change in ("ok","foreign","short","boundary","stale","more","unrelated","source",
                       "mismatch","duplicate","inactive","hidden","ambiguous"):
            with self.subTest(change=change):
                work = bytearray(base.LOW)
                struct.pack_into("<I",work,pending.LENGTH,1)
                struct.pack_into("<II",work,pending.QUEUE,base.EXTRA<<16 | pending.SHOW_MEMBER,84)
                struct.pack_into("<3H",work,pending.MEMBER_COUNT,2,84,82)
                rows = [["ChainStep",257,3,0,100],["CardLockon",0,base.EXTRA,2,24],
                        ["CardLockon",0,base.EXTRA | 256,2,26],["ChainEnd",257,3,1,100]]
                cards = {80:24,82:24,84:26}
                current = dict(number=1,player=1,zone=3,state=1,card=100,uid=47)
                struct.pack_into("<I",work,pending.LINKED,1)
                struct.pack_into("<I",work,pending.LINKED-12,1)
                struct.pack_into("<3H16xH",work,pending.LINKS,100,1,3,47)
                chain = [current]
                start,end = 0,4
                if change=="foreign":rows[2][1] = 2
                if change=="short":end = 2
                if change=="boundary":start = 1
                if change=="stale":current["number"] = 2
                if change=="more":rows[3] = ["CardLockon",0,base.EXTRA | 512,2,24]
                if change=="unrelated":rows[0][1] = 0
                if change=="source":rows[0][2] = 4
                if change=="mismatch":rows[0][-1] = 101
                if change=="duplicate":chain.append(current.copy())
                if change=="inactive":current["state"] = 2
                if change=="ambiguous":
                    cards[86] = 26
                    struct.pack_into("<H",work,pending.MEMBER_UIDS+2,86)
                class Local:
                    def __call__(self,name,p,z,i):
                        return int(change=="hidden" and i==1)
                e = Local()
                e.work = work
                s = SimpleNamespace(e=e,want=rows,cursor=1,asked=[dict(end=start),dict(end=end)],next=1,
                                    public=SimpleNamespace(chain=chain,resolving=1,shown={base.EXTRA:[{},{}]}),
                                    card=cards.__getitem__,pile=lambda p,z:list(cards),seat=SimpleNamespace(stays={80:1}))
                before=work.copy()
                self.assertEqual(displays(s,1),change=="ok")
                if change=="ok":
                    # Prefer the original selected 82 over unselected 80 of the very same printing.
                    struct.pack_into("<2H",before,pending.MEMBER_UIDS,82,84)
                    struct.pack_into("<I",before,pending.QUEUE+4,82)
                self.assertEqual(work,before)

    def test_later_extra_reveal_uses_only_the_resolving_chain_link(self):
        from duelframe.shadow.extra import displays
        for number in (2,3,16):
            with self.subTest(number=number):
                work = bytearray(base.LOW)
                shift = pending.LINK_SIZE*(number-1)
                struct.pack_into("<I",work,pending.LENGTH,1)
                struct.pack_into("<II",work,pending.QUEUE,base.EXTRA<<16 | pending.SHOW_MEMBER,84)
                for offset in (pending.LINKED-12,pending.LINKED):
                    struct.pack_into("<I",work,offset,number)
                for start in (0,shift):
                    # The first entry has the very same source, group
                    # size and first uid. Its selection must stay intact.
                    struct.pack_into("<3H16xH",work,pending.LINKS+start,100,1,3,47)
                    struct.pack_into("<3H",work,pending.MEMBER_COUNT+start,2,84,82)
                rows = [["ChainStep",257,3,0,100],["CardLockon",0,base.EXTRA,2,24],
                        ["CardLockon",0,base.EXTRA | 256,2,26],["ChainEnd",257,3,number,100]]
                chain = [dict(number=i,player=1,zone=3,card=100,uid=47,state=int(i==number))
                         for i in range(1,number+1)]
                cards = {82:24,84:26}
                class Local:
                    def __call__(self,name,p,z,i):
                        return 0
                e = Local()
                e.work = work
                s = SimpleNamespace(e=e,want=rows,cursor=1,asked=[dict(end=4)],next=0,
                                    public=SimpleNamespace(chain=chain,resolving=number,shown={base.EXTRA:[{},{}]}),
                                    card=cards.__getitem__,pile=lambda p,z:list(cards),seat=SimpleNamespace(stays={}))
                for field in ("card","player","zone","uid"):
                    offset = pending.LINKS+shift+{"card":0,"player":2,"zone":4,"uid":22}[field]
                    work[offset] ^= 1
                    before = work.copy()
                    self.assertFalse(displays(s,1),field)
                    self.assertEqual(work,before)
                    work[offset] ^= 1
                for offset in (pending.LINKED-12,pending.LINKED,pending.MEMBER_COUNT+shift):
                    old = work[offset]
                    work[offset] = 0 if offset != pending.MEMBER_COUNT+shift else 11
                    before = work.copy()
                    self.assertFalse(displays(s,1))
                    self.assertEqual(work,before)
                    work[offset] = old
                expected = work.copy()
                struct.pack_into("<2H",expected,pending.MEMBER_UIDS+shift,82,84)
                struct.pack_into("<I",expected,pending.QUEUE+4,82)
                self.assertTrue(displays(s,1))
                self.assertEqual(work,expected)

    def test_chain_restoration_checks_capacity_and_ordinals_before_writing(self):
        from duelframe.shadow.land import Land
        buf = ctypes.create_string_buffer(base.LOW)
        s = SimpleNamespace(at=ctypes.addressof(buf),public=SimpleNamespace(chain=[]),
                            manner=lambda link,k:1,word=lambda at:ctypes.c_uint32.from_buffer(buf,at))
        links = [dict(number=n,player=0,zone=2,card=n+100,effect=11,targets=[]) for n in range(1,18)]
        self.assertEqual(pending.LINK_CAPACITY,16)
        Land.chain(s,links[:-1])
        self.assertEqual(s.word(pending.LINKED).value,16)
        self.assertEqual(len(s.public.chain),16)
        before = buf.raw,s.public.chain.copy()
        for bad in (links,links[:1]+links[2:4],[links[0]]*2,[dict(links[0],number=True)]):
            with patch("duelframe.shadow.land.C.memset") as clear:
                with self.assertRaises(base.Lost):
                    Land.chain(s,bad)
                clear.assert_not_called()
            self.assertEqual((buf.raw,s.public.chain),before)

    def test_extra_series_rejects_ambiguous_or_stale_groups_without_writes(self):
        data = bytearray(base.LOW)
        struct.pack_into("<I",data,pending.LENGTH,1)
        struct.pack_into("<II",data,pending.QUEUE,base.EXTRA<<16 | pending.SHOW_MEMBER,12)
        struct.pack_into("<3H",data,pending.MEMBER_COUNT,2,12,16)
        cards = {10:35,12:26,16:28,18:33}
        for offset,value in ((pending.LENGTH,2),(pending.QUEUE,0),(pending.QUEUE+4,16),
                             (pending.MEMBER_COUNT,0),(pending.MEMBER_COUNT,1),
                             (pending.MEMBER_UIDS+2,12),(pending.MEMBER_UIDS+2,19)):
            work = data.copy()
            struct.pack_into("<H",work,offset,value)
            before = work.copy()
            self.assertFalse(pending.displayed(work,[(0,35),(1,33)],cards,{},player=0))
            self.assertEqual(work,before)
        for prior in ({18:0,16:0},{18:1},{22:0}):
            work = data.copy()
            self.assertFalse(pending.displayed(work,[(0,35),(1,33)],cards,prior,player=0))
            self.assertEqual(work,data)

    def test_public_return_binds_only_the_record_cleared_by_the_material_selection(self):
        s = Shadow.__new__(Shadow)
        at = base.NODES + 16
        owner, pile, old, survivor = 1, 0, 14, 18
        s.records = lambda head: [at] if head == s.players(owner) else []
        s.cursor, s.uids, s.card = 1, [old], lambda uid: 222
        s.want = [["CardMove", 0, base.OUT << 1, base.GRAVE << 1, 222]]
        before = SimpleNamespace(why="RunList 0 39", cursor=0, low=bytearray(base.LOW))
        s.stack = [before]
        for i, uid in enumerate((old, survivor)):
            for address in (base.SLOTS[base.OUT][pile] + 4*i, base.IDS + 8*uid):
                struct.pack_into("<HBB", before.low, address, 222, uid & 1, uid >> 1)
        struct.pack_into("<HHIHH", before.low, at, 77, 1, old << 4 | 3, 77, 8)
        point = SimpleNamespace(low=bytearray(base.LOW))
        struct.pack_into("<HHIHH", point.low, at, 77, 1, 3, 77, 9)
        self.assertFalse(s.return_slot(point, owner, 77, pile, 222, survivor))  # reused record
        struct.pack_into("<H", point.low, at + 10, 8)
        self.assertFalse(s.return_slot(point, owner, 77, pile, 222, 20))  # absent from original pile
        self.assertFalse(s.return_slot(point, owner, 76, pile, 222, survivor))
        expected = point.low.copy()
        struct.pack_into("<I", expected, at + 4, survivor << 4 | 3)
        self.assertTrue(s.return_slot(point, owner, 77, pile, 222, survivor))
        self.assertEqual(point.low, expected)
        self.assertFalse(s.return_slot(point, owner, 77, pile, 222, survivor))

        # The empty record can retain only a one-bit marker. A CURRENT
        # end-phase command discloses the return before any card moves.
        struct.pack_into("<I", before.low, at + 4, old << 4 | 13)
        struct.pack_into("<I", point.low, at + 4, 1)
        s.me, s.him, s.next, s.stats = owner, pile, 0, collections.Counter()
        s.up = lambda player, index: True
        s.pile = lambda player, area: [survivor] if (player, area) == (pile, base.OUT) else []
        restored = []
        s.back = restored.append
        command = dict(api="command", args=[owner, engine.NOWHERE, 0, 3], card_id=77, phase_item=0)
        frame = dict(board=dict(phase=5), choices=[command])
        s.asked = [dict(end=1, ask=["RunDialog", 4, 1, 3]),
                   dict(end=2, ask=["WaitInput", 4, 0, 2], said=[dict(frame=frame)])]
        s.offered_return(point)
        self.assertFalse(restored)
        s.asked[1]["end"] = 1
        s.offered_return(point)
        self.assertEqual(restored, [point])
        self.assertEqual(struct.unpack_from("<I", point.low, at + 4)[0], survivor << 4 | 13)

    def test_an_in_flight_link_is_rebound_before_the_activating_command(self):
        s = Shadow.__new__(Shadow)
        s.cursor, s.him, s.uids, s.released, s.waive = 4, 1, [3, 3, 0, 3], {}, set()
        s.binds = collections.defaultdict(set)
        s.want = [["CardMove", 0, 31, 27, 11], ["CardMove", 0, 31, 27, 22],
                  ["PhaseChange", 1, 2, 0, 0], ["CardHappen", 15, 22, 0, 22]]
        s.book = SimpleNamespace(first=[None, 0, 1], label=lambda w: 11*w, must=lambda w: None)
        s.public = SimpleNamespace(chain=[dict(uid=3)])
        s.fourth = lambda *args: False
        s.instead = lambda *args: 5
        s.bind = lambda *args: None
        self.assertEqual(s.binding(), 3)
        s.public.chain.clear()
        self.assertIsNone(s.binding())

    def test_native_input_is_owned_by_one_callback_and_one_receipt(self):
        class Native(engine.Engine):
            def __init__(self):
                self.work = bytearray(engine.LOW)
                self.busy, self.events, self.waiting, self.sent = {}, [], None, []

            def __call__(self, name, *args):
                self.sent.append((name, *args))
                if name == "DuelComDoCommand":
                    struct.pack_into("<I", self.work, engine.ACT_TYPE, 0)
                if name == "DuelDlgSetResult":
                    struct.pack_into("<I", self.work, engine.DIALOG_RESULT, args[0])
                return 0

        e = Native()
        struct.pack_into("<I", e.work, engine.ACT_TYPE, 2)
        struct.pack_into("<I", e.work, engine.COMMAND_USER, 1)
        # The command can be prepared before the input callback.
        e.step()
        e.on_event(4, 2, 0, 0)
        previous = e.waiting
        self.assertEqual(previous, ("WaitInput", 2, 0, 0, 1))
        self.assertEqual(e.on_busy(4), 1)
        with self.assertRaisesRegex(ValueError, "pending"):
            e.step()
        calls = [("DuelComDoCommand", 1, 13, 0, 3)]
        e.respond(previous, calls)
        self.assertEqual(e.on_busy(4), 0)
        self.assertEqual(e.sent, [("DuelSysAct",), *calls])
        struct.pack_into("<I", e.work, engine.ACT_TYPE, 2)
        e.on_event(4, 2, 0, 0)
        with self.assertRaisesRegex(ValueError, "while waiting"):
            e.respond(previous, calls)  # identical wording on a new callback
        with self.assertRaisesRegex(ValueError, "did not consume"):
            e.respond(e.waiting, [("DuelComMovePhase", 5)])
        self.assertEqual(e.on_busy(4), 1)
        self.assertEqual(e.sent.count(("DuelComMovePhase", 5)), 1)
        e = Native()
        e.on_event(55, 3, 1, 0)
        e.respond(e.waiting, [("DuelDlgSetResult", 1)])
        self.assertIsNone(e.waiting)
        for kind in engine.DISPLAYS:
            e.on_event(56, 1, kind, 0)
            calls = engine.unoffered(e, "RunList", 1, kind, 0, None)
            self.assertEqual(calls, [])
            e.respond(e.waiting, calls)
        self.assertEqual(e.sent, [("DuelDlgSetResult", 1)])
        # The engine can combine two separate list submissions into
        # one result immediately before it closes the view.
        for before in (0, 1, 2, 3):
            struct.pack_into("<I", e.work, engine.DIALOG_RESULT, before)
            e.on_event(55, engine.CLOSE, 0, 0)
            with self.assertRaisesRegex(ValueError, "closing"):
                e.respond(e.waiting, [("DuelDlgSetResult", 0)])
            e.respond(e.waiting, engine.acknowledge("RunDialog", engine.CLOSE, 0))
            self.assertEqual(struct.unpack_from("<I", e.work, engine.DIALOG_RESULT)[0], before)
            self.assertEqual(e.on_busy(55), 0)
        self.assertEqual(e.sent, [("DuelDlgSetResult", 1)])

    def test_display_auto_and_full_selection_are_distinct(self):
        class Native(engine.Engine):
            def __init__(self):
                self.work = bytearray(engine.LOW)
                self.events, self.sent, self.waiting = [], [], None
                struct.pack_into("<H", self.work, engine.LIST_COUNT, 2)

            def __call__(self, name, *args):
                if name == "DuelListIsMultiMode":
                    return 1
                self.sent.append((name, *args))
                if name == "DuelListSetCardExData":
                    struct.pack_into("<I", self.work, engine.LIST_MARKS + 4 * args[0], args[1] << 6)
                if name == "DuelListSetIndex" and args[0] < 2:
                    struct.pack_into("<H", self.work, engine.LIST_INDEX, args[0])

        e = Native()
        e.on_event(56, 0, 8, 0)
        calls = engine.submit(e, "RunList", 8, dict(api="multi", args=[1, 0]))
        e.respond(e.waiting, calls)
        self.assertEqual(e.sent, calls)
        e.list = lambda: dict(items=[(3,), (3,)])
        self.assertEqual(engine.auto_copy(e), [("DuelDlgSetResult", 1), ("DuelListSetCardExData", 0, 1), ("DuelListSetIndex", 0)])
        e.on_event(56, 1, 5, 0)
        with self.assertRaisesRegex(ValueError, "display list"):
            e.respond(e.waiting, calls)
        self.assertEqual(e.sent, calls)

    def test_an_identified_hand_payment_is_bound_before_the_first_submission(self):
        book = Ledger(lambda *args: True)
        prior = [book.new(0), book.new(1)]
        for t, name in zip(prior, (41, 42)):
            book.learn(t, name)
        stays = book.mix(0, prior)
        book.about = [0, stays[0], stays[0]]
        s = Shadow.__new__(Shadow)
        s.him, s.book, s.cursor, s.stats = 1, book, 1, collections.Counter()
        s.want = [["HandShuffle", 1, 0, 0, 0], ["CardLockon", 1, base.HAND, 1, 0],
                  ["CardMove", 0, 27 | 1 << 14, 31, 0]]
        pile = [7, 9]
        s.pile = lambda p, z: pile[:]
        s.free = lambda uid: False
        s.owner = {1: 7, 2: 9}.get
        s.e = SimpleNamespace(list=lambda: dict(items=[[42, 9, base.HAND]]))
        def exchange(p, z, i, j):
            self.assertEqual((p, z), (1, base.HAND))
            pile[i], pile[j] = pile[j], pile[i]
        s.exchange = exchange
        s.bind_hand_selection()
        self.assertEqual(pile, [9, 7])
        self.assertEqual(book.card(1), (42, 2))
        self.assertEqual(book.crossed, [])
        s.bind_hand_selection()
        self.assertEqual(book.swaps, 1)

    def test_a_failed_hand_assignment_keeps_the_open_window(self):
        s = Shadow.__new__(Shadow)
        s.cursor, s.stack, s.him = 6, [object()], 1
        s.book = SimpleNamespace(must=lambda w: None)
        s.way = s.card = lambda u: u
        s.free = s.other = lambda *args: False
        s.pile = lambda p, z: [7, 9]
        s.back = lambda *args: self.fail("an unproven assignment rewound the engine")
        self.assertIsNone(s.fill(7, [9], [9], collections.Counter()))

    def test_option_proof_requires_the_activated_source_and_the_public_link(self):
        s = Shadow.__new__(Shadow)
        s.him, s.next, s.cursor, s.asked = 1, 0, 0, [dict(end=3)]
        s.uid = lambda *args: 7
        s.card = lambda uid: 55
        s.want = [["CardHappen", 1 << 14 | 9, 55, 11 << 16, 55],
                  ["RunDialog", 1, 4, 10 << 16 | 55, 0], ["ChainSet", 1, 4, 1, 55]]
        command = [("DuelComDoCommand", 1, 4, 0, 3)]
        self.assertEqual(s.announced_option(command), 7)
        self.assertEqual(s.announced_option([("DuelComDoCommand", 1, 3, 0, 3)]), 0)
        s.asked[0]["end"] = 2
        self.assertEqual(s.announced_option(command), 0)
        s.asked[0]["end"] = 3
        s.want[1][3] += 1 << 16
        self.assertEqual(s.announced_option(command), 0)

    def test_public_command_for_source_missing_from_menu_of_borrowed_effects(self):
        s = Shadow.__new__(Shadow)
        s.him, s.next, s.cursor, s.asked = 1, 0, 2, [dict(end=4)]
        s.want = [None, None, ["CardHappen", 1 << 14 | 9, 55, 12 << 16, 55],
                  ["ChainSet", 257, 4, 1, 55]]
        s.pushed, s.public = set(), SimpleNamespace(said={"text": 276})
        s.first = lambda n: 55 if n == 56 else n
        s.uid, s.card = lambda *args: 13, lambda uid: 55
        items = [[66, 7, 10, 1 << 16 | 66, 1, 0]]
        s.items = lambda: items
        point = SimpleNamespace(cursor=2)
        cmd = [("DuelComDoCommand", 1, 4, 0, 3)]
        self.assertTrue(s.missing_announced_option(point, cmd))
        s.asked[0]["end"] = 3
        self.assertFalse(s.missing_announced_option(point, cmd))
        s.asked[0]["end"] = 4
        self.assertFalse(s.missing_announced_option(point, [("DuelComDoCommand", 1, 2, 0, 3)]))
        s.pushed.add(2)
        self.assertFalse(s.missing_announced_option(point, cmd))
        s.pushed.clear()
        items.append([56, 13, 4, 11 << 16 | 56, 1, 0])
        self.assertFalse(s.missing_announced_option(point, cmd))

    def test_a_later_activation_can_change_a_level_before_a_synchro_summon(self):
        s = Shadow.__new__(Shadow)
        s.him = 1
        s.shown_ = lambda kind: {(1, 4): (6, 6)}
        s.card, s.uid, s.kind = lambda uid: uid, lambda p, z, i: 55 if z == 2 else 44, lambda _: (18,)
        s.e = SimpleNamespace(d=SimpleNamespace(DLL_CardGetLevel=lambda mid: 11, DLL_CardGetRank=lambda mid: 0),
                              basic=lambda p, z, i: [0] * 9 + [7 if z == 2 else 1])
        end = ["ChainEnd", 257, 2, 1, 55]
        summon = [["CardMove", 0, 5, 33, 55], ["CardMove", 0, 7, 97, 44], ["CardMove", 3 << 16, 29, 1, 77]]
        next_link = ["CardHappen", 16391, 66, 12 << 16, 66]
        self.assertEqual(s.yes([463], [end, *summon]), 1)
        self.assertEqual(s.yes([463], [end, next_link, *summon]), 1)
        self.assertEqual(s.yes([463], [end, next_link, ["CardLockon", 1, 2, 0, 0], *summon]), 0)
        self.assertEqual(s.yes([463], [end, next_link, ["CardLockon", 1, 5, 0, 0], *summon]), 1)
        # Even if the same printing now occupies that square, a
        # replacement material did not receive the earlier level change.
        for change in (["CardMove",3<<16,27,16389,55],["CardMove",0,5,33,55],
                       ["MonstShuffle",1,4,0,0],["CardSwap",0,5,9,0],["CardFlipTurn",5,0,0,55]):
            self.assertEqual(s.yes([463],[end,next_link,change,*summon]),0)
            self.assertEqual(s.tuned([end,next_link,change,*summon]),0)
        self.assertEqual(s.yes([463],[end,["CardSwap",0,9,11,0],*summon]),1)
        self.assertEqual(s.yes([463],[end,["CardMove",0,5,33,56],*summon[1:]]),0)
        s.shown_ = lambda kind: {(1, 4): (6, 3)}
        self.assertEqual(s.yes([463], [end]), 1)

    def test_mixed_level_dialog_and_number_dialog_stop_at_the_current_prompt(self):
        s = Shadow.__new__(Shadow)
        s.him,s.me,s.next,s.cursor = 1,0,0,0
        s.want = [["ChainEnd",257,2,1,55],["CardMove",0,5,33,55],
                  ["CardMove",0,7,97,44],["CardMove",3<<16,29,1,77]]
        s.asked = [dict(end=1)]
        s.public = SimpleNamespace(chain=[],activating=None,resolving=None,locked=[])
        s.whose = lambda i:self.assertEqual(i,0)
        s.shown_ = lambda k:{}
        s.shown_draw_slot = lambda:None
        s.own_activation_cost = lambda *args:None
        s.opposing_tribute = lambda mix:False
        s.public_transfer = lambda *args:None
        s.counter_quantity = s.paid_count = lambda:None
        s.e = SimpleNamespace(d=SimpleNamespace(),work=bytearray(30000))
        for a,word in ((3,463),(13,218),(13,362)):
            s.e.dialog = lambda:dict(mix=[[1,word]])
            for b in (word,1):
                s.waiting = ("RunDialog",a,b,0 if a==3 else 4<<24|1<<16,1)
                s.e.waiting = s.waiting
                self.assertEqual(s.ways()[0],[("DuelDlgSetResult",0 if a==3 else 1)])

    def test_value_comparison_requires_a_continuous_stay_up_to_this_question(self):
        s = Shadow.__new__(Shadow)
        s.next,s.cursor = 0,0
        s.want = [["CardMove",3<<16,27,16389,55]]
        record = dict(player=1,locate=2,index=0,level=7,atk=1500,card_id=55)
        s.asked = [dict(end=0,said=[dict(frame=dict(board=dict(cards=[record])))])]
        s.uid,s.card = lambda *args:9,lambda u:55
        s.e = SimpleNamespace(basic=lambda *args:[0,0,1200]+[0]*6+[4,0])
        self.assertEqual(s.shown_(0),{(1,2):(4,7)})
        self.assertEqual(s.shown_(3),{(1,2):(1200,1500)})
        s.asked[0]["end"] = 1
        self.assertEqual(s.shown_(0),{})
        self.assertEqual(s.shown_(3),{})
        s.want = [["CardMove",0,69,33,55]]  # material without the host
        self.assertEqual(s.shown_(0),{(1,2):(4,7)})

    def test_a_fully_public_resolution_never_enables_every_trigger_on_the_source(self):
        s = Shadow.__new__(Shadow)
        s.him,s.me,s.next = 1,0,0
        s.want = [["RunSpSummon",16384,0,0,76],["CutinSuccess",0,0,4,76],
                  ["RunSpSummon",16386,0,0,77],["CutinSuccess",0,0,4,77],
                  ["ChainEnd",0,2,1,44],["CardHappen",16389,55,11<<16,55],
                  ["ChainSet",257,2,1,55],["ChainRun",257,2,1,55],
                  ["ChainStep",257,2,0,55],["CardMove",6<<16,16384,16416,76],
                  ["ChainEnd",257,2,1,55]]
        s.asked = [dict(end=len(s.want))]
        s.uid = lambda *args:{(1,2,0):7,(0,0,0):4,(0,1,0):8}.get(args,0)
        s.card = {7:55,4:76,8:77}.get
        s.e = lambda op,*args:{"DuelGetCurrentPhase":2,"DuelWhichTurnNow":0,
                              "DuelGetCardFace":1,"DuelGetCardNum":0}[op]
        for at in (4,5):
            self.assertEqual(s.first_link_source(at),0)
        s.want.extend([["CardHappen",16389,55,11<<16,55],["ChainSet",257,2,1,55]])
        s.pushed,s.public = {11},SimpleNamespace(chain=[],resolving=None,activating=None,locked=[])
        s.battle_steps = {}
        s.whose,s.pile = lambda row:7,lambda p,z:[7]
        s.uids = [0]*len(s.want)
        for s.cursor in (4,5):
            self.assertEqual(s.next_used(0),(0,[]))
        s.asked[0]["end"] = 13
        self.assertEqual(s.next_used(0),(0,[]))
        s.cursor = 11
        self.assertEqual(s.next_used(0),(7,[7]))
        s.cursor,s.pushed = 5,{5}
        self.assertEqual(s.next_used(0),(7,[7]))
        s.want.insert(11,["HandShuffle",1,0,0,0])
        s.cursor,s.pushed = 11,{11}
        s.asked[0]["end"] = 12
        self.assertEqual(s.deed(True)[3],1)
        s.whose = Mock(side_effect=AssertionError("cannot use a later observation"))
        self.assertEqual(s.next_used(0),(0,[]))
        s.asked[0]["end"] = 14
        s.whose = Mock(return_value=7)
        self.assertEqual(s.next_used(0),(7,[7]))
        s.whose.assert_called_once_with(12)
        del s.want[11:]
        s.asked[0]["end"] = 11
        s.asked[0]["end"] -= 1
        self.assertEqual(s.first_link_source(5),7)
        s.asked[0]["end"] += 1
        for at,k in ((6,3),(7,1),(8,4),(9,2),(9,3),(9,4),(10,2)):
            s.want[at][k] ^= 1
            self.assertFalse(s.public_field_resolution(5,11,7))
            s.want[at][k] ^= 1
        s.want.insert(10,["CardMove",6<<16,16386,16480,77])
        self.assertTrue(s.public_field_resolution(5,12,7))
        s.want[10][2] = 16384
        self.assertFalse(s.public_field_resolution(5,12,7))
        s.want[10][2] = 2
        self.assertFalse(s.public_field_resolution(5,12,7))

    def test_a_new_trigger_belongs_only_to_the_first_link_after_resolution(self):
        s = Shadow.__new__(Shadow)
        s.him, s.me, s.next, s.asked = 1, 0, 0, [dict(end=4)]
        s.want = [["ChainEnd", 0, 2, 1, 44], ["HandShuffle", 1, 0, 0, 0],
                  ["CardHappen", 16389, 55, 12 << 16, 55], ["ChainSet", 257, 2, 1, 55]]
        s.uid = lambda *slot: 7 if slot == (1, 2, 0) else 0
        s.card = lambda uid: 55
        s.e = lambda name: 2
        self.assertEqual(s.first_link_source(1), 7)
        s.asked[0]["end"] = 3
        self.assertEqual(s.first_link_source(1), 0)
        s.asked[0]["end"] = 4
        s.want[0][3] = 2
        self.assertEqual(s.first_link_source(1), 0)
        s.want[0][3] = 1
        s.want[-1][3] = 2
        self.assertEqual(s.first_link_source(1), 0)
        s.want[-1][3] = 1
        s.e = lambda name: 3
        self.assertEqual(s.first_link_source(1), 0)
        for phase in (2,4):
            s.e = dict(DuelWhichTurnNow=1, DuelGetCurrentPhase=phase).__getitem__
            self.assertEqual(s.first_link_source(1),0)
            s.e = dict(DuelWhichTurnNow=0, DuelGetCurrentPhase=phase).__getitem__
            self.assertEqual(s.first_link_source(1),7)
        s.e = dict(DuelWhichTurnNow=1, DuelGetCurrentPhase=1).__getitem__
        self.assertEqual(s.first_link_source(1),7)
        s.want.append(["ChainRun", 257, 2, 1, 55])
        s.asked[0]["end"] = 5
        self.assertEqual(s.first_link_source(1),0)
        s.e = dict(DuelWhichTurnNow=1, DuelGetCurrentPhase=2).__getitem__
        self.assertEqual(s.first_link_source(1), 0)

    def test_a_revealed_activation_uses_the_announced_source_until_the_link_is_set(self):
        s = Shadow.__new__(Shadow)
        s.him, s.next, s.asked = 1, 0, [dict(end=3)]
        s.want = [["CardFlipTurn", 16403, 1, 0, 55], ["CardHappen", 16403, 55, 11 << 16, 55],
                  ["ChainSet", 257, 9, 1, 55]]
        s.uid = lambda *slot: 15 if slot == (1, 9, 0) else 0
        s.card, s.e = lambda u: 55, lambda name: 2
        self.assertEqual(s.disclosed_activation(0), 15)
        self.assertEqual(s.disclosed_activation(1), 0)
        s.asked[0]["end"] = 2
        self.assertEqual(s.disclosed_activation(0), 0)
        s.asked[0]["end"] = 3
        s.want[0] = ["CardMove", 4 << 16, 27, 16403, 55]
        s.uid = lambda *slot: 29 if slot == (1, base.HAND, 0) else 0
        self.assertEqual(s.disclosed_activation(0), 29)
        s.card = lambda u: 66
        self.assertEqual(s.disclosed_activation(0), 0)

    def test_only_the_disclosed_self_tribute_can_respond_to_our_summon(self):
        s = Shadow.__new__(Shadow)
        s.him, s.me, s.next, s.asked = 1, 0, 0, [dict(end=4)]
        s.uid, s.card, s.e = lambda *slot: 7, lambda uid: 55, lambda name: 2
        s.want = [["CutinSuccess", 0, 0, 5, 66], ["CardHappen", 16389, 55, 13 << 16, 55],
                  ["CardMove", 1 << 24 | 8 << 16, 49157, 33, 55], ["ChainSet", 257, 2, 1, 55]]
        self.assertEqual(s.first_link_source(1), 7)
        s.want[2][2] += 2
        self.assertEqual(s.first_link_source(1), 0)
        s.want[2][2] -= 2
        s.want[2][1] = 8 << 16
        self.assertEqual(s.first_link_source(1), 0)

    def test_public_self_tribute_cannot_open_the_preceding_damage_window(self):
        s = Shadow.__new__(Shadow)
        s.him, s.next, s.asked, s.battle_steps = 1, 0, [dict(end=3)], {}
        spell = 1 << 14 | 7
        s.want = [["CardHappen", spell, 55, 13 << 16, 55],
                  ["CardMove", 1 << 24 | 8 << 16, spell, 33, 55], ["ChainSet", 1, 3, 1, 55]]
        s.uid, s.card = lambda *slot: 17, lambda uid: 55
        s.e = dict(DuelWhichTurnNow=1, DuelGetCurrentPhase=3).__getitem__
        self.assertEqual(s.announced_release(0), 17)
        s.battle_steps[0] = (3, 5)
        self.assertEqual(s.announced_release(0), 0)
        s.e = dict(DuelWhichTurnNow=0, DuelGetCurrentPhase=3).__getitem__
        s.battle_steps.clear()
        self.assertEqual(s.announced_release(0), 0)
        s.battle_steps[0] = (2, 0)
        self.assertEqual(s.announced_release(0), 17)
        s.want[1][2] += 2
        self.assertEqual(s.announced_release(0), 0)

    def test_an_application_and_its_highlight_are_two_distinct_field_objects(self):
        s = Shadow.__new__(Shadow)
        rows = [["CardHappen", 11, 55, 0, 55], ["CardLockon", 1, 1, 1, 0]]
        left = [(1, 5, 0), (1, 1, 0)]
        self.assertEqual(s.replacement_target(55, rows, left), left[1])
        self.assertIsNone(s.replacement_target(66, rows, left))
        self.assertIsNone(s.replacement_target(55, rows, left[:1]))
        rows[1][3] = 2
        self.assertIsNone(s.replacement_target(55, rows, left))

    def test_a_missing_announced_target_is_not_replaced_by_another_zone(self):
        s = Shadow.__new__(Shadow)
        s.public = SimpleNamespace(activating=dict(player=1, zone=11, card=55, uid=17), said=None)
        s.missing, s.him, s.next, s.cursor, s.asked = None, 1, 0, 0, [dict(end=2)]
        s.uid, s.card = lambda *slot: 17, lambda uid: 55
        rows = [["CardLockon", 1, 3, 0, 0], ["ChainSet", 257, 11, 1, 55]]
        choices = {(1, 0, 0): (1, 0, 0), (1, 4, 0): (1, 4, 0)}
        s.asked[0]["end"] = 1
        self.assertIsNone(s.announced_target(rows, choices))
        self.assertIsNone(s.missing)
        s.asked[0]["end"] = 2
        self.assertEqual(s.announced_target(rows, choices), [])
        self.assertEqual(s.missing, ((1, 11, 0), (3,), 55, 0))
        choices[1, 3, 0] = (1, 3, 0)
        self.assertEqual(s.announced_target(rows, choices), [[("DuelComDoCommand", 1, 3, 0, 12)]])
        self.assertIsNone(s.announced_target(rows[1:], choices))
        s.public.said = dict(mix=[[1, 278], [8, 2]])
        self.assertEqual(s.announced_target(rows[1:], choices), [])
        s.public.activating["zone"] = 7
        self.assertIsNone(s.announced_target(rows[1:], choices))

    def test_ordered_overlay_members_respect_the_effect_and_the_last_missing_copy(self):
        s = Shadow.__new__(Shadow)
        s.public = SimpleNamespace(said=dict(text=385))
        slots = [(0, i, 0) for i in (1, 3, 4)]
        rows = [["CardMove", 0, 16384 + 2*z, 16390 + (i << 6), 55]
                for i, (_, z, _) in enumerate(slots, 1)]
        rows.append(["CardMove", 3 << 16, 2*base.EXTRA, 16390, 66])
        taken = [slots[0], slots[2]]
        self.assertEqual(s.overlay_member(66, rows, slots[1:2], taken), slots[1])
        self.assertIsNone(s.overlay_member(55, rows, slots[1:2], taken))
        self.assertIsNone(s.overlay_member(66, rows, slots[1:], slots[:1]))
        rows.insert(0, ["CardHappen", 8, 55, 0, 55])
        self.assertEqual(s.overlay_member(66, rows, slots[1:], slots[:1]), slots[2])
        rows[2][3] += 2
        self.assertIsNone(s.overlay_member(66, rows, slots[1:], slots[:1]))

    def test_a_surviving_negated_target_requires_a_unique_new_flag(self):
        s = Shadow.__new__(Shadow)
        s.me, s.cursor, s.next = 1, 0, 0
        s.public = SimpleNamespace(resolving=2)
        s.e = SimpleNamespace(negated=lambda p, z, me: z == 4)
        field = [dict(at=[1, 4], negated=True), dict(at=[1, 9], negated=True)]
        s.asked = [dict(end=3, said=[dict(facts=dict(field=field))])]
        s.want = [["ChainEnd", 0, 8, 2, 55], ["ChainRun", 1, 7, 1, 23], ["ChainStep", 1, 7, 0, 23]]
        self.assertEqual(s.newly_negated(s.want), (1, 9, 0))
        self.assertEqual(s.yes([353], s.want), 1)
        field.append(dict(at=[1, 10], negated=True))
        self.assertIsNone(s.newly_negated(s.want))
        field.pop()
        s.want[2] = ["CardMove", 0, 19, 33, 11]
        self.assertIsNone(s.newly_negated(s.want))

    def test_hidden_eligibility_only_uses_an_activation_already_shown(self):
        s = Shadow.__new__(Shadow)
        s.him, s.next, s.asked = 1, 0, [dict(end=4)]
        spot = 1 << 14 | 9 << 1 | 1
        for reveal in (["CardFlipTurn", spot, 1, 0, 55], ["CardMove", 4 << 16, 27, spot, 55]):
            s.want = [reveal, ["CardHappen", spot, 55, 11 << 16, 55],
                      ["CardLockon", 0, 1, 0, 0], ["ChainSet", 257, 9, 1, 55]]
            self.assertTrue(s.visible_activation(0))
            self.assertTrue(s.visible_activation(1))
            self.assertTrue(s.visible_activation(1, 1))
            self.assertFalse(s.visible_activation(1, 2))
            self.assertFalse(s.visible_activation(2))
            s.asked[0]["end"] = 3
            self.assertFalse(s.visible_activation(0))
            s.asked[0]["end"] = 4
            s.want[3][4] = 66
            self.assertFalse(s.visible_activation(0))
            s.want[3][4] = 55
            s.want[2] = ["ChainEnd", 1, 8, 1, 77]
            self.assertFalse(s.visible_activation(0))

    def test_damage_step_excludes_earlier_windows_at_the_same_log_offset(self):
        s = Shadow.__new__(Shadow)
        s.him, s.next, s.asked = 1, 0, [dict(end=2)]
        spot = 1 << 14 | 9 << 1 | 1
        s.battle_steps = {1: (3, 2)}
        for reveal in (["CardFlipTurn", spot, 1, 0, 55], ["CardMove", 4 << 16, 27, spot, 55]):
            s.want = [reveal, ["CardHappen", spot, 55, 11 << 16, 55]]
            for step, damage, before in ((2, 0, True), (3, 1, True), (3, 2, False), (3, 3, False)):
                s.e = dict(DuelGetCurrentPhase=3, DuelGetCurrentStep=step, DuelGetCurrentDmgStep=damage).__getitem__
                self.assertEqual(s.later_battle_window(0), before)
                self.assertEqual(s.later_battle_window(1), before)
            s.asked[0]["end"] = 1
            s.e = lambda *_: self.fail("the timing has not been published")
            self.assertFalse(s.later_battle_window(0))
            s.asked[0]["end"] = 2
            s.want[1][4] = 66
            self.assertFalse(s.later_battle_window(0))

    def test_a_request_to_respond_in_the_end_step_resolves_the_continuation(self):
        s = Shadow.__new__(Shadow)
        s.e = dict(DuelGetCurrentPhase=3, DuelGetCurrentStep=2).__getitem__
        s.next, s.cursor = 0, 27
        title = dict(mix=[[1, 68], [2, 0], [1, 269]])
        s.asked = [dict(end=27, ask=["RunDialog", 4, 1, 1], said=[dict(facts=dict(asking=title))])]
        self.assertTrue(s.end_step_announced())
        title["mix"][0] = [1, 95]
        self.assertFalse(s.end_step_announced())
        title["mix"][0] = [1, 68]
        s.asked[0]["end"] += 1
        self.assertFalse(s.end_step_announced())

    def test_a_disclosed_start_step_link_cannot_be_moved_to_the_battle_step(self):
        s = Shadow.__new__(Shadow)
        s.me, s.him, s.next, s.cursor, s.stack = 1, 0, 0, 0, []
        s.e = dict(DuelGetCurrentPhase=3, DuelGetCurrentStep=1).__getitem__
        s.public = SimpleNamespace(chain=[])
        s.waiting = ("RunDialog", 4, 1, 1, 0)
        s.asked, s.battle_steps = [dict(end=3, ask=["RunList", 1, 39, 0])], {0: (1, 0)}
        s.whose = lambda i: 0
        s.want = [["CardHappen", 26, 55, 11 << 16, 55],
                  ["CardMove", 1 << 24, 26, 32, 55], ["ChainSet", 0, 13, 1, 55]]
        self.assertEqual(s.ways(), [[("DuelDlgSetResult", 1)]])

    def test_invalid_damage_steps_are_rejected_before_appending_the_log(self):
        for pair in ([-1, 2], [0, 0], [0, 6], [1, 2], [True, 2], [0, True]):
            s = Shadow.__new__(Shadow)
            s.want, s.battle_steps, s.book = [], {}, None
            with self.assertRaisesRegex(ValueError, "Battle Phase"):
                s.tell(dict(facts=dict(log=[["CardHappen", 0, 55, 0, 55]], damage_steps=[pair])))
            self.assertEqual(s.want, [])

    def test_battle_end_and_damage_are_different_windows_for_the_same_action(self):
        s = Shadow.__new__(Shadow)
        s.him, s.next, s.asked = 1, 0, [dict(end=1)]
        s.want = [["CardHappen", 1, 55, 11 << 16, 55]]
        s.battle_steps = {0: (4, 0)}
        for step, dmg in ((1, 0), (2, 0), (3, 5), (4, 0)):
            s.e = dict(DuelGetCurrentPhase=3, DuelGetCurrentStep=step, DuelGetCurrentDmgStep=dmg).__getitem__
            self.assertEqual(s.later_battle_window(0), step != 4)
        s.e = dict(DuelGetCurrentPhase=3, DuelGetCurrentStep=3, DuelGetCurrentDmgStep=5).__getitem__
        s.battle_steps = {0: (2, 0)}
        self.assertTrue(s.later_battle_window(0))  # the Battle Step can recur

    def test_battle_timing_cannot_refer_to_another_row_or_duplicate_a_mark(self):
        s = Shadow.__new__(Shadow)
        s.want, s.battle_steps, s.book = [], {}, None
        events = [["CardHappen", 0, 55, 0, 55], ["CardMove", 0, 0, 32, 55]]
        for markers in ([[1, 4, 0]], [[0, 2, 1]], [[0, 3, 6]], [[0, 5, 0]], [[0, 3, 2], [0, 4, 0]]):
            with self.assertRaisesRegex(ValueError, "Battle Phase"):
                s.tell(dict(facts=dict(log=events, battle_steps=markers)))
            self.assertFalse(s.battle_steps)

    def test_a_published_payment_holds_until_the_link_is_set(self):
        s = Shadow.__new__(Shadow)
        s.him, s.next = 0, 0
        s.asked = [dict(end=2)]
        s.public = SimpleNamespace(activating=dict(player=0, zone=3, effect=12, card=44))
        s.want = [["CardMove", 1 << 24, 3 << 6 | 26, 32, 55], ["ChainSet", 0, 3, 1, 44]]
        self.assertTrue(s.visible_cost(0))
        self.assertFalse(s.visible_cost(1))
        s.want[-1][2] = 4
        self.assertFalse(s.visible_cost(0))
        s.want[-1][2] = 3
        s.want[0] = ["CardMove", 1 << 24, 32, 34, 55]
        self.assertTrue(s.visible_cost(0))
        s.want[0][1] = 0
        self.assertFalse(s.visible_cost(0))
        s.want[0][1] = 1 << 24
        s.asked[0]["end"] = 1
        self.assertFalse(s.visible_cost(0))
        s.asked[0]["end"] = 3
        s.want = [["CardLockon", 0, 2, 1, 0], ["CardMove", 1 << 24, 4 | 1 << 14, base.DECK << 1, 55],
                  ["ChainSet", 0, 3, 1, 44]]
        self.assertTrue(s.visible_cost(0))
        s.want[1][2] = 4  # the recorded card was not face up
        self.assertFalse(s.visible_cost(0))

    def test_tribute_prompt_passes_over_the_dropped_xyz_materials(self):
        s = Shadow.__new__(Shadow)
        s.public = SimpleNamespace(said=dict(text=18))
        rows = [["CardMove", 8 << 16, 7, 33, 44], ["CardMove", 0, 71, 97, 45],
                ["CardMove", 0, 71, 161, 46], ["CardMove", 8 << 16, 13, 225, 47]]
        choices = [(1, 3, 1), (1, 3, 2), (1, 6, 0)]
        self.assertEqual(s.tribute_member(rows, choices, [(1, 3, 0)]), (1, 6, 0))
        self.assertIsNone(s.tribute_member(rows[:3], choices, [(1, 3, 0)]))
        self.assertIsNone(s.tribute_member(rows, choices, [(1, 1, 0)]))

    def test_a_mixed_payment_ignores_an_incidental_destruction_and_counts_only_the_actual_cards(self):
        s = Shadow.__new__(Shadow)
        s.cursor, s.him = 0, 1
        s.uid, s.loose = lambda *slot: 5, lambda uid: True
        hand = 1, base.HAND, 2
        field = 1, 0, 0
        extra = [(1, base.EXTRA, i) for i in range(3)]
        there = {field: field, hand: hand, (1, base.EXTRA, -1): (1, base.EXTRA, 0)}
        there.update({v: (1, base.EXTRA, i + 1) for i, v in enumerate(extra)})
        s.want = [
            ["CardFlipTurn", 16385, 0, 2, 55], ["CardMove", 0, 16385, 35, 55],
            ["CardMove", 6 << 16, 16399, 33, 66], ["CardMove", 0, 29, 99, 0],
            ["CardMove", 0, 29, 163, 0], ["CardMove", 0, 155, 227, 0],
            ["CardMove", 3 << 16, 27, 16393, 77],
        ]
        done = [[("DuelComCancelCommand2", 1)]]
        paid = []
        for slot in [field, there[extra[0]], there[extra[1]], hand]:
            self.assertEqual(s.materials(s.want, there, paid, done), [[("DuelComDoCommand", *slot, 12)]])
            paid.append(slot)
        self.assertEqual(s.materials(s.want, there, paid, done), done)
        s.want[2][1] = 8 << 16
        self.assertIsNone(s.materials(s.want, there, paid, done))

    def test_mixed_ritual_materials_count_the_pile_receipt_once(self):
        s = Shadow.__new__(Shadow)
        s.cursor, s.him = 25, 1
        s.card = lambda uid: uid
        s.uid = lambda p, z, i: (55, 55, 56)[i]
        rows = [["CardMove", 8 << 16, 7, 161, 44], ["CardMove", 0, 161, 35, 55],
                ["CardMove", 0, 97, 99, 56], ["CardMove", 3 << 16, 27, 5, 66]]
        choices = [(1, base.GRAVE, i) for i in (-1, 0, 1, 2)]
        def point(prompt, call, offer=()):
            return SimpleNamespace(cursor=25, n=1, waiting=prompt, ways=[[call]], offer=offer)
        s.stack = [point(("WaitInput", 8, 40), ("DuelComDoCommand", 1, 3, 0, 12))]
        self.assertIsNone(s.ritual_member(rows, choices, 40))  # two copies remain possible
        s.stack += [point(("WaitInput", 8, 40), ("DuelComDoCommand", 1, base.GRAVE, 0, 12)),
                    point(("RunList", 1, 39), ("DuelListSetCardExData", 0, 1), [55])]
        self.assertEqual(s.ritual_member(rows, choices, 40), (1, base.GRAVE, 2))
        self.assertIsNone(s.ritual_member(rows, choices, 41))
        s.stack[-1].offer = []
        self.assertIsNone(s.ritual_member(rows, choices, 40))

    def test_pure_grave_ritual_never_spends_a_same_name_on_the_field(self):
        s = Shadow.__new__(Shadow)
        s.cursor, s.him, s.stack = 25, 1, []
        s.uid = lambda p, z, i: 2 * i + 1
        s.card = lambda uid: 55
        s.copies = lambda items, picks: [1]
        rows = [["CardMove", 0, 161, 35, 55], ["CardMove", 3 << 16, 27, 5, 66]]
        choices = [(1, 2, 0), (1, base.HAND, 0), (1, base.GRAVE, -1), (1, base.GRAVE, 1), (1, base.GRAVE, 2)]
        with patch("duelframe.shadow.rules.RITUAL_MONSTERS", {66}):
            self.assertEqual(s.ritual_member(rows, choices, 40), (1, base.GRAVE, 2))
            self.assertIsNone(s.ritual_member(rows, choices[:3], 40))
            rows[-1][-1] = 77
            self.assertIsNone(s.ritual_member(rows, choices, 40))

    def test_an_updated_hand_binding_restarts_before_the_pending_zone(self):
        s = Shadow.__new__(Shadow)
        s.him = 1
        s.stack = [SimpleNamespace(cursor=0, waiting=None),
                   SimpleNamespace(cursor=6, waiting=("WaitInput", 2, 0, 2, 1)),
                   SimpleNamespace(cursor=6, waiting=("WaitInput", 7, 17, -1, 1)),
                   SimpleNamespace(cursor=7, waiting=("RunDialog", 4, 1, 0, 0))]
        self.assertEqual(s.entry_before(6), 1)
        self.assertEqual(s.entry_before(7), 3)
        s.stack[1].waiting = ("WaitInput", 2, 0, 2, 0)
        self.assertEqual(s.entry_before(6), 2)

    def test_declaring_a_fresh_attack_with_the_same_monster_ends_the_replay(self):
        s = Shadow.__new__(Shadow)
        attack = ["BattleAttack", 2 << 8 | 1, 0, -1, 0]
        s.cursor, s.want = 1, [attack, attack.copy()]
        self.assertEqual(s.yes([223], s.want[1:]), 0)
        s.want[1][3] = 2
        self.assertEqual(s.yes([223], s.want[1:]), 1)

    def test_an_unnamed_payment_qualifies_only_its_disclosed_hand_slot(self):
        s = Shadow.__new__(Shadow)
        s.him, s.excluded = 1, {}
        s.next, s.asked = 0, [dict(end=1)]
        s.uid = lambda p, z, i: 2 * i + 1
        s.free = lambda uid: uid == 5
        s.want = [["CardLockon", 1, 2 << 8 | base.HAND, 1, 0],
                  ["CardMove", 0, 2 << 6 | 27, 31, 0]]
        self.assertEqual(s.anonymous_hand_cost(0), 0)
        s.asked[0]["end"] = 2
        self.assertEqual(s.anonymous_hand_cost(0), 5)
        self.assertEqual(s.anonymous_hand_cost(1), 0)
        s.excluded[0, 5] = {1}
        self.assertEqual(s.anonymous_hand_cost(0), 0)
        s.excluded.clear()
        s.want[1][-1] = 44
        self.assertEqual(s.anonymous_hand_cost(0), 0)
        s.want[1][-1], s.want[1][2] = 0, 27
        self.assertEqual(s.anonymous_hand_cost(0), 0)

    def test_last_material_counts_the_visible_names_of_already_selected_copies(self):
        s = Shadow.__new__(Shadow)
        s.public = SimpleNamespace(said=dict(text=1, mix=[[1, 12], [8, 3]]))
        s.card = {2: 55, 4: 66, 6: 66, 8: 77}.__getitem__
        moves = [["CardMove", 0, base.GRAVE << 1, base.DECK << 1, c] for c in (55, 66, 77)]
        rows = [*moves, ["CardMove", 3 << 16, base.EXTRA << 1, 1, 99]]
        items = [(66, 6, base.GRAVE), (77, 12, base.GRAVE), (77, 8, base.GRAVE)]
        s.copies = lambda xs, chosen: chosen
        self.assertEqual(s.final_material(items, [2, 4], rows, [2, 6, 8, 0]), 2)
        self.assertIsNone(s.final_material(items, [2], rows, [2, 6, 8, 0]))
        self.assertIsNone(s.final_material(items, [4, 6], rows, [2, 6, 8, 0]))
        self.assertIsNone(s.final_material(items, [2, 4], rows, [2, 6, 0, 0]))
        self.assertIsNone(s.final_material(items, [2, 4], moves, [2, 6, 8]))

    def test_counted_final_material_preserves_a_lower_links_source(self):
        s = Shadow.__new__(Shadow)
        s.cursor = s.next = 0
        s.asked, s.uids, s.stats = [], [], collections.Counter()
        s.card = {3: 55, 5: 44, 7: 44}.__getitem__
        s.pile = lambda p, z: [3, 5, 7] if p else []
        s.kind = lambda _: (0,)
        s.misplaced = lambda *args: 0
        lower = dict(number=1, uid=7, state=0, card=44, player=1, zone=base.GRAVE)
        s.public = SimpleNamespace(resolving=2, chain=[lower], said=dict(text=1, mix=[[1, 12], [8, 2]]))
        s.want = [["CardMove", 1 << 26, 161, 31, 55], ["CardMove", 1 << 26, 97, 31, 44],
                  ["CardMove", 3 << 16, 29, 1, 99], ["ChainEnd", 1, 16, 2, 55],
                  ["ChainRun", 1, 16, 1, 44], ["CardMove", 1 << 26, 33, 31, 44], ["ChainEnd", 1, 16, 1, 44]]
        items = [(44, 7, base.GRAVE), (44, 5, base.GRAVE)]
        self.assertEqual(s.final_material(items, [3], s.want, [3, 7]), 1)
        lower["state"] = 2
        self.assertEqual(s.final_material(items, [3], s.want, [3, 7]), 0)

    def test_a_tuner_has_to_be_both_disclosed_and_offered(self):
        s = Shadow.__new__(Shadow)
        s.him = 0
        s.cursor, s.next, s.asked = 7, 0, [dict(end=10)]
        s.uid = lambda p, z, i: 44 if z == 4 else 22
        s.card = lambda u: u
        rows = [["CardMove", 0, 2, 32, 22], ["CardMove", 0, 8, 96, 44], ["CardMove", 3 << 16, 28, 2, 66]]
        choices = [(0, 1, 0), (0, 4, 0)]
        with patch("duelframe.shadow.rules.TUNERS", {44}), patch("duelframe.shadow.rules.SYNCHROS", {66}):
            self.assertEqual(s.synchro_tuner(66, rows, choices), (0, 4, 0))
            self.assertIsNone(s.synchro_tuner(66, rows, choices[:1]))
            self.assertIsNone(s.synchro_tuner(66, rows[:-1], choices))
            with patch.dict(s.asked[0], end=9):
                self.assertIsNone(s.synchro_tuner(66, rows, choices))
            s.next = 1
            self.assertIsNone(s.synchro_tuner(66, rows, choices))
            s.next = 0
            rows[0][4] = 44  # multiple printed Tuners
            self.assertIsNone(s.synchro_tuner(66, rows, choices))

    def test_counted_grave_materials_follow_consecutive_banished_slots(self):
        s = Shadow.__new__(Shadow)
        s.him, s.public = 0, SimpleNamespace(said=dict(text=1, mix=[[1, 12], [8, 3]]))
        s.card = {6: 44, 8: 44, 10: 55, 12: 66}.__getitem__
        s.copies = lambda items, picks: picks
        rows = [["CardMove", 0, 160, 16384 + 34, 44], ["CardMove", 0, 96, 16384 + 98, 55],
                ["CardMove", 0, 32, 16384 + 162, 66], ["CardMove", 3 << 16, 28, 2, 77]]
        items = [(44, 8, base.GRAVE), (55, 10, base.GRAVE), (66, 12, base.GRAVE)]
        self.assertEqual(s.ordered_grave_material(items, [], rows), 0)
        self.assertEqual(s.ordered_grave_material(items, [6], rows), 1)
        self.assertEqual(s.ordered_grave_material(items, [6, 10], rows), 2)
        self.assertIsNone(s.ordered_grave_material(items, [10], rows))
        self.assertIsNone(s.ordered_grave_material(items, [6], rows[:-1]))
        rows[1][3] += 64
        self.assertIsNone(s.ordered_grave_material(items, [6], rows))
        rows[1][3] -= 64 + 16384
        self.assertIsNone(s.ordered_grave_material(items, [6], rows))

    def test_grave_materials_subtract_the_names_already_selected(self):
        s = Shadow.__new__(Shadow)
        s.him, s.card, s.public = 0, lambda uid: 44, SimpleNamespace(said=dict(text=86))
        rows = [["CardMove", 0, 160, 34, 44], ["CardMove", 0, 96, 98, 55],
                ["CardMove", 0, 32, 162, 77], ["CardMove", 3 << 16, 28, 2, 88]]
        items = [(44, 8, base.GRAVE), (55, 10, base.GRAVE), (99, 12, base.GRAVE)]
        self.assertEqual(s.grave_material(items, [6], rows), 1)
        self.assertIsNone(s.grave_material(items + [(77, 16, base.GRAVE)], [6], rows))
        self.assertIsNone(s.grave_material(items, [6, 8], rows))
        self.assertIsNone(s.grave_material(items, [6], rows[:-1]))

    def test_grave_materials_finish_before_an_independent_extra_deck_payment(self):
        s = Shadow.__new__(Shadow)
        s.me = 1
        s.card = lambda uid: uid
        s.uid = lambda p, z, i: {(1, 0): 55, (0, 2): 66}[p, i]
        selected = [(0, base.GRAVE, 3), (1, base.GRAVE, 1)]
        rows = [["CardMove", 0, 33, 35, 55], ["CardMove", 0, 32, 34, 66],
                ["CardMove", 0, 29, 99, 77], ["ChainEnd", 0, 3, 1, 7]]
        self.assertTrue(s.paid_grave_group(rows, selected))
        self.assertFalse(s.paid_grave_group(rows, selected[1:]))
        self.assertFalse(s.paid_grave_group(rows, selected[::-1]))
        self.assertFalse(s.paid_grave_group(rows[:-1], selected))
        rows[2][2] = 33
        self.assertFalse(s.paid_grave_group(rows, selected))

    def test_revealed_material_uses_the_hand_instance_even_with_grave_copies(self):
        s = Shadow.__new__(Shadow)
        s.him, s.card = 1, lambda uid: 55
        s.public = SimpleNamespace(said=dict(text=1, mix=[[1, 12], [8, 3]]))
        rows = [["CardMove", 1 << 26, 33, 31, 55], ["CardLockon", 1, 269, 2, 77],
                ["CardMove", 1 << 26, 91, 31, 0], ["CardMove", 1 << 26, 33, 31, 55],
                ["CardMove", 3 << 16, 29, 3, 99]]
        items = [(77, 6, base.GRAVE), (77, 17, base.HAND), (77, 8, base.GRAVE)]
        self.assertEqual(s.revealed_material(items, [1], rows, [0, 17]), 1)
        rows[1][2] = base.HAND
        self.assertIsNone(s.revealed_material(items, [1], rows, [0, 17]))

    def test_order_of_the_visible_pile_distinguishes_separated_copies(self):
        s = Shadow.__new__(Shadow)
        s.cursor, s.next = 0, 0
        s.pile = lambda p, z: [11, 13, 15, 17]
        s.card = {11: 55, 13: 44, 15: 55, 17: 66}.__getitem__
        cards = [dict(player=1, locate=base.GRAVE, index=i, card_id=c) for i, c in enumerate([44, 55, 66, 55])]
        s.asked = [dict(end=3, said=[dict(frame=dict(board=dict(cards=cards)))])]
        s.want = [["CardLockon", 1, 3 << 8 | base.GRAVE, 0, 0], ["CardLockon", 1, base.OUT, 0, 0],
                  ["ChainSet", 0, 16, 1, 22]]
        xs = [[55, 15, base.GRAVE], [55, 11, base.GRAVE]]
        self.assertEqual(s.promoted_instance(xs, s.want), 1)
        cards[2]["card_id"] = 0
        self.assertIsNone(s.promoted_instance(xs, s.want))
        cards[2]["card_id"] = 66
        s.want[1][2] = base.GRAVE
        self.assertIsNone(s.promoted_instance(xs, s.want))

    def test_grave_promotion_beneath_a_later_trigger_cost(self):
        s = Shadow.__new__(Shadow)
        s.cursor, s.next = 0, 0
        s.pile = lambda p, z: [11, 13, 15, 17]
        s.card = {11: 88, 13: 55, 15: 44, 17: 55}.__getitem__
        cards = [dict(player=0, locate=16, index=i, card_id=c) for i, c in enumerate((44, 55, 55))]
        s.asked = [dict(end=5, said=[dict(frame=dict(board=dict(cards=cards)))])]
        top = 3 << 6 | 32
        s.want = [["CardLockon", 0, 3 << 8 | 16, 0, 0], ["ChainSet", 0, 16, 2, 37],
                  ["CardHappen", top, 88, 12 << 16, 88], ["CardMove", 1 << 24, top, 34, 88],
                  ["ChainSet", 0, 16, 3, 88]]
        options = [[55, 17, 16], [55, 13, 16]]
        self.assertEqual(s.promoted_instance(options, s.want), 1)
        s.want[3][1] = 0
        self.assertIsNone(s.promoted_instance(options, s.want))

    def test_public_target_suffix_constrains_the_surviving_copy(self):
        s = Shadow.__new__(Shadow)
        s.cursor, s.next = 0, 0
        s.pile = lambda p, z: [11, 13, 15, 17]
        s.card = {11: 55, 13: 88, 15: 44, 17: 55}.__getitem__
        s.public = SimpleNamespace(chain=[dict(number=1, card=55, uid=17)])
        cards = [dict(player=0, locate=16, index=i, card_id=c) for i, c in enumerate((44, 55, 55, 88))]
        links = [dict(number=1, card=55, now=[0, 16, 1]), dict(number=2, card=37, targets=[[0, 16, 3]]),
                 dict(number=3, card=88, now=[0, 16, 3])]
        s.asked = [dict(end=5, said=[dict(frame=dict(board=dict(cards=cards)), facts=dict(chain=links))])]
        s.want = [["CardLockon", 0, 3 << 8 | 16, 0, 0]] * 2 + [
            ["ChainSet", 0, 4, 2, 37], ["CardHappen", 3 << 6 | 32, 88, 12 << 16, 88],
            ["ChainSet", 0, 16, 3, 88]]
        offered = {(0, 16, i) for i in range(4)}
        self.assertEqual(s.remaining_locks(offered), (0, 16, 0))
        links[1]["targets"] = []
        self.assertIsNone(s.remaining_locks(offered))

    def test_a_higher_activation_can_move_the_first_or_middle_target_to_the_top(self):
        s = Shadow.__new__(Shadow)
        s.pile = lambda p, z: [11, 12, 13, 14]
        s.card = {11: 71, 12: 72, 13: 73, 14: 74}.__getitem__
        s.public = SimpleNamespace(chain=[])
        s.cursor = s.next = 0
        slot = 3 << 8 | base.GRAVE
        top = 3 << 6 | base.GRAVE << 1
        links = [dict(number=1, card=37, targets=[[0, 16, 3]]), dict(number=2, card=71, now=[0, 16, 3])]
        offered = {(0, 16, i) for i in range(4)}
        for chosen in ((71, 72, 73), (72, 71, 73), (72, 73, 71)):
            shown = [74, 72, 73, 71]
            cards = [dict(player=0, locate=16, index=i, card_id=c) for i, c in enumerate(shown)]
            s.asked = [dict(end=6, said=[dict(frame=dict(board=dict(cards=cards)), facts=dict(chain=links))])]
            s.want = [["CardLockon", 0, slot, 0, 0]] * 3 + [
                ["ChainSet", 0, 4, 1, 37], ["CardHappen", top, 71, 0, 71], ["ChainSet", 0, 16, 2, 71],
                ["ChainRun", 0, 16, 2, 71], ["ChainEnd", 0, 16, 2, 71], ["ChainRun", 0, 4, 1, 37]]
            for i, card in enumerate(chosen):
                s.want += [["CardMove", 0, top - (i << 6), base.HAND << 1 | i << 6, card],
                           ["CardLockon", 0, base.HAND | i << 8, 2, card]]
            s.want.append(["ChainEnd", 0, 4, 1, 37])
            self.assertEqual(s.promoted([0, 1, 2], [9, 11, 13], (0, 16)), [9, 11, 13])
            for i, card in enumerate(chosen):
                s.cursor = i
                self.assertEqual(s.remaining_locks(offered), (0, 16, card - 71))
            s.cursor = 0
            for key, value, entry in (("targets", [], links[0]), ("now", [0, 16, 2], links[1]),
                                      ("card", 88, links[1])):
                original, entry[key] = entry[key], value
                self.assertIsNone(s.promoted([0, 1, 2], [9, 11, 13], (0, 16)))
                self.assertIsNone(s.remaining_locks(offered))
                entry[key] = original
            cards[0]["card_id"] = 71
            s.card = {11: 71, 12: 72, 13: 73, 14: 71}.__getitem__
            self.assertIsNone(s.promoted([0, 1, 2], [9, 11, 13], (0, 16)))
            self.assertIsNone(s.remaining_locks(offered))
            cards[0]["card_id"] = 74
            s.card = {11: 71, 12: 72, 13: 73, 14: 74}.__getitem__
            for i in (8, -1):
                s.want[i][4] = 99
                self.assertIsNone(s.promoted([0, 1, 2], [9, 11, 13], (0, 16)))
                s.want[i][4] = 37
            s.want.pop()
            self.assertIsNone(s.reactivated_targets(0, 3, dict(enumerate(shown))))
            s.want.append(["ChainEnd", 0, 4, 1, 37])
            s.want[12][2] = 13
            self.assertIsNone(s.reactivated_targets(0, 3, dict(enumerate(shown))))

    def test_same_name_extra_summon_uses_only_a_public_source_slot(self):
        s = Shadow.__new__(Shadow)
        source = 1 | base.EXTRA << 1 | 15 << 6 | 1 << 14
        s.uid = lambda p, z, i: 51 if (p, z, i) == (1, base.EXTRA, 15) else 0
        s.e = lambda name, *args: 1
        xs = [(55, 69, base.EXTRA), (55, 59, base.EXTRA), (55, 51, base.EXTRA)]
        move = ["CardMove", 3 << 16, source, 5, 55]
        self.assertEqual(s.extra_summon(move, xs), 2)
        self.assertEqual(s.extra_summon(move, xs[::-1]), 0)
        self.assertIsNone(s.extra_summon(move, xs[:2]))
        self.assertIsNone(s.extra_summon([*move[:2], source ^ (1 << 14), 5, 55], xs))
        s.e = lambda name, *args: 0
        self.assertIsNone(s.extra_summon(move, xs))

    def test_declared_type_requires_the_complete_public_group(self):
        s = Shadow.__new__(Shadow)
        s.him = 1
        moves = [["CardMove", 0, 27, 33, 55], ["CardMove", 0, 17, 97, 56]]
        end = ["ChainEnd", 1, 12, 1, 57]
        with patch("duelframe.shadow.rules.CARD_TYPES", {55: 4, 56: 4, 57: 1}):
            self.assertEqual(s.public_card_type([*moves, end]), 442)
            self.assertIsNone(s.public_card_type(moves))
            for card in (57, 0):
                moves[1][-1] = card
                self.assertIsNone(s.public_card_type([*moves, end]))

    def test_public_activations_and_tribute_announcements_answer_the_prompt(self):
        s = Shadow.__new__(Shadow)
        s.him = 1
        spot = 1 << 14 | 12 << 1 | 1
        self.assertEqual(s.public_transfer(191, [["CardMove", 0, 31, spot, 55], ["CardHappen", spot, 55, 0, 55]]), 1)
        self.assertEqual(s.public_transfer(57, [["CardMove", 0, 31, 33, 55]]), 1)
        self.assertEqual(s.public_transfer(28, [["CardMove", 11 << 16, 31, 27, 0]]), 1)
        self.assertEqual(s.public_transfer(208, [["DeckShuffle", 1, 0, 0, 0]]), 0)
        self.assertIsNone(s.public_transfer(208, [["DeckShuffle", 0, 0, 0, 0]]))
        self.assertIsNone(s.public_transfer(57, [["CardMove", 0, 27, 33, 55]]))
        self.assertEqual(s.yes([336], [["CardHappen", 37, 55, 0, 0], ["CardMove", 8 << 16, 5, 33, 55]]), 1)
        self.assertEqual(s.yes([270], [["LifeDamage", 1, -1000, 513, 0]]), 1)
        self.assertIsNone(s.yes([270], [["LifeDamage", 0, -1000, 513, 0]]))

    def test_optional_actions_use_the_actual_exit_and_source(self):
        s = Shadow.__new__(Shadow)
        s.him = 1
        self.assertEqual(s.yes([74], [["CardLockon", 0, 6, 1, 0], ["CardMove", 0, 12, 34, 55]]), 1)
        self.assertEqual(s.yes([74], [["CardLockon", 0, 6, 1, 0], ["CardMove", 0, 14, 34, 55]]), 0)
        self.assertEqual(s.yes([500], [["CardHappen", 9, 55, 0, 55], ["CardMove", 2 << 16, 27, 7, 88]]), 1)
        self.assertEqual(s.yes([749], [["LifeDamage", 1, -400, 1, 0]]), 0)
        self.assertEqual(s.yes([749], [["CardMove", 0, (1 << 6) | 5, 33, 65]]), 1)
        self.assertEqual(s.yes([768], [["CardMove", 0, 3, 33, 22], ["CardMove", 3 << 16, 29, 1, 44]]), 1)
        self.assertIsNone(s.yes([768], [["CardMove", 0, 33, 35, 22], ["CardMove", 3 << 16, 29, 1, 44]]))
        self.assertEqual(s.yes([772], [["CardLockon", 1, 3, 1, 0]]), 1)
        self.assertIsNone(s.yes([772], [["CardLockon", 0, 3, 1, 0]]))

    def test_optional_payments_require_the_correct_player_and_link(self):
        s = Shadow.__new__(Shadow)
        s.him = 0
        self.assertEqual(s.public_transfer(9, [["CardMove", 10 << 16, 26, 32, 44]]), 1)
        self.assertIsNone(s.public_transfer(9, [["CardMove", 10 << 16, 27, 33, 44]]))
        s.public = SimpleNamespace(activating=dict(player=0, card=55))
        paid = [["CardMove", 1 << 24, 8, 32, 66], ["ChainSet", 0, 7, 1, 55]]
        self.assertEqual(s.yes([270], paid), 1)
        paid[1][4] = 77
        self.assertIsNone(s.yes([270], paid))
        before = [["CardHappen", 17, 55, 0, 55], ["LifeDamage", 0, -500, 1281, 0],
                  ["LifeDamage", 0, -500, 1280, 0]]
        self.assertEqual(s.yes([335], before + [["CardMove", 8 << 16, 4, 32, 44]]), 1)
        self.assertEqual(s.yes([335], before + [["CardMove", 2 << 16, 26, 2, 44]]), 0)

    def test_field_spell_activation_after_the_old_one_leaves(self):
        s = Shadow.__new__(Shadow)
        s.him = 0
        spot = 1 << 14 | 12 << 1
        rows = [["CardMove", 0, spot, 32, 44], ["CardMove", 0, 30, spot, 55], ["CardHappen", spot, 55, 0, 55]]
        self.assertEqual(s.public_transfer(191, rows), 1)
        self.assertIsNone(s.public_transfer(191, rows[:1]))
        rows[2][1] += 1
        self.assertIsNone(s.public_transfer(191, rows))

    def test_a_summons_announced_side_selects_the_dialog_item(self):
        s = Shadow.__new__(Shadow)
        s.e = SimpleNamespace(dialog=lambda: dict(items=[[370, 1], [369, 1]]))
        s.cursor, s.him = 0, 1
        s.waiting = "RunDialog", 6, 368, 27, 1
        s.whose = lambda n: 0
        for player in (0, 1):
            s.want = [["CardMove", 3 << 16, 31, (2 << 1) | player, 55]]
            self.assertEqual(s.ways(), [[("DuelDlgSetResult", player)]])

    def test_control_return_is_due_before_any_move_can_be_seen(self):
        s = Shadow.__new__(Shadow)
        s.cursor, s.next, s.him = 2, 0, 1
        placing = dict(card=17, at=[1, 2, 0], seen=True)
        s.asked = [dict(end=2, ask=["WaitInput", 7, 51, -1], said=[dict(facts=dict(placing=placing))])]
        s.waiting = "WaitInput", 4, 0, 2, 1
        s.uid, s.card = lambda *spot: 77 if spot == (1, 2, 0) else 0, lambda u: 17
        items = [[23, 0, 18, 0, 4 << 16, 75], [23, 0, 18, 0, 4 << 16, 77]]
        s.e = SimpleNamespace(list=lambda: dict(items=items))
        self.assertEqual(s.owed(), [[("DuelComDoCommand", 1, engine.NOWHERE, 1, 3)]])
        placing["at"] = [1, 3, 0]
        self.assertIsNone(s.return_command())
        placing["at"] = [1, 2, 0]
        items[0][-1] = 77
        self.assertIsNone(s.return_command())
        items[0][4] = items[1][4] = 1 << 16
        self.assertIsNone(s.return_command())

    def test_both_sides_of_a_control_exchange_are_known_before_the_first_move(self):
        class Choices:
            def slots(self):
                return [(self.side, i, 0) for i in range(5)]

            def __call__(self, name, *args):
                return engine.TARGET

        s = Shadow.__new__(Shadow)
        s.e, s.him, s.cursor = Choices(), 0, 0
        s.waiting = "WaitInput", 7, 0, -1, 0
        s.whose = lambda n: 0
        s.want = [["CardMove", 1 << 16, 1, 2 << 1, 55], ["CardMove", 1 << 16, 3 << 1, 4 << 1 | 1, 44]]
        for player, zone in ((0, 2), (1, 4)):
            s.e.side = player
            self.assertEqual(s.ways(), [[("DuelComDoCommand", player, zone, 0, 12)]])

    def test_a_direct_send_selects_the_public_hand_slot_once(self):
        class Choices:
            def slots(self):
                return [(1, base.HAND, i) for i in range(3)]

            def __call__(self, name, *args):
                return engine.TARGET

        s = Shadow.__new__(Shadow)
        s.e, s.him, s.stack, s.cursor = Choices(), 1, [], 0
        s.waiting = ("WaitInput", 8, 26, 0, 1)
        s.uid = lambda p, z, i: 1 + i * 2
        s.card = lambda u: 55
        s.whose = lambda n: 1  # an earlier, now stale copy
        s.want = [["CardMove", 0, (2 << 6) | base.HAND << 1 | 1, base.GRAVE << 1 | 1, 55]]
        self.assertEqual(s.ways(), [[("DuelComDoCommand", 1, base.HAND, 2, 12)]])

        # A release can occur while a summon is being chosen. It
        # doesn't establish which monster the opponent will summon.
        s.want[0][1] = 8 << 16
        s.chosen = lambda *args: [1]
        self.assertEqual(s.ways()[0], [("DuelComDoCommand", 1, base.HAND, 1, 12)])

    def test_effect_lists_validate_the_full_chain_before_mutation(self):
        work = ctypes.create_string_buffer(base.LOW)
        s = Shadow.__new__(Shadow)
        s.at = ctypes.addressof(work)
        head = s.players(0)
        s.hang(head, 7, 1, 42)
        s.hang(head, 8, 2, 53)
        self.assertEqual([x[2] for x in s.hung(head)], [42, 53])
        first, second = s.records(head)
        for invalid in (1, 2, 256, 0xFFFF):
            s.word(second + 12).value = invalid
            before = work.raw
            for fn in (lambda: s.hung(head), lambda: s.hang(head, 9, 3), lambda: s.unhang(head, lambda *x: True)):
                with self.assertRaises(base.Lost):
                    fn()
                self.assertEqual(work.raw, before)
        s.word(second + 12).value = 0
        s.unhang(head, lambda t, *_: t == 7)
        self.assertEqual(s.records(head), [second])
        self.assertEqual(s.word(first + 2).value, 0)

    def test_the_opposing_deck_cannot_enter_the_board_or_final_observation(self):
        for me in (0, 1):
            def board(p, z, face=False, card=34):
                return dict(my_player=me, cards=[dict(player=p, locate=z, face_up=face, card_id=card)])

            visible_board(board(me, base.HAND), me)
            visible_board(board(1 - me, base.OUT, card=0), me)
            visible_board(board(1 - me, 0, True), me)
            for z in (base.HAND, base.EXTRA, base.DECK, base.OUT, 0):
                with self.assertRaisesRegex(ValueError, "private card"):
                    visible_board(board(1 - me, z), me)
            with self.assertRaisesRegex(ValueError, "board data"):
                visible_board(dict(my_player=me, decks=[[], []]), me)

    def test_only_the_current_public_question_reaches_the_follower(self):
        q = dict(seq=7, frame=dict(board=dict(my_player=0)), facts=dict(log=[], log_at=3, forced=[0]),
                 row=1, prediction={"opens": {}}, engine_ahead={"forced": [1]}, decks=["mine", "other"])
        view = bare(q)
        self.assertEqual(view, dict(seq=7, frame=q["frame"], facts=dict(log=[], log_at=3)))
        f = Follower.__new__(Follower)
        f.pending, f.last = False, None
        f.shadow = SimpleNamespace(me=0, want=[[], [], []])
        for name in ("row", "engine_ahead", "decks", "prediction"):
            with self.assertRaises(ValueError):
                f.question(dict(view, **{name: q[name]}))
        with self.assertRaisesRegex(ValueError, "another seat"):
            f.question(dict(view, frame=dict(board=dict(my_player=1))))
        for where in (2, 4):
            with self.assertRaisesRegex(ValueError, "public log"):
                f.question(dict(view, facts=dict(log=[], log_at=where)))
        with self.assertRaisesRegex(ValueError, "public log"):
            f.question(dict(view, facts=dict(log=[], log_at=3, lost=1)))
        self.assertFalse(f.pending)

    def test_it_needs_the_standard_library_alone(self):
        """The Python it runs with under Wine has no numpy."""
        code = "import sys; sys.modules['numpy'] = None; import duelframe.shadow; print(duelframe.__version__, 'numpy.core' in sys.modules)"
        said = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split()
        self.assertEqual(said[1], "False")

    def test_a_missing_part_of_our_own_is_not_passed_over(self):
        code = "import sys; sys.modules['duelframe.seat'] = None; import duelframe"
        self.assertIn("duelframe.seat", subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True).stderr)

    def test_no_per_card_rules_are_loaded(self):
        code = """
import sys
from pathlib import Path
sys.modules["numpy"] = None
read = Path.read_text
def checked(path, *args, **kwargs):
    if path.suffix == ".json" and path.name != "cards.json":
        raise AssertionError(path)
    return read(path, *args, **kwargs)
Path.read_text = checked
import duelframe.shadow
"""
        subprocess.run([sys.executable, "-B", "-c", code], cwd=ROOT, check=True)

    def test_placeholders_follow_the_catalogue(self):
        kinds = [(17, 3), (17, 6), (17, 8), (4, 0), (0x80002, 0), (0x800001, 4)]
        for start in (2, 71):
            deck = Cards([(i, t, 0, 0, level, 0, 0) for i, (t, level) in enumerate(kinds, 1)],
                         md=[(start + i - 1, i) for i in range(1, 7)])
            fill = base.placeholders(deck)
            self.assertEqual([fill[k] for k in ("m", "m1", "m2", "b", "f", "extra")], list(range(start, start + 6)))

    def test_new_illustrations_never_change_the_anonymous_deck(self):
        groups = [(17,3),(17,6),(17,8),(4,0),(0x80002,0),(0x800001,4)]
        stats = [(i,t,0,0,level,0,0) for i,(t,level) in enumerate(groups*2,1)]
        primary = [(i+100,i) for i in range(1,13)]
        variants = [(i+k,i) for k in (0,200) for i in range(1,7)]
        expected = base.placeholders(Cards(stats,md=primary))
        for rows in (primary+variants,variants+primary):
            changed = Cards(stats,md=rows,md_artworks=[(mid,100+i) for mid,i in variants])
            self.assertEqual(base.placeholders(changed),expected)
            self.assertTrue(all(changed.original_id(mid)==mid for mid in expected.values()))

    def test_placement_rules_work_across_artwork_and_use_the_required_class(self):
        cards = Cards(
            [(1, 0x11, 2, 4, 7, 0, 0), (2, 0x11, 4, 2, 8, 0, 0), (3, 0x21, 1, 8, 1, 0, 0)],
            artworks=[(4, 3)], md=[(11, 1), (12, 2), (13, 3), (14, 4)],
            placements=[(3, "double_race", 2), (3, "double_attribute", 2), (3, "set_in_back_row", 1)],
        )
        rules = base.placement_classes(cards)
        self.assertEqual(rules[13], dict(double_race=12, double_attribute=11, set_in_back_row=1))
        self.assertEqual(rules[14], rules[13])
        self.assertNotIn(11, rules)

    def test_the_same_unseen_draw_does_not_swap_the_same_pair_again(self):
        s = Shadow.__new__(Shadow)
        s.him, s.stats, s.waive = 1, collections.Counter(), set()
        s.book = Ledger(lambda card, kind: True)
        s.book.read([["CardMove", 9 << 16, 31, 27, 0]])
        s.stack = [object()]
        s.again = s.back = lambda point: None
        s.pile = lambda player, zone: [5, 7]
        s.free = lambda uid: True
        log = []
        s.exchange = lambda *args: log.append(args)
        tried = collections.Counter()
        for _ in range(2):
            s.redraw(base.Drawn(5, 0, 0), tried)
        self.assertEqual(len(log), 1)
        self.assertEqual(s.waive, {(0, 5)})

    def test_a_missing_summon_after_a_response_does_not_spend_an_anonymous_hand_card(self):
        s = Shadow.__new__(Shadow)
        s.cursor, s.next, s.him, s.asked, s.stats = 0, 0, 1, [], collections.Counter()
        s.want, s.public = [["ChainEnd", 257, 2, 1, 41]], SimpleNamespace(resolving=1)
        s.e = SimpleNamespace(work=ctypes.create_string_buffer(12), waiting=("RunList", 1, 6, 0, 1),
                              busy={}, events=[], commands=lambda: [(1, base.HAND, 0, engine.TARGET)])
        offered = [(13, 17, base.EXTRA)]
        s.e.list = lambda: dict(min=1, multi=False, items=offered)
        s.pile = lambda p, z: [17, 19] if (p, z) == (1, base.EXTRA) else []
        s.uid = lambda *args: 23
        excluded = []
        s.exclude = lambda group: excluded.extend(group) or True
        with patch.object(engine, "after", return_value=("WaitInput", 8, 41, 2)) as after:
            self.assertTrue(s.empty_search())
            self.assertEqual(excluded, [23])
            self.assertEqual(after.call_count, 1)
            after.return_value = ("WaitInput", 8, 41, 1)
            self.assertFalse(s.empty_search())  # the player could finish
            after.return_value = ("WaitInput", 8, 41, 2)
            s.e.commands = lambda: [(1, 4, 0, engine.TARGET)]
            self.assertFalse(s.empty_search())
            offered.append((22, 19, base.EXTRA))
            self.assertFalse(s.empty_search())  # no trying other summons
            self.assertEqual(after.call_count, 3)
            self.assertEqual(excluded, [23])

    def test_same_pile_response_removes_the_only_target_of_an_empty_lower_link(self):
        s = Shadow.__new__(Shadow)
        s.cursor, s.next = 0, 0
        s.asked = [dict(end=9)]
        s.uid = lambda p, z, i: 16
        s.public = SimpleNamespace(chain=[dict(player=0, zone=12, number=1,
                                               targets=[dict(slot=(0, 16, 2), uid=16)])], resolving=None)
        s.want = [["CardLockon", 0, 2 << 8 | 16, 0, 0],
                  ["ChainSet", 257, 13, 2, 88], ["ChainRun", 257, 13, 2, 88],
                  ["ChainStep", 257, 13, 0, 88], ["CardMove", 0, 2 << 6 | 32, 34, 99],
                  ["ChainEnd", 257, 13, 2, 88], ["ChainRun", 0, 12, 1, 77],
                  ["ChainStep", 0, 12, 0, 77], ["ChainEnd", 0, 12, 1, 77]]
        self.assertEqual(s.interrupted_target(0, base.GRAVE, 99), 16)
        self.assertIsNone(s.interrupted_target(0, base.GRAVE, 98))
        s.asked[0]["end"] = 8
        self.assertIsNone(s.interrupted_target(0, base.GRAVE, 99))
        s.asked[0]["end"] = 9
        s.want[7][0] = "CardDisable"
        self.assertIsNone(s.interrupted_target(0, base.GRAVE, 99))

    def test_later_hand_requirement_needs_one_matching_arrival(self):
        for arrivals, kind, resolved in (([], "n", False), ([21], "n", True), ([21, 33], "n", False),
                                         ([21], "m", True), ([33], "m", False)):
            s = Shadow.__new__(Shadow)
            s.him, s.cursor, s.stats = 1, 0, collections.Counter()
            s.suits = lambda card, k: k == "n" or k == "m" and card == 21
            book = s.book = Ledger(s.suits)
            original = book.new(0)
            s.way = lambda _uid: book.of[original]
            s.want = [["ChainEnd", 1, 0, 1, 0]]
            book.about.append(0)
            group = [original]
            for i, name in enumerate(arrivals, 1):
                added = book.new(i)
                book.name[added] = name
                book.about.append(added)
                group.append(added)
                s.want.append(["CardMove", 0, 1, 27, name])
            fresh = book.mix(len(s.want), group)
            s.want.append(["HandShuffle", 1, 0, 0, 0])
            book.kind[fresh[0]] = kind
            self.assertEqual(s.later_hand_requirement(5), resolved)
            self.assertEqual(book.must(book.of[original]), None if resolved else kind)
            self.assertEqual(book.label(book.of[fresh[0]]), 21 if resolved else 0)

    def test_full_mill_reserves_different_prior_exits_before_naming_the_group(self):
        def scene():
            s = Shadow.__new__(Shadow)
            s.him, s.held, s.stay, s.released = 1,set(),{},{}
            s.public = SimpleNamespace(shown={base.DECK: [{},{}]})
            s.told,s.shown,s.stats = set(),{},collections.Counter()
            s.card = s.real = lambda u: 33
            s.name,s.reserved_order = Mock(),lambda: set()
            s.pile = lambda *_: [5,7,9]
            s.book = SimpleNamespace(card=lambda n:(33,1))
            back = ["CardMove",0,33,31,33]
            shuffle = ["DeckShuffle",1,0,0,0]
            draw = ["CardMove",9<<16,31,27,0]
            s.want = [back,shuffle,draw,back,back,shuffle,draw]
            s.uids = [5,0,11,7,9,0,13]
            s.cursor = len(s.want)
            s.want.extend(["CardMove",0,31,16417+i*64,name] for i,name in enumerate((33,40,41)))
            return s

        for deck in ([5,7,9],[9,5,7],[7,9,5]):
            s = scene()
            s.exhausted_deck(deck,s.cursor,len(s.want))
            self.assertEqual(s.released,{5:3,7:7})
            self.assertEqual({call.args for call in s.name.call_args_list},{(5,base.MONSTER),(7,base.MONSTER)})
        for issue in ("reused","released","missing","partial","position","shown","held","pin","owner","private"):
            s = scene()
            if issue=="reused": s.released[21] = 3
            if issue=="released": s.released[5] = 1
            if issue=="missing": s.uids[2] = 0
            if issue=="partial": s.want.pop()
            if issue=="position": s.want[-1][3] -= 64
            if issue=="shown": s.shown[7] = 33
            if issue=="held": s.held.add(7)
            if issue=="pin": s.reserved_order = lambda: {9}
            if issue=="owner": s.want[-1][2] = 30
            if issue=="private": s.want[-1][4] = 0
            before = s.released.copy()
            s.exhausted_deck([5,7,9],s.cursor,len(s.want))
            self.assertEqual(s.released,before,issue)
            s.name.assert_not_called()

    def test_stock_reusing_a_returned_instance_keeps_both_exits_consumed(self):
        for full in (True,False):
            s = Shadow.__new__(Shadow)
            s.him,s.cursor,s.uids = 1,7,[7,5,0,11,5,0,13]
            s.released,s.prior_exits = {5:4},{}
            s.held,s.told,s.shown,s.stay,s.widened = set(),set(),{},{},set()
            s.stats,s.reserved_order = collections.Counter(),lambda: set()
            s.public = SimpleNamespace(shown={base.DECK:[{},{}],base.EXTRA:[{},{}]})
            s.want = [["CardMove",0,33,31,33],["CardMove",0,33,31,33],
                      ["DeckShuffle",1,0,0,0],["CardMove",0,31,33,33],
                      ["CardMove",0,33,31,44],["DeckShuffle",1,0,0,0],
                      ["CardMove",0,31,97,44],["CardMove",0,31,16417,40],
                      ["CardMove",0,31,16481,33]]
            s.book = SimpleNamespace(of=range(9),about=range(9),label=lambda n:s.want[n][4],
                                     card=lambda n:(s.want[n][4],n))
            cards = {7:33,5:44}
            s.pile = lambda *_:[7,5]
            s.card,s.name = cards.get,cards.__setitem__
            s.real = lambda u: 33 if u==7 else (44 if s.released[u]==4 else 0)
            s.stock(9 if full else 8)
            self.assertEqual(cards,{7:33,5:40})
            self.assertEqual(s.used_exits(),{4,7})
            self.assertEqual([s.cutoff(5,n) for n in (3,4,6,7)],[0,4,4,7])
            s.held.clear()
            self.assertEqual(s.consumed_copies([7]),{})
            self.assertFalse(s.available([7],base.DECK))

    def test_post_exit_identity_does_not_rewrite_an_earlier_grave_slot(self):
        import itertools
        s = Shadow.__new__(Shadow)
        work = ctypes.create_string_buffer(base.HIGH+1)
        s.at, s.size = ctypes.addressof(work), ctypes.sizeof(work)
        s.e,s.public,s.seat = SimpleNamespace(),SimpleNamespace(),SimpleNamespace()
        s.names,s.stats,s.told,s.shown,s.held = [],collections.Counter(),set(),{},set()
        s.serial,s.here,s.next,s.cursor,s.waiting,s.say = itertools.count(),0,0,1,None,None
        s.uids,s.released = [5,5,0,11],{}
        uid = 5
        identity = base.IDS+8*uid
        grave,deck = base.SLOTS[base.GRAVE][1],base.SLOTS[base.DECK][1]
        s.forms = {i:(i.to_bytes(2,"little"),0) for i in (33,40,base.MONSTER)}
        s.card = lambda u:int.from_bytes(work[base.IDS+8*u:base.IDS+8*u+2],"little")
        work[identity:identity+2] = b"\x21\0"
        work[grave:grave+4] = b"\x21\0\x01\x02"
        early = s.keep()
        work[deck:deck+4] = work[grave:grave+4]
        work[grave:grave+4] = bytes(4)
        s.cursor = 4
        late = s.keep()
        s.release(uid,4)
        s.name(uid,base.MONSTER)
        s.name(uid,40)
        for _ in range(2):
            s.back(early)
            self.assertEqual((s.card(uid),work[grave:grave+4]),(33,b"\x21\0\x01\x02"))
            s.back(late)
            self.assertEqual((s.card(uid),work[deck:deck+4]),(40,b"\x28\0\x01\x02"))

    def test_an_empty_search_requires_a_distinct_observed_exit_for_each_returned_copy(self):
        s = Shadow.__new__(Shadow)
        s.him, s.held, s.stay, s.released = 1, set(), {}, {}
        s.public = SimpleNamespace(shown={base.DECK: [{}, {}]}, resolving=1)
        s.card = s.real = lambda uid: 33
        s.pile = lambda p, z: [5, 7]
        s.book = SimpleNamespace(card=lambda n: (33, 1))
        s.want = [["CardMove", 0, 33, 31, 33], ["DeckShuffle", 1, 0, 0, 0],
                  ["CardMove", 9 << 16, 31, 27, 0], ["CardMove", 0, 33, 31, 33],
                  ["DeckShuffle", 1, 0, 0, 0], ["CardMove", 9 << 16, 31, 27, 0],
                  ["ChainEnd", 257, 6, 1, 55]]
        s.uids, s.cursor = [5, 0, 9, 7, 0, 11], 6
        self.assertEqual(s.consumed_copies([5, 7]), {5: 2, 7: 5})
        s.released[13] = 3
        self.assertEqual(s.consumed_copies([5, 7]), {})
        s.released.clear()
        s.public.shown[base.DECK][1][5] = 0
        self.assertEqual(s.consumed_copies([5, 7]), {})
        s.public.shown[base.DECK][1].clear()
        s.want[4] = ["HandShuffle", 1, 0, 0, 0]
        self.assertEqual(s.consumed_copies([5, 7]), {})
        s.want[4] = ["DeckShuffle", 1, 0, 0, 0]
        s.next, s.asked, s.excluded, s.stats = 0, [], {}, collections.Counter()
        s.e = SimpleNamespace(list=lambda: dict(min=1, multi=False, items=[(33, 5, 15), (33, 7, 15)]))
        s.release, s.name = s.released.__setitem__, lambda *args: None
        self.assertTrue(s.empty_search())
        self.assertEqual(s.released, {5: 3, 7: 6})
        self.assertFalse(s.empty_search())

    def test_an_anonymous_draw_ends_the_prior_name_through_another_return(self):
        s = Shadow.__new__(Shadow)
        s.him, s.cursor, s.uids, s.released = 1, 3, [5] * 3, {}
        s.waive, s.binds = {(1, 5)}, collections.defaultdict(set)
        s.book = SimpleNamespace(first=[None, 0, 1, 2], label=[0, 42, 0, 51].__getitem__,
                                 must=[None, "m", "b", "b"].__getitem__)
        s.fourth = lambda *args: False
        s.suits = lambda card, kind: (card, kind) in ((42, "m"), (51, "b"))
        s.instead = lambda *args: self.fail("there is no card left to exchange in the deck")
        bound = []
        s.bind = lambda w, uid, was: bound.append((w, uid, was))
        self.assertIsNone(s.binding())
        self.assertEqual(bound, [(1, 5, 0), (2, 5, 0), (3, 5, 0)])

    def test_renaming_a_card_does_not_rename_an_effect_with_identical_bytes(self):
        shadow = Shadow.__new__(Shadow)
        shadow.forms = {89: (b"Y\0", 0)}
        low = bytearray(base.LOW)
        uid = 5
        at = base.IDS + 8 * uid
        struct.pack_into("<H", low, at, 73)
        effect = base.NODES + 16
        slot = base.SLOTS[base.DECK][1]
        for pos in (slot, effect, shadow.zone(1, 2) + 8, shadow.players(1)):
            struct.pack_into("<HH", low, pos, 73, 517)
        shadow.rename(low, uid, 89)
        self.assertEqual([struct.unpack_from("<H", low, pos)[0] for pos in (at, slot, effect, shadow.zone(1, 2) + 8, shadow.players(1))],
                         [89, 89, 73, 73, 73])

    def test_reassigning_a_returned_card_updates_the_next_draw_before_another_swap(self):
        s = Shadow.__new__(Shadow)
        s.book = SimpleNamespace(first=[None, 0, 1, 3, 4], crossed=[(2, 1, 2), (5, 3, 4)])
        s.want = [["HandShuffle", 1, 0, 0, 0]] * 7
        s.public = SimpleNamespace(chain=[])
        s.stats = collections.Counter()
        # UID 7 was returned to the Deck and redrawn at event 3.
        # Its old stay (1) and the later draw (3) are distinct.
        point = SimpleNamespace(cursor=7, low=[], came=[7, 9, 0, 7, 11, 0, 11], here={1: 7, 2: 9, 3: 7, 4: 11})
        s.stack = [point]
        s.cross = lambda low, a, b, whole: low.append((a, b))
        self.assertTrue(s.turn_about())
        self.assertEqual(point.low, [(7, 9), (9, 11)])
        self.assertEqual(point.came, [7, 9, 0, 9, 11, 0, 9])
        self.assertEqual(point.here, {1: 7, 2: 9, 3: 9, 4: 11})
        self.assertFalse(s.turn_about())

    def test_a_later_change_of_slot_does_not_redirect_a_previous_shuffle(self):
        s = Shadow.__new__(Shadow)
        s.book = SimpleNamespace(first=[None, 0, 1, 3])
        s.want = [["HandShuffle", 1, 0, 0, 0]] * 5
        before = SimpleNamespace(cursor=2, here={1: 7, 2: 9}, came=[7, 9], low=bytearray(base.LOW))
        struct.pack_into("<HBBHBB", before.low, base.SLOTS[base.HAND][1], 17, 1, 3, 31, 1, 4)
        after = SimpleNamespace(cursor=5, here={1: 19, 2: 9, 3: 13}, came=[7, 9, 0, 13, 0])
        s.stack = [before, after]
        self.assertEqual(s.crossing_owner(2, 1), 7)
        self.assertEqual(s.crossing_owner(2, 2), 9)
        s.cross = lambda *args: None
        after.low = []
        s.exchange_history(after, 13, 15, 3)
        self.assertEqual((after.here[3], after.came[3]), (15, 15))
        self.assertEqual(after.here[1], 19)

    def test_card_swaps_preserve_effects_and_materials(self):
        shadow = Shadow.__new__(Shadow)
        low = bytearray(base.LOW)
        a, b = shadow.zone(0, 1), shadow.zone(0, 3)
        for pos, uid, name in ((a, 2, 31), (b, 4, 32)):
            struct.pack_into("<H", low, base.IDS + uid * 8, name)
            struct.pack_into("<HH", low, pos, name, uid << 7)
        low[a + 8], low[b + 8] = 11, 12
        shadow.cross(low, 2, 4, whole=True)
        self.assertEqual((low[a], low[a + 8], low[b], low[b + 8]), (32, 12, 31, 11))
        # One of the two has since become a material of another monster.
        low[a:a + 28] = bytes(28)
        node = base.NODES + 16
        struct.pack_into("<HHI", low, node, 1019, 5, 4)
        shadow.cross(low, 2, 4)
        self.assertEqual((low[b], low[b + 3], low[node + 4]), (32, 2, 2))

    def test_cards_shuffled_together_are_told_apart_by_their_names_alone(self):
        """Two copies known in a hand and a card nobody knows: whichever shows itself as that card is one of the two."""
        for first in range(3):
            with self.subTest(first):
                book = Ledger(lambda card, kind: True)
                stays = [book.new(0) for _ in range(3)]
                [book.learn(s, 5) for s in stays[:2]]
                now = book.mix(1, stays)
                book.learn(now[first], 5)
                self.assertEqual((book.label(book.of[now[first]]), sum(book.label(w) == 5 for w in range(1, 4)), book.odd), (5, 2, []))
                book.learn(now[(first + 1) % 3], 7)
                self.assertEqual((sorted(book.label(w) for w in range(1, 4)), book.odd), ([5, 5, 7], []))

    def test_identity_assignment_commits_a_complete_path_once(self):
        # A single reveal forces all nine positions. An intermediate
        # history may keep its name or take its predecessor's name.
        book = Ledger(lambda *args: True)
        before = [book.new(0) for _ in range(9)]
        for code, stay in enumerate(before, 1):
            book.learn(stay, code)
        after = book.mix(1, before)
        for i in range(1, len(after)):
            book.never[after[i]] = set(range(1, 10)) - {i, i + 1}
        book.name[after[0]] = 9
        labels = lambda: [book.label(book.of[s]) for s in after]
        plan = book.assignment(1)
        self.assertEqual((len(plan), book.swaps, book.crossed), (8, 0, []))
        self.assertTrue(book.settle(1))
        self.assertEqual(labels(), [9, *range(1, 9)])
        self.assertEqual(book.swaps, 8)
        self.assertTrue(all(book.sound(stays) for stays in book.ways))

    def test_impossible_identity_assignment_has_no_partial_changes(self):
        book = Ledger(lambda *args: True)
        old = [book.new(0) for _ in range(4)]
        for i, s in enumerate(old, 1):
            book.learn(s, i)
        fresh = book.mix(1, old)
        book.name[fresh[0]] = 5
        original = list(book.of)
        self.assertFalse(book.settle(1))
        self.assertEqual((book.of, book.crossed, book.swaps), (original, [], 0))

    def test_an_earlier_shuffle_can_use_a_suffix_assigned_at_a_later_one(self):
        book = Ledger(lambda *args: True)
        a, b, c = [book.new(0) for _ in range(3)]
        book.name[b] = 2
        book.never[c].add(3)
        left, right = book.mix(1, [a, c])
        book.name[left] = 1
        middle, last = book.mix(2, [b, right])
        book.name[last] = 2
        revealed, _ = book.mix(3, [left, middle])
        book.name[revealed] = 3
        self.assertEqual(book.assignment(1), ((2, 1, 2), (1, 2, 3), (0, 3, 1)))
        self.assertTrue(book.settle(1))
        self.assertEqual([book.label(i) for i in (1, 2, 3)], [3, 2, 1])
        self.assertTrue(all(book.sound(stays) for stays in book.ways))

    def test_automatic_copy_matches_the_next_visible_placement(self):
        s = Shadow.__new__(Shadow)
        s.e = SimpleNamespace(list=lambda: dict(items=[(10, 4), (10, 6)]))
        s.items = lambda: s.e.list()["items"]
        s.uid = lambda p, z, i: (4, 6)[i]
        for i in range(2):
            upcoming = dict(said=[dict(facts=dict(placing=dict(at=[0, base.EXTRA, i])))])
            self.assertEqual(s.selected_copy(upcoming)[-1], ("DuelListSetIndex", i))
        self.assertEqual(s.selected_copy(dict(said=[dict(facts={})]))[-1], ("DuelListSetIndex", 0))

    def test_a_face_up_hand_copy_is_identified_before_it_moves(self):
        s = Shadow.__new__(Shadow)
        s.book, s.stats, s.next = Ledger(lambda card, kind: True), collections.Counter(), 0
        sources = [s.book.new(0), s.book.new(1), s.book.new(2)]
        for stay in sources:
            s.book.learn(stay, 33)
        mixed = s.book.mix(3, sources)
        s.card = lambda u: 33
        s.e = lambda name, p, i: 255 if i == 1 else 0
        s.asked = [dict(end=4, said=[dict(facts=dict(hand=[[2, 33]]))])]
        order = [7, 9, 11]
        for _ in range(2):
            s.hand_disclosures(0, 1, [7, 9, 11], order)
            self.assertEqual(order, [7, 11, 9])
            self.assertEqual([s.book.of[x] for x in mixed], [1, 3, 2])
        self.assertEqual(s.stats["hand copies identified by open slot"], 1)

    def test_exit_face_distinguishes_a_chain_source_from_a_new_hand_copy(self):
        for face, earlier, want in ((0, [], [7, 5]), (1, [], [5, 7]), (0, [["ChainEnd", 1, 13, 1, 39]], [5, 7])):
            with self.subTest(face=face, earlier=earlier):
                s = Shadow.__new__(Shadow)
                s.book, s.stats = Ledger(lambda card, kind: True), collections.Counter()
                s.me,s.him = 1,0
                sources = [s.book.new(0), s.book.new(1)]
                for stay in sources:
                    s.book.learn(stay, 39)
                mixed = s.book.mix(0, sources)
                s.public = SimpleNamespace(chain=[dict(player=1, zone=base.HAND, uid=5)])
                s.e = lambda name, p, z, i: int(i == 0)
                s.card = lambda uid: 39
                s.want = [["HandShuffle", 1, 0, 0, 0], *earlier, ["CardMove", 3 << 16, 27 | face << 14, 16385, 39]]
                s.book.about = [0] * (1 + len(earlier)) + [mixed[0]]
                order = [5, 7]
                for _ in range(2):
                    s.hand_faces(0, 1, [5, 7], order)
                    self.assertEqual(order, want)
                    self.assertEqual([[5, 7][s.book.of[t] - 1] for t in mixed], want)
                self.assertEqual(s.book.crossed, [])

    def test_own_activated_hand_copy_leaves_from_the_exposed_slot_after_shuffle(self):
        for p in (0,1):
            for copies in (2,3):
                for open_slots in ((0,),(0,1)):
                    with self.subTest(p=p,copies=copies,open_slots=open_slots):
                        s = Shadow.__new__(Shadow)
                        s.me,s.him,s.say = p,1-p,None
                        s.book,s.stats = Ledger(lambda card,kind:True),collections.Counter()
                        hand = [2*i+p for i in range(1,copies+1)]
                        original = hand.copy()
                        sources = [s.book.new(i) for i in range(copies)]
                        for t in sources:
                            s.book.learn(t,39)
                        mixed = s.book.mix(0,sources)
                        # Only the first copy activated. An unrelated
                        # exposed namesake still prevents a unique match.
                        s.public = SimpleNamespace(chain=[dict(player=p,zone=base.HAND,uid=hand[0])])
                        s.e = lambda name,player,z,i: int(i in open_slots)
                        s.card = lambda uid:39
                        s.want = [["HandShuffle",p,0,0,0],
                                  ["CardMove",6<<16,16384|((copies-1)<<6)|26|p,16416|p,39]]
                        s.book.about = [0,mixed[-1]]
                        s.pile = lambda player,zone:hand.copy()
                        s.owner = lambda w:original[w-1]
                        def exchange(player,zone,i,j):
                            hand[i],hand[j] = hand[j],hand[i]
                        s.exchange = exchange
                        s.arrange(0)
                        expected = original.copy()
                        if len(open_slots) == 1:
                            expected[0],expected[-1] = expected[-1],expected[0]
                        self.assertEqual(hand,expected)
                        self.assertEqual([s.owner(s.book.of[t]) for t in mixed],expected)

    def test_two_unseen_banished_cards_return_in_effect_order(self):
        book = Ledger(lambda card, kind: True)
        book.read([
            ["CardMove", 0, 31, 35, 0],
            ["CardMove", 0, 31, 99, 0],
            ["CardMove", 0, 99, 27, 0],
            ["CardMove", 5 << 16, 27, 32775, 0],
        ])
        first, second = [book.card(n)[1] for n in (0, 1)]
        self.assertTrue(book.leaving(2, first))
        self.assertFalse(book.leaving(2, first))
        book.read([["CardMove", 0, 35, 27, 0], ["CardFlipTurn", 16391, 0, 3, 21]])
        self.assertEqual(book.card(2), (21, first))
        self.assertEqual(book.card(4), (0, second))
        self.assertEqual((book.odd, book.crossed), ([], []))

    def test_a_reveal_identifies_the_artwork_of_a_previously_listed_extra_card(self):
        s = Shadow.__new__(Shadow)
        s.cursor, s.him, s.widened, s.held = 0, 1, set(), set()
        s.stats = collections.Counter()
        s.public = SimpleNamespace(shown={base.DECK: [{}, {}], base.EXTRA: [{}, {}]})
        names = {3: 56, 5: 44}
        s.shown = dict(names)
        s.e = lambda name, *args: 0
        s.pile = lambda p, z: list(names)
        s.card, s.name = names.__getitem__, names.__setitem__
        s.first = lambda c: 44 if c == 45 else c
        s.want = [["CardLockon", 1, base.EXTRA, 2, 45]]
        with patch("duelframe.shadow.whose.EXTRA_MONSTERS", {44, 45, 56}):
            s.stock(1)
        self.assertEqual(names, {3: 56, 5: 45})
        self.assertEqual(s.shown, names)
        self.assertEqual(s.held, {5})

    def test_a_copied_effect_uses_its_own_text_and_ordinal(self):
        s = Shadow.__new__(Shadow)
        s.cursor, s.him = 0, 1
        s.waiting = "RunList", 1, 39, 0, 1
        s.public = SimpleNamespace(said={"text": 276})
        s.want = [["CardHappen", 1 << 14 | 3, 44, 2 << 16, 55], ["ChainSet", 257, 1, 3, 55]]
        s.whose = s.uid = lambda *args: 3
        s.items = lambda: [[55, 3, 1, 55, 1, 0], [44, 7, 11, 1 << 16 | 44, 1, 0]]
        s.e = SimpleNamespace(list=lambda: dict(min=1, max=1, multi=False))
        self.assertEqual(s.ways(), [[("DuelDlgSetResult", 1), ("DuelListSetCardExData", 1, 1), ("DuelListSetIndex", 1)]])

    def test_departing_banished_copy_uses_the_disclosed_face_not_the_promoted_slot(self):
        s = Shadow.__new__(Shadow)
        s.pile = lambda p, z: [7, 9] if (p, z) == (1, base.OUT) else []
        s.up, s.card = lambda p, i: int(i == 1), lambda uid: 22
        s.stats, s.cursor = collections.Counter(), 0
        items = [(22, 7, base.OUT), (22, 9, base.OUT)]
        for face in (0, 1):
            s.want = [["CardMove", 0, (face << 14) | (1 << 6) | 35, 3 << 6, 22]]
            self.assertEqual(s.copies(items, [1 - face]), [face])

    def test_a_second_reveal_keeps_the_previously_exposed_copy(self):
        s = Shadow.__new__(Shadow)
        s.cursor, s.him = 0, 0
        s.want = [["CardLockon", 0, base.EXTRA, 2, 77]]
        s.public = SimpleNamespace(shown={base.EXTRA: [{8: 0}, {}]})
        candidates = [(77, 6, base.EXTRA), (77, 8, base.EXTRA)]
        picked = s.chosen(candidates, s.want, [0])
        self.assertEqual(s.copies(candidates, picked), [1])

    def test_complete_extra_menu_reserves_the_proved_copy_before_a_placeholder(self):
        for order in ([3,5,7],[7,3,5],[5,7,3]):
            for proof in ("return","shown","held","display","face"):
                s = Shadow.__new__(Shadow)
                s.me,s.him,s.waiting = 0,1,("RunList",1,7,0,1)
                s.public = SimpleNamespace(shown={base.EXTRA:[{},{5:0} if proof=="display" else {}]})
                s.shown = {5:22} if proof=="shown" else {}
                s.held = {5} if proof=="held" else set()
                s.real = lambda u:22 if u==5 and proof=="return" else 0
                s.e = lambda name,p,z,*args:3 if name=="DuelGetCardNum" else int(proof=="face" and args[0]==1)
                s.pile = lambda *_:[3,5,7]
                s.ordered_top = lambda *_:None
                names = {3:22,5:22,7:44}
                s.card,s.name,s.first = names.get,names.__setitem__,lambda mid:mid
                menu = [[names[u],u,base.EXTRA] for u in order]
                s.items = lambda:menu
                def packet(codes):
                    counts = [[0]*18 for _ in range(2)]
                    counts[1][base.EXTRA] = 3
                    return dict(seq=7,frame=dict(window="RunList",subtype=7,board=dict(my_player=0,counts=counts),
                                selection=dict(count=len(codes),picked=[]),
                                choices=[dict(api="pick",args=[i],card_id=m) for i,m in enumerate(codes)]))
                for change in ("extra","seat","taken","slot","pile","deck","hidden","index","material"):
                    q = packet([22,33,44,0] if change=="extra" else [22,33,44])
                    frame = q["frame"]
                    row = frame["choices"][1]
                    if change=="seat": frame["board"]["my_player"] = 1
                    if change=="taken": frame["selection"]["picked"] = [0]
                    if change=="slot": row["candidate_slot"] = [0,base.HAND,0]
                    if change=="material": row["material_slot"] = [1,3,1]
                    if change=="pile": row["candidate_pile"] = [1,base.DECK]
                    if change=="deck": row["own_deck_candidate"] = True
                    if change=="hidden": row["card_id"] = 0
                    if change=="index": row["args"] = [0]
                    before = s.shown.copy()
                    self.assertFalse(s.listed(q,collections.Counter()),change)
                    self.assertEqual(s.shown,before)
                    self.assertEqual(names,{3:22,5:22,7:44})
                self.assertFalse(s.listed(packet([33,33,44]),collections.Counter()))
                self.assertEqual(names,{3:22,5:22,7:44})
                self.assertTrue(s.listed(packet([22,33,44]),collections.Counter()))
                self.assertEqual(names,{3:33,5:22,7:44})
                self.assertEqual([r[1] for r in menu],order)
                self.assertEqual(s.shown,names)

    def test_extra_reveal_and_exit_share_a_reservation_but_two_exits_never_do(self):
        for known in ((),(5,),(5,7)):
            s = Shadow.__new__(Shadow)
            s.him,s.cursor,s.widened,s.held = 1,0,set(),set()
            s.public = SimpleNamespace(shown={base.DECK:[{},{}],base.EXTRA:[{},{7:0}]})
            s.pile = lambda p,z:[5,7]
            s.e = lambda *_:0
            s.card = lambda u:44
            s.free = lambda u:u not in known
            s.book = SimpleNamespace(of=[0,1,2],about=[0,1,2],label=lambda w:44)
            s.want = [["CardLockon",1,base.EXTRA,2,44],
                      ["CardMove",0,29,16417,44],["CardMove",0,29,16481,44]]
            s.stock(3)
            self.assertEqual([s.held_by_row[i] for i in (1,2)],[5,7] if known else [7,5])

    def test_only_anonymous_exact_extra_matches_use_the_reveal(self):
        for fresh,code in ((True,44),(False,55)):
            s = Shadow.__new__(Shadow)
            s.him,s.cursor,s.widened,s.held = 1,0,set(),set()
            prior = {} if fresh else {7:0}
            s.public = SimpleNamespace(shown={base.DECK:[{},{}],base.EXTRA:[{},prior]})
            s.pile = lambda *_:[5,7]
            s.e = lambda *args:0
            names = {5:base.LARGE if fresh else 44,7:44}
            s.card,s.name,s.first = names.get,names.__setitem__,lambda x:x
            s.free = lambda u:True
            s.loose = lambda u:u not in s.held
            s.book = SimpleNamespace(of=[0,1],about=[0,1],label=lambda w:code)
            s.want = [["CardLockon",1,base.EXTRA,2,44],["CardMove",0,29,16417,code]]
            with patch("duelframe.shadow.whose.EXTRA_MONSTERS",{44}):
                s.stock(2)
            if fresh:
                self.assertEqual(s.held_by_row,{0:7,1:7})
            else:
                self.assertEqual(s.held_by_row,{1:5})
                self.assertEqual(names,{5:55,7:44})

    def test_new_extra_deck_index_cannot_use_the_previously_shown_copy(self):
        s = Shadow.__new__(Shadow)
        s.cursor, s.him, s.widened, s.held = 0, 1, set(), set()
        s.stats = collections.Counter()
        s.public = SimpleNamespace(shown={base.DECK: [{}, {}], base.EXTRA: [{}, {7: 0}]})
        names = {7: 44, 9: base.LARGE, 11: 56}
        s.shown, s.e = {}, lambda name, *args: 0
        s.pile = lambda p, z: list(names)
        s.card, s.name = names.__getitem__, names.__setitem__
        s.first, s.loose = lambda c: c, lambda u: u == 9
        s.want = [["CardLockon", 1, i << 8 | base.EXTRA, 2, card] for i, card in ((1, 44), (2, 56), (0, 44))]
        with patch("duelframe.shadow.whose.EXTRA_MONSTERS", {44, 56}):
            s.stock(3)
        self.assertEqual(names, {7: 44, 9: 44, 11: 56})
        self.assertEqual(s.chosen([(c, u, base.EXTRA) for u, c in names.items()], s.want, [0]*3), [1, 2, 0])

    def test_a_deck_reveal_uses_ordinals_across_batches_but_not_as_depths(self):
        s = Shadow.__new__(Shadow)
        s.me, s.him, s.cursor, s.book = 1, 0, 0, None
        # Two cards have already been shown. This time the first card
        # is a new copy, then another new one, then the original copy.
        deck = [2, 4, 6, 8]
        s.public = SimpleNamespace(shown={base.DECK: [{2: 0, 4: 1}, {}]})
        s.want = [["CardLockon", 0, (i << 8) | base.DECK, 2, card]
                  for i, card in ((2, 77), (3, 42), (0, 77), (0, 77))]
        s.card = {2: 77, 4: 33, 6: 77, 8: 42}.__getitem__
        s.pile = lambda p, z: deck.copy()
        s.stay = {}

        def exchange(p, z, i, j, point):
            deck[i], deck[j] = deck[j], deck[i]

        s.exchange = exchange
        s.rig(0)
        self.assertEqual(deck, [6, 8, 2, 4])
        s.rig(0)
        self.assertEqual(deck, [6, 8, 2, 4])

    def test_an_announced_phase_binds_only_the_corresponding_open_transition(self):
        s = Shadow.__new__(Shadow)
        s.cursor, s.him, s.stats = 5, 1, collections.Counter()
        s.want = [None] * s.cursor + [["PhaseChange", 1, 3, 0, 0]]
        end, battle = [("DuelComMovePhase", 5)], [("DuelComMovePhase", 3)]
        before = SimpleNamespace(cursor=s.cursor, why="WaitInput 2 0", ways=[end, battle], n=1)
        current = SimpleNamespace(cursor=s.cursor, why="mine", waiting=("RunDialog", 4, 1, 3, 0), low=bytearray(base.LOW))
        current.low[base.PHASE_DESTINATION] = 5
        s.stack, restored = [before, current], []
        s.back = restored.append
        s.change_phase = lambda cmd, point, target, initial: False
        s.announced_phase()
        self.assertEqual((before.ways, restored), ([end, battle], []))
        s.change_phase = lambda cmd, point, target, initial: initial and cmd is before and point is current and target == 3
        before.cursor -= 1
        s.announced_phase()
        self.assertEqual(restored, [])
        before.cursor = s.cursor
        s.announced_phase()
        self.assertEqual((before.ways, before.n, restored), ([battle], 1, [current]))

    def test_the_battle_exit_is_known_only_once_main_two_has_an_action(self):
        s = Shadow.__new__(Shadow)
        s.cursor, s.him, s.stats = 0, 1, collections.Counter()
        end, second = [("DuelComMovePhase", 5)], [("DuelComMovePhase", 4)]
        before = SimpleNamespace(cursor=0, why="WaitInput 3 0", ways=[end, second], n=1)
        current = SimpleNamespace(cursor=0, why="mine", waiting=("RunDialog", 4, 1, 1, 0), low=bytearray(base.LOW))
        s.stack, restored = [before, current], []
        s.back = restored.append
        s.change_phase = lambda cmd, point, target, initial: initial and cmd is before and point is current and target == 4
        current.low[base.BATTLE_DESTINATION] = 5
        s.want = [["PhaseChange", 1, 4, 0, 0], ["PhaseChange", 1, 5, 0, 0]]
        s.announced_phase()
        self.assertEqual((before.ways, restored), ([end, second], []))
        s.want[1] = ["CardMove", 4 << 16, 27, 15, 77]
        s.announced_phase()
        self.assertEqual((before.ways, restored), ([second], [current]))

    def test_phase_after_chain_changes_only_an_outstanding_timing(self):
        for destination in (3, 4):
            with self.subTest(destination=destination):
                s = Shadow.__new__(Shadow)
                s.cursor, s.him, s.stats = 2, 1, collections.Counter()
                s.want = [["ChainSet", 0, 1, 1, 55], ["ChainEnd", 0, 1, 1, 55],
                          ["PhaseChange", 1, destination, 0, 0], ["CardMove", 0, 27, 9, 80]]
                end, correct = [("DuelComMovePhase", 5)], [("DuelComMovePhase", destination)]
                before = SimpleNamespace(cursor=0, why=f"WaitInput {destination-1} 0", ways=[end, correct], n=1)
                first = SimpleNamespace(cursor=0, why="mine", waiting=("RunDialog", 4, 1, 1, 0), low=bytearray(base.LOW))
                dest = base.PHASE_DESTINATION if destination == 3 else base.BATTLE_DESTINATION
                pos, mode = base.PHASE_TIMING
                first.low[dest], first.low[base.BATTLE_EXIT_FLAG] = 5, 1
                first.low[pos], first.low[mode] = 22, 9
                current = SimpleNamespace(cursor=2, why="mine", waiting=first.waiting, low=bytearray(first.low))
                current.low[base.PENDING_PHASE], current.low[pos] = 5, 23
                current.low[100:102] = b"LP"
                s.stack, restored = [before, first, current], []
                s.twig = lambda p: SimpleNamespace(low=bytearray(p.low))
                s.back = restored.append
                def change(cmd, probe, to, initial):
                    self.assertTrue(initial)
                    probe.low[dest], probe.low[base.BATTLE_EXIT_FLAG] = to, 0
                    probe.low[pos], probe.low[mode] = 35, 0
                    return True
                s.change_phase = change
                s.want[1][3] = 2
                s.announced_phase()
                self.assertFalse(restored)  # still inside the chain
                s.want[1][3] = 1
                s.announced_phase()
                self.assertEqual((before.ways, restored), ([correct], [current]))
                self.assertEqual(current.low[100:102], b"LP")
                self.assertEqual(first.low[dest], 5)
                if destination == 3:
                    self.assertEqual((current.low[base.PENDING_PHASE], current.low[pos], current.low[mode]), (3, 36, 0))
                else:
                    self.assertEqual(current.low[base.BATTLE_EXIT_FLAG], 0)

    def test_available_response_must_emit_the_disclosed_effect_at_the_right_time(self):
        s = Shadow.__new__(Shadow)
        s.e = SimpleNamespace(work=(ctypes.c_ubyte * 8)(), events=[], waiting=None, busy={})
        s.him, s.waiting, s.cursor, s.stack = 1, ("RunDialog", 4, 1, 3, 1), 0, []
        s.offered = lambda act: [("DuelComDoCommand", 1, 2, 0, 3)]
        window = s.waiting
        effect = ["CardHappen", 16389, 55, 11 << 16, 55]
        move = ["CardMove", 1 << 16, 16384, 16393, 22]

        def check(before, seen):
            def after(e, calls, receipt=None):
                if receipt is None:
                    return "WaitInput", 4, 0, 0
                receipt.extend(seen)
                return "RunDialog", 2, 1, 0

            s.want = before + [effect, ["ChainSet", 257, 2, 1, 55]]
            with patch.object(engine, "after", after):
                value = s.offers(((1, 2, 0), (3,), 55, len(before)))
            self.assertEqual(s.waiting, window)
            return value

        active = ("CardHappen", 16389, 55, (11 << 16) | 42)
        self.assertEqual(check([], [active]), 1)
        self.assertEqual(check([], [("CardHappen", 16389, 55, (12 << 16) | 42)]), 0)
        self.assertEqual(check([move], [active]), 0)
        self.assertEqual(check([move], [tuple(move[:4]), active]), 1)

    def test_a_paid_trigger_requires_the_public_summon_and_link_in_one_interval(self):
        s = Shadow.__new__(Shadow)
        s.him, s.next = 0, 0
        s.uid = lambda *slot: 12 if slot == (0, 3, 0) else 0
        s.card = lambda uid: 55
        s.want = [
            ["RunSummon", 16390, 0, 0, 55], ["CutinSuccess", 0, 0, 0, 55],
            ["CardHappen", 16390, 55, 11 << 16, 55],
            ["CardMove", 1 << 24, 2 * base.HAND, 2 * base.GRAVE, 0],
            ["ChainSet", 0, 3, 1, 55],
        ]
        s.asked = [dict(end=5)]
        self.assertEqual(s.summoned_trigger(1), 2)
        self.assertEqual(s.summoned_trigger(2), 2)
        self.assertEqual(s.paid_trigger_source(2), 12)
        s.want[3][2] |= 1
        self.assertEqual(s.paid_trigger_source(2), 0)
        s.want[3][2] &= ~1
        s.want[0][1] += 2
        self.assertIsNone(s.summoned_trigger(1))
        s.want[0][1] -= 2
        s.want[4][3] = 2
        self.assertIsNone(s.summoned_trigger(1))
        s.want[4][3] = 1
        s.asked = [dict(end=2), dict(end=5)]
        self.assertIsNone(s.summoned_trigger(1))
        s.next = 1
        self.assertIsNone(s.summoned_trigger(2))

    def test_a_shuffle_before_the_trigger_does_not_require_a_deck_identity(self):
        s = Shadow.__new__(Shadow)
        s.him, s.next = 0, 0
        s.want = [
            ["RunSpSummon", 49156, 0, 0, 77], ["CutinSuccess", 0, 0, 132, 77],
            ["DeckShuffle", 0, 0, 0, 0], ["ChainEnd", 0, 16, 1, 88],
            ["CardHappen", 16388, 77, 12 << 16, 77], ["ChainSet", 0, 2, 1, 77],
        ]
        s.asked = [dict(end=6)]
        self.assertEqual(s.summoned_trigger(1), 4)
        self.assertEqual(s.paid_trigger_source(4), 0)
        s.want[2][0] = "PhaseChange"
        self.assertIsNone(s.summoned_trigger(1))

    def test_paid_summon_trigger_keeps_its_uid_after_the_last_link_has_closed(self):
        s = Shadow.__new__(Shadow)
        s.me,s.him,s.next = 0,1,0
        s.public = SimpleNamespace(resolving=None,chain=[])
        s.e = dict(DuelWhichTurnNow=1,DuelGetCurrentPhase=2).__getitem__
        s.uid = lambda *at:7 if at==(1,2,0) else 0
        s.card = lambda uid:55
        s.want = [
            ["RunSpSummon",49157,0,0,55],["CutinSuccess",1,0,4,55],
            ["DeckShuffle",1,0,0,0],["ChainEnd",257,9,1,66],
            ["CardHappen",16389,55,12<<16,55],["CardMove",1<<24,27,16417,33],
            ["ChainSet",257,2,1,55]]
        s.uids = [7,7,0,11,0,0,0]
        s.asked = [dict(end=len(s.want))]
        self.assertEqual(s.first_link_source(3),0)
        self.assertEqual(s.first_link_source(4),7)
        for index,key in ((0,1),(0,4),(1,1),(1,4),(4,1),(5,2),(6,2),(6,3)):
            s.want[index][key] ^= 1
            self.assertEqual(s.first_link_source(4),0,(index,key))
            s.want[index][key] ^= 1
        s.uids[0] = 9
        self.assertEqual(s.first_link_source(4),0)
        s.uids[0] = 7
        s.public.resolving = 1
        self.assertEqual(s.first_link_source(4),0)
        s.public.resolving = None
        s.asked = [dict(end=1),dict(end=len(s.want))]
        s.next = 1
        self.assertEqual(s.first_link_source(4),0)

    def test_public_maintenance_is_a_phase_item_of_the_same_source(self):
        s = Shadow.__new__(Shadow)
        s.him = 0
        s.e = lambda name: 1
        s.uid = lambda p, z, i: 8
        s.items = lambda: [[55, 12, 7, 0, 2 << 16, 0], [55, 8, 8, 0, 2 << 16, 0]]
        rows = [["CardHappen", 16, 55, 0, 55], ["LifeDamage", 0, -1000, 513, 0], ["LifeDamage", 0, -1000, 512, 0]]
        self.assertEqual(s.maintenance(rows), [("DuelComDoCommand", 0, engine.NOWHERE, 1, 3)])
        rows[2][2] = -700
        self.assertIsNone(s.maintenance(rows))

    def test_upkeep_requires_the_observed_charge_and_its_source(self):
        s = Shadow.__new__(Shadow)
        s.him,s.me,s.cursor,s.next = 1,0,1,0
        s.uids = [13]
        s.want = [["CardHappen",19,55,0,55], ["LifeDamage",1,-750,513,0], ["LifeDamage",1,-750,512,0]]
        s.asked = [dict(end=3)]
        s.public = SimpleNamespace(chain=[])
        s.uid = lambda *at: 13 if at == (1,9,0) else 0
        s.card = lambda uid: 55
        s.waiting = ("RunDialog",3,1,13,1)
        answers = dict(DuelGetCurrentPhase=1,DuelGetCardFace=1,DuelGetLP=4000)
        s.e = Mock(waiting=s.waiting,side_effect=lambda op,*args:answers[op])
        mix = [[1,232],[8,750],[engine.INS_CARD,55]]
        self.assertTrue(s.paid_maintenance(13,mix))
        s.e.dialog.return_value = dict(mix=mix)
        s.stats,s.room = collections.Counter(),True
        s.whose = lambda i:0
        s.shown_draw_slot = lambda: None
        s.own_activation_cost = lambda *args: None
        self.assertEqual(s.ways(),[[("DuelDlgSetResult",1)]])
        with patch.dict(s.asked[0],end=2):
            self.assertEqual(len(s.ways()),2)
        for obj,key,val in ((s.uids,0,15),(s.want[0],1,21),(s.want[0],2,54),(s.want[0],3,1),
                            (s.want[1],1,0),(s.want[1],3,257),(s.want[2],3,256),(s.want[2],2,-500),
                            (s.want[2],4,55),(mix[0],1,7),(mix[1],1,500),(mix[2],1,54),
                            (s.asked[0],"end",2),(answers,"DuelGetCurrentPhase",2),
                            (answers,"DuelGetCardFace",0),(answers,"DuelGetLP",750)):
            with self.subTest(key=key,val=val):
                previous,obj[key] = obj[key],val
                self.assertFalse(s.paid_maintenance(13,mix))
                obj[key] = previous
        s.uid = lambda *at: 15
        self.assertFalse(s.paid_maintenance(13,mix))

    def test_public_stats_resolve_only_the_unconfirmed_interval(self):
        def point(why, no):
            return SimpleNamespace(why=why, no=no, cursor=no, n=1, ways=[[1], [0]])

        s = Shadow.__new__(Shadow)
        s.stack = [point("RunDialog 13 128", 0), point("mine", 1), point("RunDialog 3 472", 2)]
        tried = collections.Counter()
        self.assertEqual(s.value_choice(1, tried), 2)
        self.assertIsNone(s.value_choice(1, tried))
        s.stack.pop()
        self.assertIsNone(s.value_choice(1, tried))

    def test_a_resolved_target_can_return_before_the_lower_link_finishes(self):
        s = Shadow.__new__(Shadow)
        target = dict(slot=(0, base.OUT, 7), uid=86)
        link = dict(state=2, number=2, card=33, targets=[target])
        s.public = SimpleNamespace(activating=None, chain=[link])
        receipt = dict(state=2, number=2, card=33, targets=[])
        q = dict(facts=dict(extra=[], chain=[receipt]), frame=dict(board=dict(cards=[])))
        s.stats = collections.Counter()
        s.uid = lambda *slot: 0
        s.lay(q, [])
        self.assertEqual(link["targets"], [target])
        s.uid = lambda *slot: 86
        receipt["targets"] = [[0, base.OUT, 7]]
        s.lay(q, [])
        self.assertEqual(link["targets"], [target])
        receipt["targets"] = []
        s.lay(q, [])
        self.assertEqual(link["targets"], [])

    def test_a_duplicated_trigger_can_be_settled_across_later_graveyard_changes(self):
        s = Shadow.__new__(Shadow)
        s.next = s.cursor = 0
        s.pile = lambda p, z: [4, 6, 8, 10]
        s.card = {4: 33, 6: 44, 8: 55, 10: 33}.__getitem__
        slot = lambda i: base.GRAVE << 1 | i << 6
        s.want = [
            ["CardHappen", slot(3), 33, 12 << 16, 33], ["ChainSet", 0, base.GRAVE, 1, 33],
            ["CardMove", 3 << 16, slot(3), 2, 33], ["CardMove", 0, 2, slot(3), 33],
            ["CardMove", 0, 4, slot(4), 66], ["CardHappen", slot(4), 66, 11 << 16, 66],
            ["CardMove", 3 << 16, slot(1), 6, 55],
        ]
        cards = [dict(player=0, locate=base.GRAVE, index=i, card_id=n)
                 for i, n in enumerate((44, 33, 33, 66))]
        s.asked = [dict(end=len(s.want), said=[dict(frame=dict(board=dict(cards=cards)))])]
        self.assertEqual(s.activated_copy(0, base.GRAVE, 33, 0, 10), 4)
        cards[0]["card_id"] = 0
        self.assertEqual(s.activated_copy(0, base.GRAVE, 33, 0, 10), 10)
        cards[0]["card_id"] = 44
        s.want[5] = ["CardLockon", 0, 4 << 8 | base.GRAVE, 0, 0]
        self.assertEqual(s.activated_copy(0, base.GRAVE, 33, 0, 10), 10)

    def test_the_copy_banished_as_cost_is_known_by_the_remaining_order(self):
        s = Shadow.__new__(Shadow)
        s.next = s.cursor = 0
        s.pile = lambda p, z: [4, 6, 8]
        s.card = {4: 33, 6: 44, 8: 33}.__getitem__
        last = 2 << 6 | base.GRAVE << 1
        s.want = [["CardHappen", last, 33, 0, 33], ["CardMove", 0, last, base.OUT << 1, 33]]
        cards = [dict(player=0, locate=base.GRAVE, card_id=n) for n in (44, 33)]
        s.asked = [dict(end=2, said=[dict(frame=dict(board=dict(cards=cards)))])]
        self.assertEqual(s.activated_copy(0, base.GRAVE, 33, 0, 8), 4)
        cards.reverse()
        self.assertEqual(s.activated_copy(0, base.GRAVE, 33, 0, 4), 8)
        cards[0]["card_id"] = 0
        self.assertEqual(s.activated_copy(0, base.GRAVE, 33, 0, 4), 4)

    def test_material_moves_keep_the_correct_temporarily_banished_instance(self):
        s = Shadow.__new__(Shadow)
        s.cursor = s.next = 0
        s.want = [["CardMove", 0, (i << 6) | base.OUT << 1, base.GRAVE << 1, card]
                  for i, card in ((4, 22), (3, 33))]
        def show(*cards):
            board = [dict(player=0, locate=base.OUT, index=i, card_id=card) for i, card in enumerate(cards)]
            s.asked = [dict(end=2, said=[dict(frame=dict(board=dict(cards=board)))])]

        names = [11, 33, 22, 44, 33]
        show(11, 44, 33)
        self.assertEqual(s.departed_copy(0, base.OUT, 33, names), 1)
        show(11, 33, 44)
        self.assertEqual(s.departed_copy(0, base.OUT, 33, names), 4)
        # Removing either adjacent copy has the same visible result.
        self.assertIsNone(s.departed_copy(0, base.OUT, 33, [11, 33, 33, 22, 44]))
        show(11, 0, 44)
        self.assertIsNone(s.departed_copy(0, base.OUT, 33, names))
        show(44, 11, 33)
        self.assertIsNone(s.departed_copy(0, base.OUT, 33, names))

    def test_immediate_lock_and_move_keep_the_other_copies_in_order(self):
        s = Shadow.__new__(Shadow)
        s.cursor = s.next = 0
        s.want = [
            ["CardLockon", 1, 3 << 8 | base.GRAVE, 1, 0],
            ["CardMove", 0, (3 << 6) | 1 | base.GRAVE << 1, 31, 15],
            ["CardLockon", 1, 2 << 8 | base.GRAVE, 1, 0],
            ["CardMove", 0, (2 << 6) | 1 | base.GRAVE << 1, 31, 31],
        ]
        cards = [dict(player=1, locate=base.GRAVE, index=i, card_id=c) for i, c in enumerate((7, 15))]
        s.asked = [dict(end=4, said=[dict(frame=dict(board=dict(cards=cards)))])]
        self.assertEqual(s.departed_copy(1, base.GRAVE, 15, [15, 7, 31, 15]), 0)
        s.want[0][3] = 0
        self.assertIsNone(s.departed_copy(1, base.GRAVE, 15, [15, 7, 31, 15]))
        s.want[0][3] = 1
        s.want[0][2] -= 256
        self.assertIsNone(s.departed_copy(1, base.GRAVE, 15, [15, 7, 31, 15]))

    def test_an_earlier_link_still_requires_its_own_material(self):
        s = Shadow.__new__(Shadow)
        s.cursor = s.next = 0
        s.asked = []
        link = dict(number=1, uid=7, state=0, card=35, player=1, zone=base.GRAVE)
        s.public = SimpleNamespace(resolving=2, chain=[link])
        s.want = [["ChainEnd", 1, base.GRAVE, 2, 48], ["ChainRun", 1, base.GRAVE, 1, 35],
                  ["CardMove", 0, base.GRAVE << 1 | 1, base.DECK << 1 | 1, 35], ["ChainEnd", 1, base.GRAVE, 1, 35]]
        self.assertEqual(s.pending_sources(1, base.GRAVE, 35), {7})
        link["state"] = 2
        self.assertFalse(s.pending_sources(1, base.GRAVE, 35))
        s.public.resolving = None
        later = dict(number=1, player=1, card=35, now=[1, base.GRAVE, 4])
        s.asked = [dict(end=3, said=[dict(facts=dict(chain=[later]))])]
        self.assertEqual(s.pending_sources(1, base.GRAVE, 35), {7})
        later["now"] = None
        self.assertFalse(s.pending_sources(1, base.GRAVE, 35))

    def test_a_card_sent_during_resolution_has_its_own_trigger(self):
        s = Shadow.__new__(Shadow)
        s.public = SimpleNamespace(resolving=1, chain=[])
        s.asked, s.next, s.cursor = [], 0, 2
        grave, hand = base.GRAVE << 1, base.HAND << 1
        s.want = [["ChainRun", 0, 0, 2, 8], ["CardMove", 0, hand, grave, 35],
                  ["CardMove", 0, grave, hand, 35], ["ChainEnd", 0, 3, 1, 9],
                  ["HandShuffle", 0, 0, 0, 0], ["CardHappen", grave, 35, 11 << 16, 35]]
        s.uids = [3, 7]
        self.assertEqual(s.pending_sources(0, base.GRAVE, 35), {7})
        s.want.insert(-1, ["PhaseChange", 0, 3, 0, 0])
        self.assertFalse(s.pending_sources(0, base.GRAVE, 35))
        extra = base.EXTRA << 1
        s.want = [["ChainRun", 0, 0, 2, 8], ["CardMove", 0, 0, extra | 1 << 14, 35],
                  ["CardMove", 0, extra, hand, 35], ["ChainEnd", 0, 3, 1, 9],
                  ["CardHappen", extra | 1 << 14, 35, 12 << 16, 35]]
        self.assertEqual(s.pending_sources(0, base.EXTRA, 35), {7})
        s.want[1][3] = extra
        self.assertFalse(s.pending_sources(0, base.EXTRA, 35))

    def test_promotion_changes_the_slot_of_a_later_move_in_the_same_chain(self):
        s = Shadow.__new__(Shadow)
        s.cursor, s.pairs = 0, {0: 3}
        s.want = [
            ["CardLockon", 0, 2 << 8 | base.GRAVE, 0, 0],
            ["ChainSet", 0, 1, 1, 15],
            ["CardMove", 3 << 16, (1 << 6) | (base.GRAVE << 1), 2, 7],
            ["CardMove", 0, (1 << 6) | (base.GRAVE << 1), 26, 9],
        ]
        pile = [9, 7, 9]
        self.assertLess(s.misplaced(0, base.GRAVE, 9, pile, 2), s.misplaced(0, base.GRAVE, 9, pile, 0))

    def test_promotions_leave_an_existing_link_source_below_the_targets(self):
        s = Shadow.__new__(Shadow)
        s.cursor = s.next = 0
        s.public = SimpleNamespace(resolving=None, chain=[dict(number=1, uid=7, player=1, card=35)])
        s.want = [["CardLockon", 1, (5 << 8) | base.GRAVE, 0, 0]] * 2 + [["ChainSet", 1, 3, 2, 17]]
        link = dict(number=1, card=35, player=1, now=[1, base.GRAVE, 3])
        s.asked = [dict(end=3, said=[dict(facts=dict(chain=[link]))])]
        self.assertEqual(s.pending_sources(1, base.GRAVE, 35), {7})
        link["now"][2] = 4
        self.assertFalse(s.pending_sources(1, base.GRAVE, 35))

    def test_a_new_link_distinguishes_its_grave_source_from_its_target(self):
        s = Shadow.__new__(Shadow)
        s.cursor = s.next = 0
        source = dict(uid=7, player=1, zone=base.GRAVE, card=35)
        s.public = SimpleNamespace(resolving=None, chain=[], activating=source)
        s.want = [["CardLockon", 1, 5 << 8 | base.GRAVE, 0, 0], ["ChainSet", 1, base.GRAVE, 1, 35]]
        link = dict(card=35, player=1, number=1, now=[1, base.GRAVE, 4], targets=[[1, base.GRAVE, 5]])
        s.asked = [dict(end=2, said=[dict(facts=dict(chain=[link]))])]
        self.assertEqual(s.pending_sources(1, base.GRAVE, 35), {7})
        link["now"] = [1, base.GRAVE, 5]
        self.assertFalse(s.pending_sources(1, base.GRAVE, 35))
        link["now"][2] = 4
        link["targets"] = []
        self.assertFalse(s.pending_sources(1, base.GRAVE, 35))

    def test_a_cost_added_above_the_targets_preserves_the_group_return_order(self):
        s = Shadow.__new__(Shadow)
        s.pairs, s.ordered_locks, s.asked = {}, set(), []
        lock = ["CardLockon", 1, 7 << 8 | base.GRAVE, 0, 0]
        s.want = [
            ["CardHappen", 33, 11, 1 << 16, 11], lock, lock, lock,
            ["ChainSet", 257, 16, 1, 11], ["CardHappen", 3, 22, 1 << 16, 22],
            ["CardMove", 1 << 24, 67, 33 | 8 << 6, 44], ["ChainSet", 257, 1, 2, 22],
            ["ChainRun", 257, 1, 2, 22], ["ChainEnd", 257, 1, 2, 22],
            ["ChainRun", 257, 16, 1, 11], ["ChainStep", 257, 16, 0, 11],
            ["CardMove", 0, 33 | 8 << 6, 29, 55], ["CardMove", 0, 33 | 7 << 6, 31, 66],
            ["CardMove", 0, 33 | 6 << 6, 29, 77], ["ChainEnd", 257, 16, 1, 11],
        ]
        self.assertEqual([s.paired(i) for i in (1, 2, 3)], [14, 13, 12])
        self.assertEqual(s.ordered_locks, {1, 2, 3})
        s.pairs.clear()
        s.ordered_locks.clear()
        s.want[13][1] = 1 << 26
        self.assertEqual([s.paired(i) for i in (1, 2, 3)], [12, 13, 14])

    def test_a_higher_link_can_remove_unrelated_cards_before_the_group_returns(self):
        s = Shadow.__new__(Shadow)
        s.pairs, s.ordered_locks, s.asked = {}, set(), []
        lock = ["CardLockon", 0, 5 << 8 | base.GRAVE, 0, 0]
        s.want = [
            ["CardHappen", 14, 11, 0, 11], ["RunDialog", 0, 4, 33, 0], lock, lock,
            ["ChainSet", 0, 7, 1, 11], ["ChainSet", 1, 0, 2, 12],
            ["ChainRun", 1, 0, 2, 12], ["CardMove", 0, 32 | 2 << 6, 30, 21],
            ["ChainEnd", 1, 0, 2, 12], ["ChainRun", 0, 7, 1, 11],
            ["CardMove", 0, 32 | 4 << 6, 30, 23], ["CardMove", 0, 32 | 3 << 6, 30, 25],
            ["ChainEnd", 0, 7, 1, 11],
        ]
        self.assertEqual([s.paired(i) for i in (2, 3)], [11, 10])
        self.assertEqual(s.ordered_locks, {2, 3})

    def test_banished_targets_return_after_one_is_summoned(self):
        s = Shadow.__new__(Shadow)
        s.cursor, s.pairs, s.ordered_locks, s.asked = 1, {}, set(), []
        s.want = [
            ["CardHappen", 0, 13, 1, 13],
            *[["CardLockon", 0, 2 << 8 | base.OUT, 0, 0] for _ in range(3)],
            ["ChainSet", 0, 0, 1, 13],
            ["ChainRun", 0, 0, 1, 13],
            ["CardMove", 3 << 16, (2 << 6) | (base.OUT << 1), 0, 13],
            ["CardMove", 1 << 26, (1 << 6) | (base.OUT << 1), 30, 42],
            ["CardMove", 1 << 26, base.OUT << 1, 30, 63],
            ["ChainEnd", 0, 0, 1, 13],
        ]
        self.assertEqual([s.paired(i) for i in (1, 2, 3)], [8, 7, 6])

    def test_a_revived_group_is_one_choice_despite_individual_summon_notifications(self):
        s = Shadow.__new__(Shadow)
        cards = [(17, 7, base.GRAVE), (23, 9, base.GRAVE)]
        s.chosen = lambda cards, rows, about, through: [1, 0]
        s.pile = lambda p, z: [7, 9] if (p, z) == (1, base.GRAVE) else []
        s.copies = lambda items, picks: picks
        rows = []
        for i, card in enumerate((23, 17)):
            rows.extend([["CardMove", 3 << 16, 33, 1 | i << 1, card], ["RunSpSummon", 1, 0, 0, card],
                         ["CutinSuccess", 1, 0, 0, card]])
        rows.append(["ChainEnd", 1, 4, 1, 29])
        self.assertEqual(s.revived_group(cards, rows, [], 1, 2), [1, 0])
        self.assertIsNone(s.revived_group(cards, rows, [], 1, 1))
        self.assertIsNone(s.revived_group(cards, rows[:-1], [], 1, 2))
        rows[3][2] = 32
        self.assertIsNone(s.revived_group(cards, rows, [], 1, 2))

    def test_a_public_deck_exit_identifies_the_artwork_of_an_ambiguous_search(self):
        s = Shadow.__new__(Shadow)
        s.cursor, s.me, s.e, s.whose = 0, 1, None, lambda n: 0
        cards = [[41, 13, base.DECK], [22, 3, base.DECK], [42, 5, base.DECK]]
        point = SimpleNamespace(offer=(7, "multi", [0], {0: [2]}, cards))
        move = ["CardMove", 0, 31, 33, 42]
        for events, item in (([move], 2), ([move, move], 0), ([["CardMove", 0, 30, 32, 42]], 0)):
            s.want = events
            s.identify_picks(point)
            self.assertEqual(point.ways, [[("DuelListSetCardExData", item, 1), ("DuelListSetIndex", 1)]])

    def test_owning_link_carries_the_deck_order_for_two_extra_deck_returns(self):
        s = Shadow.__new__(Shadow)
        s.pairs, s.ordered_locks, s.asked = {}, set(), []
        top = ["CardLockon", 0, 4 << 8 | base.GRAVE, 0, 0]
        s.want = [
            ["CardHappen", 32, 17, 1, 17], top, top,
            ["ChainSet", 0, 16, 1, 17], ["ChainRun", 0, 16, 1, 17],
            ["CardMove", 1 << 26, 32 | 4 << 6, 30, 17],
            ["CardMove", 0, 32 | 3 << 6, 28, 41],
            ["CardMove", 0, 32 | 2 << 6, 28, 42],
            ["ChainEnd", 0, 16, 1, 17],
        ]
        s.book = SimpleNamespace(about=[1, 2, 3, 0, 0, 1, 2, 3, 0])
        self.assertEqual([s.paired(i) for i in (1, 2)], [6, 7])
        self.assertEqual(s.ordered_locks, {1, 2})

    def test_field_target_fixes_the_direction_of_repeated_pile_returns(self):
        s = Shadow.__new__(Shadow)
        s.pairs, s.ordered_locks, s.asked = {}, set(), []
        top = ["CardLockon", 1, 4 << 8 | base.GRAVE, 0, 0]
        s.want = [
            ["CardHappen", 5, 23, 1, 23], top, top, ["CardLockon", 0, 2, 0, 0],
            ["ChainSet", 1, 2, 1, 23], ["ChainRun", 1, 2, 1, 23],
            ["CardMove", 0, 33 | 4 << 6, 31, 41],
            ["CardMove", 0, 33 | 3 << 6, 31, 42],
            ["CardMove", 0, 4 | 3 << 14, 30, 43], ["ChainEnd", 1, 2, 1, 23],
        ]
        self.assertEqual([s.paired(i) for i in (1, 2)], [6, 7])
        self.assertFalse(s.ordered_locks)  # a single multi-pick still reverses the pile
        s.pairs.clear()
        s.ordered_locks.clear()
        s.want[3][2] = 3  # a different slot is no evidence for that order
        self.assertEqual([s.paired(i) for i in (1, 2)], [7, 6])

    def test_an_arrival_before_the_group_does_not_change_its_members(self):
        s = Shadow.__new__(Shadow)
        top = ["CardLockon", 0, 4 << 8 | base.GRAVE, 0, 0]
        for offset in (0, 1):
            s.pairs, s.ordered_locks, s.asked = {}, set(), []
            s.want = [
                ["CardHappen", 2, 31, 1, 31], top, top, ["ChainSet", 0, 1, 1, 31],
                ["ChainSet", 1, 4, 2, 62], ["ChainRun", 1, 4, 2, 62],
                ["CardMove", 6 << 16, 0, (5 << 6) | 32, 67], ["ChainEnd", 1, 4, 2, 62],
                ["ChainRun", 0, 1, 1, 31],
                ["CardMove", 0, 32 | (4+offset) << 6, 30, 79],
                ["CardMove", 0, 32 | (3+offset) << 6, 30, 80],
                ["ChainEnd", 0, 1, 1, 31],
            ]
            self.assertEqual([s.paired(i) for i in (1, 2)], [9, 10])

    def test_the_sources_later_summon_does_not_reverse_an_ordered_return(self):
        s = Shadow.__new__(Shadow)
        s.pairs, s.ordered_locks, s.asked = {}, set(), []
        top = ["CardLockon", 0, 4 << 8 | base.GRAVE, 0, 0]
        s.want = [
            ["CardHappen", 32, 17, 1, 17], top, top,
            ["ChainSet", 0, 16, 1, 17], ["ChainRun", 0, 16, 1, 17],
            ["CardMove", 1 << 26, 32 | 4 << 6, 30, 41],
            ["CardMove", 1 << 26, 32 | 3 << 6, 30, 42],
            ["CardMove", 3 << 16, 32 | 2 << 6, 0, 17],
            ["ChainEnd", 0, 16, 1, 17],
        ]
        s.book = SimpleNamespace(about=[1, 2, 3, 0, 0, 2, 3, 1, 0])
        self.assertEqual([s.paired(i) for i in (1, 2)], [5, 6])
        self.assertEqual(s.ordered_locks, {1, 2})
        # Target two and the source share a name. Their former pile
        # positions no longer identify either object after promotion.
        s.pairs.clear()
        s.ordered_locks.clear()
        s.want[6][4] = s.want[0][4]
        s.book.about[7] = 4
        self.assertEqual([s.paired(i) for i in (1, 2)], [5, 6])
        self.assertEqual(s.ordered_locks, {1, 2})

    def test_interleaved_locks_resolve_from_the_top_of_each_pile(self):
        s = Shadow.__new__(Shadow)
        s.pairs, s.ordered_locks = {}, set()
        first = ["CardLockon", 0, base.GRAVE | 2 << 8, 0, 0]
        second = ["CardLockon", 1, base.GRAVE | 4 << 8, 0, 0]
        s.want = [
            ["CardHappen", 0, 5, 0, 5], first, second, first,
            ["ChainSet", 0, 0, 1, 5], ["ChainRun", 0, 0, 2, 6],
            ["CardMove", 0, 33 | 4 << 6, 35, 7], ["ChainEnd", 0, 0, 2, 6],
            ["ChainRun", 0, 0, 1, 5], ["CardMove", 0, 32 | 2 << 6, 34, 8],
            ["CardMove", 0, 33 | 3 << 6, 35, 9], ["CardMove", 0, 32 | 1 << 6, 34, 10],
            ["ChainEnd", 0, 0, 1, 5],
        ]
        self.assertEqual([s.paired(i) for i in (1, 2, 3)], [11, 10, 9])
        self.assertEqual(s.ordered_locks, {1, 2, 3})
        s.pairs.clear()
        # The same targeting pattern can be followed by an explicit
        # bottom-of-Deck order. That order is independent of promotion.
        for i in (9, 10, 11):
            s.want[i][1] = 1 << 26
            s.want[i][3] = base.DECK << 1 | int(i == 10)
        self.assertEqual([s.paired(i) for i in (1, 2, 3)], [9, 10, 11])
        s.pairs.clear()
        for i in (9, 10, 11):
            s.want[i][1] = 0
            s.want[i][3] = base.OUT << 1 | int(i == 10)
        s.want[10][2] = 33 | 4 << 6
        self.assertIsNone(s.paired(1))

    def test_two_links_can_overlap_on_only_part_of_one_pile(self):
        s = Shadow.__new__(Shadow)
        s.pairs, s.ordered_locks = {}, set()
        first = ["CardLockon", 0, base.GRAVE | 2 << 8, 0, 0]
        second = ["CardLockon", 1, base.GRAVE | 4 << 8, 0, 0]
        s.want = [
            ["CardHappen", 0, 5, 0, 5], first, second, second,
            ["ChainSet", 0, 0, 1, 5], ["CardHappen", 0, 6, 0, 6], second,
            ["ChainSet", 0, 0, 2, 6], ["ChainRun", 0, 0, 2, 6],
            ["CardMove", 0, 33 | 4 << 6, 31, 7], ["ChainEnd", 0, 0, 2, 6],
            ["ChainRun", 0, 0, 1, 5], ["CardMove", 0, 33 | 3 << 6, 31, 8],
            ["CardMove", 0, 32 | 2 << 6, 30, 9], ["ChainEnd", 0, 0, 1, 5],
        ]
        self.assertEqual([s.paired(i) for i in (1, 2, 3)], [13, 12, 9])
        self.assertEqual(s.ordered_locks, {1, 2, 3})

    def test_declining_a_private_option_has_no_effect_except_the_notice(self):
        other = 1
        notice = ["RunDialog", other, 4, engine.DECLINED, 0]
        end = ["ChainEnd", 257, 9, 2, 41]
        s = Shadow.__new__(Shadow)
        s.me, s.him, s.public = 0, other, SimpleNamespace(resolving=2)
        s.seat, s.cursor, s.next = SimpleNamespace(log=[]), 0, 0
        s.card = lambda uid: 41
        s.uids, s.trail, s.stats = [0, 0], [], collections.Counter()
        s.want, s.asked = [notice, end], [dict(end=1)]
        s.public_decline(257, 9, 2)
        s.asked[0]["end"] = 2
        s.public_decline(257, 8, 2)
        s.public_decline(257, 9, 1)
        s.want[0] = ["RunDialog", other, 4, engine.UNUSED, 0]
        s.public_decline(257, 9, 2)
        self.assertEqual((s.cursor, s.seat.log), (0, []))
        s.want[0] = notice
        s.public_decline(257, 9, 2)
        self.assertEqual((s.cursor, s.seat.log), (1, [notice]))
        self.assertEqual(s.public.said["mix"], [[1, engine.CHOSEN], [4, engine.DECLINED]])

    def test_mandatory_empty_list_has_no_index(self):
        s = Shadow.__new__(Shadow)
        s.him, s.cursor, s.want = 1, 0, []
        s.waiting = ("RunList", 1, engine.AUTO, 0, 1)
        s.e = SimpleNamespace(list=lambda: dict(min=1, max=0, multi=False, items=[]))
        self.assertEqual(s.ways(), [])
        with self.assertRaisesRegex(ValueError, "no items"):
            engine.unoffered(s.e, *s.waiting[:4], base.FIRST)

    def test_battle_window_advances_instead_of_modifying_the_menu(self):
        s = Shadow.__new__(Shadow)
        s.room, s.me, s.known = True, 1, 1
        s.want, s.cursor = [["BattleAttack", 1, 0, 2, 0], ["ChainSet", 0, 7, 1, 23]], 2
        def question(ids):
            rows = [dict(api="command", args=[1, i, 0, 3]) for i in ids] + [dict(api="pass", args=[])]
            return dict(frame=dict(board=dict(phase=3), window="WaitInput", subtype=5, choices=rows),
                        facts=dict(ask=["WaitInput", 5, 0, 2], field=[], players=[], texts=[[0, 0]] * len(rows)))
        p = SimpleNamespace(cursor=1, why="RunDialog 4 1", n=1, mark=12, done={},
                            ways=[[("DuelDlgSetResult", i)] for i in (1, 0)])
        s.stack, s.said = [p], question([0, 2])
        tried = collections.Counter()
        s.stats = collections.Counter()
        self.assertIsNone(s.battle_window(question([0, 3]), tried))
        self.assertEqual(s.battle_window(question([0]), tried), 0)
        self.assertEqual(p.ways[p.n-1], [("DuelDlgSetResult", 0)])
        self.assertEqual(s.said, question([0, 2]))
        p.n = 1
        self.assertIsNone(s.battle_window(question([0]), tried))

    def test_every_public_hand_position_is_applied_in_its_own_draw(self):
        for size in range(1, 81):
            for slot in range(size):
                state = hand_state(size, slot)
                for _ in range(2):
                    state = state * base.TIMES + base.PLUS & 0xFFFFFFFF
                self.assertEqual((state >> 16 & 0x7FFF) * size >> 15, slot)
        self.assertIsNone(hand_state(4, 4))

    def test_rolls_change_only_matching_pending_dice(self):
        work = bytearray(base.LOW)
        struct.pack_into("<II", work, pending.OPERATION, 0x12, 10)
        struct.pack_into("<I", work, pending.LENGTH, 2)
        struct.pack_into("<HH", work, pending.DICE, 1, 2)
        struct.pack_into("<4I", work, pending.QUEUE, 0x4005F, pending.SINGLE + 1, 0x12805F, pending.SINGLE + 2)
        original = work[:]
        def dice(*values):
            return [("RunDice", pending.SINGLE + x) for x in values]
        for pair in (dice(0, 6), dice(1, 7), dice(2), [("RunCoin", 1), ("RunCoin", 0)]):
            self.assertEqual(pending.rolls(work, pair), 0)
        self.assertEqual(work, original)
        for a in range(1, 7):
            for b in range(1, 7):
                self.assertEqual(pending.rolls(work, dice(a, b)), 2)
                self.assertEqual(struct.unpack_from("<HH", work, pending.DICE), (a, b))
                self.assertEqual(struct.unpack_from("<4I", work, pending.QUEUE),
                                 (0x4005F, pending.SINGLE + a, 0x12805F, pending.SINGLE + b))
        for address in (pending.DICE, pending.LENGTH, pending.STAGE, pending.QUEUE, pending.QUEUE + 4, pending.QUEUE + 9):
            changed = original[:]
            changed[address] ^= 0x80
            before = changed[:]
            self.assertFalse(pending.rolls(changed, dice(3, 5)))
            self.assertEqual(changed, before)

    def test_simultaneous_dice_are_one_event_per_die(self):
        work = bytearray(base.LOW)
        struct.pack_into("<II", work, pending.OPERATION, 0x12, 10)
        struct.pack_into("<I", work, pending.LENGTH, 3)
        struct.pack_into("<HHH", work, pending.DICE, 3, 3, 4)
        for i, face in enumerate((3, 3, 4)):
            struct.pack_into("<II", work, pending.QUEUE + 8 * i, 0xB005F, 3 << 24 | i << 16 | face)
        original = work[:]
        bad = [("RunDice", 3 << 24 | 2)] * 3
        self.assertFalse(pending.rolls(work, bad))
        self.assertEqual(work, original)
        for a in range(1, 7):
            for b in range(1, 7):
                for c in range(1, 7):
                    events = [("RunDice", 3 << 24 | i << 16 | v) for i, v in enumerate((a, b, c))]
                    self.assertEqual(pending.rolls(work, events), 3)
                    self.assertEqual(struct.unpack_from("<HHH", work, pending.DICE), (a, b, c))
                    self.assertEqual([pending.word(work, pending.QUEUE + 8 * i + 4) for i in range(3)],
                                     [v for _, v in events])

    def test_simultaneous_coins_are_packed_as_one_mask(self):
        work = bytearray(base.LOW)
        struct.pack_into("<I", work, pending.LENGTH, 1)
        for count in (1, 2, 3):
            struct.pack_into("<III", work, pending.OPERATION, 0x11, 1, (16 + count) << 24 | 3)
            struct.pack_into("<II", work, pending.QUEUE, count << 22 | pending.TOSS, 3)
            struct.pack_into("<H", work, pending.DICE, 0)
            for bits in range(1 << count):
                self.assertEqual(pending.rolls(work, [("RunCoin", bits)]), 1)
                self.assertEqual(pending.word(work, pending.QUEUE + 4), bits << 16 | 3)
                self.assertEqual(struct.unpack_from("<H", work, pending.DICE)[0], bits)
            before = work[:]
            self.assertFalse(pending.rolls(work, [("RunCoin", 1 << count)]))
            self.assertEqual(work, before)

    def test_unreported_dice_need_both_receipts_and_the_resolving_source(self):
        work = bytearray(base.LOW)
        struct.pack_into("<I", work, pending.LENGTH, 1)
        struct.pack_into("<II", work, pending.QUEUE, 2500 << 16 | 0x8024, 26 << 16 | 0x8000)
        struct.pack_into("<I", work, pending.DAMAGE, 0x06C80000 | 2500)
        rows = [["LifeDamage", 0, -1500, f, 0] for f in (1, 0)]
        before = work[:]
        for observed, source in ((rows, 25), (rows[:1], 26), (rows * 2, 26), (list(reversed(rows)), 26)):
            self.assertFalse(pending.damage(work, observed, source))
        self.assertEqual(work, before)
        self.assertTrue(pending.damage(work, rows, 26))
        self.assertEqual(struct.unpack_from("<II", work, pending.QUEUE), (1500 << 16 | 0x24, 26 << 16))
        self.assertEqual(pending.word(work, pending.DAMAGE), 0x06880000 | 1500)
        self.assertFalse(pending.damage(work, rows, 26))

    def test_promotions_of_a_pile_are_counted_by_object(self):
        grave, out = base.GRAVE, base.OUT

        def mark(i, z=grave, kind=1):
            return ["CardLockon", 0, i << 8 | z, kind, 0]

        def take(i, z=grave):
            return ["CardMove", 0, i << 6 | z << 1, base.DECK << 1, 0]

        # Two independent piles, both with repeated indices. The exit
        # positions alone identify even anonymous, face-down objects.
        rows = [mark(2)] * 2 + [mark(9, out)] * 10 + [take(2)] + [take(i, out) for i in reversed(range(10))]
        self.assertEqual(repeated_marks(rows, {}, {}), {1})
        self.assertFalse(repeated_marks([mark(9, kind=0)] * 10, {}, {}))
        before = {(0, grave): [1, 2, 3, 1]}
        held = [mark(3), mark(3)]
        self.assertFalse(repeated_marks(held, before, {(0, grave): [2, 3, 1, 1]}))
        self.assertEqual(repeated_marks(held, before, before), {1})
        # Two exits can name different cards even if a single promotion
        # would also explain the final order.
        self.assertFalse(repeated_marks(held + [take(3), take(2)], before, {(0, grave): [1, 2]}))

    def test_link_rating_uses_each_observed_material_at_most_once(self):
        s = Shadow.__new__(Shadow)
        rates = {7: 2, 9: 2, 11: 3}
        s.card = lambda u: u
        s.e = SimpleNamespace(d=SimpleNamespace(DLL_CardGetLinkNum=rates.get))
        moved = [["CardMove", 0, i << 1, base.GRAVE << 1, u] for i, u in enumerate(rates)]
        roles = [*rates, 0]
        for total, expected in ((3, []), (4, [7]), (5, [11]), (6, [7, 11])):
            rates[20] = total
            rows = moved + [["CardMove", 3 << 16, base.EXTRA << 1, 0, 20]]
            self.assertEqual([u for u in roles[:-1] if s.counts(u, rows, roles)], expected)
            equip = ["CardMove", 6 << 16, 14, base.GRAVE << 1, 88]
            with_equip = [*moved, equip, rows[-1]]
            self.assertEqual([u for u in roles[:-1] if s.counts(u, with_equip, [7, 9, 11, 88, 0])], expected)

    def test_a_second_activation_can_promote_an_unrelated_grave_card(self):
        s = Shadow.__new__(Shadow)
        spot = 2 << 8 | base.GRAVE
        s.want = [
            ["CardLockon", 0, spot, 0, 0], ["CardLockon", 0, spot, 0, 0],
            ["ChainSet", 0, 4, 1, 7], ["CardHappen", base.GRAVE << 1 | 2 << 6, 80, 0, 80],
            ["CardMove", 0, 0, 0, 23], ["CardMove", 0, 0, 0, 45],
        ]
        cards = [dict(player=0, locate=base.GRAVE, index=i, card_id=v) for i, v in enumerate((45, 23, 80))]
        s.asked = [dict(end=4, said=[dict(frame=dict(board=dict(cards=cards)))])]
        self.assertEqual(s.promoted([0, 1], [4, 5], (0, base.GRAVE)), [5, 4])
        cards[-1]["card_id"] = 20
        self.assertIsNone(s.promoted([0, 1], [4, 5], (0, base.GRAVE)))

    def test_public_pile_after_a_single_lock_can_replace_a_stale_uid(self):
        s = Shadow.__new__(Shadow)
        s.cursor = s.next = 0
        s.public = SimpleNamespace(activating=True)
        s.pile = lambda p, z: [5, 7, 9]
        for zone in (base.GRAVE, base.OUT):
            s.want = [
                ["CardLockon", 1, 2 << 8 | zone, 0, 0], ["ChainSet", 1, 1, 1, 99],
                ["CardHappen", 1 | zone << 1 | 2 << 6, 80, 0, 80],
            ]
            board = [dict(player=1, locate=zone, index=i, card_id=card) for i, card in enumerate((22, 44, 80))]
            s.asked = [dict(end=3, said=[dict(frame=dict(board=dict(cards=board)))])]
            offers = [(22, 5, zone), (44, 7, zone), (80, 9, zone)]
            self.assertEqual(s.promoted_target(offers, s.want, 3), 1)
            self.assertIsNone(s.promoted_target(offers, s.want, 5))
            s.want[-1] = ["CardMove", 0, 1 | zone << 1 | 2 << 6, 1, 44]
            board[:] = [dict(player=1, locate=zone, index=0, card_id=0)]
            self.assertEqual(s.promoted_target(offers, s.want, 3), 1)
            s.want[-1][-1] = 0
            self.assertIsNone(s.promoted_target(offers, s.want, 3))
            s.want[-1] = s.want[0]
            self.assertIsNone(s.promoted_target(offers, s.want, 3))

    def test_consecutive_hand_choices_are_independent_of_intervening_animation_ticks(self):
        for drawn in ({1: (5, 2)}, {13: (6, 5)}, {2: (3, 0), 4: (2, 1)}, {1: (7, 6), 2: (6, 0), 3: (5, 4)},
                      {i * i: (12 - i, (3 * i) % (12 - i)) for i in range(1, 12)}):
            state = 0
            for k in range(1, max(drawn) + 1):
                if k in drawn:
                    state = hand_state(*drawn[k])
                state = state * base.TIMES + base.PLUS & 0xFFFFFFFF
                if k in drawn:
                    state = state * base.TIMES + base.PLUS & 0xFFFFFFFF
                    self.assertEqual((state >> 16 & 0x7FFF) * drawn[k][0] >> 15, drawn[k][1])
