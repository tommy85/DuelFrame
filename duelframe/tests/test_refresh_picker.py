"""A CardUpdate can arrive between list publication and the first pick."""
from collections import deque
from types import SimpleNamespace
import struct
import unittest
from unittest.mock import Mock, patch

from duelframe.live.clicks import CheckedInput, Clicks
from duelframe.live.focus import Suspended
from duelframe.live.events import ROOM
from duelframe.live.packets import CLOCK, EFFECT, LIST, RESULT
from duelframe.live.press import binary_dialog, compact_choices, confirm_selection, pending_choices, list_control, state


class Ref:
    def __init__(self,address,**fields):
        self.a,self.fields = address,fields

    def try_get(self,k,default=None):
        return self.fields.get(k,default)

    def try_any(self,*keys,default=None):
        return next((self.fields[k] for k in keys if k in self.fields),default)

    def as_array(self,n):
        return self.fields["v"][:n]

    def as_list(self,n):
        return self.as_array(n)


class UpdatedSelection(unittest.TestCase):
    def setUp(self):
        self.ids,self.cards = [21,23,25],[41,42,41]
        self.names = dict(listType=7,selMin=1,selMax=1,itemMax=3,itemUids=list(self.ids),itemIds=list(self.cards))
        self.rows = [Ref(10+i,dataSource=2,dataindex=i,listIndexForEngine=k,cardid=(43 if k==1 else self.cards[k]))
                     for i,k in enumerate((1,2,0))]
        self.data = Ref(9,**dict(self.names,itemIds=Ref(12,v=self.cards),itemUids=Ref(13,v=self.ids)))
        self.selected = Ref(8,_size=0,v=[])
        self.control = Ref(7,_interactable=False)
        self.panel = Ref(4,m_SelectedList=self.selected,m_GroupedDataList=Ref(5,_size=3,v=self.rows),m_ListType=8,
                         m_UseDecideButton=True,m_Open=False,m_IsWaitInput=False,m_Cancable=False,
                         m_DecideButton=self.control)
        self.worker = Ref(2,currentViewType=39,currentActType=0,inputting=True)
        self.hud = Ref(3,cardSelectionList=self.panel)
        self.reader = Mock()
        self.reader._component_is_active.return_value = True
        self.reader._btn_visible_on_screen.return_value = True
        self.reader.list_source = self.panel.a,self.data.a
        self.reader._get_engine_work.return_value = Ref(17,currentListData=self.data), "room"
        self.reader.room_picker.side_effect = lambda *args: self.visible()
        self.reader._is_csl_visible.side_effect = lambda _: self.visible()
        self.hand = h = object.__new__(Clicks)
        h.mode,h.checking_list = ROOM,True
        h.net = SimpleNamespace(pump=Mock(),items=deque())
        h.room = SimpleNamespace(me=1,names=self.names)
        self.ask = ("RunList",1,7,0)
        self.plan = [dict(api="pick",args=[2]),dict(api="multi",args=[2])]
        self.want = LIST,dict(multi=True,res=[2])
        h.pending_choices = pending_choices(h,self.ask,self.plan,self.want)

    def visible(self):
        return compact_choices(self.hand,self.reader,self.worker,self.hud,self.panel,self.data,
                               lambda x,y:x==y or (x,y)==(42,43))

    def test_disabled_before_the_pick_and_enabled_only_for_the_actual_selection(self):
        self.assertTrue(self.visible())
        a = Mock(reader=self.reader,confirm_selection=("m_DecideButton",(4,9),(1,)),confirm_display=None)
        control = lambda: list_control(a,self.worker,self.panel,self.control,self.hud)
        self.assertFalse(control()[1])
        self.selected.fields.update(_size=1,v=[1])
        self.control.fields["_interactable"] = True
        self.assertEqual(control(),(True,True))
        with patch.dict(self.selected.fields,v=[2]):
            self.assertFalse(self.visible())
            self.assertFalse(control()[1])
        opt = [SimpleNamespace(index=i,meta=dict(eng_idx=x),uid=self.ids[x]) for i,x in enumerate((1,2,0))]
        p = SimpleNamespace(kind="SELECT_LIST",options=opt)
        self.assertEqual(self.hand.move(p,self.ask,self.plan),dict(indices=[1]))

    def test_visibility_requires_one_complete_current_publication(self):
        for obj,change in (
                (self.worker.fields,dict(currentActType=9)), (self.worker.fields,dict(currentViewType=56)),
                (self.worker.fields,dict(inputting=False)), (self.worker.fields,dict(duelOver=True)),
                (self.panel.fields,dict(m_Opening=True)), (self.panel.fields,dict(m_Cancable=True)),
                (self.panel.fields,dict(m_CloseButton=Ref(37))), (self.panel.fields,dict(m_UseDecideButton=False)),
                (self.hud.fields,dict(cardSelectionList=Ref(23))), (self.data.fields,dict(selMax=2)),
                (self.rows[0].fields,dict(cardid=47)), (self.rows[1].fields,dict(uniqueid=21)),
                (self.rows[1].fields,dict(dataSource=1)),(self.rows[1].fields,dict(listIndexForEngine=0)),
                (self.rows[2].fields,dict(dataindex=1)), (self.names,dict(itemUids=[21,25,23])),
                (self.data.fields,dict(itemIds=Ref(19,v=[41,43,41]))),
                (self.data.fields,dict(itemUids=Ref(20,v=[25,23,21]))),
                (self.selected.fields,dict(_size=1,v=[True]))):
            with self.subTest(change=change),patch.dict(obj,change):
                self.assertFalse(self.visible())
        self.hand.room.names = dict(self.names)
        self.assertFalse(self.visible())

    def test_no_blind_optional_partial_or_unrelated_binding(self):
        def bind():
            return pending_choices(self.hand,self.ask,self.plan,self.want)
        for change in (dict(itemUids=[21,21,25]),dict(itemMax=2),dict(selMin=0),dict(itemIds=[41,0,41])):
            with patch.dict(self.names, change):
                self.assertIsNone(bind())
        for kind in (5,14,138):
            with patch.dict(self.names,listType=kind):
                self.assertIsNone(pending_choices(self.hand,("RunList",1,kind,0),self.plan,self.want))
        self.assertIsNone(pending_choices(self.hand,("RunList",0,7,0),self.plan,self.want))
        self.assertIsNone(pending_choices(self.hand,self.ask,self.plan,(LIST,dict(multi=True,res=[0]))))
        self.hand.mode = None
        self.assertIsNone(bind())

    def test_reopened_or_blind_list_never_inherits_an_unverified_choice(self):
        self.hand.list_refreshed = True
        for key in ("m_Open","m_IsWaitInput"):
            with patch.dict(self.panel.fields,{key:True}), patch.dict(self.worker.fields,currentViewType=56):
                self.assertTrue(self.visible())
                with patch.dict(self.data.fields,itemUids=Ref(20,v=[25,23,21])):
                    self.assertFalse(self.visible())
                for blind in (14,138):
                    hidden = Mock()
                    hidden.as_array.side_effect = AssertionError("read blind identifiers")
                    with patch.dict(self.panel.fields,m_ListType=blind),patch.dict(self.data.fields,itemUids=hidden):
                        self.assertFalse(self.visible())
                        hidden.as_array.assert_not_called()

    def test_input_during_hover_prevents_the_physical_press(self):
        self.hand.responding = True
        refresh = "packet",struct.pack(">B4i",EFFECT,39,0,0,0),3
        next_prompt = "packet",struct.pack(">B4i",EFFECT,56,1,6,0),4
        send = Mock()
        controller = Mock()
        def press(check):
            check()
            send()
        controller.left_click.side_effect = press
        win = CheckedInput(controller,Mock(),advanced=self.hand.changed_before_press)
        queue = self.hand.net.items
        with self.assertRaises(Suspended):
            win.left_click(check=lambda:queue.append(refresh))
        self.assertTrue(self.hand.list_refreshed)
        for event in (("answer",*self.want),next_prompt):
            with self.assertRaises(Suspended):
                win.left_click(check=lambda:queue.append(event))
            self.assertEqual(queue.pop(),event)
        send.assert_not_called()
        win.left_click(check=lambda:self.assertTrue(self.visible()))
        send.assert_called_once()

    def confirmation(self):
        a = Mock(reader=self.reader,confirm_display=None)
        a._get_live_roots.return_value = None,self.worker,self.hud,None
        a.win = CheckedInput(Mock(),Mock())
        self.reader.list_size = 3
        self.selected.fields.update(_size=1,v=[1])
        self.control.fields["_interactable"] = True
        manager = Ref(40,currentPointedItem=self.control)
        a._ctx.return_value.get_class.return_value = Ref(41,instance=manager,s_instance=Ref(42))
        self.hand.say = Mock()
        return a,manager

    def test_first_refresh_between_confirm_read_and_mouse_down_requires_a_fresh_check(self):
        a,_ = self.confirmation()
        def read(*args):
            snap = state(*args)
            self.hand.net.items.append(("packet",struct.pack(">B4i",EFFECT,39,0,0,0),7))
            return snap
        def click():
            a.win.left_click(check=Mock())
            return True,""
        with patch("duelframe.live.press.state",side_effect=read),patch("duelframe.live.press.left_button") as send:
            with self.assertRaises(Suspended):
                confirm_selection(a,self.control,self.hand,click)
            self.assertTrue(self.hand.list_refreshed)
            send.assert_not_called()

    def test_refresh_after_mouse_down_preserves_capture_and_release(self):
        a,manager = self.confirmation()
        refresh = "packet",struct.pack(">B4i",EFFECT,39,0,0,0),7
        def click():
            a.win.left_click(check=Mock())
            return True,"ok"
        def send(down):
            self.control.fields["pointerDown"] = down
            manager.fields["pressedItem"] = self.control if down else None
            if down:
                self.hand.net.items.append(refresh)
            else:
                manager.fields.update(preClickedItem=self.control, preClickedTime=123.0)
        with patch("duelframe.live.press.left_button",side_effect=send) as edges:
            self.assertEqual(confirm_selection(a,self.control,self.hand,click),(True,"ok"))
        self.assertEqual([entry.args[0] for entry in edges.call_args_list],[True,False])
        self.assertTrue(self.hand.confirmed_list_click)
        self.assertTrue(self.hand.list_refreshed)
        self.assertEqual(list(self.hand.net.items),[refresh])

    def test_refresh_is_preserved_and_only_the_real_receipt_is_consumed(self):
        event = lambda k,v:struct.pack(">B4i",k,v,0,0,0)
        body = event(EFFECT,39)
        refresh = ("packet",body,21)
        clock = ("packet",event(CLOCK,0)+body,22)
        self.hand.net.items.extend([refresh,clock])
        self.assertIsNone(self.hand.answer())
        self.assertFalse(self.hand.advanced())
        self.hand.net.items.append(("answer",LIST,dict(multi=True,res=[0])))
        self.assertTrue(self.hand.advanced())
        self.assertEqual(self.hand.answer(),(LIST,dict(multi=True,res=[0])))
        self.assertEqual(list(self.hand.net.items),[refresh,clock])
        for packet in (body+b"!",event(EFFECT,39)+event(EFFECT,2),event(EFFECT,40),body[:-1]):
            self.hand.net.items = deque([refresh,("packet",packet,23),("answer",*self.want)])
            self.assertEqual(self.hand.answer(),())
            self.assertEqual(len(self.hand.net.items),3)
        self.hand.pending_choices = None
        self.assertEqual(self.hand.answer(),())

    def test_a_binary_decision_survives_only_a_pure_refresh(self):
        h = self.hand
        h.simulation,h.responding = None,True
        ask = ("RunDialog",3,350,0)
        rows = [dict(api="dialog",args=[i],text_id=350) for i in (1,0)]
        want = RESULT,[1]
        args = (ask,rows,rows[:1],want)
        self.assertTrue(binary_dialog(h,*args))
        for bad in ((ask,rows,rows[1:],want),(ask,rows[:1],rows[:1],want),
                    (ask,[rows[0],dict(rows[1],card_id=42)],rows[:1],want),
                    (ask,rows[:1]*2,rows[:1],want),(ask,rows,[dict(rows[0],value=1)],want),
                    (("RunDialog",4,350,0),*args[1:]), (("RunDialog",3,351,0),*args[1:])):
            self.assertFalse(binary_dialog(h,*bad))
        refresh = "packet",struct.pack(">B4i",EFFECT,39,0,0,0),21
        h.net.items = deque([refresh])
        def receive(*_):
            self.assertTrue(h.pending_dialog)
            self.assertIsNone(h.answer())
            self.assertFalse(h.list_refreshed)
            self.assertFalse(h.changed_before_press())
            h.net.items.append(("answer",*want))
            self.assertTrue(h.changed_before_press())
            return h.answer()
        h._drive = receive
        self.assertEqual(h.do(*args),want)
        self.assertFalse(h.pending_dialog)
        self.assertEqual(list(h.net.items),[refresh])
        self.assertEqual(h.answer(),())
        h.pending_dialog = True
        for raw in (struct.pack(">B4i",EFFECT,39,1,0,0),struct.pack(">B4i",EFFECT,56,1,5,0),
                    refresh[1]+struct.pack(">B4i",EFFECT,2,0,0,0),refresh[1][:-1]):
            h.net.items = deque([refresh,("packet",raw,22),("answer",*want)])
            self.assertEqual(h.answer(),())
            self.assertEqual(len(h.net.items),3)

    def test_active_binary_panel_with_a_missing_cache_id(self):
        from duelframe.live.clicks import PendingClick
        h = self.hand
        h.room.box = dict(player=1,dlgType=3)
        h.net.shown = True
        ask = ("RunDialog",3,93,0)
        rows = [dict(api="dialog",args=[v],text_id=93,card_id=0) for v in (1,0)]
        h.pending_dialog = binary_dialog(h,ask,rows,rows[:1],(RESULT,[1]))
        opts = [SimpleNamespace(index=i,action_type="dialog") for i in (0,1)]
        p = SimpleNamespace(kind="DIALOG",dialog_type="YesNo",options=opts,signature="same",
                act_type=0,summary="Select another card?",
                raw_data=dict(dialog_source="confirmDialog",text_id=0,dialog_type_id=3))
        for worker in (0,93):
            original = 55,worker,810,p.summary,"NO","YES"
            p.raw_data["confirmation"] = original
            for answer in (0,1):
                self.assertEqual(h.move(p,ask,[rows[answer]]),dict(index=answer,confirm_text=93))
            marker = PendingClick(p,h.move(p,ask,rows[:1]),0)
            for idx,value in ((0,39),(1,42),(2,0),(3,"Another question")):
                changed = list(original)
                changed[idx] = value
                with patch.dict(p.raw_data, confirmation=tuple(changed)):
                    self.assertFalse(marker.same(p,0))
                    if idx!=3 or not worker:
                        self.assertIsNone(h.move(p,ask,rows[:1]))
            for source,bad in ((vars(h.net),dict(shown=False)), (h.room.box,dict(player=0)),
                               (h.room.box,dict(dlgType=2)),(p.raw_data,dict(text_id=42)),
                               (p.raw_data,dict(dialog_type_id=2)),(vars(p),dict(act_type=4))):
                with patch.dict(source,bad):
                    self.assertIsNone(h.move(p,ask,rows[:1]))
        p.raw_data["confirmation"] = 55,0,810,p.summary,"",""
        self.assertIsNone(h.move(p,ask,rows[:1]))

    def test_confirm_once_even_if_the_client_publishes_its_text_after_press(self):
        from collections import Counter
        h = self.hand
        h.room.box = dict(player=1,dlgType=3)
        h.net.shown, h.patience, h.counts, h.say = True, 10, Counter(), Mock()
        h.advanced, h.agree = Mock(return_value=False), Mock(return_value=False)
        h.tend, h.ours = Mock(), Mock()
        rows = [dict(api="dialog",args=[i],text_id=93,card_id=0) for i in (1,0)]
        def menu(identifier,panel):
            return SimpleNamespace(kind="DIALOG",dialog_type="YesNo",list_type="",act_type=0,
                min_select=1,max_select=1,cancelable=True,summary="Next?",signature=str(identifier),
                options=[SimpleNamespace(index=i,action_type="dialog",label=str(i)) for i in (0,1)],
                raw_data=dict(dialog_type_id=3,text_id=identifier,dialog_source="confirmDialog",
                              confirmation=(55,0,panel,"Next?","NO","YES")))
        want = (RESULT,[1])
        args = (("RunDialog",3,93,0),rows,rows[:1],want)
        with patch("duelframe.live.clicks.active",return_value=True),patch("duelframe.live.clicks.active_time",return_value=0):
            for simulated in (False,True):
                h.simulation = Mock() if simulated else None
                if h.simulation:
                    h.simulation.wait.return_value = False
                for changed in (False,True):
                    h.answer = Mock(side_effect=[None,None,None,want])
                    h.prompt = Mock(side_effect=[menu(0,71),menu(0 if changed else 93,72 if changed else 71)])
                    h.execute = Mock(return_value=SimpleNamespace(ok=True,message="",steps=[],chosen_label="yes"))
                    if changed:
                        h.execute.side_effect = Suspended("changed during hover")
                        with self.assertRaisesRegex(RuntimeError,"pending selection changed"):
                            h.do(*args)
                    else:
                        self.assertEqual(h.do(*args),want)
                    h.execute.assert_called_once()

    def test_binary_mouse_matches_the_current_question_and_checks_again_on_hover(self):
        h = self.hand
        h.pending_choices,h.pending_dialog = None,True
        h.a = Mock()
        ask = ("RunDialog",3,350,0)
        opts = [SimpleNamespace(index=i,action_type="dialog") for i in (0,1)]
        p = SimpleNamespace(kind="DIALOG",dialog_type="YesNo",options=opts,signature="d1",summary="question",
                            raw_data=dict(dialog_source="confirmDialog",text_id=350))
        h.prompt = Mock(return_value=p)
        for value in (0,1):
            plan = [dict(api="dialog",args=[value],text_id=350)]
            self.assertEqual(h.move(p,ask,plan),dict(index=1-value,confirm_text=350))
            for target,bad in ((p.raw_data,dict(text_id=351)),(p.raw_data,dict(dialog_source="selectDialog")),
                               (vars(p),dict(options=opts[:1])),(vars(p),dict(options=opts[::-1])),
                               (vars(p),dict(dialog_type="Ok"))):
                with patch.dict(target,bad):
                    self.assertIsNone(h.move(p,ask,plan))
        h.ours = Mock()
        h.reader = self.reader
        h.reader._pid = 23
        panel = Ref(17,isShowing=True)
        worker = Ref(31,confirmDialog=panel)
        h.a._get_live_roots.return_value = None,worker,None,None
        left,right = Ref(23),Ref(24)
        find = h.a._find_dialog_confirm_buttons
        for pair in ((None,right),(left,None),(left,left)):
            find.return_value = pair
            with self.assertRaises(Suspended):
                h.execute(p,h.move(p,ask,[dict(api="dialog",args=[0],text_id=350)]))
        h.a._click_button.assert_not_called()
        h.a._right_click_cancel.assert_not_called()
        h.a.execute.assert_not_called()
        find.return_value = (left,right)
        def changed(*a,**kwargs):
            kwargs["check"]()
            p.raw_data["text_id"] = 352
            kwargs["check"]()
        h.a._click_button.side_effect = changed
        with self.assertRaises(Suspended):
            h.execute(p,h.move(p,ask,plan))
        p.raw_data["text_id"] = 350
        def swapped(*a,**kwargs):
            find.return_value = (right,left)
            kwargs["check"]()
        h.a._click_button.side_effect = swapped
        with self.assertRaises(Suspended):
            h.execute(p,h.move(p,ask,plan))
        find.return_value = (left,right)
        def submitted(*a,**kwargs):
            kwargs["check"]()
            return True,""
        h.a._click_button.side_effect = submitted
        for value,target in ((1,right),(0,left)):
            plan = [dict(api="dialog",args=[value],text_id=350)]
            self.assertTrue(h.execute(p,h.move(p,ask,plan)).ok)
            self.assertIs(h.a._click_button.call_args.args[1],target)
