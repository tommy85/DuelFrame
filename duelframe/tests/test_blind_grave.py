"""A revealed blind group and the public order of the remaining cards."""
import collections
import struct
import unittest
from types import SimpleNamespace

from duelframe.shadow import pending
from duelframe.shadow.base import DECK, GRAVE, LOW, OUT
from duelframe.shadow.shadow import Shadow


class Work:
    def __init__(self):
        self.work = bytearray(LOW)
        struct.pack_into("<IIH3H", self.work, pending.OPERATION, pending.BLIND_GROUP, 2, 888, 12, 18, 26)
        struct.pack_into("<3H", self.work, pending.BLIND_REMAINDER, 12, 18, 26)

    def __call__(self, api, *_):
        if api == "DuelGetCardNum":
            return 1
        raise AssertionError(api)


class BlindGroup(unittest.TestCase):
    def setUp(self):
        s = self.s = Shadow.__new__(Shadow)
        s.stats = collections.Counter()
        s.me, s.him, s.e = 1, 0, Work()
        s.waiting = ("RunList", 1, 138, 0, 1)
        s.public = SimpleNamespace(resolving=1, shown={DECK: [{18: 0, 12: 1, 26: 2}, {}]})
        s.public.chain = [dict(number=1, player=0, zone=2, card=91, state=1)]
        s.cursor, s.next = 4, 0
        s.want = [
            ["ChainStep", 0, 2, 0, 91],
            ["CardLockon", 0, 15, 2, 11], ["CardLockon", 0, 271, 2, 22], ["CardLockon", 0, 527, 2, 33],
            ["CardMove", 3 << 16, 30, 49160, 11], ["RunSpSummon", 49160, 0, 0, 11],
            ["CutinSuccess", 0, 0, 4, 11], ["CardMove", 0, 30, 16480, 33], ["CardMove", 0, 30, 16544, 22],
            ["DeckShuffle", 0, 0, 0, 0], ["ChainEnd", 0, 2, 1, 91],
        ]
        s.asked = [dict(end=len(s.want))]
        s.pile = lambda *_: [26, 12, 18, 52]
        s.card = {18: 11, 12: 22, 26: 33}.__getitem__
        s.items = lambda: [[0, 0, DECK, 0, 34820, 0]] * 3
        self.pick = [("DuelDlgSetResult", 1), ("DuelListSetIndex", 0)]

    def test_local_index_is_translated_only_after_the_public_exit(self):
        s = self.s
        before = bytes(s.e.work)
        s.asked[0]["end"] -= 1
        self.assertEqual(s.blind_summon(self.pick), self.pick)
        s.asked[0]["end"] += 1
        self.assertEqual(s.blind_summon(self.pick)[1], ("DuelListSetIndex", 1))
        self.assertEqual(self.pick[1], ("DuelListSetIndex", 0))
        self.assertEqual(bytes(s.e.work), before)

    def test_selected_instance_and_position_response_stay_fixed_on_both_sides(self):
        s = self.s
        for kind, answer in ((0, 1), (1, 1), (2, 0), (3, 1)):
            s.waiting = ("RunDialog", 10, 247, (kind << 16) | 18, 0)
            position = [("DuelDlgSetResult", answer)]
            for side in (0, 1):
                s.me, s.him, s.e = side, 1-side, Work()
                struct.pack_into("<HH", s.e.work, pending.BLIND_UIDS+8, 11, 18)
                expected = s.e.work[:]
                for pos in (pending.BLIND_UIDS, pending.BLIND_REMAINDER):
                    struct.pack_into("<3H", expected, pos, 26, 18, 12)
                self.assertEqual(s.blind_summon(position), position)
                self.assertEqual(s.e.work, expected)

    def test_reject_conflicting_group_chain_and_pile_evidence(self):
        s = self.s
        for row, index in ((0, 4), (2, 4), (4, 2), (5, 1), (6, 4), (7, 3), (8, 4), (9, 1), (10, 3)):
            with self.subTest(row=row, field=index):
                s.want[row][index] ^= 1
                self.assertEqual(s.blind_summon(self.pick), self.pick)
                s.want[row][index] ^= 1
        s.pile = lambda *_: [12, 18]
        self.assertEqual(s.blind_summon(self.pick), self.pick)

    def test_positions_and_resolving_source_must_agree_before_writing(self):
        s = self.s
        s.waiting = ("RunDialog", 10, 247, (1 << 16) | 18, 0)
        struct.pack_into("<HH", s.e.work, pending.BLIND_UIDS+8, 11, 18)
        before = bytes(s.e.work)
        for calls in ([], [("DuelListSetIndex", 1)], [("DuelDlgSetResult", 0)]):
            self.assertEqual(s.blind_summon(calls), calls)
            self.assertEqual(bytes(s.e.work), before)
        s.want[0][4] = s.want[-1][4] = 22
        s.blind_summon([("DuelDlgSetResult", 1)])
        self.assertEqual(bytes(s.e.work), before)

    def test_replacement_uses_the_actual_face_up_banished_pile_and_keeps_the_selected_uid(self):
        class Replaced(Work):
            def __call__(self,api,owner,zone):
                return {OUT:5,GRAVE:1}[zone]
        s = self.s
        s.e = Replaced()
        s.waiting = ("RunDialog",10,247,1<<16 | 18,0)
        calls = [("DuelDlgSetResult",1)]
        struct.pack_into("<HH",s.e.work,pending.BLIND_UIDS+8,11,18)
        pristine = bytes(s.e.work)
        for i in (0,1):
            s.want[7+i][3] = 1<<14 | (5+i)<<6 | OUT<<1
        s.waiting = ("RunList",1,138,0,1)
        self.assertEqual(s.blind_summon(self.pick)[1],("DuelListSetIndex",1))
        self.assertEqual(bytes(s.e.work),pristine)
        for j,k,bad in ((5,2,9),(5,3,1),(6,2,1),(6,3,0),(6,3,5),(6,1,1)):
            saved = s.want[j][k]
            s.want[j][k] = bad
            self.assertEqual(s.blind_summon(self.pick),self.pick)
            s.waiting = ("RunDialog",10,247,1<<16 | 18,0)
            self.assertEqual(s.blind_summon(calls),calls)
            self.assertEqual(bytes(s.e.work),pristine)
            s.waiting = ("RunList",1,138,0,1)
            s.want[j][k] = saved
        s.waiting = ("RunDialog",10,247,1<<16 | 18,0)
        for mask in (1<<14,1<<15,1<<6,2,1):
            s.want[8][3] ^= mask
            self.assertEqual(s.blind_summon(calls),calls)
            self.assertEqual(bytes(s.e.work),pristine)
            s.want[8][3] ^= mask
        self.assertEqual(s.blind_summon(calls),calls)
        for offset in (pending.BLIND_UIDS,pending.BLIND_REMAINDER):
            self.assertEqual(struct.unpack_from("<3H",s.e.work,offset),(26,18,12))

    def test_no_partial_write_for_stale_or_ambiguous_permutations(self):
        cards = {18: 11, 12: 22, 26: 33}
        for offset in (pending.OPERATION, pending.STAGE, pending.BLIND_UIDS, pending.BLIND_REMAINDER,
                       pending.BLIND_UIDS+6, pending.BLIND_UIDS+8, pending.BLIND_UIDS+10):
            with self.subTest(offset=offset):
                work = Work().work
                struct.pack_into("<HH", work, pending.BLIND_UIDS+8, 11, 18)
                work[offset] ^= 1
                original = work[:]
                self.assertIsNone(pending.blind_summon(work, cards, (11, 33, 22), 18))
                self.assertEqual(original, work)
        self.assertIsNone(pending.blind_summon(Work().work, {18: 11, 12: 22, 26: 22}, (11, 22, 22)))
