"""An orphan second link must have one verified, local predecessor."""
from contextlib import nullcontext
import unittest
from collections import Counter
from types import SimpleNamespace
from unittest.mock import Mock, patch

from duelframe.live.clicks import Clicks
from duelframe.live.events import ROOM
from duelframe.live.packets import EFFECT
from duelframe.live.player import Player, sends
from duelframe.live.table import Seat, Table
from duelframe.shadow import engine as d
from duelframe.shadow.client import OutOfSync, Process
from duelframe.shadow.trigger import projected, submitted


class Visible:
    def __init__(self, p):
        self.p = p
        self.locations = {(p, 2, 0): 31, (1-p, 8, 0): 45}
        self.fronts = {31, 45}

    def card(self, uid):
        return {31: 321, 32: 321, 45: 654}.get(uid, 0)

    def at(self, *slot):
        return self.locations.get(slot, 0)

    def __call__(self, name, *args):
        if name == "DuelGetCardUniqueID":
            return self.at(*args)
        if name == "DuelGetCardFace":
            return int(self.at(*args) in self.fronts)
        return {"DuelWhichTurnNow":self.p, "DuelGetTurnNum":3, "DuelGetCurrentPhase":2}[name]


def setup(p=0):
    display = Mock()
    t = Table("test", display=display)
    t.me, t.room = p, Visible(p)
    t.public = d.Public(t.room)
    t.seat = Seat(t.room,t.public,p,"test")
    t.seat.told = 12
    t.seat.shown.add(321)
    address = 16388+p
    counts = [[0]*18 for _ in range(2)]
    counts[p][2] = 1
    counts[1-p][8] = 1
    card = dict(player=p,locate=2,index=0,face_up=True,card_id=321)
    back = dict(player=1-p,locate=8,index=0,face_up=False,card_id=0)
    board = dict(my_player=p,turn=3,phase=2,turn_player=p,counts=counts,cards=[card,back])
    choices = [dict(api="list",args=[0],card_id=321,text_id=13<<16|321,candidate_slot=[p,2,0]),
               dict(api="pass",args=[],card_id=0,text_id=0)]
    frame = dict(board=board,window="RunList",subtype=39,choices=choices,
                 selection=dict(min=1,max=1,count=1,multi=False,picked=[]))
    facts = dict(chain=[],locked=[],activating=None,resolving=None,said=dict(text=403,mix=[]),
                 log_at=9,ask=["RunList",p,39,0],
                 log=[["CardMove",2<<16,p|d.HAND<<1,address,321],
                      ["RunSummon",address,0,0,321],["CutinSuccess",p,0,0,321]])
    return t, dict(seq=8,frame=frame,facts=facts)


def reply(t, number=2):
    r = 1-t.me
    t.happen("CardFlipTurn", 16400+r, 1, 0, t.me)
    t.happen("CardHappen", 16400+r, 654, 8<<16|45, t.me)
    t.happen("CardLockon", t.me, 2, 0, t.me)
    t.happen("ChainSet", 257*r, 8, 45<<16|number, t.me)


