"""Anonymous reciprocal picks have no transferable button index."""
from copy import deepcopy
import struct
from types import SimpleNamespace as Obj
from unittest import TestCase
from unittest.mock import Mock, patch

from duelframe.shadow import engine, pending, reciprocal
from duelframe.shadow.base import DECK, HAND, LOW
from duelframe.shadow.shadow import Shadow


def scene(me=0,actor=1,submitting=False):
    first = actor == 1
    link = dict(number=1,player=1,zone=8,card=60,effect=17,targets=[],state=1)
    at = 2
    rows = [["ChainRun",257,8,1,60],["ChainStep",257,8,0,60]]
    for p in (1,0):
        rows += [["CardMove",11<<16,DECK*2+p,HAND*2+p+64,21+p if p==me else 0],
                 ["CardLockon",p,HAND+256,2,21+p]]
    rows += [["DeckShuffle",p,0,0,0] for p in (1,0)] + [["ChainEnd",257,8,1,60]]
    counts = [[0]*18 for _ in (0,1)]
    for pile in counts:
        pile[DECK],pile[HAND] = 3,1
    board = dict(turn=4,turn_player=1,phase=2,my_player=me,counts=counts)
    waiting = ("RunList",actor,138,0,actor)
    public = Obj(resolving=1,chain=[dict(link,uid=19)],locked=[],activating=None,
                 said=dict(text=88,mix=[]),shown={DECK:({},{})})
    e = Mock(work=bytearray(LOW),waiting=waiting)
    struct.pack_into("<II",e.work,pending.OPERATION,pending.BLIND_GROUP,2)
    struct.pack_into("<HHI",e.work,engine.LIST_SEAT,256+actor,138,1)
    struct.pack_into("<HH",e.work,engine.LIST_COUNT,3,60)
    e.side_effect = lambda fn,*args: counts[args[0]][args[1]] if fn=="DuelGetCardNum" else {
        "DuelGetTurnNum":4,"DuelWhichTurnNow":1,"DuelGetCurrentPhase":2}[fn]
    deck = [[2,4,6],[3,5,7]]
    names = {2:11,4:21,6:31,3:12,5:22,7:32}
    points = []
    for i in range(2+int(not first)+int(submitting)):
        owner,kind = 1-(i%2),6 if i<2 else 138
        cmds = [("DuelListSetCardExData",0,1) if i<2 else ("DuelDlgSetResult",1),("DuelListSetIndex",0)]
        points.append(Obj(cursor=at,n=1,ways=[cmds],waiting=("RunList",owner,kind,0,owner),
                          next=1,why="mine" if owner==me else "other",
                          offer=None if owner==me else deck[owner],
                          nomination=tuple((u,DECK) for u in deck[owner]) if owner==me else None))
    asked = []
    for kind,text in ((6,59),(138,88)):
        ask = ["RunList",me,kind,0]
        facts = dict(ask=ask,said=dict(text=text,mix=[]),resolving=1,locked=[],chain=[deepcopy(link)],
                     log_at=0 if kind==6 else at,log=deepcopy(rows[:at]) if kind==6 else [])
        choices = [dict(api="list" if kind==6 else "blind",args=[index],card_id=names[u] if kind==6 else 0,
                        own_deck_candidate=kind==6,text_id=0) for index,u in enumerate(deck[me])]
        frame = dict(board=board,window="RunList",subtype=kind,choices=choices,
                     selection=dict(min=1,max=1,count=3,multi=False,picked=[]))
        q = dict(facts=facts,frame=frame)
        if kind==6:
            q["row"] = 0
        asked.append(dict(ask=ask,said=[q],end=at))
    if not first:
        asked.append(dict(said=[dict(facts=dict(log_at=at,log=deepcopy(rows[at:])))],end=len(rows)))
    return Obj(e=e,me=me,him=1-me,waiting=waiting,asked=asked,next=len(asked)-1,public=public,
               want=rows if not first else rows[:at],cursor=at,uids=[19,0],stack=points,pile=lambda p,z:deck[p] if z==DECK else [],
               card=names.__getitem__,first=lambda c:c,held=set(),shown=set(),way=lambda u:0,stay={})


