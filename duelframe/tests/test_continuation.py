"""Evidence boundaries for private continuation questions."""
from collections import Counter
from contextlib import nullcontext
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from duelframe.shadow import continuation
from duelframe.shadow.base import DECK, GRAVE, HAND, OUT
from duelframe.shadow.rules import Rules


def shown(p, zone, card):
    slot = p | zone << 1
    return [["CardMove", 11 << 16, p | DECK << 1, slot, 0],
            ["CardSet", p, zone, 0, 0],
            ["CardFlipTurn", slot | 1 << 14, 1, 4, card],
            ["CardLockon", p, zone, 2, card],
            ["CardFlipTurn", slot, 0, 4, 0]]


class Engine:
    def __init__(self, mix, p):
        self.mix = mix
        self.counts = {(p,DECK): 3, (p,10): 1, (p,7): 0, (1-p,HAND): 3, (p,GRAVE): 2}
        self.faces = {(p,2,0): 1, (p,10,0): 0}

    def __call__(self, name, *args):
        return {"DuelGetCardNum": self.counts, "DuelGetCardFace": self.faces}[name][args]

    def dialog(self):
        return dict(mix=self.mix)


class FieldPlacement(unittest.TestCase):
    def scene(self, p=0, side=0, replace=True, owner=None):
        if owner is None:
            owner = side
        s = Rules()
        s.me,s.him,s.next,s.stats,s.whose = 1-p,p,1,Counter(),lambda k:0
        self.mix = [[1,784],[5,99]]
        s.e = Engine(self.mix,p)
        s.shown_draw_slot = lambda:None
        s.e.counts[1-side,12] = 0
        s.e.counts[side,12] = int(replace)
        s.e.counts[owner,GRAVE] = 4
        s.e.faces[side,12,0] = 1
        actor,old,chosen = 8+p,22+owner,40+p
        s.pile = lambda who,z:[chosen] if (who,z)==(p,DECK) else []
        s.held_by_row = {2+int(replace):chosen}
        s.uid = lambda x,y,z:old if (x,y,z) == (side,12,0) else 0
        s.card = {actor:80,old:99}.__getitem__
        s.waiting = s.e.waiting = ("RunDialog",3,1,chosen,p)
        link = dict(number=1,player=p,zone=3,uid=actor,card=80,effect=11,state=1)
        s.public = SimpleNamespace(activating=None,locked=[],chain=[link],resolving=1)
        s.want = [["ChainRun",257*p,3,1,80],["ChainStep",257*p,3,0,80]]
        s.uids,s.cursor = [actor,0],2
        slot = 16384 | side | 24
        if replace:
            s.want.append(["CardMove",0,slot,16384 | 4<<6 | GRAVE<<1 | owner,99])
        s.want.extend([["CardMove",13<<16,30+p,slot,99],["DeckShuffle",p,0,0,0],
                       ["ChainEnd",257*p,3,1,80]])
        s.asked = [dict(end=0),dict(end=len(s.want))]
        return s

    def test_either_field_zone_with_or_without_an_existing_copy(self):
        for p in (0,1):
            for side in (0,1):
                for replace in (True,False):
                    s = self.scene(p,side,replace)
                    self.assertEqual(s.ways(),[[("DuelDlgSetResult",1)]])
                    self.assertEqual(s.stats["placement confirmed by public field arrival"],1)

    def test_old_field_spell_goes_to_its_owner(self):
        s = self.scene(side=1,owner=0)
        self.assertEqual(s.ways(),[[("DuelDlgSetResult",1)]])
        s.want[2][3] |= 1
        self.assertIn([("DuelDlgSetResult",0)],s.ways())
        s.want[2][3] = 16384 | 3<<6 | OUT<<1
        s.e.counts[0,OUT] = 3
        self.assertEqual(s.ways(),[[("DuelDlgSetResult",1)]])

    def test_plain_question_precedes_selection_and_has_no_named_deck_slot(self):
        for replace in (True,False):
            s = self.scene(replace=replace)
            s.waiting = s.e.waiting = ("RunDialog",3,784,0,0)
            s.held_by_row = {}
            s.e.mix = [[1,784],[5,123]]  # stale parts from an earlier dialog
            if not replace:
                s.e.counts[0,9] = 0
                s.want[2][3] = 16384 | 9<<1
            self.assertEqual(s.ways(),[[("DuelDlgSetResult",1)]])
            s.asked[1]["end"] -= 1
            self.assertIn([("DuelDlgSetResult",0)],s.ways())

    def test_plain_placement_from_hand_does_not_assume_a_deck_shuffle(self):
        s = self.scene(replace=False)
        s.waiting = s.e.waiting = ("RunDialog",3,784,0,0)
        s.want[2][2] = HAND<<1
        s.e.counts[0,HAND] = 1
        del s.want[3]
        s.asked[1]["end"] = len(s.want)
        self.assertEqual(s.ways(),[[("DuelDlgSetResult",1)]])
        s.want[2][2] |= 1
        self.assertIn([("DuelDlgSetResult",0)],s.ways())

    def test_reveal_index_is_not_carried_across_a_hand_shuffle(self):
        s = self.scene(replace=False)
        s.waiting = s.e.waiting = ("RunDialog",3,784,0,0)
        s.e.counts[0,HAND] = 2
        s.want[2:4] = [["CardMove",0,16416,90,85],["CardLockon",0,269,2,85],
                       ["HandShuffle",0,0,0,0],["CardMove",13<<16,26,16408,99]]
        s.uids.extend([56,56,0])
        s.cursor = 5
        s.asked[1]["end"] = len(s.want)
        self.assertEqual(s.ways(),[[("DuelDlgSetResult",1)]])
        s.want[3][2] = HAND
        self.assertIn([("DuelDlgSetResult",0)],s.ways())
        del s.want[3],s.uids[3]
        s.cursor -= 1
        s.asked[1]["end"] -= 1
        self.assertEqual(s.ways(),[[("DuelDlgSetResult",1)]])

    def test_plain_placement_from_a_public_pile_checks_the_slot(self):
        for z in (GRAVE,OUT):
            s = self.scene(replace=False)
            s.waiting = s.e.waiting = ("RunDialog",3,784,0,0)
            s.want[2][2] = 16384 | z<<1
            s.uid = lambda owner,zone,index:22 if (owner,zone,index)==(0,z,0) else 0
            s.e.counts[0,z] = 1
            s.e.faces[0,z,0] = 1
            self.assertEqual(s.ways(),[[("DuelDlgSetResult",1)]])
            s.e.faces[0,z,0] = 0
            self.assertIn([("DuelDlgSetResult",0)],s.ways())
            s.e.faces[0,z,0] = 1
            s.want[2][4] = 98
            self.assertIn([("DuelDlgSetResult",0)],s.ways())

    def test_published_top_slot_belongs_to_the_observed_stay(self):
        for z in (GRAVE,OUT):
            s = self.scene(replace=False)
            s.waiting = s.e.waiting = ("RunDialog",3,784,0,0)
            s.want[2][2] = 16384 | z<<1 | 2<<6
            s.e.counts[0,z] = 3
            s.e.faces[0,z,0] = 1
            s.uid = lambda p,zone,i:[22,24,26][i]
            s.card = {22:99,24:99,26:98}.__getitem__
            s.pile = lambda p,zone:[22,24,26]
            s.up = lambda p,i:True
            s.seat = SimpleNamespace(stays={22:(10,0,z,99),24:(11,0,z,99),26:(12,0,z,98)})
            s.arrivals = SimpleNamespace(by_row={2:s.seat.stays[22]})
            self.assertEqual(s.ways(),[[("DuelDlgSetResult",1)]])
            s.arrivals.by_row[2] = (9,0,z,99)
            # A matching name at the physical top must not substitute
            # for a stay missing from the arrival history.
            s.card = {22:99,24:99,26:99}.__getitem__
            s.seat.stays[26] = (12,0,z,99)
            s.e.faces[0,z,2] = 1
            self.assertIn([("DuelDlgSetResult",0)],s.ways())
            s.arrivals.by_row[2] = s.seat.stays[22]
            s.want[2][2] -= 1<<6
            self.assertIn([("DuelDlgSetResult",0)],s.ways())

    def test_exclusive_hand_return_closes_without_a_placement(self):
        s = self.scene(replace=False)
        s.waiting = s.e.waiting = ("RunDialog",3,784,0,0)
        s.want[2:4] = [["CardMove",0,16416,90,99],["CardLockon",0,269,2,99]]
        s.e.counts[0,HAND] = 1
        s.e.faces[0,GRAVE,0] = 1
        s.uid = lambda p,z,i:22 if (p,z,i)==(0,GRAVE,0) else 0
        self.assertEqual(s.ways(),[[("DuelDlgSetResult",0)]])
        for row,k,bad in ((s.want[3],2,13),(s.want[3],4,98),(s.want[4],3,2),(s.asked[1],"end",4)):
            old,row[k] = row[k],bad
            self.assertIn([("DuelDlgSetResult",1)],s.ways())
            row[k] = old

    def test_a_local_deck_reservation_cannot_identify_a_hidden_copy(self):
        s = self.scene(replace=False)
        s.pile = lambda *_:[40,42]
        s.card = {40:99,42:99}.__getitem__
        s.held_by_row = {2:42,12:40}
        s.shown = {}
        s.public.shown = {DECK:({},{})}
        s.real = lambda u:0
        s.reserved_order = lambda:set()
        self.assertEqual(s.ways(),[[("DuelDlgSetResult",1)]])
        self.assertEqual(s.held_by_row,{2:42,12:40})
        for u in (40,42):
            with patch.dict(s.shown,{u:98}):
                self.assertIn([("DuelDlgSetResult",0)],s.ways())
        for key,fn in (("reserved_order",lambda:{42}),("real",lambda u:98),
                       ("card",lambda u:99 if u==42 else 98),("whose",lambda n:42)):
            with patch.object(s,key,fn):
                self.assertIn([("DuelDlgSetResult",0)],s.ways())
        s.public.shown[DECK][0][40] = 1
        self.assertIn([("DuelDlgSetResult",0)],s.ways())

    def test_only_a_complete_same_link_replacement_is_evidence(self):
        s = self.scene()
        for data,k,bad in ((s.asked[0],"end",1),(s.asked[1],"end",5),(s.uids,0,22),
                           (s.e.faces,(0,12,0),0),(s.e.counts,(0,GRAVE),3),
                           (s.want[2],2,16385),(s.want[3],2,31),(s.want[3],3,16409),
                           (s.want[3],4,98),(s.want[4],1,1),(s.want[5],3,2),(self.mix[1],1,0)):
            with self.subTest(key=k,value=bad):
                old,data[k] = data[k],bad
                self.assertIn([("DuelDlgSetResult",0)],s.ways())
                data[k] = old
        s = self.scene(replace=False)
        for data,k,bad in ((s.e.counts,(0,12),1),(s.held_by_row,2,42),
                           (s.asked[1],"end",s.cursor),(s.want[3],1,1)):
            old,data[k] = data[k],bad
            self.assertIn([("DuelDlgSetResult",0)],s.ways())
            data[k] = old
        s.pile = lambda *_:[42]
        self.assertIn([("DuelDlgSetResult",0)],s.ways())