class TriggerProof(unittest.TestCase):
    def test_confirmed_or_advanced_single_trigger_and_subsequent_disable(self):
        for p in (0,1):
            for advanced in (True,False):
                with self.subTest(p=p,advanced=advanced):
                    t, q = setup(p)
                    rows = q["frame"]["choices"]
                    proof = [["CardHappen",16388+p,321,14<<16,321],["ChainSet",p*257,2,1,321]]
                    verify = Mock(return_value=proof)
                    follower = SimpleNamespace(answer=Mock(),trigger=verify)
                    expected = sends("RunList",39,rows[0])
                    hand = SimpleNamespace(do=Mock(return_value=() if advanced else expected),
                                           delivered_row=rows[0] if advanced else None)
                    player = Player(t,follower,None,hand,Mock())
                    player.owed = [("answer",q,dict(row=0))]
                    player.done(("RunList",p,39,0),rows,[rows[0]],expected)
                    follower.answer.assert_called_once_with(q,row=0)
                    verify.assert_not_called()
                    self.assertIsNotNone(t.first_link)
                    reply(t)
                    verify.assert_called_once_with(8)
                    self.assertIsNone(t.first_link)
                    self.assertEqual(t.transport["restored_first_links"],1)
                    self.assertEqual(t.seat.log[:2],proof)
                    self.assertEqual([x["number"] for x in t.public.chain],[1,2])
                    self.assertEqual([x["card"] for x in t.public.happened],[321,654])
                    self.assertEqual([e["name"] for e in t.seat.events],
                                     ["CardHappen","ChainSet","CardFlipTurn","CardHappen","ChainSet"])
                    self.assertEqual(t.display.call_count,6)
                    self.assertEqual([a.args[0][3] for a in t.display.call_args_list
                                      if a.args[0][0]=="ChainSet"],[1,2])
                    t.happen("ChainEnd",257*(1-p),8,45<<16|2,p)
                    t.happen("ChainRun",257*p,2,31<<16|1,p)
                    t.happen("CardDisable",0,0,31,p)
                    self.assertEqual(t.seat.log[-1],["CardDisable",0,0,1,321])
                    t.happen("ChainEnd",257*p,2,31<<16|1,p)
                    self.assertEqual(t.public.chain,[])

    def test_advance_before_click_and_an_earlier_delivery_are_not_proof(self):
        t, q = setup()
        rows = q["frame"]["choices"]
        want = sends("RunList",39,rows[0])
        for delivered in (None,rows[0].copy()):
            hand = SimpleNamespace(do=Mock(return_value=()),delivered_row=delivered)
            player = Player(t,Mock(),None,hand,Mock())
            player.owed = [("answer",q,dict(row=0))]
            player.done(("RunList",0,39,0),rows,[rows[0]],want)
            self.assertIsNone(t.first_link)
        # A packet queued before the first click resets even an identical row.
        hand = Clicks.__new__(Clicks)
        hand.delivered_row = rows[0]
        hand.answer = Mock(return_value=())
        hand.counts = {"answered unseen":0}
        self.assertEqual(hand.do(("RunList",0,39,0),rows,[rows[0]],want),())
        self.assertIsNone(hand.delivered_row)

    def test_reply_must_have_been_face_down_on_the_public_board(self):
        for key, value in (("index",1),("face_up",True),("card_id",654),("player",0),("locate",7)):
            t,q = setup()
            q["frame"]["board"]["cards"][1][key] = value
            self.assertIsNone(submitted(q,0,0))
        t,q = setup()
        board = q["frame"]["board"]
        board["counts"][1][7] = 1
        board["cards"][1]["locate"] = 7
        verify = Mock()
        t.remember_trigger(q,0,verify)
        reply(t)
        verify.assert_not_called()
        self.assertEqual([x["number"] for x in t.public.chain],[2])

    def test_clicked_list_confirmation_requires_exact_instance_and_control(self):
        for mismatch in (None,"uid","button","zone","seat","slot","source","binding","index"):
            with self.subTest(mismatch=mismatch):
                t, q = setup()
                t.room.me = 0
                t.room.names = {"itemUids":[32 if mismatch=="source" else 31]}
                rows = q["frame"]["choices"]
                option = SimpleNamespace(index=0,uid=32 if mismatch=="uid" else 31,cid=321,
                                         pos_id=3 if mismatch=="zone" else 2,label="monster",
                                         meta={"is_mine":mismatch!="seat","eng_idx":1 if mismatch=="index" else 0,
                                               "field_at":(0,3,0) if mismatch=="slot" else (0,2,0)})
                binding = (2,3,(),((0,0,0,option.uid,321,option.meta["field_at"]),),"public trigger")
                panel = SimpleNamespace(kind="SELECT_LIST",signature="public trigger",options=[option],
                                        min_select=1,max_select=1,cancelable=True,list_type="Selectable",
                                        raw_data={"list_binding":binding if mismatch!="binding" else None},
                                        act_type=0,dialog_type="")
                hand = Clicks.__new__(Clicks)
                hand.room,hand.net,hand.mode = t.room,SimpleNamespace(shown=True,pump=Mock()),ROOM
                hand.simulation,hand.patience,hand.counts = None,10,Counter()
                hand.answer = Mock(side_effect=[None,None,()] if mismatch is None else [None,()])
                hand.tend,hand.ours,hand.say = Mock(),Mock(),Mock()
                hand.prompt = Mock(side_effect=[panel,SimpleNamespace(**dict(vars(panel),signature="ticked"))])
                hand.advanced,hand.agree = Mock(return_value=False),Mock(return_value=False)
                def execute(prompt,move):
                    hand.confirmed_list_click = mismatch!="button"
                    return SimpleNamespace(ok=True,message="",chosen_label="",steps=[])
                hand.execute = Mock(side_effect=execute)
                hand.do(("RunList",0,39,0),rows,[rows[0]],sends("RunList",39,rows[0]))
                hand.execute.assert_called_once()
                self.assertIs(hand.delivered_row,rows[0] if mismatch is None else None)

    def test_projection_restores_list_cache_and_question_even_if_rejected(self):
        for outcome in ("confirmed","intervening","failure"):
            for prior in (True,False):
                t,q = setup()
                q["row"] = 0
                e = Mock(return_value=1)
                e.waiting = ("RunList",0,39,0,0)
                s = SimpleNamespace(me=0,him=1,e=e,adrift=False,want=[None]*12,cursor=12,
                                    isolated=nullcontext,follow=Mock(),apart=Mock(return_value={}),
                                    public=t.public,force=Mock(),uid=Mock(return_value=12),card=Mock(return_value=321))
                original = object()
                if prior:
                    s.said = s.lists = original
                def answer(_):
                    s.said,s.lists = {},[]
                    return []
                s.answer = answer
                def advance(engine, calls, events):
                    if not calls:
                        notice = ("RunDialog",2,1,12)
                        engine.waiting = (*notice,0)
                        events.extend([("CutinActivate",0,12,14<<16|4),("CardHappen",16388,321,14<<16|12),notice])
                        return notice
                    if outcome == "failure":
                        raise ValueError("no response")
                    prompt = ("RunDialog",4,1,3)
                    engine.waiting = (*prompt,1)
                    if outcome == "intervening":
                        events.append(("CardMove",1,2,3))
                    events.extend([("CardUpdate",0,0,0),("ChainSet",0,2,12<<16|1),prompt])
                    return prompt
                f = SimpleNamespace(last=q,shadow=s,pending=False)
                with patch.object(d,"aside",return_value=nullcontext()),patch.object(d,"after",side_effect=advance):
                    if outcome == "failure":
                        with self.assertRaises(ValueError):
                            projected(f,8)
                    else:
                        self.assertEqual(projected(f,8), submitted(q,0,0).rows() if outcome == "confirmed" else None)
                for key in ("said","lists"):
                    if prior:
                        self.assertIs(getattr(s,key),original)
                    else:
                        self.assertFalse(hasattr(s,key))

    def test_hold_only_the_unconfirmed_reply_events(self):
        t, q = setup()
        t.remember_trigger(q,0,Mock())
        t.happen("CardFlipTurn",16401,1,0,0)
        t.seat.request = Mock(return_value={"seq":9})
        cpu = (d.VIEWS.index("CpuThinking"),0,0,0)
        self.assertEqual(list(t.take(EFFECT,cpu,None)),[])
        t.seat.request.assert_not_called()
        list(t.ask("RunDialog",4,1,0,0))
        self.assertIsNone(t.first_link)
        self.assertEqual(list(t.take(EFFECT,cpu,None)),[("tell",{"seq":9})])

    def test_no_pass_extra_choice_changed_instance_or_wrong_link(self):
        t, q = setup()
        self.assertIsNone(submitted(q,0,1))
        self.assertIsNone(submitted(q,0,False))
        self.assertIsNone(submitted(q,1,0))
        q["frame"]["choices"].append(dict(api="list"))
        self.assertIsNone(submitted(q,0,0))
        for conflict in ("instance","face","link","offset","receipt","turn","phase","actual","payment","notice"):
            with self.subTest(conflict=conflict):
                t, q = setup()
                check = Mock(return_value=submitted(q,0,0).rows())
                t.remember_trigger(q,0,check)
                if conflict=="instance":
                    t.room.locations[0,2,0] = 32
                    t.room.fronts.add(32)
                if conflict=="face":
                    t.room.fronts.remove(45)
                if conflict=="offset":
                    t.seat.told += 1
                if conflict=="turn":
                    t.room.p = 1
                if conflict=="phase":
                    selected, uid, verify = t.first_link
                    t.first_link = selected._replace(phase=4),uid,verify
                if conflict=="notice":
                    t.seat.events.append(dict(name="MissedEffect",card_id=321,entry=7,log_at=t.seat.told))
                if conflict=="receipt":
                    check.return_value[0][3] += 1<<16
                if conflict=="actual":
                    t.happen("CardHappen",16388,321,14<<16|31,0)
                    t.happen("ChainSet",0,2,31<<16|1,0)
                if conflict=="payment":
                    t.seat.log.append(["CardMove",0,26,32,0])
                reply(t,1 if conflict=="link" else 2)
                self.assertEqual(t.transport["restored_first_links"],0)
                self.assertEqual(check.call_count,int(conflict=="receipt"))
                self.assertIsNone(t.first_link)

    def test_projection_only_after_last_committed_question(self):
        proc = Process.__new__(Process)
        proc.finished,proc.pending,proc.last = False,8,7
        proc._exchange = Mock(return_value={"seq":7,"rows":None})
        with self.assertRaises(OutOfSync):
            proc.trigger(7)
        proc.pending = None
        with self.assertRaises(OutOfSync):
            proc.trigger(8)
        self.assertIsNone(proc.trigger(7))
        proc._exchange.assert_called_once_with("trigger",seq=7)