class PairedBlind(TestCase):
    items = [[0,0,DECK,0,0x804,0] for _ in range(3)]

    def test_before_my_prompt_no_future_reply_or_exit_is_needed(self):
        s = scene()
        self.assertEqual(reciprocal.paired(s,self.items),())
        s.asked[-1]["said"][0]["copies"] = ["blind",[99]]
        s.want.append(["CardMove",0,0,0,0])
        self.assertEqual(reciprocal.paired(s,self.items),())
        s.public.shown[DECK][1][3] = 0
        self.assertIsNone(reciprocal.paired(s,self.items))

    def test_singleton_uses_actual_answer_without_creating_a_copy_offer(self):
        s = scene()
        actor = Shadow.__new__(Shadow)
        actor.__dict__.update(vars(s))
        point = actor.stack.pop()
        actor.keep = lambda why:point
        actor.seat = Obj(picks=[],copies=None)
        actor.room,actor.early,actor.blind = False,None,None
        actor.said = s.asked[0]["said"][0]
        actor.public.said = actor.said["facts"]["said"]
        actor.waiting = actor.e.waiting = point.waiting
        actor.e.list.return_value = dict(min=1,max=1,multi=0,items=[
            [s.card(u),u,DECK,0,4,0] for u in s.pile(0,DECK)])
        point.nomination = None
        actor.answered(actor.answer(actor.said))
        self.assertIsNone(point.offer)
        self.assertEqual(point.nomination,((2,DECK),(4,DECK),(6,DECK)))
        actor.waiting = actor.e.waiting = s.waiting
        actor.public.said = dict(text=88,mix=[])
        self.assertEqual(reciprocal.paired(actor,self.items),())

    def test_reject_an_optional_or_different_window(self):
        s = scene()
        a,b = (q["said"][0] for q in s.asked)
        for dst,args in ((a,dict(row=1)),(a["facts"],dict(log_at=1)),(a["facts"]["chain"][0],dict(effect=8)),
                         (b["facts"],dict(resolving=2)),(b["frame"]["selection"],dict(min=0)),
                         (b["frame"]["choices"][1],dict(card_id=12)),(b["frame"]["choices"][0],dict(args=[1]))):
            with patch.dict(dst,args):
                self.assertIsNone(reciprocal.paired(s,self.items))
        self.assertIsNone(reciprocal.paired(s,[[0,2,DECK,0,0x804,0],*self.items[1:]]))
        s.stack[0].cursor -= 1
        self.assertIsNone(reciprocal.paired(s,self.items))

    def test_both_confirmed_exits_required(self):
        s = scene(1,0)
        self.assertEqual(reciprocal.paired(s,self.items),((1,91,22),(0,90,21)))
        with patch.dict(s.asked[-1],end=8):
            self.assertIsNone(reciprocal.paired(s,self.items))
        for i in range(2,len(s.want)):
            with self.subTest(i=i):
                # An opponent's previously unknown name is first
                # supplied by that confirmation. Corrupt the slot.
                field = 2 if i == 5 else 4
                s.want[i][field] += 1
                s.asked[-1]["said"][0]["facts"]["log"] = deepcopy(s.want[2:])
                self.assertIsNone(reciprocal.paired(s,self.items))
                s.want[i][field] -= 1

    def queued(self,me):
        s = scene(me,0,True)
        exits = reciprocal.paired(s,self.items,submitting=True)
        self.assertEqual(exits,((1,91,22),(0,90,21)))
        work = s.e.work
        struct.pack_into("<I",work,pending.LENGTH,5)
        struct.pack_into("<H",work,pending.QUEUE+16,0x35)
        struct.pack_into("<2H",work,pending.MEMBER_UIDS,2,3)
        for i,(p,dst,_) in enumerate(exits):
            struct.pack_into("<8H",work,pending.QUEUE+24*i,0x3e,(2+p)<<6|DECK*2|p,dst,0x4000,0x53|p<<15,2+p,0,1)
        return s,exits

    def test_only_own_private_references_change(self):
        for me in (0,1):
            s,exits = self.queued(me)
            before = bytes(s.e.work)
            self.assertTrue(reciprocal.settle(s,exits))
            changes = {i for i,b in enumerate(before) if b != s.e.work[i]}
            start = pending.QUEUE + (1-me)*24
            self.assertEqual(struct.unpack_from("<H",s.e.work,pending.MEMBER_UIDS+me*2)[0],4+me)
            self.assertEqual(struct.unpack_from("<H",s.e.work,start+2)[0],(4+me)<<6|DECK*2|me)
            self.assertEqual(struct.unpack_from("<H",s.e.work,start+10)[0],4+me)
            self.assertLessEqual(changes,{pending.MEMBER_UIDS+me*2,start+2,start+3,start+10})
            self.assertFalse(reciprocal.settle(s,exits))

    def test_live_menu_owns_the_selection_even_if_the_outer_operation_is_stale(self):
        s = scene()
        struct.pack_into("<II",s.e.work,pending.OPERATION,1,10)
        self.assertEqual(reciprocal.paired(s,self.items),())
        for off in (engine.LIST_SEAT,engine.LIST_KIND,engine.LIST_COUNT,engine.LIST_SOURCE):
            s.e.work[off] ^= 1
            self.assertIsNone(reciprocal.paired(s,self.items))
            s.e.work[off] ^= 1
        s,exits = self.queued(1)
        struct.pack_into("<II",s.e.work,pending.OPERATION,1,10)
        self.assertTrue(reciprocal.settle(s,exits))

    def test_no_partial_repair_after_a_shift_or_conflict(self):
        for off in (engine.LIST_SEAT,engine.LIST_KIND,engine.LIST_SEAT+4,engine.LIST_COUNT,engine.LIST_SOURCE,
                    pending.QUEUE+16,pending.LENGTH,pending.MEMBER_UIDS,pending.MEMBER_UIDS+2,
                    *(pending.QUEUE+i*24+j for i in (0,1) for j in (0,2,4,6,8,10,12,14))):
            s,exits = self.queued(0)
            s.e.work[off] ^= 1
            before = bytes(s.e.work)
            self.assertFalse(reciprocal.settle(s,exits),off)
            self.assertEqual(bytes(s.e.work),before)
        for bound in (2,4):
            s,exits = self.queued(0)
            s.held.add(bound)
            self.assertFalse(reciprocal.settle(s,exits))
            s.held.clear()
            s.way = lambda u:u==bound
            self.assertFalse(reciprocal.settle(s,exits))

    def test_player_zero_starts_and_the_second_confirmation_is_for_player_one(self):
        s,exits = self.queued(0)
        s.want[0][1] = s.want[1][1] = 0
        s.public.chain[0].update(player=0,uid=18)
        s.uids[0] = 18
        w = s.e.work
        struct.pack_into("<H",w,engine.LIST_SEAT,257)
        at = pending.QUEUE
        w[at:at+16],w[at+24:at+40] = w[at+24:at+40],w[at:at+16]
        self.assertFalse(reciprocal.settle(s,exits[::-1]))
        struct.pack_into("<H",w,at+16,0x8035)
        with patch.dict(s.public.chain[0],uid=28):
            self.assertFalse(reciprocal.settle(s,exits[::-1]))
        self.assertTrue(reciprocal.settle(s,exits[::-1]))

    def test_own_return_has_history_even_without_an_opponent_way(self):
        for bound in (2,4,6):
            s,exits = self.queued(0)
            s.card = lambda u:21 if u in (4,6) else 11
            s.uids[1] = bound
            self.assertFalse(reciprocal.settle(s,exits))
            s.uids = [19,0,bound]
            self.assertTrue(reciprocal.settle(s,exits))