class DeckTransfers(unittest.TestCase):
    def setUp(self):
        s = self.s = Rules()
        s.me,s.him,s.cursor,s.next,s.stats,s.room = 0,1,2,0,Counter(),True
        s.want = [["ChainRun",257,2,1,77],["ChainStep",257,2,0,77],
                  ["CardMove",0,31,16545,78],["CardMove",0,31,16609,78],
                  ["DeckShuffle",1,0,0,0],["ChainEnd",257,2,1,77]]
        s.uids = [5,0]
        ask = ["RunDialog",4,1,3]
        self.facts = dict(log_at=0,log=s.want,ask=ask)
        s.asked = [dict(end=6,ask=ask,said=[dict(facts=self.facts,frame=dict(board=dict(my_player=0)))])]
        s.waiting = ("RunDialog",3,83,0,1)
        s.e = Engine([[1,113],[8,1]],1)
        s.e.waiting = s.waiting
        s.pile = lambda p,z:[7,9,11]
        s.card = {5:77,7:78,9:78,11:78}.get
        s.whose = lambda at:0
        s.public = SimpleNamespace(resolving=1,chain=[dict(player=1,zone=2,number=1,card=77,state=1,uid=5)],
                                   said=dict(text=58,mix=[]),activating=None,locked=[],shown={DECK:({},{})})
        def point(prompt,offer,calls):
            return SimpleNamespace(cursor=2,next=0,n=1,waiting=prompt,offer=offer,ways=[calls],applied={tuple(calls)})
        pick = [("DuelListSetCardExData",0,1),("DuelListSetIndex",0)]
        menu = ("RunList",1,6,0,1)
        s.stack = [point(menu,[7,9,11],pick),point(s.waiting,[],[("DuelDlgSetResult",1)]),point(menu,[9,11],pick)]
        self.events = [("CardMove",7,95,16545),("CardMove",9,31,16609),
                       ("DeckShuffle",1,0,0),("DeckReset",1,15,0),("ChainEnd",257,2,5<<16|1)]
        def observe(e,calls,seen,*,stop_at):
            self.assertEqual(calls,[("DuelDlgSetResult",0)])
            self.assertEqual(stop_at,"ChainEnd")
            seen.extend(self.events)
        a = patch.object(continuation.d,"aside",return_value=nullcontext())
        b = patch.object(continuation.d,"after",side_effect=observe)
        a.start()
        self.run_step = b.start()
        self.addCleanup(a.stop)
        self.addCleanup(b.stop)

    def test_follow_the_distinct_confirmed_choices_without_a_third_pick(self):
        s = self.s
        self.assertEqual(s.ways(),[[("DuelDlgSetResult",0)]])
        self.run_step.assert_called_once()
        self.events[0] = ("CardMove",7,95|1<<14,16545)
        self.assertFalse(continuation.finished_transfers(s))
        self.events[0] = ("CardMove",7,95,16545)
        self.events[1] = ("CardMove",11,31,16609)
        self.assertFalse(continuation.finished_transfers(s))

    def test_missing_confirmation_address_or_receipt_keeps_the_question_open(self):
        s = self.s
        original = s.stack
        for rows in (original[:1],original[1:],original[::2],original[:2]):
            with patch.object(s,"stack",rows):
                self.assertFalse(continuation.finished_transfers(s))
        with patch.object(original[1],"applied",set()):
            self.assertFalse(continuation.finished_transfers(s))
        for obj,k,x in ((s.uids,0,7),(s.want[1],2,3),(s.want[2],3,16609),(s.want[2],2,95),
                        (s.want[4],1,0),(s.want[5],3,2),(s.asked[0],"end",5),(self.facts,"log_at",1),
                        (original[2].offer,0,7)):
            old,obj[k] = obj[k],x
            self.assertFalse(continuation.finished_transfers(s))
            obj[k] = old
        self.run_step.assert_not_called()


