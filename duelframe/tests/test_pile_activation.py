"""An activation chosen in a pile is already commanded at its option dialog."""

from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock

from duelframe.shadow import engine as d
from duelframe.live.player import Player, sends
from duelframe.shadow.shadow import Shadow


class PileActivation(TestCase):
    def prepare(self,zone=d.GRAVE,p=1):
        self.zone,self.p = zone,p
        self.items = [[809,5,zone,286,8,0],[809,9,zone,286,8,0]]
        def scalar(op,*args):
            if op == "DuelGetCardNum":
                return 2
            if op == "DuelGetCardUniqueID":
                return (5,9)[args[2]]
            if op == "DuelDlgGetSelectItemDefault":
                return int(args[0]==2)
            raise AssertionError(op)
        e = Mock(side_effect=scalar)
        e.list.return_value = dict(min=1,max=1,multi=0,items=self.items)
        e.card.return_value = 809
        e.dialog.return_value = dict(items=[[809,1],[66345,0],[428,1]])
        seat = self.seat = d.Seat.__new__(d.Seat)
        seat.me,seat.e,seat.seq,seat.told = p,e,39,58
        seat.events,seat.log,seat.placed = [],[],None
        seat.prompt = ("WaitInput",2,0,2)
        self.command = dict(api="command",args=[p,zone,0,3])
        self.pick = dict(api="list",args=[1],card_id=809,text_id=286,candidate_slot=[p,zone,1])
        seat.commanded = d.activation_uid(seat,"WaitInput",2,self.command)
        self.assertEqual(seat.commanded,0)
        seat.seq += 1
        seat.prompt = ("RunList",p,39,0)
        return seat

    def test_selected_slot_suppresses_only_its_own_cancel(self):
        for p in (0,1):
            for z in (d.GRAVE,d.EXTRA):
                s = self.prepare(z,p)
                s.commanded = d.activation_uid(s,"RunList",39,self.pick)
                self.assertEqual(s.commanded,9)
                self.assertTrue(s.from_pile)
                s.prompt = ("RunDialog",6,1,9)
                self.assertIsNone(s.earlier())
                s.prompt = ("RunDialog",6,1,5)
                self.assertEqual(s.earlier(),("RunDialog",3,d.UNUSED,5))
                self.assertEqual(d.activation_uid(s,"RunList",39,self.pick),0)

    def test_ignore_unrelated_or_outdated_list(self):
        for issue in ("owner","zone","slot","sequence","event","origin","name","text","stale uid",
                      "not activation","pass","view","kind","multi","missing","other"):
            with self.subTest(issue=issue):
                s = self.prepare()
                row,view,kind = self.pick,"RunList",39
                if issue == "owner": row["candidate_slot"][0] ^= 1
                if issue == "zone": row["candidate_slot"][1] = d.EXTRA
                if issue == "slot": row["candidate_slot"][2] = 0
                if issue == "sequence": s.seq += 1
                if issue == "event": s.told += 1
                if issue == "origin": self.items[1][2] = d.HAND
                if issue == "name": self.items[1][0] = 810
                if issue == "text": row["text_id"] += 1
                if issue == "stale uid": self.items[1][1] = 7
                if issue == "not activation":
                    d.activation_uid(s,"WaitInput",2,dict(api="command",args=[1,d.GRAVE,0,2]))
                if issue == "pass": row = dict(api="pass",args=[])
                if issue == "view": view = "WaitInput"
                if issue == "kind": kind = 6
                if issue == "multi": s.e.list.return_value["multi"] = 1
                if issue == "missing": del row["candidate_slot"]
                if issue == "other": row["args"]=[2]
                self.assertEqual(d.activation_uid(s,view,kind,row),0)
                self.assertFalse(s.from_pile)
                self.assertIsNone(s.pile_activation)

    def test_source_expires_before_a_subsequent_trigger(self):
        for issue in ("move","clock","prompt","new uid","new name"):
            with self.subTest(issue=issue):
                seat = self.prepare()
                seat.commanded = d.activation_uid(seat,"RunList",39,self.pick)
                seat.prompt = ("RunDialog",6,1,9)
                if issue == "move": seat.log.append(["CardMove",0,0,0,0])
                if issue == "clock": seat.told += 1
                if issue == "prompt": seat.seq += 1
                if issue == "new uid":
                    original = seat.e.side_effect
                    seat.e.side_effect = lambda op,*args: 5 if op=="DuelGetCardUniqueID" else original(op,*args)
                if issue == "new name": seat.e.card.return_value = 810
                self.assertEqual(seat.earlier(),("RunDialog",3,d.UNUSED,9))

    def submit(self,seat,rows,planned,actual,*,header=None):
        hand,follower = Mock(),SimpleNamespace(answer=Mock())
        player = Player(SimpleNamespace(me=seat.me,seat=seat,room=seat.e),follower,None,hand,Mock())
        prompt = seat.prompt
        kind = prompt[1] if prompt[0]=="WaitInput" else prompt[2]
        q = dict(frame=dict(choices=rows,subtype=kind))
        player.owed = [("answer",q,dict(row=planned))]
        player.pile = header
        hand.do.return_value = sends(prompt[0],kind,rows[actual])
        player.done(prompt,rows,[rows[planned]],sends(prompt[0],kind,rows[planned]))
        follower.answer.assert_called_once_with(q,row=actual)
        return player

    def test_player_uses_the_actual_copy_or_pass_after_the_pile_header(self):
        for selected in (0,1,2):
            s = self.prepare()
            s.pile_activation = None
            s.seq,s.prompt = 39,("WaitInput",2,0,2)
            player = self.submit(s,[self.command],0,0,header=9)
            self.assertEqual(s.pile_activation,(1,d.GRAVE,39,58))
            self.assertEqual(player.pile,9)
            s.seq,s.prompt = 40,("RunList",1,39,0)
            rows = [dict(self.pick,args=[0],candidate_slot=[1,d.GRAVE,0]),self.pick,dict(api="pass",args=[])]
            self.submit(s,rows,1,selected)
            self.assertEqual(s.commanded,(5,9,0)[selected])
            self.assertIsNone(s.pile_activation)
            s.prompt = ("RunDialog",6,1,5)
            self.assertEqual(s.earlier(),None if selected==0 else ("RunDialog",3,d.UNUSED,5))

    def test_changing_a_pile_command_clears_the_binding(self):
        s = self.prepare()
        s.prompt = ("WaitInput",2,0,2)
        player = self.submit(s,[self.command,dict(api="phase",args=[5])],0,1,header=9)
        self.assertIsNone(player.pile)
        self.assertIsNone(s.pile_activation)
        self.assertEqual(s.commanded,0)

    def test_archived_explicit_activation_prompt_keeps_its_own_reply(self):
        seat = self.prepare()
        seat.commanded = d.activation_uid(seat,"RunList",39,self.pick)
        seat.prompt = ("RunDialog",6,1,9)
        s = Shadow.__new__(Shadow)
        s.seat,s.next,s.cursor,s.room,s.sure = seat,0,58,True,False
        s.asked = [dict(end=58,ask=["RunDialog",3,d.UNUSED,9],said=[dict(facts={})])]
        self.assertEqual(s.reply((*seat.prompt,1),0),2)
        self.assertEqual(seat.prompt,("RunDialog",3,d.UNUSED,9))
        self.assertEqual(seat.unused(),None)
