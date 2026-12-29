"""Observe the client's automatic blind selection before asking a policy."""
from collections import Counter, deque
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import Mock, patch

from duelframe.live.clicks import Clicks, list_binding
from duelframe.live.direct import Direct
from duelframe.live.events import ROOM
from duelframe.live.packets import LIST, RESULT
from duelframe.live.player import Frames, Player
from duelframe.live.solo import exchange
from duelframe.shadow.engine import blind_count
from duelframe.regression import validate_answer
from duelframe.shadow.client import OutOfSync
from duelframe.windows import blind
from duelframe.windows.actuator import MasterDuelActuator
from duelframe.windows.il2cpp import OwnedRef
from duelframe.windows.reader import MasterDuelReader


class BlindReceipt(unittest.TestCase):
    def setUp(self):
        self.h = h = Clicks.__new__(Clicks)
        h.mode, h.room = ROOM, Obj(me=1)
        h.net = Mock(items=deque(),shown=False)
        h.counts, h.tend, h.say, h.patience = Counter(),Mock(),Mock(),2
        def ref(k,**fields):
            item = OwnedRef(None,k,0)
            item.fields = fields
            def read(key, default=None):
                if key in ("itemIds","itemUids","itemFrom","cardid","uniqueid"):
                    raise AssertionError("a blind list used an identity")
                return fields.get(key,default)
            item.try_get = read
            return item
        self.group = ref(10,_size=2)
        self.group.as_list = lambda count: [ref(20+i,dataindex=i,listIndexForEngine=1-i) for i in range(2)]
        self.panel = ref(11,m_Open=True,m_Opening=False,m_Closing=False,m_IsWaitInput=True,m_ListType=138,
                         m_SelectMinNum=1,m_SelectMaxNum=1,m_SelectedList=ref(19,_size=0),m_GroupedDataList=self.group)
        self.data = ref(12,listType=138,selMin=1,selMax=1,itemMax=2)
        h.a = Mock()
        h.a._get_live_roots.return_value = (None,ref(1,duelOver=False),ref(2,cardSelectionList=self.panel),None)
        h.a.reader._get_engine_work.return_value = (ref(13,currentListData=self.data),"")
        h.a._ctx.return_value.validate_snapshot.return_value = True
        self.buttons = {i:ref(30+i,_interactable=True) for i in range(2)}
        self.empty = ref(32,_interactable=True)
        self.replacement = ref(33,_interactable=True)
        h.a._read_list_item_table.return_value = self.buttons
        reader = MasterDuelReader.__new__(MasterDuelReader)
        h.prompt = Mock(return_value=reader._build_list_prompt(None,0,"",self.panel,self.data,1,{}))
        self.answer = ("answer",LIST,dict(multi=False,res=1))
        self.ask = ("RunList",1,138,0)
        rows = [dict(api="blind",args=[i],card_id=0,candidate_slot=None) for i in range(2)]
        self.shown = [["CardLockon",0,15 | i << 8,2,100+i] for i in range(2)]
        frame = dict(choices=rows,window="RunList",subtype=138,
                     selection=dict(min=1,max=1,count=2,multi=False,picked=[]))
        self.said = dict(seq=8,frame=frame,events=[dict(name="RunList")],
                         facts=dict(ask=list(self.ask),log=self.shown,log_at=3))
        self.seat = Obj(earlier=lambda:None,placed=None,prompt=self.ask,events=[],
                        request=Mock(return_value=self.said),scales=False)
        self.follower, self.policy = Mock(), Mock(return_value=0)
        self.player = Player(Obj(me=1,seat=self.seat,room=Mock()),
                             self.follower,Frames(self.policy),h,Mock())
        h.do = Mock(side_effect=AssertionError("duplicate delivery"))

    def test_an_actual_ordinal_belongs_to_the_shadow_and_preserves_reveals(self):
        for direct in (False,True):
            self.setUp()
            h = self.h
            if direct:
                adapter = Direct.__new__(Direct)
                adapter.hand, adapter.tend, adapter.seq = h,Mock(),12
                self.player.hand = adapter
            h.net.items.extend([self.answer,("packet",b"next",2)])
            self.player.question(*self.ask)
            self.policy.assert_not_called()
            h.do.assert_not_called()
            self.follower.question.assert_called_once_with(self.said)
            self.follower.answer.assert_called_once_with(self.said,row=1)
            self.assertEqual(self.player.changed,0)
            self.assertEqual(list(h.net.items),[("packet",b"next",2)])
            self.assertEqual(self.follower.journal.call_args.kwargs["receipt"]["actual"], self.answer[1:])
            self.assertEqual(h.counts["automatic blind"],1)
            self.player.frames.post(dict(facts=dict(log=[],log_at=5),events=[]))
            received = self.policy.call_args.args[0]
            self.assertEqual(received["facts"]["log"], self.shown)
            self.assertEqual(received["facts"]["log_at"],3)
            self.assertEqual(received["events"],self.said["events"])

    def test_one_local_pick_per_compulsory_blind_question_on_both_outputs(self):
        for direct in (False,True):
            self.setUp()
            h = self.h
            h.net.shown = True
            adapter = h
            if direct:
                adapter = Direct.__new__(Direct)
                adapter.hand,adapter.tend,adapter.seq = h,Mock(),12
                self.player.hand = adapter
            adapter.do = Mock(return_value=self.answer[1:])
            with patch("duelframe.live.player.randbelow",return_value=1) as rng:
                self.player.question(*self.ask)
            rng.assert_called_once_with(2)
            self.policy.assert_not_called()
            adapter.do.assert_called_once()
            self.assertEqual(adapter.do.call_args.args[2][0]["args"],[1])
            self.follower.answer.assert_called_once_with(self.said,row=1)
            self.assertFalse(self.player.changed)
            self.assertEqual(self.player.frames.log,self.shown)

    def test_an_issued_blind_command_still_requires_the_matching_receipt(self):
        self.h.net.shown = True
        self.h.do = Mock(return_value=self.answer[1:])
        with patch("duelframe.live.player.randbelow",return_value=0) as rng:
            self.player.question(*self.ask)
        rng.assert_called_once_with(2)
        self.assertEqual(self.player.changed,1)
        self.follower.answer.assert_called_once_with(self.said,row=1)
        self.policy.assert_not_called()

    def test_only_anonymous_mandatory_ordinals_are_local(self):
        frame = self.said["frame"]
        self.assertEqual(blind_count(frame),2)
        for changed in (dict(min=0),dict(max=2),dict(picked=[0]),dict(multi=True),dict(count=1)):
            self.assertEqual(blind_count(dict(frame,selection=dict(frame["selection"],**changed))),0)
        for changed in (dict(api="list"),dict(card_id=15),dict(candidate_slot=[0,15,0]),
                        dict(text_id=123),dict(args=[True]),dict(args=[0]),dict(own_deck_candidate=True)):
            first,second = frame["choices"]
            self.assertEqual(blind_count(dict(frame,choices=[first,dict(second,**changed)])),0)
        self.assertEqual(blind_count(dict(frame,subtype=39)),0)

    def test_both_driver_modes_use_the_seeded_answer_stream_only_for_blind_ordinals(self):
        from tools.mf_runtime_md_engine import client_pick
        rng = Mock()
        rng.randrange.return_value = 1
        frame = self.said["frame"]
        self.assertEqual(client_pick(frame,rng),["blind",[1]])
        optional = dict(frame,selection=dict(frame["selection"],min=0))
        self.assertIsNone(client_pick(optional,rng))
        self.assertIsNone(client_pick(dict(frame,subtype=6),rng))
        rng.randrange.assert_called_once_with(2)

    def test_failed_or_unseen_ordinal_never_reaches_the_shadow_as_an_answer(self):
        for invalid in (None,(),(RESULT,[1]),(LIST,dict(multi=False,res=True)),
                        (LIST,dict(multi=False,res=2)),(LIST,dict(multi=True,res=[0]))):
            self.setUp()
            self.h.net.shown = True
            self.h.do = Mock(return_value=invalid)
            with self.assertRaises(OutOfSync):
                self.player.question(*self.ask)
            self.follower.answer.assert_not_called()
            self.policy.assert_not_called()

    def test_only_unarmed_in_range_blind_receipts_can_be_replayed(self):
        row = dict(self.said,seat=1,armed=False,copies=["blind",[1]])
        row["frame"]["board"] = dict(my_player=1)
        validate_answer(row)
        only = dict(row["frame"],choices=row["frame"]["choices"][:1],
                    selection=dict(row["frame"]["selection"],count=1))
        validate_answer(dict(row,frame=only,copies=["blind",[0]]))
        only["choices"] = [dict(only["choices"][0],card_id=42)]
        with self.assertRaises(ValueError):
            validate_answer(dict(row,frame=only,copies=["blind",[0]]))
        for change in (dict(armed=True),dict(copies=["blind",[True]]),dict(copies=["blind",[2]]),
                       dict(copies=["blind",[]]),dict(facts=dict(ask=["RunList",0,138,0]))):
            with self.assertRaises(ValueError):
                validate_answer(dict(row,**change))

    def test_a_malformed_solo_receipt_cannot_confirm_the_local_answer(self):
        for change in (dict(name="Picked"),dict(choice=True),dict(request=True),dict(choice=0)):
            frame = dict(self.said["frame"],board=dict(my_player=1))
            event = dict(dict(name="Submitted",request=1,choice=1),**change)
            link, hand, shadow = Mock(), Mock(), Mock()
            hand.room.me = 1
            shadow.observe.side_effect = lambda s,local:s
            link.read.side_effect = [dict(self.said,duel="D",seq=1,armed=True,frame=frame),
                                     dict(duel="D",seq=2,armed=False,frame=frame,events=[event])]
            with patch("duelframe.live.solo.Remote") as service, patch("duelframe.live.solo.randbelow",return_value=1):
                service.return_value.return_value = None
                with self.assertRaises(OutOfSync):
                    exchange(link,hand,Mock(),Mock(),"engine",Mock(),shadow)
            shadow.confirm.assert_not_called()

    def test_solo_forwards_the_display_without_requesting_a_decision(self):
        frame = dict(self.said["frame"],board=dict(my_player=1))
        first = dict(self.said,duel="D",seq=1,armed=True,frame=frame)
        final = dict(duel="D",seq=2,armed=False,frame=dict(board=frame["board"],choices=[]),
                     events=[dict(name="Submitted",request=1,choice=1),dict(name="Outcome",result="Win",finish=1),
                             dict(name="Detached")])
        link, h = Mock(),Mock()
        h.room.me = 1
        h.counts = Counter()
        link.read.side_effect = [first,final]
        with patch("duelframe.live.solo.Remote") as service, patch("duelframe.live.solo.randbelow",return_value=1) as rng:
            remote = service.return_value
            remote.return_value = None
            exchange(link,h,Mock(),Mock(),"engine",Mock())
        rng.assert_called_once_with(2)
        self.assertEqual(link.send.call_args_list[0].args[1]["index"],1)
        visible,end = [call.args[0] for call in remote.call_args_list]
        self.assertFalse(visible["armed"])
        self.assertFalse(visible["frame"]["choices"])
        self.assertEqual(visible["facts"]["log"],self.shown)
        self.assertEqual([x["name"] for x in end["events"]],["Outcome","Detached"])

    def test_an_interactive_list_stays_interactive_until_a_receipt_arrives(self):
        self.h.net.shown = True
        self.assertIsNone(self.h.blind_reply(2))
        self.h.prompt.side_effect = lambda:self.h.net.items.append(self.answer) or self.h.prompt.return_value
        self.assertEqual(self.h.blind_reply(2),self.answer[1:])

    def test_an_inactive_or_partial_panel_waits_for_the_actual_reply(self):
        for reason in ("count","closing","ticks","stale","hidden","disabled","missing","action",
                       "engine","slot","hidden index","different group","corrupt"):
            self.setUp()
            h = self.h
            h.net.shown = True
            p = h.prompt.return_value
            self.assertTrue(blind.ready(h.a,p,2))
            self.assertTrue(all(not o.cid and not o.uid for o in p.options))
            if reason=="count": p.raw_data["total_items"] = 3
            if reason=="closing": self.panel.fields["m_Closing"] = True
            if reason=="ticks": self.panel.fields["m_SelectedList"].fields["_size"] = 1
            if reason=="stale": self.panel.fields["m_IsWaitInput"] = False
            if reason=="hidden": self.panel.fields["m_Open"] = False
            if reason=="disabled": self.buttons[0].fields["_interactable"] = False
            if reason=="missing": del self.buttons[0]
            if reason=="action": p.options[0].action_type = "dialog"
            if reason=="engine": p.options[0].meta["eng_idx"] = 0
            if reason=="slot": p.options[0].meta["ui_idx"] = 1
            if reason=="hidden index": self.group.as_list = lambda n:[None,None]
            if reason=="different group": self.group.a += 1
            if reason=="corrupt": h.a._ctx.return_value.validate_snapshot.return_value = False
            def receive(wait=0):
                if wait: h.net.items.append(self.answer)
            h.net.pump.side_effect = receive
            self.assertEqual(h.blind_reply(2),self.answer[1:],reason)
            h.do.assert_not_called()

    def test_checked_slot_stays_bound_through_confirmation_without_a_second_request(self):
        self.panel.fields["m_UseDecideButton"] = True
        ticks = self.panel.fields["m_SelectedList"]
        ticks.as_list = lambda size:[1][:size]
        p = self.h.prompt.return_value
        initial = list_binding(p,self.panel,self.data)
        ticks.fields["_size"] = 1
        reader = MasterDuelReader.__new__(MasterDuelReader)
        current = reader._build_list_prompt(None,0,"",self.panel,self.data,1,{})
        self.assertEqual(current.signature,p.signature)
        bound = list_binding(current,self.panel,self.data)
        self.assertEqual(bound,(*initial[:2],(1,),*initial[3:]))
        self.assertFalse(blind.ready(self.h.a,current,2))
        ticks.as_list = lambda size:[2]
        self.assertIsNone(blind.slots(self.panel,self.data))

    def test_an_unmatched_blind_panel_never_reads_any_card_fields(self):
        reader = MasterDuelReader.__new__(MasterDuelReader)
        for panel,typ in ((14,None),(138,5),(138,None),(6,138),(None,14)):
            self.panel.fields["m_ListType"] = panel
            self.data.fields["listType"] = typ
            p = reader._build_list_prompt(None,0,"",self.panel,self.data,1,{})
            self.assertEqual(p.list_type,"BlindSelect")
            self.assertEqual(p.options,[])
            self.assertIsNone(p.raw_data["blind_source"])

    def test_revalidate_the_blind_group_on_delivery(self):
        h = self.h
        p = h.prompt.return_value
        h.net.shown = True
        row = self.said["frame"]["choices"][1]
        self.assertIsNone(h.move(p,self.ask,[row]))
        self.assertIsNone(h.blind_reply(2))
        self.assertEqual(h.move(p,self.ask,[row]),dict(indices=[0]))
        p.list_type = "Selectable"
        self.assertIsNone(h.move(p,self.ask,[row]))
        p.list_type = "BlindSelect"
        self.group.a += 1
        self.assertIsNone(h.move(p,self.ask,[row]))
        reader = MasterDuelReader.__new__(MasterDuelReader)
        changed = reader._build_list_prompt(None,0,"",self.panel,self.data,1,{})
        self.assertIsNone(h.move(changed,self.ask,[row]))
        self.group.a -= 1
        h.net.items.append(self.answer)
        self.assertIsNone(h.move(p,self.ask,[row]))
        self.assertEqual(list(h.net.items),[self.answer])

    def test_optional_blind_choices_bind_the_panel_without_accepting_an_early_receipt(self):
        h = self.h
        self.panel.fields["m_SelectMinNum"] = self.data.fields["selMin"] = 0
        self.panel.fields.update(m_Cancable=True,m_CloseButton=self.empty)
        reader = MasterDuelReader.__new__(MasterDuelReader)
        p = reader._build_list_prompt(None,0,"",self.panel,self.data,1,{})
        self.assertTrue(p.cancelable)
        self.assertEqual((p.min_select,p.max_select),(0,1))
        h.net.shown = True
        h.prompt.return_value = p
        frame = self.said["frame"]
        frame["selection"]["min"] = 0
        frame["choices"].append(dict(api="pass",args=[],card_id=0))
        h.do = Mock(return_value=(LIST,dict(multi=False,res=0)))
        self.player.question(*self.ask)
        self.policy.assert_called_once()
        h.do.assert_called_once()
        self.assertEqual(h.move(p,self.ask,[frame["choices"][0]]),dict(indices=[1]))
        self.assertEqual(h.move(p,self.ask,[frame["choices"][2]]),dict(cancel=True))
        self.panel.fields["m_CloseButton"] = None
        self.assertIsNone(h.move(p,self.ask,[frame["choices"][2]]))
        self.panel.fields.update(m_Cancable=False,m_UseDecideButton=True,m_DecideButton=self.empty)
        p = h.prompt.return_value = reader._build_list_prompt(None,0,"",self.panel,self.data,1,{})
        self.assertFalse(p.cancelable)
        self.assertIsNone(h.move(p,self.ask,[frame["choices"][2]]))
        self.assertIsNone(h.blind_reply(2,(0,1)))
        self.assertEqual(h.move(p,self.ask,[frame["choices"][2]]),dict(indices=[]))
        self.panel.fields["m_SelectMinNum"] = 1
        self.assertIsNone(h.move(p,self.ask,[frame["choices"][2]]))
        h.net.items.append(self.answer)
        with self.assertRaises(OutOfSync):
            h.blind_reply(2,(0,1))
        self.assertEqual(list(h.net.items),[self.answer])

    def test_only_a_verified_optional_button_may_be_pressed(self):
        for cancel in (True,False):
            self.setUp()
            self.panel.fields["m_SelectMinNum"] = self.data.fields["selMin"] = 0
            self.panel.fields.update(m_Cancable=cancel,m_UseDecideButton=not cancel)
            reader = MasterDuelReader.__new__(MasterDuelReader)
            actor = self.h.a
            p = reader._build_list_prompt(None,0,"",self.panel,self.data,1,{})
            key = "m_CloseButton" if cancel else "m_DecideButton"
            def send():
                return MasterDuelActuator._exec_select_list(actor,1,p,[],cancel,[])
            self.assertFalse(send()[0])
            actor._right_click_cancel.assert_not_called()
            actor._click_button.assert_not_called()
            self.panel.fields[key] = self.buttons[0]
            self.assertFalse(send()[0])
            self.panel.fields[key] = self.empty
            def act(hwnd,btn,label,steps,**kwargs):
                self.assertIs(btn,self.empty)
                self.assertEqual(label,"ListClose" if cancel else "ListDecide(0)")
                kwargs["check"]()
                self.panel.fields[key] = self.replacement
                with self.assertRaises(RuntimeError):
                    kwargs["check"]()
                return True,""
            actor._click_button.side_effect = act
            self.assertTrue(send()[0])
            actor._right_click_cancel.assert_not_called()

    def test_last_blind_receipt_keeps_the_public_display_for_the_terminal_packet(self):
        self.h.net.items.append(self.answer)
        self.player.question(*self.ask)
        self.player.t.terminal = lambda:dict(log_at=5,log=[["CardLockon",1,16,0,0]],pile_refs=[[5,2]])
        self.seat.request.return_value = dict(facts=None,events=[])
        self.player.end(2,1)
        self.policy.assert_called_once()
        closing = self.policy.call_args.args[0]["closing"]
        self.assertEqual(closing, dict(log_at=3,log=[*self.shown,["CardLockon",1,16,0,0]],pile_refs=[[5,2]]))

    def test_an_unrelated_panel_or_absent_ordinal_never_supplies_an_index(self):
        h = self.h
        h.net.shown = True
        h.prompt.return_value.list_type = "Selectable"
        def after_display(wait=0):
            if wait:
                h.net.items.append(self.answer)
        h.net.pump.side_effect = after_display
        self.assertEqual(h.blind_reply(2),self.answer[1:])
        for invalid in (("packet",b"",1),("answer",RESULT,[1]),("answer",LIST,dict(multi=True,res=[1])),
                        ("answer",LIST,dict(multi=False,res=True)),("answer",LIST,dict(multi=False,res=2))):
            h.net.items = deque([invalid])
            with self.assertRaises(OutOfSync):
                self.player.question(*self.ask)
            self.assertEqual(list(h.net.items),[invalid])
        self.policy.assert_not_called()
        h.do.assert_not_called()