class Continuation(unittest.TestCase):
    def scene(self, kind, p=0):
        s = Rules()
        s.him, s.me, s.next, s.stats = p, 1-p, 1, Counter()
        s.waiting = ("RunDialog", 3, 1, 68, p)
        self.mix = [[1, kind], [5, 821]]
        s.e = Engine(self.mix, p)
        s.whose = lambda n: 0
        s.uid = lambda r,z,i: {(p, 2, 0): 68, (p,10,0): 4, (p,GRAVE,0): 12,
                               (p,GRAVE,1): 16, (1-p,HAND,0): 3, (1-p,HAND,1): 5, (1-p,HAND,2): 7}.get((r,z,i), 0)
        s.pile = lambda r,z: [3,5,7] if (r,z) == (1-p,HAND) else [12,16] if (r,z) == (p,GRAVE) else []
        s.card = lambda uid: {68: 821, 4: 302, 3: 33, 5: 55, 7: 77, 12: 303, 16: 304}.get(uid)
        self.link = dict(player=p, uid=68, zone=2, number=2, card=821, state=1)
        note = dict(text=54 if kind == 38 else 58, mix=[])
        s.public = SimpleNamespace(resolving=2, chain=[dict(number=1, state=0), self.link],
                                   locked=[], activating=None, said=note)
        s.want = [["ChainRun", p*257, 2, 2, 821], ["ChainStep", p*257, 2, 0, 821]]
        s.uids = [68,0]
        board = dict(my_player=1-p, counts=[[0]*19 for _ in range(2)],
                     cards=[dict(player=1-p, locate=HAND, index=i, card_id=x) for i,x in enumerate((33,77))])
        board["counts"][1-p][HAND] = 2
        if kind == 38:
            s.want += shown(p,10,302) + shown(p,7,119)
            s.want += [["MonstShuffle", p, 1 << 10 | 1 << 7, 0, 0], ["DeckShuffle", p, 0, 0, 0],
                       ["ChainEnd", p*257, 2, 2, 821]]
            s.uids += [4,0,0,4,0]
            s.cursor = 7
        else:
            me = 1-p
            s.want += [["CardMove", 0, p | HAND << 1, p | GRAVE << 1 | 1 << 14, 303],
                      ["CardMove", 0, p | DECK << 1, p | GRAVE << 1 | 1 << 14 | 1 << 6, 304],
                      ["DeckShuffle", p, 0, 0, 0],
                      ["CardLockon", me, HAND | 1 << 8, 1, 0],
                      ["CardMove", 0, me | HAND << 1 | 1 << 6, me | DECK << 1, 55],
                      ["DeckShuffle", me, 0, 0, 0],
                      ["ChainEnd", p*257, 2, 2, 821]]
            s.cursor = 5
            s.uids += [12,16,0]
        s.asked = [dict(end=0), dict(end=len(s.want), said=[dict(frame=dict(board=board))])]
        return s

    def test_only_the_proven_answer_is_offered_in_both_seats(self):
        for player in (0,1):
            for kind in (38,122):
                s = self.scene(kind, player)
                self.assertEqual(s.ways(), [[("DuelDlgSetResult", 1)]])
                self.assertEqual(s.stats["continuation confirmed by public resolution"], 1)

    def test_instance_link_and_visible_interval_are_required(self):
        for kind in (38,122):
            for key, bad in (("player",1), ("uid",70), ("zone",4), ("state",2), ("card",304), ("number",1)):
                s = self.scene(kind)
                self.link[key] = bad
                self.assertFalse(continuation.confirmed(s,68,self.mix))
            s = self.scene(kind)
            self.assertFalse(continuation.confirmed(s,70,self.mix))
            self.assertFalse(continuation.confirmed(s,68,[[1,kind],[5,99]]))
            self.assertFalse(continuation.confirmed(s,68,[[1,kind]]))
            s.asked[0]["end"] = 1
            self.assertFalse(continuation.confirmed(s,68,self.mix))
            s.asked[0]["end"] = 0
            s.asked[1]["end"] -= 1
            self.assertFalse(continuation.confirmed(s,68,self.mix))
            s = self.scene(kind)
            s.uid = lambda *args: 70
            self.assertFalse(continuation.confirmed(s,68,self.mix))
            s = self.scene(kind)
            s.public.said = None
            self.assertFalse(continuation.confirmed(s,68,self.mix))

    def test_different_slots_are_required_even_for_a_matching_print(self):
        s = self.scene(38)
        s.want[7:12] = shown(0,7,302)
        self.assertTrue(continuation.confirmed(s,68,self.mix))
        s.want[7:12] = shown(0,10,302)
        self.assertFalse(continuation.confirmed(s,68,self.mix))
        s.want[7:12] = shown(0,12,302)
        self.assertFalse(continuation.confirmed(s,68,self.mix))
        s.want[7:12] = shown(1,7,302)
        self.assertFalse(continuation.confirmed(s,68,self.mix))

    def test_missing_or_unrelated_callbacks_do_not_force_a_response(self):
        for kind, length in ((38,15),(122,9)):
            for i in range(length):
                s = self.scene(kind)
                s.want[i][0] = "TurnChange"
                self.assertFalse(continuation.confirmed(s,68,self.mix))
        s = self.scene(122)
        s.want[6][4] = 0
        self.assertFalse(continuation.confirmed(s,68,self.mix))
        s.want[6][4] = 44
        self.assertFalse(continuation.confirmed(s,68,self.mix))
        s.want[6][4] = 55
        s.want[5][2] = HAND
        self.assertFalse(continuation.confirmed(s,68,self.mix))

    def test_conflicting_actors_or_a_changed_board_do_not_prove_a_choice(self):
        for kind in (38,122):
            for change in (lambda s: s.public.chain[0].update(state=1),
                           lambda s: s.e.faces.update({(0,2,0): 0}),
                           lambda s: setattr(s.public, "locked", [dict(uid=68)]),
                           lambda s: setattr(s.public, "activating", dict(uid=68)),
                           lambda s: s.uids.__setitem__(0,13)):
                s = self.scene(kind)
                change(s)
                self.assertFalse(continuation.confirmed(s,68,self.mix))
        for change in (lambda s: s.uids.__setitem__(5,8),
                       lambda s: s.uids.__setitem__(2,7),
                       lambda s: s.e.counts.update({(0,10): 0}),
                       lambda s: s.e.counts.update({(0,7): 1}),
                       lambda s: s.e.counts.update({(0,DECK): 0}),
                       lambda s: s.e.faces.update({(0,10,0): 1}),
                       lambda s: s.want[12].__setitem__(2,0)):
            s = self.scene(38)
            change(s)
            self.assertFalse(continuation.confirmed(s,68,self.mix))

    def test_payments_are_the_two_public_grave_arrivals(self):
        for pair in ([12,12], [16,12], [68,16], [12,0]):
            s = self.scene(122)
            s.uids[2:4] = pair
            self.assertFalse(continuation.confirmed(s,68,self.mix))
        s = self.scene(122)
        s.want[2][3] += 64
        s.want[3][3] += 64
        self.assertFalse(continuation.confirmed(s,68,self.mix))
        s = self.scene(122)
        s.want[2][4] = 304
        self.assertFalse(continuation.confirmed(s,68,self.mix))
        s = self.scene(122)
        s.e.counts[0,GRAVE] = 3
        self.assertFalse(continuation.confirmed(s,68,self.mix))

    def test_two_public_payments_from_deck_require_both_arrivals(self):
        for p in (0,1):
            s = self.scene(122,p)
            s.want[2][2] = p | DECK << 1
            self.assertEqual(s.ways(), [[("DuelDlgSetResult", 1)]])
            s.uids[2] = s.uids[3]
            self.assertFalse(continuation.confirmed(s,68,self.mix))
            for source in ((1-p) | DECK << 1, p | DECK << 1 | 1 << 6,
                           p | HAND << 1 | 1 << 14, p | GRAVE << 1):
                s = self.scene(122,p)
                s.want[2][2] = source
                self.assertFalse(continuation.confirmed(s,68,self.mix))
            s = self.scene(122,p)
            s.want[3][2] = p | HAND << 1
            self.assertFalse(continuation.confirmed(s,68,self.mix))

    def departed(self):
        s = self.scene(122)
        s.public.chain.append(dict(number=3,state=2,uid=21,player=1,zone=5,card=508))
        slot = 1<<14 | 2<<1
        grave = 1<<14 | GRAVE<<1
        s.want[2][3] += 64
        s.want[3][3] += 64
        s.want[:0] = [["CardMove",6<<16,slot,grave,821],["ChainEnd",257,5,3,508]]
        s.uids[:0] = [68,21]
        s.cursor += 2
        s.asked[1]["end"] += 2
        s.arrivals = SimpleNamespace(entered={8:1},movement={8:7})
        s.seat = SimpleNamespace(stays={68:(8,0,GRAVE,821)},pile_entry={68:7})
        s.e.counts[0,GRAVE] = 3
        original_uid, original_pile, original_card = s.uid,s.pile,s.card
        s.pile = lambda p,z:[68,12,16] if (p,z)==(0,GRAVE) else original_pile(p,z)
        s.uid = lambda p,z,i:(s.pile(p,z)[i] if (p,z)==(0,GRAVE)
                              else 88 if (p,z,i)==(0,2,0) else original_uid(p,z,i))
        s.card = lambda u:821 if u==88 else original_card(u)
        return s

    def test_hand_return_after_the_source_was_destroyed_on_a_higher_link(self):
        s = self.departed()
        self.assertEqual(s.ways(),[[("DuelDlgSetResult",1)]])
        self.assertEqual(s.uid(0,2,0),88)
        self.assertFalse(continuation.confirmed(s,88,self.mix))
        self.assertFalse(continuation.confirmed(s,68,[[1,38],[5,821]]))
        for change in (lambda s:s.uids.__setitem__(0,88),
                       lambda s:s.uids.__setitem__(1,23),
                       lambda s:s.want[0].__setitem__(2,1<<14 | 3<<1),
                       lambda s:s.want[1].__setitem__(3,2),
                       lambda s:s.seat.pile_entry.update({68:8}),
                       lambda s:s.seat.stays.update({68:(10,0,GRAVE,821)}),
                       lambda s:s.arrivals.entered.update({8:2}),
                       lambda s:s.asked[0].update(end=1),
                       lambda s:s.want[-3].__setitem__(4,33)):
            s = self.departed()
            change(s)
            self.assertFalse(continuation.confirmed(s,68,self.mix))

    def test_reconstruct_departure_before_a_higher_link_removes_an_earlier_card(self):
        for bad in (1,63):
            s = self.departed()
            s.want[0][3] += bad<<6
            self.assertFalse(continuation.confirmed(s,68,self.mix))
        s = self.departed()
        s.public.chain.append(dict(number=4,state=2,uid=31,player=1,zone=3,card=507))
        s.want[0][3] += 1<<6
        s.want[1:1] = [["ChainEnd",257,3,4,507],["ChainRun",257,5,3,508],
                       ["ChainStep",257,5,0,508],["CardMove",3<<16,1<<14|GRAVE<<1,1<<14|2<<1,821]]
        s.uids[1:1] = [31,21,0,88]
        s.cursor += 4
        s.asked[1]["end"] += 4
        self.assertTrue(continuation.confirmed(s,68,self.mix))
        for i,j in ((0,3),(1,3),(2,1),(3,4),(4,2),(5,2)):
            s.want[i][j] ^= 1
            self.assertFalse(continuation.confirmed(s,68,self.mix),(i,j))
            s.want[i][j] ^= 1
        s.uids[4] = 68
        self.assertFalse(continuation.confirmed(s,68,self.mix))

    def test_disconnected_or_repeated_links_never_confirm_the_departed_source(self):
        for kind in ("ChainEnd","ChainStep","ChainRun","ChainSet","TurnChange","PhaseChange","DuelEnd"):
            s = self.departed()
            s.want.insert(2,[kind,257,5,3,508])
            s.uids.insert(2,21)
            s.cursor += 1
            s.asked[1]["end"] += 1
            self.assertFalse(continuation.confirmed(s,68,self.mix),kind)

    def test_known_hand_must_match_the_ordered_survivors(self):
        s = self.scene(122)
        board = s.asked[1]["said"][0]["frame"]["board"]
        board["cards"][1]["card_id"] = 33
        self.assertFalse(continuation.confirmed(s,68,self.mix))
        board["cards"][1]["card_id"] = 77
        board["counts"][1][HAND] = 3
        self.assertFalse(continuation.confirmed(s,68,self.mix))
        board["counts"][1][HAND] = 2
        s.want.append(["HandShuffle",1,0,0,0])
        s.asked[1]["end"] += 1
        self.assertFalse(continuation.confirmed(s,68,self.mix))

    def test_unrelated_question_is_not_pinned(self):
        for kind in (38,122):
            s = self.scene(kind)
            s.public.chain[0]["state"] = 1
            s.shown_draw_slot = lambda: None
            s.own_activation_cost = lambda *args: None
            self.assertEqual(len(s.ways()), 2)
            self.assertFalse(s.stats)
