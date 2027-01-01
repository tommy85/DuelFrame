"""Foreground and engine delivery of duplicate public Xyz material names."""
from collections import Counter
from types import SimpleNamespace as Obj
from unittest.mock import Mock, patch
import unittest

from duelframe.live import materials
from duelframe.live.clicks import Clicks, bind_list
from duelframe.live.direct import Direct
from duelframe.live.events import ROOM
from duelframe.shadow.client import OutOfSync


class Binding(unittest.TestCase):
    def setUp(self):
        ids = [9103,9101,9102]
        self.room = Obj(me=1,names=dict(itemUids=ids,listType=39,selMin=1,selMax=1,itemMax=3),
                        at=lambda p,z,i:9100+i,card=lambda u:25 if u==9101 else 26,
                        DuelGetCardFace=lambda p,z,i:1,DuelGetThisCardOverlayNum=lambda p,z:3)
        self.rows = [dict(api="list",args=[index],card_id=25 if depth==1 else 26,material_slot=[1,0,depth])
                     for index,depth in enumerate((3,1,2))]
        self.ask = ("RunList",1,39,0)
        self.options=[Obj(index=k,uid=uid,cid=self.room.card(uid),meta=dict(eng_idx=ids.index(uid),button_binding=(uid,ids.index(uid),None)))
                      for k,uid in enumerate((9102,9101,9103))]
        self.panel=Obj(options=self.options,kind="SELECT_LIST",raw_data={})
        self.multi=[dict(self.rows[k],api="pick") for k in (2,0)]+[dict(api="multi",args=[2,0])]

    def select_many(self):
        self.room.names.update(listType=40,selMin=2,selMax=2)
        self.ask=("RunList",1,40,0)

    def click(self,plan):
        h=Obj(room=self.room,pending_dialog=False)
        return Clicks.move(h,self.panel,self.ask,plan)

    def test_mouse_maps_both_prints_by_visible_instance(self):
        self.assertEqual(self.click(self.rows[:1]),dict(indices=[2]))
        self.assertEqual(self.click(self.rows[2:]),dict(indices=[0]))
        self.select_many()
        self.assertEqual(self.click(self.multi),dict(indices=[0,2]))
        self.options[0].uid=9103
        self.assertIsNone(self.click(self.multi))

    def test_set_host_needs_a_named_row_bound_to_our_visible_material(self):
        self.room.DuelGetCardFace=lambda p,z,i:int(i>0)
        with self.assertRaises(OutOfSync):
            self.click(self.rows[:1])
        self.room.names["itemIds"]=[26,25,26]
        self.assertEqual(self.click(self.rows[:1]),dict(indices=[2]))
        self.room.names["itemIds"][0]=25
        with self.assertRaises(OutOfSync):
            self.click(self.rows[:1])

    def test_material_position_conflict_rejects_click(self):
        self.select_many()
        self.options[0].uid=9102
        self.options[0].meta["field_at"]=(1,0,3)
        self.assertIsNone(self.click(self.multi))

    def test_inferred_uids_are_not_displayed_item_identity(self):
        self.select_many()
        self.panel.list_type="Selectable"
        self.panel.signature="menu"
        panel=Mock()
        for option in self.options:
            option.meta.pop("eng_idx")
        panel.try_get.return_value.as_list.return_value=[]
        bind_list(self.panel,panel)
        self.assertIsNone(self.click(self.multi))
        def item(uid,index):
            fields=dict(dataSource=0,listIndexForEngine=index)
            return Obj(try_get=fields.get,try_any=lambda *a,**kw:uid)
        group=panel.try_get.return_value
        group.as_list.return_value=[item(0,-1)]*3
        bind_list(self.panel,panel)
        self.assertIsNone(self.click(self.multi))
        group.as_list.return_value=[item(0,2),item(0,1),item(0,0)]
        bind_list(self.panel,panel)
        self.assertEqual(self.click(self.multi),dict(indices=[0,2]))
        group.as_list.return_value[0]=item(9103,2)
        bind_list(self.panel,panel)
        self.assertIsNone(self.click(self.multi))

    def test_invalid_material_bindings_never_choose_another_name(self):
        for slot in (None,[],[0,8,1],[1,0,0],[1,0,True],[0,1,2,3]):
            with self.assertRaises(OutOfSync):
                materials.selected([dict(self.rows[0],material_slot=slot)])
        with self.assertRaises(OutOfSync):
            materials.selected([*self.multi[:2],dict(api="multi",args=[0,2])])
        for case in ("face","duplicate","moved","name","depth"):
            self.setUp()
            self.select_many()
            if case=="face":
                self.room.DuelGetCardFace=lambda p,z,i:int(i!=2)
            elif case=="duplicate":
                self.room.names["itemUids"]=[9102,9101,9102]
            elif case=="moved":
                self.room.names["itemUids"]=[9102,9101,9103]
            elif case=="name":
                self.room.card=lambda uid:22
            else:
                self.room.DuelGetThisCardOverlayNum=lambda p,z:1
            with self.subTest(case=case), self.assertRaises(OutOfSync):
                self.click(self.multi)

    def hand(self):
        h=Mock(mode=ROOM,counts=Counter(),simulation=None,patience=5,room=self.room)
        h.reader._pid=12
        h.net.shown=True
        h.advanced.return_value=False
        h.answer.side_effect=[None,(7,[1])]
        return h

    def test_new_plugin_receives_positions_only_and_rechecks_advance(self):
        for plan in (self.rows[2:],self.multi):
            if plan==self.multi:
                self.select_many()
            h=self.hand()
            with patch("duelframe.live.direct.Link"), patch("duelframe.live.direct.active",return_value=True), patch("duelframe.live.direct.now",return_value=0):
                direct=Direct(h)
                direct.link.read.side_effect=lambda key:(
                    dict(me=1,mode="room",material_slots=True) if key=="ready" else None)
                h.hold.return_value=dict(seq=1)
                direct.tend()
                self.assertEqual(direct.do(self.ask,self.rows,plan,None),(7,[1]))
                h.do.assert_not_called()
                data=direct.link.send.call_args.args[1]
                self.assertEqual(data["materials"],[[2,1,0,2,26],[0,1,0,3,26]][:len(plan)])
                self.assertNotIn("910",str(data))
                h.advanced.assert_called()

    def test_inconsistent_bounds_or_replaced_list_cannot_supply_a_button(self):
        with self.assertRaises(OutOfSync):
            self.click(self.multi)
        self.select_many()
        for field,value in (("listType",42),("itemMax",2),("selMin",3),("selMax",1)):
            with patch.dict(self.room.names,{field:value}), self.assertRaises(OutOfSync):
                self.click(self.multi)
        self.options.pop()
        self.assertIsNone(self.click(self.multi))

    def test_old_plugin_uses_only_the_checked_mouse_path(self):
        self.select_many()
        h=self.hand()
        with patch("duelframe.live.direct.Link"):
            direct=Direct(h)
            direct.bound=True
            h.do.return_value=(7,[1])
            self.assertEqual(direct.do(self.ask,self.rows,self.multi,None),(7,[1]))
            h.do.assert_called_once()
            direct.link.send.assert_not_called()
