"""An inventory change needs review, never implicit permission to press."""
import io
import json
from unittest import TestCase
from unittest.mock import Mock, patch

from duelframe.windows.constants import DLG_TYPES
from duelframe.windows.il2cpp import OwnedRef
from duelframe.windows.notices import ACKNOWLEDGEMENTS, PANEL_TYPES, blocked
from duelframe.windows.reader import MasterDuelReader
from tools.audit_notices import audit, log_counts


def ref(address, **fields):
    item = OwnedRef(None,address,0)
    item.get = fields.__getitem__
    item.try_get = {**dict.fromkeys(PANEL_TYPES), "selector":None, **fields}.get
    item.class_name = lambda: "SelectionButton"
    return item


class Inventory(TestCase):
    def setUp(self):
        self.inventory = dict(types={n:i for i,n in enumerate(DLG_TYPES)}, panels=PANEL_TYPES.copy(),
                              unverified=[])

    def test_changed_fields_numbers_and_visibility_need_review(self):
        self.assertTrue(audit(self.inventory)["ok"])
        for key, value in (("types",dict(self.inventory["types"], Ok=False)),
                           ("types",dict(self.inventory["types"], Confirm=0)),
                           ("panels",dict(PANEL_TYPES, extra="NewDialog")),
                           ("panels",dict(PANEL_TYPES, infoDialog="NewInfoDialog")),
                           ("unverified",["ritualDialog"])):
            self.assertFalse(audit(dict(self.inventory, **{key:value}))["ok"])
        del self.inventory["panels"]["choiceFirstPlayer"]
        self.assertFalse(audit(self.inventory)["ok"])
        with self.assertRaises(ValueError):
            audit({})

    def test_every_other_visible_panel_blocks_an_acknowledgement(self):
        reader = MasterDuelReader.__new__(MasterDuelReader)
        reader._btn_visible_on_screen = reader._component_is_active = lambda *_: True
        for source in PANEL_TYPES:
            panel = ref(2,isShowing=True,okButton=ref(3,_interactable=True))
            worker = ref(1, **{source:panel})
            allowed = source in ("okDialog","infoDialog")
            self.assertEqual(bool(reader.notice_button(worker,source)),allowed)
            if not allowed:
                continue
            for other in PANEL_TYPES:
                if other == source:
                    continue
                for state in (True,False,None):
                    with self.subTest(source=source, other=other, showing=state):
                        worker = ref(1, **{source:panel, other:ref(4,isShowing=state)})
                        self.assertEqual(blocked(worker,source), state is not False)
                        self.assertEqual(bool(reader.notice_button(worker,source)),state is False)
        self.assertTrue(blocked(None, "okDialog"))
        self.assertTrue(blocked(ref(1), "newDialog"))
        self.assertEqual(set(ACKNOWLEDGEMENTS), {"Ok","Info"})

    def test_unreadable_worker_field_cannot_be_treated_as_null(self):
        fields = dict.fromkeys(PANEL_TYPES)
        worker = ref(1)
        worker.try_get = fields.get
        self.assertFalse(blocked(worker,"okDialog"))
        del fields["messageDialogNoResponse"]
        self.assertTrue(blocked(worker,"okDialog"))

    def test_unreadable_controls_cannot_make_the_hud_button_unique(self):
        reader = MasterDuelReader.__new__(MasterDuelReader)
        reader._btn_visible_on_screen = reader._component_is_active = lambda *_: True
        button = ref(9,_interactable=True)
        panel = ref(2,isShowing=True)
        worker = ref(1,okDialog=panel)
        self.assertEqual(reader.notice_button(worker,"okDialog",standalone=button),(panel,button))
        panel.get = Mock(side_effect=ValueError("unreadable"))
        self.assertIsNone(reader.notice_button(worker,"okDialog",standalone=button))
        for state in (False,None):
            blocked_button = ref(9,_interactable=state)
            worker = ref(1,okDialog=ref(2,isShowing=True,okButton=blocked_button))
            self.assertIsNone(reader.notice_button(worker,"okDialog",standalone=button))
        worker = ref(1,okDialog=ref(2,isShowing=True,okButton=button,button=ref(10)))
        self.assertIsNone(reader.notice_button(worker,"okDialog"))

    def test_audit_reports_counts_without_visible_text(self):
        path = Mock()
        path.open.return_value = io.StringIO(
            '01:00:00 clicked away PRIVATE true\n01:00:01 notice closed {}\n'
            '01:00:02 hidden notice closed {}\n01:00:03 notice pending PRIVATE\n')
        result = log_counts([path])
        self.assertEqual(result, {"files":1,"clicked away":1,"notice closed":1,"notice pending":1})
        self.assertNotIn("PRIVATE",json.dumps(result))

    def test_a_window_surface_is_not_a_second_choice_only_for_the_observed_ok_button(self):
        reader = MasterDuelReader.__new__(MasterDuelReader)
        reader._btn_visible_on_screen = reader._component_is_active = lambda *_: True
        ok, surface = ref(9,_interactable=True), ref(12,_interactable=True)
        ok.class_name = lambda: "YgomSystem.UI.SelectionButton"
        backing = ref(5)
        backing.array_len = lambda: 2
        items = ref(4,_size=2,_items=backing)
        panel = ref(2,isShowing=True,selector=ref(3,items=items))
        root = ref(1,okDialog=panel)
        with (patch("duelframe.windows.reader.go_from_component", return_value=8) as go,
              patch("duelframe.windows.reader.go_name", return_value="Dialog") as name,
              patch("duelframe.windows.reader.go_parent_name", return_value="Window") as parent):
            for order in ([ok,surface], [surface,ok]):
                items.as_list = lambda n: order[:n]
                surface.class_name = lambda: "YgomSystem.UI.RectSelectionItem"
                self.assertIsNone(reader.notice_button(root,"okDialog"))
                self.assertEqual(reader.notice_button(root,"okDialog",standalone=ok),(panel,ok))
                self.assertIsNone(reader.notice_button(root,"okDialog",standalone=surface))
                self.assertIsNone(reader.notice_button(root,"okDialog",standalone=ref(30)))
                self.assertIsNone(reader.notice_button(ref(1,infoDialog=panel),"infoDialog",standalone=ok))
                for kind in ("SelectionButton","SelectionToggle","Other.RectSelectionItem"):
                    surface.class_name = lambda: "YgomSystem.UI."+kind
                    self.assertIsNone(reader.notice_button(root,"okDialog",standalone=ok))
            surface.class_name = lambda: "YgomSystem.UI.RectSelectionItem"
            wrapper = ref(42,Item1=surface,Item2=ref(32,_interactable=True))
            wrapper.class_name = lambda: "System.ValueTuple"
            items.as_list = lambda n: [wrapper,ok][:n]
            self.assertIsNone(reader.notice_button(root,"okDialog",standalone=ok))
            items.as_list = lambda n: [surface,ok][:n]
            for get in ({"button":ref(11,_interactable=True)}.__getitem__,
                        Mock(side_effect=ValueError("unreadable alias"))):
                surface.get = get
                self.assertIsNone(reader.notice_button(root,"okDialog",standalone=ok))
            surface.get = {}.__getitem__
            for check,wrong in ((go,0),(name,""),(parent,""),(name,"Button"),(parent,"List")):
                previous = check.return_value
                check.return_value = wrong
                self.assertIsNone(reader.notice_button(root,"okDialog",standalone=ok))
                check.return_value = previous