class ShownCopies(TestCase):
    def sample(self,p=1):
        me = 1-p
        menu = ("RunList",p,6,0,p)
        c = dict(player=p,number=1,zone=9,card=17,effect=11,state=1)
        link = dict(resolving=1,chain=[c],locked=[],activating=None,said=dict(text=59,mix=[]))
        shown = ({},{})
        shown[p][2+p] = 0
        rows = [["CardLockon",p,15,2,71],["CardLockon",me,15,2,92],
                ["CardLockon",p,271,2,71],["CardLockon",me,271,2,92]]
        ask = ["RunList",me,6,0]
        shown[me][2+me] = 0
        frame = dict(board=dict(my_player=me),window="RunList",subtype=6,
                     choices=[dict(api="list",args=[0],card_id=92,own_deck_candidate=True)],
                     selection=dict(min=1,max=1,count=1,multi=False,picked=[]))
        request = dict(ask=ask,end=2,said=[dict(frame=frame,row=0,facts=dict(deepcopy(link),ask=ask))])
        receipt = dict(ask=ask,end=4,said=[dict(frame=frame,facts=dict(log_at=2,log=rows[2:],ask=ask))])
        self.items = [[71,2+p,15],[71,4+p,15]]
        return Obj(me=me,him=p,cursor=2,waiting=menu,e=Obj(waiting=menu),next=0,
                   public=Obj(**link,shown={15:shown}),want=rows,asked=[request,receipt],
                   first=lambda x:x,card=lambda uid:71 if uid&1==p else 92,pile=lambda a,z:[2+a,4+a,6+a])

    def test_ordinal_not_the_menu_index_determines_repeated_copy(self):
        for p in (0,1):
            s = self.sample(p)
            self.assertEqual(reciprocal.displayed_copy(s,self.items),1)
            self.items.reverse()
            self.assertEqual(reciprocal.displayed_copy(s,self.items),0)
            s.want[2][2] = 15
            self.assertEqual(reciprocal.displayed_copy(s,self.items),1)

    def test_unanswered_or_conflicting_own_choice_is_not_evidence(self):
        s = self.sample()
        question,receipt = (q["said"][0] for q in s.asked)
        for obj,change in ((question,dict(row=None)),(question,dict(row=3)),
                           (receipt,dict(frame=dict(board=dict(my_player=1))))):
            with patch.dict(obj,change):
                self.assertIsNone(reciprocal.displayed_copy(s,self.items))
        for col,value in ((2,99<<8 | DECK),(4,85)):
            old,s.want[3][col] = s.want[3][col],value
            self.assertIsNone(reciprocal.displayed_copy(s,self.items))
            s.want[3][col] = old

    def test_no_choice_without_complete_unambiguous_evidence(self):
        for bad in ("second","gap","duplicate","unknown","unseen","chain","scope","name"):
            s = self.sample()
            if bad=="second":
                s.want[3][1] = 1
            elif bad=="gap":
                s.want[2][2] = 527
            elif bad=="duplicate":
                self.items.append(self.items[1])
            elif bad=="unknown":
                self.items.append([71,7,15])
            elif bad=="unseen":
                s.public.shown[15][1].clear()
            elif bad=="chain":
                s.public.chain[0]["card"] += 1
            elif bad=="scope":
                s.asked[1]["end"] -= 1
            else:
                s.want[2][4] += 1
            self.assertIsNone(reciprocal.displayed_copy(s,self.items),bad)
