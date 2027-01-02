"""Successive prompts must use the copies that actually left the pile."""
from collections import Counter
from contextlib import nullcontext
import pickle
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from duelframe.shadow import piles
from duelframe.shadow.base import DECK, EXTRA, GRAVE, HAND, OUT
from duelframe.shadow.ledger import Ledger
from duelframe.shadow.shadow import Shadow


def slot(zone, index=0, up=True):
    return (zone << 1) | (index << 6) | (int(up) << 14)


@patch.dict(piles.CARD_TYPES,{101:1,102:1,103:1,104:1},clear=True)
@patch.object(piles,"EXTRA_MONSTERS",frozenset({102,104}))
class MaterialStays(unittest.TestCase):
    def setUp(self):
        s = self.s = Shadow.__new__(Shadow)
        s.him,s.me,s.cursor,s.next = 0,1,0,0
        s.public = SimpleNamespace(resolving=None,chain=[],said=dict(text=78,mix=[]))
        labels = {10:(1,0,GRAVE,101),20:(2,0,GRAVE,101),30:(3,0,GRAVE,102),40:(4,0,GRAVE,103)}
        s.seat = SimpleNamespace(stays=labels)
        s.arrivals = SimpleNamespace(by_row={3:labels[10],5:labels[30],7:labels[40]})
        self.zones = {GRAVE:[10,20,30,40],HAND:[50],OUT:[]}
        s.pile = lambda p,z:self.zones[z]
        s.card = lambda u:labels[u][3] if u in labels else 100
        s.free = lambda u:u==50
        s.held,s.stay = set(),{}
        s.way = lambda u:0
        s.excluded = {}
        s.e = lambda *args:0
        mark = ["CardLockon",0,GRAVE | 3 << 8,1,0]
        s.want = [mark.copy(),["CardLockon",0,HAND,1,0],mark.copy(),
                  ["CardMove",0,slot(GRAVE,3),slot(DECK,up=False),101],
                  ["CardMove",0,slot(HAND),slot(DECK,up=False),0],
                  ["CardMove",0,slot(GRAVE,2),slot(EXTRA,up=False),102],
                  ["DeckShuffle",0,0,0,0],["CardMove",3 << 16,slot(GRAVE,1),slot(2),103],
                  ["RunSpSummon",slot(2),0,0,103],["CutinSuccess",0,0,5,103]]
        s.asked = [dict(end=len(s.want))]
        self.menu = [(101,20,GRAVE),(102,30,GRAVE),(101,10,GRAVE),(100,50,HAND)]

    def test_hidden_hand_between_two_grave_exits_has_no_assigned_name(self):
        s = self.s
        self.assertEqual(piles.material(s,self.menu,[]),2)
        self.assertEqual(piles.material(s,self.menu,[10]),3)
        self.assertEqual(piles.material(s,self.menu,[10,50]),1)
        self.assertIsNone(piles.material(s,self.menu,[20]))
        self.assertIsNone(piles.material(s,self.menu+self.menu,[]))
        s.public.said = None
        self.assertEqual(s.anonymous_materials(0),(50,))
        self.assertEqual(s.want[4][-1],0)
        s.public.said = dict(text=1,mix=[])
        self.assertIsNone(s.anonymous_materials(0))
        s.public.said = None
        self.zones[HAND].append(50)
        self.assertIsNone(s.anonymous_materials(0))
        self.zones[HAND].pop()
        s.held.add(50)
        self.assertEqual(s.anonymous_materials(0),())
        s.held.clear()
        s.e = lambda *args:1
        self.assertEqual(s.anonymous_materials(0),())
        s.e = lambda *args:0
        s.excluded[0,50] = 1
        self.assertEqual(s.anonymous_materials(0),())

    def test_a_previous_back_row_class_cannot_override_the_confirmed_payment(self):
        s = self.s
        s.want[1],s.want[2] = s.want[2],s.want[1]
        s.want[4],s.want[5] = s.want[5],s.want[4]
        s.arrivals.by_row[4] = s.arrivals.by_row.pop(5)
        s.arrivals.raised = {0:s.arrivals.by_row[3],1:s.arrivals.by_row[4]}
        s.way = lambda u:1
        s.book = SimpleNamespace(must=lambda w:"b",never={},ways={1:[1]})
        s.me = 1
        s.e = lambda op,p,z,*args:0 if op=="DuelGetHandCardOpen" else len(self.zones.get(z,()))
        counts = [[0]*18 for _ in range(2)]
        counts[0][2],counts[0][DECK],counts[0][EXTRA],counts[0][GRAVE] = 1,2,1,1
        board = dict(counts=counts,my_player=1,cards=[
            dict(player=0,locate=z,index=0,face_up=True,card_id=c) for z,c in ((2,103),(GRAVE,101))])
        facts = dict(log_at=0,log=s.want,hand=[])
        s.asked[0]["said"] = [dict(frame=dict(board=board),facts=facts)]
        self.assertEqual(s.anonymous_materials(0),(50,))
        for z in (2,DECK,EXTRA,GRAVE):
            counts[0][z] += 1
            self.assertEqual(s.anonymous_materials(0),())
            counts[0][z] -= 1
        with patch.dict(board["cards"][1],card_id=103):
            self.assertEqual(s.anonymous_materials(0),())
        s.want[-1][3] = 4
        self.assertEqual(s.anonymous_materials(0),())

    def test_hidden_hand_moves_use_compacted_indices_and_unique_anonymous_classes(self):
        s = self.s
        self.zones[HAND] = [50,52,54]
        s.free = lambda u:u in self.zones[HAND]
        s.first = lambda mid:202 if mid==201 else mid
        s.card = lambda u:piles.MONSTER if u in self.zones[HAND] else s.seat.stays[u][-1]
        s.want.insert(3,["CardLockon",0,1 << 8 | HAND,1,0])
        s.want.insert(7,["CardMove",0,slot(HAND,0),slot(DECK,up=False),0])
        s.arrivals.by_row = {4:s.seat.stays[10],6:s.seat.stays[30],9:s.seat.stays[40]}
        s.asked = [dict(end=12)]
        self.assertEqual(piles.material_group(s),([10,50,30,52],{50:0,52:1}))
        self.assertEqual(s.anonymous_materials(0),(50,52))
        with patch.dict(piles.LEVEL_CLASSES,{piles.MONSTER:{1:201}},clear=True):
            self.assertEqual(piles.material_classes(s,0),{52:202})
            self.assertEqual(piles.material(s,[(202,52,HAND)],[10,50,30]),0)
            self.assertIsNone(piles.material(s,[(203,52,HAND)],[10,50,30]))
            s.held.add(52)
            self.assertFalse(piles.material_classes(s,0))
        s.held.clear()
        s.want[7][2] = slot(HAND,1)
        self.assertIsNone(piles.material_group(s))
        s.want[7][2] = slot(HAND,0)
        s.want[3][2] = HAND
        self.assertIsNone(piles.material_group(s))

    def test_a_hand_summon_uses_the_index_after_all_hand_payments(self):
        s = self.s
        self.zones[HAND] = [50,52,54]
        s.card = lambda u:103 if u in self.zones[HAND] else s.seat.stays[u][3]
        # The summon comes from original slot 2, now at slot 1. The
        # other two copies have the same name, including the paid one.
        s.want[7][2] = slot(HAND,1,False)
        del s.arrivals.by_row[7]
        s.whose = lambda at:54 if at == 7 else 0
        s.arrivals.raised = {0:s.seat.stays[10], 2:s.seat.stays[30]}
        self.assertEqual(piles.material_group(s),([10,50,30],{50:0}))
        s.whose = lambda at:52
        self.assertIsNone(piles.material_group(s))
        s.whose = lambda at:54
        s.arrivals.raised[0] = s.seat.stays[20]
        self.assertIsNone(piles.material_group(s))
        s.arrivals.raised.clear()
        s.want[7][2] = slot(HAND,2,False)
        self.assertIsNone(piles.material_group(s))

    def test_paid_anonymous_card_cannot_be_offered_again(self):
        s = self.s
        def point(uid):
            return SimpleNamespace(next=0,cursor=0,why="RunList 0 39",
                waiting=("RunList",0,39,0,0), offer=[uid], n=1,
                ways=[[("DuelDlgSetResult",1),("DuelListSetCardExData",0,1),("DuelListSetIndex",0)]])
        s.stack = [point(10)]
        self.assertEqual(s.anonymous_materials(0),(50,))
        s.stack.append(point(50))
        self.assertEqual(s.anonymous_materials(0),())
        s.stack.append(point(30))
        self.assertEqual(s.anonymous_materials(0),())
        s.stack[1].next = 1
        self.assertIsNone(piles.paid_prefix(s,[10,50,30],waiting=s.stack[0].waiting))
        s.force = SimpleNamespace(unknown={50},wild=SimpleNamespace(value=1))
        for invalid in (point(20),point(30)):
            if invalid.offer == [30]:
                invalid.ways[0].pop()
            s.stack = [point(10),point(50),invalid]
            self.assertEqual(s.anonymous_materials(0),())
            s.eligibility_at(0,near=True)
            self.assertFalse(s.force.unknown)
            self.assertFalse(s.force.wild.value)

    def test_fresh_draw_can_pay_its_own_confirmed_slot_while_reserved(self):
        s = self.s
        draw = ["CardMove",9<<16,slot(DECK,up=False),slot(HAND,1,False),0]
        drop = ["CardMove",10<<16,slot(HAND,0,False),slot(GRAVE,3),102]
        s.want[:0] = [draw,drop]
        s.cursor = 2
        s.asked = [dict(end=len(s.want))]
        s.arrivals.by_row = {k+2:v for k,v in s.arrivals.by_row.items()}
        s.held = {50}
        s.shown = {}
        s.uids = [50,56] + [0]*(len(s.want)-2)
        s.card = lambda u:piles.MONSTER if u==50 else s.seat.stays[u][3]
        s.uid = lambda p,z,i:self.zones[z][i]
        s.way = lambda u:7 if u==50 else 0
        s.owner = lambda w:50
        s.book = SimpleNamespace(about={0:4,3:4,6:4},of={4:7},mixed={4:None},name={4:0},
                                 must=lambda w:None,never={},ways={7:[4]})
        self.assertEqual(s.anonymous_materials(2),(50,))
        self.assertEqual(s.held,{50})
        self.assertEqual(s.book.name,{4:0})
        self.assertEqual(self.zones[HAND],[50])
        for i,k in ((0,1),(0,2),(0,3),(0,4),(1,2)):
            s.want[i][k] ^= 1
            self.assertEqual(s.anonymous_materials(2),(), (i,k))
            s.want[i][k] ^= 1
        for key,value in (("mixed",0),("name",101),("of",8)):
            with patch.dict(getattr(s.book,key),{4:value}):
                self.assertEqual(s.anonymous_materials(2),())
        for row in (0,6):
            with patch.dict(s.book.about,{row:9}):
                self.assertEqual(s.anonymous_materials(2),())
        with patch.object(s,"owner",return_value=54):
            self.assertEqual(s.anonymous_materials(2),())
        with patch.object(s,"free",return_value=False):
            self.assertEqual(s.anonymous_materials(2),())
        with patch.dict(s.stay,{50:2}):
            self.assertEqual(s.anonymous_materials(2),())
        with patch.dict(s.excluded,{(2,50):1}):
            self.assertEqual(s.anonymous_materials(2),())
        s.asked.insert(0,dict(end=1))
        s.next = 1
        self.assertEqual(s.anonymous_materials(2),())
        s.asked[0]["end"] = 0
        s.uids[1] = 50
        self.assertEqual(s.anonymous_materials(2),())
        s.uids[1] = 56
        draw[3] = slot(HAND,0,False)
        drop[2] = slot(HAND,4,False)
        self.assertEqual(s.anonymous_materials(2),())
        drop[2] = slot(HAND,0,False)
        draw[3] = slot(HAND,1,False)
        for invalid in (57,0,50):
            s.uids[1] = invalid
            self.assertEqual(s.anonymous_materials(2),())
        s.uids[1] = 56
        self.assertEqual(s.anonymous_materials(2),(50,))
        draw[3] = slot(HAND,0,False)
        s.want[1] = ["HandShuffle",0,0,0,0]
        self.assertEqual(s.anonymous_materials(2),())

    def test_require_every_exit_and_the_actual_summon_in_this_interval(self):
        s = self.s
        for i,j in ((0,1),(0,2),(1,3),(2,4),(3,4),(4,2),(4,4),(5,3),(6,1),(7,4),(8,1),(9,1)):
            with self.subTest(i=i,j=j):
                s.want[i][j] ^= 1
                self.assertIsNone(piles.material(s,self.menu,[]))
                s.want[i][j] ^= 1
        s.asked[0]["end"] -= 1
        self.assertIsNone(piles.material(s,self.menu,[]))
        s.asked[0]["end"] += 1
        s.arrivals.by_row.pop(5)
        self.assertIsNone(piles.material(s,self.menu,[]))

    def known_hand(self, same_name=False):
        s = self.s
        s.public.activating, s.public.locked = None,[]
        s.want.insert(0,["HandShuffle",0,0,0,0])
        s.cursor, s.asked = 1,[dict(end=11)]
        s.arrivals.by_row = {i+1:x for i,x in s.arrivals.by_row.items()}
        book = s.book = Ledger(lambda *args:True)
        a,b = book.new(None),book.new(None)
        book.name[a],book.name[b] = (101 if same_name else 104),103
        self.stays = book.mix(0,[a,b])
        book.about = [0]*11
        book.about[2] = book.about[5] = self.stays[0]
        s.way = lambda uid:{50:1,52:2}.get(uid,0)
        s.owner = lambda w:{1:50,2:52}[w]
        s.real = lambda uid:book.label(s.way(uid))
        s.first = lambda mid:mid
        s.card = lambda uid:s.real(uid) or s.seat.stays[uid][-1]
        s.stats, s.exchange = Counter(),Mock()
        self.zones[HAND] = [50,52]
        menu = [[103,52,HAND],[101,10,GRAVE],[102,30,GRAVE]]
        if same_name:
            menu.insert(0,[101,50,HAND])
        s.e = Mock(return_value=0)
        s.e.waiting = ("RunList",0,39,0,0)
        s.e.list.return_value = dict(multi=0,min=1,max=1,items=menu)
        return s

    def remaining_hand(self):
        s = self.known_hand()
        s.want[:0] = [
            ["CardMove",11<<16,slot(DECK,up=False),slot(HAND,up=False),0],
            ["CardLockon",0,HAND,2,104],
            ["CardMove",11<<16,slot(DECK,up=False),slot(HAND,1,False),0],
            ["CardLockon",0,256|HAND,2,103]]
        s.book.about[:0] = [1,1,2,2]
        s.uids = [50,50,52,52]+[0]*11
        s.book.shuffles[0] = (4,self.stays)
        s.arrivals.by_row = {i+4:v for i,v in s.arrivals.by_row.items()}
        s.cursor,s.asked[0]["end"] = 5,15
        s.waiting = s.e.waiting
        s.e.list.return_value["items"].pop(1)
        s.held.update((50,52))
        calls = [("DuelDlgSetResult",1),("DuelListSetCardExData",1,1),("DuelListSetIndex",1)]
        s.stack = [SimpleNamespace(next=0,cursor=5,why="RunList 0 39",waiting=s.waiting,
                                   offer=[52,10,30],ways=[calls],n=1)]
        return s

    def test_the_remaining_list_and_previous_public_arrivals_identify_one_hand_material(self):
        s = self.remaining_hand()
        s.bind_hand_selection()
        s.exchange.assert_called_once_with(0,HAND,0,1)
        self.assertEqual([s.book.of[t] for t in self.stays],[2,1])
        self.assertEqual(s.held,{50,52})
        self.assertFalse(s.book.crossed)

    def pair_after_return(self):
        s = self.remaining_hand()
        # Only a single grave card and a single hand slot return to
        # the deck. The caller remains in the hand until both are paid.
        for rows in (s.want,s.uids,s.book.about):
            del rows[10],rows[7]
        s.arrivals.by_row = {7:s.seat.stays[10]}
        s.arrivals.raised = {5:s.seat.stays[10]}
        s.asked[0]["end"] = 13
        self.zones[HAND].append(54)
        card = s.card
        s.card = lambda u:103 if u == 54 else card(u)
        s.whose = lambda i:54 if i == 10 else 0
        s.want[10][2] = slot(HAND,1,False)
        s.want[12][3] = 0x4005
        s.want[:4] = [["CardMove",11<<16,slot(DECK,up=False),slot(HAND,up=False),0],
                      ["CardLockon",0,HAND,2,103], ["ChainStep",257,4,0,200],
                      ["CardMove",0,slot(2),slot(HAND,2,False),101]]
        s.book.name[1] = 101
        caller = s.book.new(None)
        s.book.name[caller] = 103
        stay = s.book.stay(s.book.of[caller],0)
        s.book.shuffles[0][1].append(stay)
        s.book.about[10] = stay
        s.book.about[:4] = [2,2,0,1]
        s.uids[:4] = [52,52,0,50]
        s.held.discard(50)
        return s

    def test_two_materials_bind_the_returned_field_card_after_a_grave_receipt(self):
        s = self.pair_after_return()
        self.assertEqual(piles.material_group(s),([10,50],{50:0}))
        self.assertEqual(piles.material(s,self.menu,[]),2)
        self.assertTrue(piles.bind_remaining_material(s))
        s.exchange.assert_called_once_with(0,HAND,0,1)
        self.assertEqual([s.book.of[t] for t in self.stays],[2,1,3])
        self.assertEqual(s.held,{52})
        self.assertFalse(s.book.crossed)

    def test_field_return_and_material_receipts_are_independent_proofs(self):
        for issue in ("face down","other player","overlay","destination","outside","reserved","cost","name",
                      "uid","way","earlier","caller","promotion","type","other hand","all hand",
                      "missing","short shuffle","extra monster"):
            with self.subTest(issue=issue):
                self.setUp()
                s = self.pair_after_return()
                move = s.want[3]
                if issue == "face down": move[2] = slot(2,up=False)
                if issue == "other player": move[2] ^= 1
                if issue == "overlay": move[2] = slot(2,1)
                if issue == "destination": move[3] ^= 1
                if issue == "outside": move[3] = slot(HAND,3,False)
                if issue == "reserved": s.held.add(50)
                if issue == "cost": move[1] = 1 << 24
                if issue == "name": move[4] = 103
                if issue == "uid": s.uids[3] = 54
                if issue == "way": s.book.about[3] = 2
                if issue == "earlier":
                    for cells in (s.want,s.uids,s.book.about):
                        cells[2],cells[3] = cells[3],cells[2]
                    s.want[3] = ["HandShuffle",0,0,0,0]
                if issue == "caller": s.whose = lambda i:52
                if issue == "promotion": s.arrivals.raised[5] = s.seat.stays[20]
                if issue == "short shuffle": s.book.shuffles[0][1].pop()
                if issue == "extra monster": s.book.name[1] = move[4] = 104
                if issue == "missing": s.arrivals.raised.clear()
                if issue == "type": s.want[12][3] = 0x4006
                if issue in ("type","missing","promotion","caller"):
                    self.assertIsNone(piles.material_group(s))
                    self.assertIsNone(piles.material(s,self.menu,[]))
                if issue == "other hand": s.e.list.return_value["items"].append([103,54,HAND])
                if issue == "all hand":
                    s.want[5][2] = HAND | 1 << 8
                    s.want[7][2:] = [slot(HAND,1),slot(DECK,up=False),0]
                    self.assertIsNone(piles.material_group(s))
                self.assertFalse(piles.bind_remaining_material(s))
                self.assertEqual(s.book.swaps,0)
                s.exchange.assert_not_called()

    def test_bind_a_remaining_slot_without_moving_the_hand_summon(self):
        for caller in (54,52):
            self.setUp()
            s = self.remaining_hand()
            self.zones[HAND].append(54)
            original = s.card
            s.card = lambda u:103 if u == 54 else original(u)
            s.whose = lambda at:caller if at == 12 else 0
            s.want[12][2] = slot(HAND,int(caller==54),False)
            del s.arrivals.by_row[12]
            result = piles.bind_remaining_material(s)
            if caller == 54:
                self.assertTrue(result)
                s.exchange.assert_called_once_with(0,HAND,0,1)
            else:
                self.assertFalse(result)
                s.exchange.assert_not_called()

    def test_a_return_from_face_up_banishment_requires_its_arrival_and_reveal(self):
        for issue in ("valid", "face down", "missing", "other name", "other owner", "reserved"):
            with self.subTest(issue=issue):
                self.setUp()
                s = self.remaining_hand()
                s.held.discard(50)
                s.want[0] = ["CardMove",0,slot(OUT,1),slot(HAND,up=False),104]
                s.arrivals.by_row[0] = (6,0,OUT,104)
                if issue == "face down":
                    s.want[0][2] = slot(OUT,1,False)
                if issue == "missing":
                    del s.arrivals.by_row[0]
                if issue == "other name":
                    s.arrivals.by_row[0] = (6,0,OUT,101)
                if issue == "other owner":
                    s.arrivals.by_row[0] = (6,1,OUT,104)
                if issue == "reserved":
                    s.held.add(50)
                self.assertEqual(piles.bind_remaining_material(s), issue == "valid")
                self.assertEqual(s.book.swaps, int(issue == "valid"))
                self.assertEqual(s.held, {50,52} if issue == "reserved" else {52})
                self.assertFalse(s.book.crossed)

    def test_only_the_confirmed_prefix_and_real_hand_reveals_can_move_a_material(self):
        for why in ("confirm","stale","other","missing","held","unseen","claimed","forbidden","taken",
                    "old name","same hand","wrong deck","wrong receipt","reserved grave",
                    "wrong source","wrong summon"):
            with self.subTest(why=why):
                self.setUp()
                s = self.remaining_hand()
                if why=="confirm":
                    s.stack[0].ways[0][0] = ("DuelDlgSetResult",0)
                if why=="stale":
                    s.stack[0].next = 1
                if why=="other":
                    s.stack[0].offer[1] = 20
                if why=="missing":
                    s.e.list.return_value["items"].pop()
                if why=="held":
                    s.stay[52] = s.cursor
                if why=="unseen":
                    s.want[3][4] = 0
                if why=="claimed":
                    s.uids[2] = 50
                if why=="forbidden":
                    s.book.never[self.stays[0]].add(103)
                if why=="taken":
                    s.e.list.return_value["items"].append([101,10,GRAVE])
                if why=="old name":
                    s.want[2][4] = 104
                if why=="same hand":
                    s.want[2][2] = slot(HAND,up=False)
                if why=="wrong deck":
                    s.want[2][2] ^= 1
                if why=="wrong receipt":
                    s.want[2][1] = 0
                if why=="reserved grave":
                    s.want[2] = ["CardMove",0,slot(GRAVE,4),slot(HAND,1,False),103]
                    s.arrivals.by_row[2] = (6,0,GRAVE,103)
                if why=="wrong source":
                    s.want[12][2] = slot(GRAVE,0)
                if why=="wrong summon":
                    s.want[14][3] = 0
                self.assertFalse(piles.bind_remaining_material(s))
                self.assertEqual(s.book.swaps,0)
                s.exchange.assert_not_called()

    def field_and_hand(self):
        s = self.s
        s.public.activating,s.public.locked = None,[]
        self.zones.update({HAND:[50,52,54],GRAVE:[40],10:[60]})
        s.uid = lambda p,z,i:self.zones[z][i] if z in self.zones and i<len(self.zones[z]) else 0
        s.e = Mock()
        def read(op,p,z,*args):
            if op=="DuelGetCardNum":
                return 30 if z==DECK else len(self.zones.get(z,[]))
            if op=="DuelGetCardFace":
                return int(z!=HAND)
            return 0
        s.e.side_effect = read
        s.card = {50:100,52:100,54:100,60:101,40:103}.get
        s.free = s.loose = lambda u:u in self.zones[HAND]
        s.first = lambda v:v
        s.arrivals.by_row = {7:s.seat.stays[40]}
        s.want = [["CardLockon",0,10,1,0],["CardLockon",0,HAND|2<<8,1,0],["CardLockon",0,HAND,1,0],
                  ["CardMove",0,slot(HAND,2),slot(DECK,up=False),0],
                  ["CardMove",0,slot(HAND,0),slot(DECK,up=False),0],
                  ["CardMove",0,slot(10),slot(DECK,up=False),101],["DeckShuffle",0,0,0,0],
                  ["CardMove",3<<16,slot(GRAVE),slot(2),103],["RunSpSummon",slot(2),0,0,103],
                  ["CutinSuccess",0,0,5,103]]
        counts = [[0]*18,[0]*18]
        counts[0][HAND],counts[0][DECK],counts[0][2] = 1,33,1
        self.board = dict(my_player=1,counts=counts,cards=[dict(player=0,locate=2,index=0,face_up=True,card_id=103)])
        ask = ["RunDialog",4,1,3]
        self.facts = dict(log=s.want,log_at=0,chain=[],locked=[],hand=[],ask=ask,pile_refs=[[7,4]])
        s.asked = [dict(end=10,ask=ask,said=[dict(facts=self.facts,frame=dict(board=self.board))])]
        return s

    def test_hand_returns_can_precede_the_first_highlighted_field_card(self):
        s = self.field_and_hand()
        self.assertEqual(piles.material_group(s),([60,54,50],{54:2,50:0}))
        self.assertEqual(s.anonymous_materials(0),(54,50))
        cards = [(100,50,HAND),(100,54,HAND),(101,60,10)]
        self.assertEqual(piles.material(s,cards,[]),2)
        self.assertEqual(piles.material(s,cards,[60]),1)
        self.assertEqual(piles.material(s,cards,[60,54]),0)
        self.assertIs(piles.material(s,cards,[50,60]),False)
        self.assertIs(piles.material(s,cards,[60,50,54]),False)
        self.assertIs(piles.material(s,cards,[60,54,50,54]),False)
        self.assertIsNone(piles.material(s,cards,[60,54,50]))
        self.assertEqual(s.want[3][4],0)
        s.want[1][2],s.want[2][2] = s.want[2][2],s.want[1][2]
        s.want[3][2],s.want[4][2] = slot(HAND),slot(HAND,1)
        self.assertEqual(piles.material_group(s),([60,50,54],{50:0,54:2}))

    def test_grave_command_supersedes_the_previous_hint_only_for_this_caller(self):
        s = self.s
        s.public.said,s.public.locked,s.public.activating = dict(text=51,mix=[]),[],None
        grave = self.zones[GRAVE] = [10,20,30,40,42,44]
        s.seat.stays.update({42:(5,0,GRAVE,103),44:(6,0,GRAVE,101)})
        s.uid = lambda p,z,i:self.zones[z][i]
        s.e = lambda op,*args: ({"DuelWhichTurnNow":0,"DuelGetCurrentPhase":2}[op]
                               if not args else len(self.zones[args[1]]) if op=="DuelGetCardNum" else 0)
        s.cursor = len(grave)
        s.want = [["CardMove",0,slot(DECK,up=False),slot(GRAVE,i),s.card(u)] for i,u in enumerate(grave)]
        s.want += [["CardLockon",0,HAND,1,0]] + [["CardLockon",0,5<<8|GRAVE,1,0]]*4
        s.want.append(["CardMove",0,slot(HAND),slot(DECK,up=False),0])
        s.arrivals.entered = {i:i for i in range(1,7)}
        s.arrivals.by_row,s.arrivals.raised = {},{}
        for i,u in enumerate((10,20,30,44)):
            s.arrivals.by_row[12+i] = s.arrivals.raised[7+i] = s.seat.stays[u]
            dest = EXTRA if u==30 else DECK
            s.want.append(["CardMove",0,slot(GRAVE,5-i),slot(dest,up=False),s.card(u)])
        s.arrivals.by_row[17] = s.seat.stays[40]
        s.want.extend([["DeckShuffle",0,0,0,0],["CardMove",3<<16,slot(GRAVE),slot(2),103],
                       ["RunSpSummon",slot(2),0,0,103],["CutinSuccess",0,0,5,103]])
        refs = [[n,v[0]] for n,v in s.arrivals.by_row.items()]
        ask = ["RunDialog",4,1,3]
        facts = dict(log=s.want,log_at=0,ask=ask,pile_refs=refs)
        s.asked = [dict(end=20,ask=ask,said=[dict(facts=facts,frame=dict(board=dict(my_player=1)))])]
        command = [("DuelComDoCommand",0,GRAVE,4,2)]
        offset = piles.SLOTS[GRAVE][0]+12
        low = bytearray(offset+4)
        low[offset:] = bytes([103,0,0,20])
        point = SimpleNamespace(cursor=6,next=0,n=1,ways=[command],waiting=("WaitInput",2,0,2,0),
                                low=low,came=grave.copy(),applied={tuple(command)},
                                mind=pickle.dumps([{},dict(stays=s.seat.stays)]))
        s.stack = [point]
        self.assertIsNone(piles.material_group(s))
        self.assertEqual(s.anonymous_materials(6),(50,))
        for wrong in ((0,GRAVE,5,2),(0,GRAVE,4,3),(1,GRAVE,4,2),(0,HAND,4,2)):
            with patch.object(point,"ways",[[("DuelComDoCommand",*wrong)]]):
                self.assertIsNone(s.anonymous_materials(6))
        for name,value in (("next",1),("applied",set()),("came",grave[:3]),("mind",pickle.dumps([{},dict(stays={})]))):
            with patch.object(point,name,value):
                self.assertIsNone(s.anonymous_materials(6))
        for obj,i,value in ((low,offset+3,21),(s.want[17],2,slot(GRAVE,1)),
                            (s.want[17],2,slot(GRAVE,0,False)),(s.want[19],3,4)):
            old,obj[i] = obj[i],value
            self.assertIsNone(s.anonymous_materials(6))
            obj[i] = old
        with patch.dict(facts,pile_refs=refs[:-1]):
            self.assertIsNone(s.anonymous_materials(6))
        with patch.dict(s.public.said,mix=[[1,3]]):
            self.assertIsNone(s.anonymous_materials(6))

    def test_one_each_from_grave_hand_and_field_preserves_the_remaining_caller(self):
        s = self.field_and_hand()
        s.want[:6] = [["CardLockon",0,GRAVE,1,0],["CardLockon",0,HAND,1,0],
                      ["CardLockon",0,10,1,0],["CardMove",0,slot(GRAVE),slot(DECK,up=False),103],
                      ["CardMove",0,slot(HAND),slot(DECK,up=False),0],
                      ["CardMove",0,slot(10),slot(DECK,up=False),101]]
        s.want[7][2] = slot(HAND,1,False)
        s.whose = lambda i:54 if i==7 else 0
        self.facts["pile_refs"] = [[3,4]]
        s.arrivals.by_row = {3:s.seat.stays[40]}
        s.arrivals.raised = {0:s.seat.stays[40]}
        s.card = {40:103,50:100,52:103,54:103,60:101}.get
        self.assertEqual(piles.material_group(s),([40,50,60],{50:0}))
        self.assertEqual(s.anonymous_materials(0),(50,))
        cards = [(100,50,HAND),(101,60,10),(103,40,GRAVE)]
        self.assertEqual(piles.material(s,cards,[]),2)
        self.assertEqual(piles.material(s,cards,[40]),0)
        self.assertEqual(piles.material(s,cards,[40,50]),1)
        self.assertIs(piles.material(s,cards,[40,60]),False)
        with patch.dict(s.arrivals.raised,{0:(9,0,GRAVE,103)}):
            self.assertIsNone(piles.material_group(s))
        for row,k,value in ((0,2,GRAVE|1<<8),(1,2,HAND|1<<8),(3,2,slot(GRAVE,1)),(3,4,101),
                            (4,4,100),(5,2,slot(9)),(7,2,slot(HAND,0,False)),(9,3,0)):
            old,s.want[row][k] = s.want[row][k],value
            self.assertIsNone(piles.material_group(s),(row,k))
            s.want[row][k] = old

    def test_no_alternative_when_a_pending_field_payment_is_missing_or_stale(self):
        s = self.field_and_hand()
        s.waiting = s.e.waiting = ("RunList",0,39,0,0)
        s.e.list.return_value = dict(min=1,max=1,multi=False)
        s.whose,s.stack,s.say,s.stats = lambda n:0,[],None,Counter()
        cards = [[100,50,HAND,0,2050,0],[100,54,HAND,0,2050,0]]
        s.items = lambda:cards
        self.assertEqual(s.ways(),[])
        cards.append([101,60,10,0,1,0])
        self.assertEqual(s.ways(),[[("DuelDlgSetResult",1),("DuelListSetCardExData",2,1),("DuelListSetIndex",2)]])
        with patch.object(s.e,"waiting",None):
            self.assertEqual(s.ways(),[])
        cards.append(cards[-1][:])
        self.assertEqual(s.ways(),[])
        cards.pop()
        s.stack = [SimpleNamespace(why="RunList 0 39",cursor=0,n=1,offer=[50,54,60],
                         ways=[[("DuelDlgSetResult",1),("DuelListSetCardExData",0,1),("DuelListSetIndex",0)]])]
        self.assertEqual(s.ways(),[])

    def test_mixed_receipt_never_uses_a_hidden_hand_identity(self):
        s = self.field_and_hand()
        read = s.card
        def visible(uid):
            if uid in self.zones[HAND]:
                self.fail("read a hidden hand member")
            return read(uid)
        s.card = visible
        self.assertEqual(piles.material_group(s),([60,54,50],{54:2,50:0}))

    def test_mixed_return_needs_the_exact_field_and_grave_copies(self):
        s = self.field_and_hand()
        for n,k in ((0,2),(1,2),(2,2),(3,2),(4,2),(5,4),(5,3),(7,2),(8,4),(9,3)):
            s.want[n][k] ^= 1
            self.assertIsNone(piles.material_group(s))
            s.want[n][k] ^= 1
        for obj,change in ((self.facts,dict(pile_refs=[[7,3]])),(self.facts,dict(hand=[[0,101]])),
                           (self.board["cards"][0],dict(card_id=101)),(self.board,dict(my_player=0)),
                           (s.asked[0],dict(end=9))):
            with patch.dict(obj,change):
                self.assertIsNone(piles.material_group(s))
        self.board["counts"][0][10] = 1
        self.assertIsNone(piles.material_group(s))

    def paid_hand(self):
        s = self.s
        s.next = 0
        hand = self.zones[HAND] = [50,52,54,56,58,60]
        s.public.activating,s.public.locked = None,[]
        s.want = [["HandShuffle",0,0,0,0]]
        s.want += [["CardLockon",0,HAND|i<<8,1,0] for i in (3,0,2)]
        s.want += [["CardMove",0,slot(HAND,i),slot(DECK,up=False),0] for i in (3,0,1)]
        s.want += [["DeckShuffle",0,0,0,0],["CardMove",3<<16,slot(HAND,2,False),slot(2),109],
                   ["RunSpSummon",slot(2),0,0,109],["CutinSuccess",0,0,5,109]]
        s.cursor,s.asked = 1,[dict(end=len(s.want))]
        s.whose = lambda n:60 if n==8 else 0
        s.uid = lambda p,z,i:self.zones[z][i]
        s.stats = Counter()
        s.first = lambda mid:mid
        s.waiting = ("RunList",0,39,0,0)
        s.e = Mock(waiting=s.waiting)
        s.e.side_effect = lambda fn,*args:len(self.zones[args[1]]) if fn=="DuelGetCardNum" else 0
        book = s.book = Ledger(lambda *args:True)
        origin = [book.new(None) for _ in hand]
        for t,mid in zip(origin,(101,103,105,106,108,109)):
            book.name[t] = mid
        self.stays = book.mix(0,origin)
        book.about = [0]*len(s.want)
        for j,i in enumerate((3,0,2)):
            book.about[j+1] = book.about[j+4] = self.stays[i]
        ways = dict(zip(hand,range(1,7)))
        s.way = ways.get
        s.owner = {w:u for u,w in ways.items()}.get
        s.card = s.real = lambda u:book.label(ways[u])
        s.e.list.return_value = dict(multi=0,min=1,max=1,items=[[s.card(u),u,HAND] for u in (50,52,54)])
        s.stack = [SimpleNamespace(cursor=1,next=0,n=1,waiting=("WaitInput",2,0,2,0),
                                   ways=[[("DuelComDoCommand",0,HAND,5,2)]])]
        def exchange(p,z,i,j):
            self.assertEqual((p,z),(0,HAND))
            hand[i],hand[j] = hand[j],hand[i]
        s.exchange = exchange
        return s

    def test_three_hand_costs_are_bound_from_their_original_positions(self):
        s = self.paid_hand()
        self.assertEqual(piles.material_group(s),([56,50,54],{56:3,50:0,54:2}))
        self.assertTrue(piles.bind_shuffled_material(s))
        self.assertEqual(self.zones[HAND],[50,56,54,52,58,60])
        self.assertEqual(piles.material_group(s),([52,50,54],{52:3,50:0,54:2}))
        self.assertEqual([s.real(u) for u in self.zones[HAND]],[101,106,105,103,108,109])
        self.assertEqual(s.book.swaps,1)
        self.assertEqual(s.book.crossed,[])
        self.assertFalse(piles.bind_shuffled_material(s))

    def whole_group(self):
        s = self.s
        s.next,s.cursor = 0,1
        s.first = lambda x:x
        s.public.activating,s.public.locked = None,[]
        hand = self.zones[HAND] = [50,52,54,56]
        self.zones.update({DECK:list(range(20)),EXTRA:list(range(10)),2:[]})
        s.uid = lambda p,z,i:self.zones[z][i]
        s.stats = Counter()
        top = GRAVE | 3<<8
        s.want = [["HandShuffle",0,0,0,0],["CardLockon",0,HAND,1,0],
                  ["CardLockon",0,top,1,0],["CardLockon",0,top,1,0],["CardLockon",0,HAND|1<<8,1,0],
                  ["CardMove",0,slot(HAND),slot(DECK,up=False),0],
                  ["CardMove",0,slot(GRAVE,3),slot(DECK,up=False),101],
                  ["CardMove",0,slot(GRAVE,2),slot(EXTRA,up=False),102],
                  ["CardMove",0,slot(HAND),slot(DECK,up=False),0],["DeckShuffle",0,0,0,0],
                  ["CardMove",3<<16,slot(GRAVE,1),slot(2),103],["RunSpSummon",slot(2),0,0,103],
                  ["CutinSuccess",0,0,5,103]]
        labels = s.seat.stays
        s.arrivals.by_row = {6:labels[10],7:labels[30],10:labels[40]}
        s.arrivals.raised = {2:labels[10],3:labels[30]}
        s.waiting = ("RunList",0,39,0,0)
        s.e = Mock(waiting=s.waiting)
        s.e.side_effect = lambda fn,*args:len(self.zones[args[1]]) if fn=="DuelGetCardNum" else 0
        self.board = dict(my_player=1,counts=[[0]*18 for _ in (0,1)],cards=[
            dict(player=0,locate=z,index=0,card_id=cid,face_up=True) for z,cid in ((GRAVE,101),(2,103))])
        self.board["counts"][0][HAND:OUT] = [2,11,23,1]
        self.board["counts"][0][2] = 1
        ask = ["RunDialog",4,1,3]
        self.facts = dict(log_at=1,log=s.want[1:],hand=[],ask=ask,pile_refs=[[6,1],[7,3],[10,4]],chain=[])
        s.asked = [dict(end=len(s.want),ask=ask,said=[dict(facts=self.facts,frame=dict(board=self.board))])]
        book = s.book = Ledger(lambda *args:True)
        origins = [book.new(None) for u in hand]
        for stay,mid in zip(origins,(111,112,113,114)):
            book.name[stay] = mid
        self.stays = book.mix(0,origins)
        book.about = [0]*len(s.want)
        book.about[1] = book.about[5] = self.stays[0]
        book.about[4] = book.about[8] = self.stays[1]
        ways = dict(zip(hand,range(1,5)))
        s.way = ways.get
        s.owner = {w:u for u,w in ways.items()}.get
        s.card = s.real = lambda u:book.label(ways[u]) if u in ways else labels[u][3]
        s.e.list.return_value = dict(multi=0,min=1,max=1,items=[
            [114,56,HAND],[101,10,GRAVE],[102,30,GRAVE],[113,54,HAND]])
        s.stack = [SimpleNamespace(cursor=1,next=0,n=1,waiting=("WaitInput",2,0,2,0),
                                   ways=[[("DuelComDoCommand",0,GRAVE,4,2)]])]
        def exchange(p,z,i,j):
            self.assertEqual((p,z),(0,HAND))
            hand[i],hand[j] = hand[j],hand[i]
        s.exchange = exchange
        return s

    def one_remaining_back(self):
        s = self.whole_group()
        book = s.book
        hand = self.zones[HAND]
        hand.pop()
        self.board["counts"][0][HAND] = 1
        history = [["CardMove",11<<16,slot(DECK,up=False),slot(HAND,3,False),111],
                   ["CardLockon",0,HAND|3<<8,2,111],["HandShuffle",0,0,0,0],
                   ["CardMove",2<<16,slot(HAND,3,False),slot(4),114],
                   ["RunSummon",slot(4),0,0,114],["CutinSuccess",0,0,0,114]]
        grave = self.zones[GRAVE]
        arrivals = [["CardMove",0,slot(DECK,up=False),slot(GRAVE,i),s.card(u)] for i,u in enumerate(grave)]
        s.want[:1] = arrivals+history
        s.uids = grave+[50,50,0,56,56,56]
        s.cursor = len(arrivals)+len(history)
        shift = s.cursor-1
        book.name[book.ways[2][0]] = book.name[book.ways[3][0]] = 0
        book.shuffles[0] = len(grave)+2,self.stays
        book.about[:1] = [0]*len(grave)+[1,1,0,self.stays[3],self.stays[3],0]
        s.held,s.held_by_row,s.shown = {50},{len(grave):50},{}
        s.free = lambda uid:uid in (52,54)
        real = s.real
        s.card = lambda uid:real(uid) or piles.MONSTER
        s.arrivals.entered = {i:i for i in range(1,5)}
        s.arrivals.by_row = {i+shift:v for i,v in s.arrivals.by_row.items()}
        s.arrivals.raised = {i+shift:v for i,v in s.arrivals.raised.items()}
        self.facts.update(log_at=0,log=s.want,pile_refs=[[i,r[0]] for i,r in s.arrivals.by_row.items()])
        s.asked[0]["end"] = len(s.want)
        s.e.side_effect = lambda fn,*args: (len(self.zones[args[1]]) if fn=="DuelGetCardNum"
                                          else 2 if fn=="DuelGetCurrentPhase" else 0)
        s.e.list.return_value["items"] = [[piles.MONSTER,54,HAND],[101,10,GRAVE],
                                            [102,30,GRAVE],[piles.MONSTER,52,HAND]]
        point, = s.stack
        point.cursor,point.offer,point.came = s.cursor,[],s.uids.copy()
        point.low = bytearray(piles.SLOTS[GRAVE][0]+16)
        point.low[-4:] = bytes([103,0,0,20])
        point.applied = {tuple(point.ways[0])}
        point.mind = pickle.dumps([{},dict(stays=s.seat.stays)])
        return s

    def test_surviving_shuffled_hand_stays_bind_only_with_the_confirming_offer(self):
        s = self.one_remaining_back()
        hand = self.zones[HAND]
        before = s.book.name.copy()
        self.assertEqual(s.anonymous_materials(s.cursor),(54,52))
        self.assertEqual(hand,[50,52,54])
        self.assertTrue(piles.bind_shuffled_material(s))
        self.assertEqual(hand,[54,52,50])
        self.assertEqual(s.book.name,before)
        self.assertEqual(s.held_by_row,{4:50})
        self.assertEqual(s.real(hand[-1]),111)
        self.assertEqual([s.real(u) for u in hand[:2]],[0,0])
        self.assertEqual(piles.material_group(s),([54,10,30,52],{54:0,52:1}))
        self.assertFalse(piles.bind_shuffled_material(s))
        self.assertEqual((s.book.swaps,s.book.crossed),(1,[]))

    def test_never_bind_a_revealed_or_ambiguous_material(self):
        for bad in ("eligible","missing","duplicate","exit","owner","reserved","shown","known","command","history",
                    "menu-name","removed-id","removed-name","counts","face","tail"):
            with self.subTest(bad=bad):
                s = self.one_remaining_back()
                menu = s.e.list.return_value["items"]
                if bad=="eligible": menu.append([111,50,HAND])
                if bad=="missing": menu.pop()
                if bad=="duplicate": menu.append(menu[0])
                if bad=="exit": s.want[7][4] = 0
                if bad=="owner": s.want[6][1] = 1
                if bad=="reserved": s.held_by_row[s.cursor] = 50
                if bad=="shown": s.shown[50] = 111
                if bad=="known": s.book.name[self.stays[2]] = 110
                if bad=="command": s.stack[0].applied.clear()
                if bad=="history": s.book.about[7] = self.stays[1]
                if bad=="menu-name": menu[0][0] = 111
                if bad=="removed-id": s.uids[7] = 57
                if bad=="removed-name": s.want[7][4] = 115
                if bad=="counts": self.board["counts"][0][HAND] += 1
                if bad=="face": self.facts["hand"] = [[0,111]]
                if bad=="tail":
                    s.want.append(["HandShuffle",0,0,0,0])
                    s.asked[0]["end"] += 1
                self.assertFalse(piles.bind_shuffled_material(s))
                self.assertEqual(self.zones[HAND],[50,52,54])
                self.assertEqual(s.book.swaps,0)

    def test_complete_payment_uses_stable_hand_order_and_no_invented_name(self):
        s = self.whole_group()
        self.assertTrue(piles.bind_shuffled_material(s))
        self.assertEqual(self.zones[HAND],[54,56,50,52])
        self.assertEqual(piles.material_group(s),([54,10,30,56],{54:0,56:1}))
        self.assertEqual([s.real(u) for u in self.zones[HAND]],[113,114,111,112])
        self.assertEqual([s.book.of[t] for t in self.stays],[3,4,1,2])
        self.assertEqual((s.book.swaps,s.book.crossed),(2,[]))
        self.assertFalse(piles.bind_shuffled_material(s))

    def test_no_partial_matching_or_trade_of_identified_slots(self):
        for problem in ("menu","order","hand","deck","refs","placement","identity","constraint","cross","reserved","moved"):
            self.setUp()
            s = self.whole_group()
            if problem=="menu":
                s.e.list.return_value["items"].pop(0)
            elif problem=="order":
                s.want[4][2] ^= 256
            elif problem=="hand":
                self.facts["hand"] = [[1,112]]
            elif problem=="deck":
                self.board["counts"][0][DECK] += 1
            elif problem=="refs":
                self.facts["pile_refs"][0][1] += 1
            elif problem=="placement":
                self.board["cards"][-1]["card_id"] = 104
            elif problem=="identity":
                s.book.name[self.stays[-1]] = 114
            elif problem=="constraint":
                s.book.never[self.stays[1]].add(113)
            elif problem=="cross":
                # Only a noncanonical pairing would violate this old
                # target. The whole group must still be interchangeable.
                s.book.excluded[self.stays[1]] = {s.book.ways[3][0]}
            elif problem=="reserved":
                s.held.add(54)
            elif problem=="moved":
                s.book.about[5] = self.stays[3]
            self.assertFalse(piles.bind_shuffled_material(s),problem)
            self.assertEqual(self.zones[HAND],[50,52,54,56])
            self.assertEqual(s.book.swaps,0)

    def test_later_disclosure_rules_out_only_that_candidate(self):
        s = self.paid_hand()
        s.e.list.return_value["items"].append([108,58,HAND])
        self.assertFalse(piles.bind_shuffled_material(s))
        self.assertEqual(s.book.swaps,0)
        s.book.name[self.stays[4]] = 108
        self.assertTrue(piles.bind_shuffled_material(s))
        self.assertEqual(self.zones[HAND],[50,56,54,52,58,60])

    def test_group_preserves_both_positions_seen_after_the_same_shuffle(self):
        for index in (1,3):
            for source in ("facts","board","excluded"):
                s = self.paid_hand()
                u = self.zones[HAND][index]
                if source=="excluded":
                    s.excluded[s.cursor,u] = True
                else:
                    facts = dict(hand=[[index,s.card(u)]] if source=="facts" else [])
                    cards = [dict(player=0,locate=HAND,index=index,card_id=s.card(u))] if source=="board" else []
                    prior = dict(end=1,lies=[(0,HAND,index,self.stays[index])],
                                 said=[dict(facts=facts,frame=dict(board=dict(cards=cards)))])
                    s.asked.insert(0,prior)
                    s.next = s.stack[0].next = 1
                self.assertFalse(piles.bind_shuffled_material(s))
                self.assertEqual(s.book.swaps,0)
                if source=="excluded":
                    del s.excluded[s.cursor,u]
                else:
                    prior["end"] = 0
                self.assertTrue(piles.bind_shuffled_material(s))

    def test_every_hand_payment_owns_a_distinct_stay_before_binding(self):
        for other in (1,2,3):
            s = self.paid_hand()
            s.book.about[2] = s.book.about[5] = self.stays[other]
            self.assertFalse(piles.bind_shuffled_material(s))
            self.assertEqual(s.book.swaps,0)
            self.assertEqual(self.zones[HAND],[50,52,54,56,58,60])

    def test_hand_group_cannot_cross_an_observation_or_spend_another_copy(self):
        for bad in ("source","slot","timing","bound","open","index","duplicate","missing","other","caller","order","mark"):
            with self.subTest(bad=bad):
                s = self.paid_hand()
                if bad=="source": s.stack[0].ways[0][0] = ("DuelComDoCommand",0,HAND,1,2)
                if bad=="slot": s.want[4][2] ^= 64
                if bad=="timing": s.asked[0]["end"] -= 1
                if bad=="bound": s.book.name[self.stays[3]] = 106
                if bad=="open":
                    read = s.e.side_effect
                    s.e.side_effect = lambda fn,*args:1 if fn=="DuelGetHandCardOpen" else read(fn,*args)
                if bad=="index": s.want[8][2] ^= 64
                if bad=="duplicate": s.e.list.return_value["items"].append([103,52,HAND])
                if bad=="missing": s.e.list.return_value["items"].pop()
                if bad=="other": s.stack[0].next = 1
                if bad=="caller": s.e.list.return_value["items"].append([109,60,HAND])
                if bad=="order": s.want[0][0] = "DeckShuffle"
                if bad=="mark": s.book.about[4] = 0
                self.assertFalse(piles.bind_shuffled_material(s))
                self.assertEqual(s.book.swaps,0)
                self.assertEqual(self.zones[HAND],[50,52,54,56,58,60])

    def test_unique_hand_payment_preserves_both_revealed_names(self):
        s = self.known_hand()
        menu = s.e.list.return_value
        rest = dict(menu,items=[r for r in menu["items"] if r[1] != 10])
        s.e.list.side_effect = [menu,rest,menu]
        def project(engine,calls,events):
            self.assertIn(("DuelListSetIndex",1),calls)
            events.append(s.e.waiting[:4])
            return s.e.waiting[:4]
        with patch.object(piles.d,"aside",return_value=nullcontext()),patch.object(piles.d,"after",side_effect=project):
            self.assertTrue(piles.bind_shuffled_material(s))
        self.assertEqual([s.book.of[k] for k in self.stays],[2,1])
        self.assertEqual([s.real(50),s.real(52)],[104,103])
        s.exchange.assert_called_once_with(0,HAND,0,1)
        self.assertFalse(piles.bind_shuffled_material(s))

    def test_reject_ambiguous_or_already_identified_slots(self):
        for issue in ("visible","newer","forbidden","held","missing","ambiguous","wrong","move","unseen"):
            with self.subTest(issue=issue):
                self.setUp()
                s = self.known_hand()
                a,b = self.stays
                items = s.e.list.return_value["items"]
                if issue=="visible":
                    s.e.return_value = 1
                if issue=="newer":
                    s.book.name[b] = 103
                if issue=="forbidden":
                    s.book.never[a].add(103)
                if issue=="held":
                    s.held.add(52)
                if issue=="missing":
                    items.pop()
                if issue=="ambiguous":
                    self.zones[HAND].append(54)
                    s.real = lambda uid:{50:104,52:103,54:104}.get(uid,0)
                    items.append([104,54,HAND])
                if issue=="wrong":
                    items[0][0] = 104
                if issue=="move":
                    s.book.about[5] = b
                if issue=="unseen":
                    s.book.name[1] = 0
                self.assertFalse(piles.bind_shuffled_material(s))
                s.exchange.assert_not_called()
                self.assertEqual(s.book.swaps,0)

    def test_pair_is_mutually_exclusive_only_by_an_ordered_native_transition(self):
        for hand_first in (False,True):
            for conflict in (None,"extra","unchanged","fewer","range"):
                with self.subTest(hand_first=hand_first, conflict=conflict):
                    self.check_ordered_pair(hand_first,conflict)

    def check_ordered_pair(self, hand_first, conflict):
        self.setUp()
        s = self.known_hand(True)
        if hand_first:
            for i in (1,4):
                s.want[i],s.want[i+1] = s.want[i+1],s.want[i]
                s.book.about[i],s.book.about[i+1] = s.book.about[i+1],s.book.about[i]
            s.arrivals.by_row[5] = s.arrivals.by_row.pop(4)
        menu = s.e.list.return_value
        remaining = [r for r in menu["items"] if r[1] not in (10,50)]
        if conflict=="fewer":
            remaining.pop()
        if conflict=="unchanged":
            remaining = [r for r in menu["items"] if r[1] != (50 if hand_first else 10)]
        after = dict(menu,items=remaining,max=2 if conflict=="range" else 1)
        s.e.list.side_effect = [menu,after]
        def project(engine,calls,events):
            self.assertIn(("DuelListSetIndex",0 if hand_first else 2),calls)
            if conflict=="extra":
                events.append(("CardMove",0,0,0))
            events.append(s.e.waiting[:4])
            return s.e.waiting[:4]
        with patch.object(piles.d,"aside",return_value=nullcontext()),patch.object(piles.d,"after",side_effect=project):
            self.assertEqual(piles.bind_shuffled_material(s), conflict is None)
        self.assertEqual(s.exchange.call_count,int(conflict is None))

    def test_two_same_name_materials_in_a_resolving_link(self):
        s = self.s
        s.public.resolving = 1
        s.public.chain = [dict(number=1,state=1,player=0)]
        s.public.said = dict(text=1,mix=[[1,12],[8,2]])
        s.arrivals.by_row = {0:s.seat.stays[20],1:s.seat.stays[10]}
        s.want = [["CardMove",0,slot(GRAVE,3),slot(OUT),101],
                  ["CardMove",0,slot(GRAVE,2),slot(OUT,1),101],
                  ["CardMove",3 << 16,slot(EXTRA,up=False),slot(4),104],
                  ["RunSpSummon",slot(4),0,0,104],["CutinSuccess",0,0,2053,104]]
        s.asked = [dict(end=5)]
        self.assertEqual(piles.material(s,self.menu,[]),0)
        self.assertEqual(piles.material(s,self.menu,[20]),2)
        self.assertIsNone(piles.material(s,self.menu,[10]))
        s.public.resolving = 2
        self.assertIsNone(piles.material(s,self.menu,[]))
        s.public.resolving = 1
        s.public.said["text"] = 78
        self.assertIsNone(piles.material(s,self.menu,[]))
        s.public.said["text"] = 1
        s.want[1][3] = slot(OUT,0)
        self.assertIsNone(piles.material(s,self.menu,[]))
        s.want[0][3] = s.want[1][3] = slot(DECK,up=False)
        self.assertEqual(piles.material(s,self.menu,[20]),2)
        s.arrivals.by_row[0] = s.arrivals.by_row[1]
        self.assertIsNone(piles.material(s,self.menu,[]))

    def test_source_and_all_additional_costs_need_their_own_public_references(self):
        s = self.s
        s.cursor = 1
        s.stack = [SimpleNamespace()]
        s.waiting = ("RunList",0,9,0,0)
        s.public.activating = dict(uid=40,player=0,zone=GRAVE,card=103,effect=12)
        s.public.said = dict(text=86,mix=[])
        s.want = [["CardHappen",slot(GRAVE,3),103,12 << 16,103],
                  ["CardMove",1 << 24,slot(GRAVE,3),slot(OUT,0),103],
                  ["CardMove",1 << 24,slot(GRAVE,2),slot(OUT,1),101],
                  ["CardMove",1 << 24,slot(GRAVE,1),slot(OUT,2),102],
                  ["ChainSet",0,GRAVE,1,103]]
        s.asked = [dict(end=5)]
        refs = s.arrivals.by_row = {i:s.seat.stays[u] for i,u in enumerate((40,40,10,30))}
        self.assertEqual(s.payment_members(self.menu,2,[]),[2,1])
        self.assertIsNone(s.payment_members(self.menu+[(103,40,GRAVE)],2,[]))
        self.assertIsNone(s.payment_members(self.menu+self.menu,2,[]))
        for conflict in ((102,10,GRAVE),(101,10,HAND)):
            self.assertIsNone(s.payment_members(self.menu+[conflict],2,[]))
        s.arrivals.by_row = {0:refs[0]}
        self.assertIsNone(s.payment_members(self.menu,2,[]))
        s.arrivals.by_row = refs
        for i in range(4):
            ref = refs.pop(i)
            self.assertIsNone(s.payment_members(self.menu,2,[]))
            refs[i] = ref
        s.public.activating["effect"] = 13
        self.assertIsNone(s.payment_members(self.menu,2,[]))
        s.public.activating["effect"] = 12
        s.asked[0]["end"] = 4
        self.assertIsNone(s.payment_members(self.menu,2,[]))
