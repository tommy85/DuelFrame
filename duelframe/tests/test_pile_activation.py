"""An activation chosen in a pile is already commanded at its option dialog."""

from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock

from duelframe.cards import name_catalogue
from duelframe.shadow import engine as d
from duelframe.live.player import Player, sends
from duelframe.shadow.shadow import Shadow
from duelframe.shadow.client import OutOfSync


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

    def opening(self):
        seat = self.prepare()
        rows = [dict(self.pick,args=[0],candidate_slot=[1,d.GRAVE,0]), self.pick,
                dict(api="pass",args=[],text_id=0)]
        for i in range(2):
            self.items[i][3] = rows[i]["text_id"] = 0
        seat.copies = None
        seat.request = Mock(return_value=dict(seq=40,frame=dict(window="RunList",subtype=39,choices=rows)))
        hand,frames = Mock(),Mock()
        follower = SimpleNamespace(answer=Mock(),question=Mock())
        hand.do.side_effect = lambda ask,rows,plan,want:want
        player = Player(SimpleNamespace(me=1,seat=seat,room=seat.e),follower,frames,hand,Mock())
        player.pile = 9
        player.pile_source = (1,d.GRAVE,1),809
        player.opens = [809,66345,d.UNUSED]
        return player,seat

    def test_pile_selection_precedes_the_predicted_effect_menu(self):
        for second,unforeseen in ((66345,0),(66346,1)):
            player,seat = self.opening()
            player.question(*seat.prompt)
            self.assertEqual((player.changed,player.unforeseen),(0,0))
            self.assertEqual(player.opens,[809,66345,d.UNUSED])
            self.assertEqual(seat.commanded,9)
            self.assertIsNone(player.pile)
            player.frames.post.assert_not_called()
            player.follower.answer.assert_called_once_with(seat.request.return_value,row=1)
            seat.prompt = ("RunDialog",6,1,9)
            rows = [dict(api="dialog",args=[i],text_id=t) for i,t in enumerate((809,second))]
            seat.request.return_value = dict(seq=41,frame=dict(window="RunDialog",subtype=6,choices=rows))
            player.ask = Mock(return_value=rows[1])
            player.question(*seat.prompt)
            self.assertEqual(player.unforeseen,unforeseen)
            self.assertIsNone(player.opens)

    def test_a_single_effect_label_on_a_different_card_keeps_the_prediction(self):
        alt,original = next(iter(name_catalogue().md_artworks.items()))
        for other,chosen in ((810,809),(809,809),(alt,original),(original,alt)):
            with self.subTest(other=other,chosen=chosen):
                player,seat = self.opening()
                rows = seat.request.return_value["frame"]["choices"]
                seat.e.card.side_effect = {5:other,9:chosen}.__getitem__
                base = name_catalogue().original_id(other)
                rows[0].update(card_id=other,text_id=base + (10 << 16))
                self.items[0][0],self.items[0][3] = base,rows[0]["text_id"]
                self.pick["card_id"] = chosen
                self.items[1][0] = name_catalogue().original_id(chosen)
                player.pile_source = (1,d.GRAVE,1),chosen
                player.opens = [chosen + (11 << 16),d.UNUSED]
                player.question(*seat.prompt)
                self.assertEqual(seat.commanded,9)
                self.assertEqual(player.opens,[chosen + (11 << 16),d.UNUSED])
                player.follower.answer.assert_called_once_with(seat.request.return_value,row=1)
                player.frames.post.assert_not_called()

    def test_other_pile_rows_must_describe_distinct_present_instances(self):
        for change in ("stale","text","wrong label","slot","origin","index","absent","pass",
                       "duplicate uid","labeled target","explicit art","old art"):
            with self.subTest(change=change):
                player,seat = self.opening()
                rows = seat.request.return_value["frame"]["choices"]
                rows[0]["text_id"] = self.items[0][3] = 809 + (10 << 16)
                if change == "stale": self.items[0][1] = 4
                if change == "text": self.items[0][3] += 1
                if change == "wrong label": self.items[0][3] = rows[0]["text_id"] = 810 + (10 << 16)
                if change == "slot": rows[0]["candidate_slot"][2] = 2
                if change == "origin": self.items[0][2] = d.HAND
                if change == "index": rows[0]["args"] = [1]
                if change == "absent": del rows[0]
                if change == "pass": rows[-1]["args"] = [0]
                if change == "duplicate uid":
                    rows[0] = dict(self.pick,args=[0])
                    self.items[0] = self.items[1][:]
                if change == "labeled target":
                    self.items[0][3] = rows[0]["text_id"] = 0
                    self.items[1][3] = self.pick["text_id"] = 809
                if change in ("explicit art","old art"):
                    alt,base = next(iter(name_catalogue().md_artworks.items()))
                    self.items[0][0] = alt if change == "explicit art" else base
                    rows[0]["card_id"] = base if change == "explicit art" else alt
                    rows[0]["text_id"] = self.items[0][3] = base + (10 << 16)
                    seat.e.card.side_effect = {5:base,9:809}.__getitem__
                with self.assertRaisesRegex(OutOfSync,"activation source"):
                    player.question(*seat.prompt)
                player.hand.do.assert_not_called()
                player.follower.answer.assert_not_called()

    def test_first_command_binds_print_and_zero_based_pile_location(self):
        player,seat = self.opening()
        menu = seat.request.return_value
        seat.prompt = ("WaitInput",2,0,2)
        seat.seq,seat.pile_activation = 39,None
        player.pile = player.pile_source = player.opens = None
        command = dict(api="command",args=[1,d.GRAVE,2,3],card_id=809,text_id=0)
        seat.request.return_value = dict(seq=39,frame=dict(window="WaitInput",subtype=2,
                                          choices=[dict(self.command,card_id=0,text_id=0),command]))
        def choose(said,first):
            player.owed.append(("answer",said,dict(row=1)))
            player.opens = [809,66345,d.UNUSED]
            return command
        player.ask = choose
        player.question(*seat.prompt)
        self.assertEqual(player.pile_source,((1,d.GRAVE,1),809))
        self.assertEqual(player.pile,9)
        self.assertEqual(seat.pile_activation,(1,d.GRAVE,39,58))
        seat.seq,seat.prompt = 40,("RunList",1,39,0)
        seat.request.return_value = menu
        player.question(*seat.prompt)
        self.assertEqual((player.changed,player.unforeseen),(0,0))
        self.assertEqual(seat.commanded,9)
        self.assertIsNone(player.pile_source)

    def test_stale_or_replaced_pile_row_fails_before_dispatch(self):
        for change in ("slot","time","text","missing","duplicate","lines","old name","old slot"):
            player,seat = self.opening()
            if change == "slot": self.pick["candidate_slot"][2] = 0
            if change == "time": seat.seq += 1
            if change == "text": self.pick["text_id"] += 1
            if change == "missing": seat.pile_activation = None
            if change == "duplicate": seat.request.return_value["frame"]["choices"].append(dict(self.pick))
            if change == "lines":
                for i,text in enumerate((809,66345)):
                    self.items[i][3] = seat.request.return_value["frame"]["choices"][i]["text_id"] = text
            if change == "old name": player.pile_source = (1,d.GRAVE,1),907
            if change == "old slot": player.pile_source = (1,d.GRAVE,0),809
            with self.assertRaisesRegex(OutOfSync,"activation source"):
                player.question(*seat.prompt)
            player.hand.do.assert_not_called()
            player.follower.answer.assert_not_called()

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
