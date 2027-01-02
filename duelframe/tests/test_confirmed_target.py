"""Private selector alignment must be justified by the current public link."""
from types import SimpleNamespace
import struct
import unittest
from unittest.mock import Mock, patch

from duelframe.shadow import engine as d, pending
from duelframe.shadow.base import EXTRA,GRAVE,OUT,SLOTS
from duelframe.shadow.shadow import Shadow


class Confirmed(unittest.TestCase):
    def setup(self, player=0):
        s = self.s = Shadow.__new__(Shadow)
        s.him, s.me, s.next, s.cursor = player, 1-player, 0, 2
        s.waiting = ("RunList", player, 6, 0, player)
        s.want = [["LifeDamage", player, -400, 513, 0], ["LifeDamage", player, -400, 512, 0],
                  ["CardLockon", player, (2 << 8) | GRAVE, 0, 0], ["ChainSet", player, 6, 1, 75]]
        s.public = SimpleNamespace(resolving=None, chain=[], locked=[],
            activating=dict(player=player, zone=6, card=75, uid=22, effect=11))
        self.link = dict(number=1, state=0, player=player, zone=6, card=75, effect=11,
                         targets=[[player, GRAVE, 2]], now=[player, 6, 0])
        self.cards = [dict(player=player, locate=GRAVE, index=i, face_up=True, card_id=x)
                      for i, x in enumerate((505, 610, 760))]
        self.cards.append(dict(player=player, locate=6, index=0, face_up=True, card_id=75))
        packet = dict(facts=dict(chain=[self.link]), frame=dict(board=dict(cards=self.cards)))
        s.asked = [dict(end=4, said=[packet])]
        s.pile = lambda p, z: [4+player, 8+player, 6+player]
        s.uid = lambda p, z, i: 22 if (p, z, i) == (player, 6, 0) else None
        s.card = {22:75, 4+player:505, 8+player:760, 6+player:610}.__getitem__
        work = self.work = bytearray(d.LOW)
        struct.pack_into("<2H", work, d.LIST_SEAT, 256+player, 6)
        struct.pack_into("<2H", work, d.LIST_COUNT, 1, 75)
        struct.pack_into("<HBB", work, d.LIST_FIRST, 505, 160+player, 2)
        struct.pack_into("<I", work, d.LIST_MARKS, 32+player)
        struct.pack_into("<HBB", work, SLOTS[GRAVE][player]+4, 760, 160+player, 4)
        def current():
            card, flags, index = struct.unpack_from("<HBB", work, d.LIST_FIRST)
            return dict(min=1, max=1, multi=0, items=[[card, index*2+(flags&1), GRAVE, 0, 8, 0]])
        s.e = SimpleNamespace(waiting=s.waiting, work=work, list=current)

    def test_target_in_the_promoted_slot_both_seats(self):
        for player in (0, 1):
            self.setup(player)
            want = self.work.copy()
            struct.pack_into("<HBB", want, d.LIST_FIRST, 760, 160+player, 4)
            self.assertTrue(pending.grave_target(self.s))
            self.assertEqual(self.work, want)
            self.assertFalse(pending.grave_target(self.s))
            self.assertEqual(self.work, want)

    def test_ambiguous_private_or_stale_data_cannot_write(self):
        for change in (lambda: self.s.public.locked.append(1),
                       lambda: self.link.update(state=2),
                       lambda: self.link.update(player=1),
                       lambda: self.link.update(card=92),
                       lambda: self.link.update(now=[0, 15, 0]),
                       lambda: self.link.update(targets=[]),
                       lambda: self.s.public.activating.update(effect=12),
                       lambda: self.cards[0].update(card_id=610),
                       lambda: self.cards[1].update(face_up=False),
                       lambda: self.cards.append(dict(self.cards[1], face_up=False)),
                       lambda: self.cards[-1].update(card_id=999),
                       lambda: self.cards.append(dict(self.cards[-1], card_id=999)),
                       lambda: self.cards.pop(),
                       lambda: self.s.asked[0]["said"][0]["frame"]["board"].update(counts=[[0]*18, [0]*18]),
                       lambda: self.s.asked[0].update(end=3),
                       lambda: self.s.want[0].__setitem__(2, -600),
                       lambda: self.s.want[1].__setitem__(3, 0),
                       lambda: self.s.e.__dict__.update(waiting=None),
                       lambda: self.s.__dict__.update(him=1)):
            self.setup()
            change()
            start = self.work.copy()
            self.assertFalse(pending.grave_target(self.s))
            self.assertEqual(start, self.work)

    def test_private_record_must_match_every_relevant_word_and_read_back(self):
        for offset in (d.LIST_SEAT, d.LIST_SOURCE, d.LIST_COUNT, d.LIST_KIND, d.LIST_MARKS,
                       d.LIST_FIRST, d.LIST_FIRST+2, SLOTS[GRAVE][0]+4, SLOTS[GRAVE][0]+7):
            self.setup()
            self.work[offset] ^= 1
            start = self.work.copy()
            self.assertFalse(pending.grave_target(self.s))
            self.assertEqual(start, self.work)
        self.setup()
        stale = self.s.e.list()
        self.s.e.list = lambda: stale
        start = self.work.copy()
        self.assertFalse(pending.grave_target(self.s))
        self.assertEqual(start, self.work)
        self.s.e.list = Mock(side_effect=[stale, ValueError("bad readback")])
        with self.assertRaisesRegex(ValueError, "bad readback"):
            pending.grave_target(self.s)
        self.assertEqual(start, self.work)

    def test_grave_source_is_now_banished_and_checked_before_face_query(self):
        self.setup()
        s = self.s
        s.public.activating["zone"] = GRAVE
        self.link.update(zone=GRAVE, now=[0, 17, 0])
        s.want[-1][2] = GRAVE
        self.cards[-1]["locate"] = 17
        s.uid = lambda p, z, i: 22 if (p, z, i) == (0, 17, 0) else 0
        s.up = Mock(return_value=1)
        self.link["now"][2] = self.cards[-1]["index"] = 150
        self.assertFalse(pending.grave_target(s))
        s.up.assert_not_called()
        self.link["now"][2] = self.cards[-1]["index"] = 0
        self.assertTrue(pending.grave_target(s))
        s.up.assert_called_once_with(0, 0)

    def observed(self,grave=True):
        self.setup()
        s = self.s
        board = s.asked[0]["said"][0]["frame"]["board"]
        board.update(my_player=1,counts=[[0]*18,[0]*18])
        board["counts"][0][GRAVE] = 3
        s.cursor,s.asked[0]["end"] = 4,6
        s.public.said = dict(text=94,mix=[])
        s.seat = SimpleNamespace(stays={4:(4,0,GRAVE,505),8:(8,0,GRAVE,760),6:(6,0,GRAVE,610)})
        s.arrivals = SimpleNamespace(by_row={4:s.seat.stays[8]})
        s.pile = lambda p,z:[4,8,6] if z==GRAVE else [22] if z==OUT else []
        s.uid = lambda p,z,i:22 if (z,i)==(OUT if grave else 6,0) else 0
        s.up = lambda p,i:True
        s.e = Mock(return_value=1,waiting=s.waiting,work=self.work)
        if grave:
            board["counts"][0][OUT] = 1
            s.public.activating["zone"] = GRAVE
            self.link.update(zone=GRAVE,now=[0,OUT,0])
            self.cards[-1]["locate"] = OUT
            origin = 16384 | 3<<6 | GRAVE<<1
            s.want[-1][2] = GRAVE
            s.want[:0] = [["CardHappen",origin,75,11<<16,75],
                          ["CardMove",1<<24,origin,16384|OUT<<1,75]]
            s.uids = [22,22,0,0]
            s.arrivals.by_row.update({0:(10,0,GRAVE,75),1:(10,0,GRAVE,75)})
        else:
            board["counts"][0][6] = 1
            dst = 16384 | 6<<1
            s.want[:2] = [["CardMove",3<<16,EXTRA<<1,dst,75],["RunSpSummon",dst,0,0,75],
                          ["CutinSuccess",0,0,0x805,75],["CardHappen",dst,75,11<<16,75]]
            s.uids = [22]*4
        data = [(505,184,2),(760,128,4),(610,160,3)]
        for i,row in enumerate(data):
            struct.pack_into("<HBB",self.work,SLOTS[GRAVE][0]+4*i,*row)
        for i,row in enumerate((data[0],data[2])):
            struct.pack_into("<HBB",self.work,d.LIST_FIRST+4*i,*row)
            struct.pack_into("<I",self.work,d.LIST_MARKS+4*i,32)
        struct.pack_into("<H",self.work,d.LIST_COUNT,2)
        def current():
            items = []
            for i in (0,1):
                mid,flags,k = struct.unpack_from("<HBB",self.work,d.LIST_FIRST+4*i)
                items.append([mid,k*2+(flags&1),GRAVE,0,8,0])
            return dict(multi=0,min=1,max=1,items=items)
        s.e.list.side_effect = current
        return s

    @patch("duelframe.shadow.base.EXTRA_MONSTERS",frozenset({75}))
    def test_receipt_preserves_the_real_flags_and_other_candidates(self):
        for grave in (False,True):
            s = self.observed(grave)
            expected = self.work.copy()
            struct.pack_into("<HBB",expected,d.LIST_FIRST,760,128,4)
            self.assertTrue(pending.grave_target(s))
            self.assertEqual(self.work,expected)
            self.assertFalse(pending.grave_target(s))
            self.assertEqual(self.work,expected)

    def test_paid_grave_chain_requires_all_earlier_links_and_receipts(self):
        for bad in (None,"state","source","targets","payment","slot","cut","sequence","ask","now","absent","shifted","instance"):
            with self.subTest(bad=bad):
                s = self.observed()
                q = s.asked[0]
                q["ask"] = ["RunDialog",4,1,3]
                prior = dict(player=1,zone=10,number=1,card=80,effect=12,state=0,now=[1,10,0])
                board = q["said"][0]["frame"]["board"]
                board["counts"][1][10] = 1
                board["counts"][1][GRAVE] = 2
                board["cards"].extend(dict(player=1,locate=z,index=i,face_up=True,card_id=name)
                                      for z,i,name in ((10,0,80),(GRAVE,0,84),(GRAVE,1,81)))
                card,uid = s.card,s.uid
                s.card = lambda u: {43:80,17:81}[u] if u in (43,17) else card(u)
                s.uid = lambda p,z,i: {(1,10,0):43,(1,GRAVE,1):17,(0,GRAVE,1):8}.get((p,z,i),uid(p,z,i))
                s.e.side_effect = lambda fn,*a: board["counts"][a[0]][a[1]] if fn=="DuelGetCardNum" else 1
                s.public.chain = [dict(prior,uid=43,targets=[dict(slot=(1,GRAVE,1),uid=17)])]
                prior["targets"] = [[1,GRAVE,1]]
                self.link["number"] = s.want[-1][3] = 2
                f = q["said"][0]["facts"]
                f.update(chain=[prior,self.link],ask=q["ask"],log=[row[:] for row in s.want],
                         log_at=0,pile_refs=[[0,10],[1,10],[4,8]])
                if bad=="now":
                    prior["now"][1] = 9
                elif bad=="absent":
                    board["counts"][1][GRAVE] = 0
                elif bad=="instance":
                    s.public.chain[0]["targets"][0]["uid"] = 13
                elif bad=="shifted":
                    prior["targets"] = [[0,GRAVE,1]]
                    s.public.chain[0]["targets"] = [dict(slot=(0,GRAVE,1),uid=8)]
                elif bad=="state":
                    prior["state"] = 1
                elif bad=="source":
                    prior["card"] += 1
                elif bad=="targets":
                    prior["targets"][0][2] += 1
                elif bad=="payment":
                    f["pile_refs"][1][1] = 11
                elif bad=="slot":
                    f["pile_refs"][2][1] = 4
                elif bad=="cut":
                    f["log"].pop()
                elif bad=="sequence":
                    self.link["number"] = 1
                elif bad=="ask":
                    f["ask"] = ["RunDialog",4,1,0]
                before = self.work.copy()
                self.assertEqual(pending.grave_target(s),bad is None)
                if bad:
                    self.assertEqual(before,self.work)

    def test_conflicting_source_target_or_list_keeps_the_full_snapshot(self):
        for issue in ("wrong_uid","target","source","tick","candidate","unrelated","stage"):
            with self.subTest(issue=issue):
                s = self.observed()
                if issue=="wrong_uid":
                    s.uids[1] = 23
                if issue=="target":
                    s.arrivals.by_row[4] = s.seat.stays[4]
                if issue=="source":
                    s.arrivals.by_row.pop(0)
                if issue=="tick":
                    self.work[d.LIST_MARKS+4] ^= 1
                if issue=="candidate":
                    self.work[d.LIST_FIRST+6] ^= 16
                if issue=="unrelated":
                    s.public.said["text"] = 88
                if issue=="stage":
                    s.asked.insert(0,dict(end=1))
                    s.next = 1
                before = self.work.copy()
                self.assertFalse(pending.grave_target(s))
                self.assertEqual(before,self.work)

    def test_new_selector_rolls_back_a_failed_identity_read(self):
        s = self.observed()
        stale = s.e.list()
        before = self.work.copy()
        s.e.list.side_effect = [stale,ValueError("unreadable menu")]
        with self.assertRaises(ValueError):
            pending.grave_target(s)
        self.assertEqual(before,self.work)

    def test_missing_or_conflicting_arrival_cannot_use_legacy_single_row(self):
        # Keep the original one-item selector and flag layout intact.
        self.setup()
        s = self.s
        s.public.activating["zone"] = GRAVE
        self.link.update(zone=GRAVE,now=[0,OUT,0])
        s.want[-1][2] = GRAVE
        self.cards[-1]["locate"] = OUT
        s.uid = lambda p,z,i:22 if (p,z,i)==(0,OUT,0) else 0
        s.up = lambda p,i:True
        s.want[:0] = [["CardHappen",16608,75,11<<16,75],["CardMove",1<<24,16608,16418,75]]
        s.cursor,s.asked[0]["end"] = 4,6
        s.arrivals = SimpleNamespace(by_row={0:(10,0,GRAVE,75),1:(10,0,GRAVE,75)})
        before = self.work.copy()
        self.assertFalse(pending.grave_target(s))
        self.assertEqual(before,self.work)
        self.setup()
        self.s.arrivals = SimpleNamespace(by_row={2:(8,0,GRAVE,610)})
        before = self.work.copy()
        self.assertFalse(pending.grave_target(self.s))
        self.assertEqual(before,self.work)

    def test_field_lp_payment_requires_the_right_target_arrival(self):
        s = self.observed(False)
        s.want[:4] = [s.want[3],["LifeDamage",0,-400,513,0],["LifeDamage",0,-400,512,0]]
        s.cursor,s.asked[0]["end"] = 3,5
        s.uids = [22,0,0]
        s.arrivals.by_row = {3:s.seat.stays[4]}
        before = self.work.copy()
        self.assertFalse(pending.grave_target(s))
        self.assertEqual(self.work,before)
        s.arrivals.by_row[3] = s.seat.stays[8]
        self.assertTrue(pending.grave_target(s))
