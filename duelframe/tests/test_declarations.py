"""Typed names use the public monster predicate and exact card identities."""
import json
import struct
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from duelframe.cards import Cards, declarations, monster_names, previous_monster_names
from duelframe.shadow.base import plain
from duelframe.live.clicks import Clicks
from duelframe.live.player import fits, sends
from duelframe.live.packets import RESULT
from duelframe.live.focus import Suspended
from duelframe.md.server import LARGEST
from duelframe.room import wire
from duelframe.room.ask import Question
from duelframe.room.field import Card, Field
from duelframe.room.tell import Teller
from duelframe.shadow.engine import Seat, unoffered
from duelframe.shadow import engine
from duelframe.shadow.base import Off
from duelframe.shadow.shadow import Shadow
from duelframe.windows.actuator import MasterDuelActuator
from duelframe.windows.il2cpp import OwnedRef
from duelframe.windows.reader import MasterDuelReader
from duelframe.windows.screen import replace_text
from duelframe.windows.state import DuelSnapshot


def ref(address=8, **fields):
    obj = OwnedRef(None, address, 0)
    obj.fields = fields
    obj.try_get = fields.get
    obj.try_any = lambda *keys, default=None: next((fields[k] for k in keys if k in fields), default)
    return obj


def group(entries):
    items = ref()
    items.array_len = lambda: len(entries)
    data = ref(_size=len(entries), _items=items)
    data.as_list = lambda limit: entries[:limit]
    return data


def array(entries):
    data = ref()
    data.as_array = lambda limit: entries[:limit]
    data.array_len = lambda: len(entries)
    return data


def names_menu(kind=143, low=1, high=0, multi=False, items=()):
    seat = Seat.__new__(Seat)
    seat.e = SimpleNamespace(list=lambda: dict(min=low, max=high, multi=multi, items=items))
    rows = []
    def add(api, args, card):
        rows.append(dict(api=api, args=list(args), card_id=card, text_id=0))
    return rows, seat.list(kind, add)


class Declare(unittest.TestCase):
    def test_typed_search_and_receipt_use_the_original_name(self):
        cards = Cards.load()
        for typed in (140,141,143,147):
            ask = ("RunList",0,typed,0)
            names = declarations()[0][typed][1]
            self.assertEqual(len(names),len({cards.name_code(mid) for mid in names}))
            for mid in names:
                original = cards.original_id(mid)
                if original == mid:
                    continue
                self.assertEqual(cards.name_code(mid),cards.name_code(original))
                self.assertTrue(fits((RESULT,[mid]),(RESULT,[original]),ask))
                panel = ref(m_GroupedDataList=group([ref(cardid=original,dataindex=9)]))
                self.assertEqual(MasterDuelActuator._declaration_index(panel,mid),9)
        # A lower alternate ID was previously used as the catalogue row.
        self.assertEqual(cards.original_id(3863),4041)
        self.assertEqual(cards.name_code(3863),46986414)
        want = sends("RunList",147,dict(api="list",args=[1],card_id=3863))
        self.assertEqual(want,(RESULT,[3863]))
        got = (RESULT,[4041])
        self.assertTrue(fits(want,got,("RunList",0,147,0)))
        for ask in (None,("RunList",0,145,0),("RunList",2,147,0),("RunDialog",147,1,0)):
            self.assertFalse(fits(want,got,ask))
        for bad in ([3801],[4041,4041],[4041.0],[None]):
            self.assertFalse(fits(want,(RESULT,bad),("RunList",0,147,0)))
        self.assertFalse(fits(got,want,("RunList",0,147,0)))

    def test_shadow_declares_the_same_original_for_either_seat(self):
        s = Shadow.__new__(Shadow)
        s.e,s.him,s.cursor,s.next,s.asked = Mock(),1,0,0,[dict(end=1)]
        s.e.waiting = s.waiting = ("RunList",1,147,0,1)
        for art in (3863,4041,3880):
            s.want = [["RunDialog",1,5,0,art]]
            self.assertEqual(s.ways(),[[("DuelDlgSetResult",4041)]])
            choice = dict(api="list",args=[1],card_id=art)
            self.assertEqual(engine.submit(None,"RunList",147,choice),[("DuelDlgSetResult",4041)])
            self.assertEqual(engine.submit(None,"RunList",145,choice),[("DuelDlgSetResult",art)])
        for bad in (0,True,13631,9999999):
            s.want = [["RunDialog",1,5,0,bad]]
            self.assertEqual(s.ways(),[])
            with self.assertRaises(ValueError):
                engine.submit(None,"RunList",147,dict(api="list",args=[1],card_id=bad))
        for notice in (["RunDialog",1,5,1,4041],["RunDialog",0,5,0,4041],
                       ["RunDialog",1,5,0,4041,0],["RunDialog",1,6,0,4041]):
            s.want = [notice]
            self.assertEqual(s.ways(),[])
        s.want = [["RunDialog",1,5,0,4041]]
        s.asked[0]["end"] = 0
        self.assertEqual(s.ways(),[])
        s.asked[0]["end"] = 1
        s.e.waiting = None
        self.assertEqual(s.ways(),[])
        for bad in (("RunList",0,147,0,1),("RunList",1,147,0,0),("RunList",1,147,1,1)):
            s.e.waiting = s.waiting = bad
            self.assertEqual(s.ways(),[])

    def test_only_name_notices_ignore_the_illustration(self):
        s = Shadow.__new__(Shadow)
        s.room,s.me,s.him = True,0,1
        s.uids,s.next,s.asked,s.about = [0],0,[],lambda raw:0
        for source,observed in ((3863,4041),(4041,3863)):
            s.cursor = 0
            s.want = [["RunDialog",0,5,0,observed]]
            s.check(["RunDialog",0,5,0,source],("RunDialog",5,0,0))
            self.assertEqual(s.cursor,1)
            self.assertEqual(s.want[0][-1],observed)
        for view,p,kind,other in (("RunDialog",1,5,4041),("RunDialog",0,5,3801),
                                  ("RunDialog",0,6,4041),("CardLockon",0,5,4041)):
            s.cursor = 0
            s.want = [[view,0,kind,0,other]]
            with self.assertRaises(Off):
                s.check([view,p,kind,0,3863],(view,kind,0,0))

    @patch("duelframe.windows.actuator._declaration_prints",return_value={17:71,18:81,117:71})
    def test_typed_card_requires_one_unambiguous_result_even_for_an_exact_id(self,_):
        def index(ids):
            entries = [ref(cardid=mid,dataindex=i) for i,mid in enumerate(ids)]
            return MasterDuelActuator._declaration_index(ref(m_GroupedDataList=group(entries)),17)
        self.assertEqual(index([18,117]),1)
        self.assertIsNone(index([117,17]))
        self.assertIsNone(index([117,117]))
        self.assertIsNone(index([81,71]))

    def test_typed_public_filters_and_opposing_declarations(self):
        cards = Cards.load()
        for kind, label, packet in [(140, "card", "8e000101000000"),
                                    (147, "normal", "8e000801000000020100401000000002010040fe7b5200000100400500004004000040")]:
            rows, selection = names_menu(kind=kind)
            self.assertEqual(selection["declaration"], label)
            ids = [r["card_id"] for r in rows]
            self.assertEqual(ids, sorted(set(ids)))
            self.assertGreater(len(ids), 256)
            self.assertIn(3801, ids)  # Blue-Eyes White Dragon
            self.assertNotIn(4007, ids)  # alternate art
            self.assertIn(4370, ids)  # original of an additional scripted name
            self.assertEqual(13631 in ids, kind == 140)
            self.assertEqual(4343 in ids, kind == 140)
            self.assertLess(len(json.dumps(rows, separators=(",", ":")).encode()), LARGEST)
            q = Question.__new__(Question)
            q.me, q.messages, q.actions = 0, [], rows
            q.tell = SimpleNamespace(cards=cards)
            q.facts = dict(activating={"card": 4968 if kind == 140 else 20535})
            q.now = SimpleNamespace(data=dict(prompt="RunList", subtype=kind, selection=selection),
                                    semantic=[(142, 0, cards.md[c]) for c in ids])
            accept = q.name()
            self.assertEqual(q.messages, [bytes.fromhex("02030034020000"), bytes.fromhex(packet)])
            for mid in (3801, 4343, 13631) if kind == 140 else (3801, 4370):
                index, steps = accept(struct.pack("<I", cards.md[mid]))
                self.assertEqual((ids[index], steps), (mid, ()))
            with self.assertRaises(ValueError):
                accept(bytes(4))
            q.now.data["subtype"] = 143
            with self.assertRaises(ValueError):
                q.name()

    def test_a_resolved_active_name_is_excluded_from_the_next_normal_declaration(self):
        cards = Cards.load()
        rows, selection = names_menu(kind=147)
        for p in (0,1):
            for disabled in (False,True):
                t = Teller(cards)
                source = t.code(20535)
                t.field,t.me,t.out,t.made = Field(0),p,[],[None,None]
                t.pending_link = p,9,source,11
                t.rows = [["RunDialog",p,5,0,3801],["ChainSet",257*p,9,1,20535]]
                t.ChainSet(1,257*p,9,1,20535)
                t.ChainRun(1,257*p,9,1,20535)
                t.ChainStep(1,257*p,9,0,20535)
                if disabled:
                    t.disabled.add(1)
                t.ChainEnd(1,257*p,9,1,20535)
                t.pending_link = p,10,source,11
                q = Question.__new__(Question)
                q.tell,q.me,q.actions,q.messages = t,p,rows,[]
                link = dict(player=p,zone=10,card=20535,effect=11)
                active = [p,20535,0x4003,3801]
                q.facts = dict(activating=link,players=[active,active])
                q.now = SimpleNamespace(data=dict(prompt="RunList",subtype=147,selection=selection),
                                        semantic=[(142,0,cards.md[x["card_id"]]) for x in rows])
                accept = q.name()
                code = cards.name_code(3801)
                if disabled:
                    self.assertEqual(q.messages[-1][2],8)
                    accept(struct.pack("<I",code))
                    continue
                self.assertEqual(q.messages[-1][2],12)
                self.assertEqual(struct.unpack("<4I",q.messages[-1][-16:]),
                                 (code,0x40000100,0x40000007,0x40000004))
                with self.assertRaises(ValueError):
                    accept(struct.pack("<I",code))
                i,_ = accept(struct.pack("<I",cards.name_code(4370)))
                self.assertEqual(rows[i]["card_id"],4370)
                with patch.dict(q.facts,players=[[p,20535,0x4013,3801]]):
                    self.assertEqual(q.active_declarations(link),(code,))
                    with self.assertRaises(ValueError):
                        q.name()(struct.pack("<I",code))
                for evidence in ([],[[1-p,20535,0x4003,3801]],[[p,20535,0x4003,4370]],
                                 [[p,20535,0x400,3801]],[[p,4968,0x4003,3801]],
                                 [[1-p,20535,0x4013,3801]],[[p,20535,0x4012,3801]]):
                    with patch.dict(q.facts,players=evidence):
                        self.assertEqual(q.active_declarations(link),())
                t.conversion_version = 14
                self.assertEqual(q.active_declarations(link),())

    def test_persistent_card_hint_is_bound_to_the_resolving_source(self):
        for side in (0, 1):
            for disabled in (False, True):
                t = Teller(Cards.load())
                t.field, t.me, t.out, t.made = Field(0), side, [], [None]
                t.field.zones[0, wire.SZONE, 0] = Card(43711255, wire.OPEN)
                t.CardHappen(0, 16398, 4968, 0, 4968)
                t.RunDialog(0, 0, 5, 0, 3801)
                self.assertEqual(t.out, [bytes.fromhex("020800a3a95705")] if side else [])
                t.ChainSet(0, 0, 7, 1, 4968)
                if disabled:
                    t.CardDisable(0, 0, 0, 1, 4968)
                t.ChainRun(0, 0, 7, 1, 4968)
                t.ChainStep(0, 0, 7, 0, 4968)
                t.ChainStep(0, 0, 7, 0, 4968)
                self.assertEqual([m for m in t.out if m[0] == wire.CARD_HINT],
                                 [] if disabled else [bytes.fromhex("a00008000502a3a95705")])

    def test_current_catalogue_is_loaded_by_both_clients(self):
        menus, hints, purposes = declarations()
        self.assertEqual(set(menus), {140, 141, 143, 147})
        self.assertTrue(hints and hints <= purposes)

    def test_any_main_deck_name_uses_the_native_non_extra_predicate(self):
        cards = Cards.load()
        rows, selection = names_menu(kind=141)
        self.assertEqual(selection["declaration"],"main")
        names = [r["card_id"] for r in rows]
        pool = declarations()[0][140][1]
        types = lambda mid:cards.stats[cards.art.get(cards.md[mid],cards.md[mid])][0]
        self.assertEqual(names,[mid for mid in pool if not types(mid)&0x4802040])
        question = Question.__new__(Question)
        question.me,question.messages,question.actions = 0,[],rows
        question.tell = SimpleNamespace(cards=cards)
        question.facts = dict(activating=dict(card=10938))
        question.now = SimpleNamespace(data=dict(prompt="RunList",subtype=141,selection=selection),
                                       semantic=[(142,0,cards.md[mid]) for mid in names])
        accept = question.name()
        self.assertEqual(question.messages,[bytes.fromhex("02030034020000"),
                                            bytes.fromhex("8e0003402080040201004007000040")])
        for kind in (1,2,4):
            index = next(i for i,mid in enumerate(names) if types(mid)&kind)
            self.assertEqual(accept(struct.pack("<I",cards.md[names[index]])),(index,()))
        for kind in (0x40,0x2000,0x800000,0x4000000):
            uid = next(mid for mid in pool if types(mid)&kind)
            with self.assertRaises(ValueError):
                accept(struct.pack("<I",cards.md[uid]))

    def test_chain_marker_rejects_wrong_zone_different_source_and_different_link(self):
        for phase in ("happen", "set", "run", "step", "link", "replace"):
            with self.subTest(phase=phase):
                t = Teller(Cards.load())
                t.field, t.me, t.out, t.made = Field(0), 0, [], [None]
                src = Card(12580477 if phase == "happen" else 43711255, wire.OPEN)
                t.field.zones[0, wire.SZONE, 0] = src
                t.CardHappen(0, 16398, 4968, 0, 4968)
                t.RunDialog(0, 0, 5, 0, 3801)
                t.ChainSet(0, 0, 8 if phase == "set" else 7, 1, 4968)
                if phase == "replace":
                    t.field.zones[0, wire.SZONE, 0] = Card(43711255, wire.OPEN)
                t.ChainRun(0, 1 if phase == "run" else 0, 7, 2 if phase == "link" else 1, 4968)
                t.ChainStep(0, 0, 8 if phase == "step" else 7, 0, 4968)
                self.assertFalse(any(m[0] == wire.CARD_HINT for m in t.out))

    def test_previous_full_monster_catalogue_keeps_its_response_indices(self):
        cards, old, new = Cards.load(), previous_monster_names(), monster_names()
        self.assertGreater(len(old), len(new))
        def request(names):
            rows = [dict(api="list", args=[i], card_id=mid, text_id=0) for i, mid in enumerate(names)]
            sel = dict(min=1, max=1, count=len(names), multi=False, picked=[], declaration="monster")
            return dict(frame=dict(window="RunList", subtype=143, choices=rows, selection=sel),
                        facts=dict(ask=["RunList", 0, 143, 0], texts=[[0, 0]]*len(names), field=[], players=[]))
        original, current = request(old), request(new)
        self.assertEqual(plain(original), plain(current))
        q = Question.__new__(Question)
        q.tell = SimpleNamespace(cards=cards)
        q.me, q.messages, q.actions = 0, [], original["frame"]["choices"]
        q.now = SimpleNamespace(data=dict(prompt="RunList", subtype=143, selection=original["frame"]["selection"]),
                                semantic=[(142, 0, cards.md[mid]) for mid in old])
        accept = q.name()
        self.assertEqual(accept(struct.pack("<I", cards.md[new[-1]])), (old.index(new[-1]), ()))
        with self.assertRaises(ValueError):
            accept(struct.pack("<I", cards.md[next(iter(set(old)-set(new)))]))
        q.actions[0]["card_id"] = q.actions[1]["card_id"]
        with self.assertRaises(ValueError):
            q.name()
        self.assertNotEqual(plain(original)[0]["selection"], plain(current)[0]["selection"])

    def test_exact_catalogue_without_physical_order_or_printing_duplicates(self):
        cards = Cards.load()
        names = monster_names()
        rows, selection = names_menu()
        self.assertLess(len(json.dumps(rows).encode()), LARGEST)
        self.assertEqual([r["card_id"] for r in rows], list(names))
        self.assertEqual(selection["count"], len(names))
        self.assertEqual(selection["declaration"], "monster")
        self.assertEqual(list(names), sorted(names))
        codes = [cards.art.get(cards.md[mid], cards.md[mid]) for mid in names]
        self.assertEqual(len(codes), len(set(codes)))
        self.assertTrue(all(cards.stats[code][0] & 0x4001 == 1 for code in codes))
        self.assertGreater(len(codes), 256)

    def test_an_enumerated_declaration_or_an_empty_other_list_stays_distinct(self):
        for args in (dict(kind=145), dict(kind=148,low=0), dict(kind=145,high=1), dict(kind=148,multi=True)):
            self.assertEqual(names_menu(**args), ([], None))
        rows, selection = names_menu(kind=145, items=[[31], [7], [31]])
        self.assertEqual([r["card_id"] for r in rows], [7, 31])
        self.assertNotIn("declaration", selection)

    def test_unrestricted_name_search_ignores_the_previous_physical_selector(self):
        stale = [[7,31,15,0,4,0],[11,55,15,0,2052,0]]
        rows, menu = names_menu(kind=140, high=1, items=stale)
        self.assertEqual(menu["declaration"], "card")
        self.assertEqual(tuple(row["card_id"] for row in rows), declarations()[0][140][1])
        seat = Seat.__new__(Seat)
        seat.e = Mock()
        seat.e.list.side_effect = AssertionError("do not read stale physical rows")
        seat.list(140, lambda *args:None)
        with self.assertRaisesRegex(ValueError, "catalogue choice"):
            unoffered(seat.e, "RunList", 0, 140, 0, None)
        ui = ref(42, m_ListType=16, m_InputFiled=ref(11))
        data = ref(17, listType=140, itemMax=2, itemIds=array([7,11]))
        self.assertEqual(MasterDuelReader.declaration_source(ui,data)[5], ())
        data.fields["listType"] = 145
        self.assertEqual(MasterDuelReader.declaration_source(ui,data)[5], (7,11))

    def test_typed_declaration_needs_the_matching_nonempty_predicate(self):
        for menu in ({}, {147:("monster",[7],[1])}, {147:("normal",[],[1])}):
            with patch("duelframe.shadow.engine.declarations",return_value=(menu,(),())):
                with self.assertRaisesRegex(ValueError,"invalid declaration"):
                    names_menu(kind=147, items=[[8]])

    def test_monster_declarations_ignore_an_illegal_leftover_row(self):
        for kind in (141,143,147):
            label, names, _ = declarations()[0][kind]
            stale = next(i for i in declarations()[0][140][1] if i not in names)
            for low, high, multi in ((1,1,False),(3,3,True),(0,0,False)):
                rows, selection = names_menu(kind=kind,low=low,high=high,multi=multi,items=[[stale]])
                self.assertEqual(selection["declaration"],label)
                self.assertEqual(tuple(r["card_id"] for r in rows),names)
                self.assertNotIn(stale, names)
            with self.assertRaisesRegex(ValueError,"catalogue choice"):
                unoffered(Mock(), "RunList", 0, kind, 0, None)
            ui = ref(42, m_ListType=19, m_InputFiled=ref(11))
            data = ref(17, listType=kind, itemMax=1, itemIds=array([stale]))
            self.assertEqual(MasterDuelReader.declaration_source(ui,data)[5],())

    def test_physical_row_count_cannot_open_an_unrestricted_search(self):
        status = dict(engine=140, view=56, inputting=True, opening=False, closing=False, items=1,
                      visible=False, waiting=False, search=False, confirm=False, grouped=0)
        source = (42, 17, 140, 16, 11, ())
        self.assertFalse(MasterDuelReader.declaration_ready(source,status))
        status.update(visible=True, waiting=True)
        self.assertFalse(MasterDuelReader.declaration_ready(source,status))
        status.update(search=True)
        self.assertTrue(MasterDuelReader.declaration_ready(source,status))
        status.update(search=False, grouped=1, confirm=True)
        self.assertTrue(MasterDuelReader.declaration_ready(source,status))
        status.update(visible=False)
        self.assertFalse(MasterDuelReader.declaration_ready(source,status))

    def test_sdk_wire_uses_type_and_preserves_response_mapping_after_reordering(self):
        cards = Cards.load()
        rows, selection = names_menu()
        rows.reverse()
        question = Question.__new__(Question)
        question.me, question.messages, question.actions = 1, [], rows
        question.tell = SimpleNamespace(cards=cards)
        question.now = SimpleNamespace(data=dict(prompt="RunList", subtype=143, selection=selection),
                                       semantic=[(142, 0, cards.md[r["card_id"]]) for r in rows])
        accept = question.name()
        self.assertEqual(question.messages, [bytes.fromhex("8e01020100000002010040")])
        code = cards.md[rows[-1]["card_id"]]
        self.assertEqual(accept(struct.pack("<I", code)), (len(rows)-1, ()))
        with self.assertRaises(ValueError):
            accept(bytes(4))
        semantic = question.now.semantic
        semantic[0], semantic[1] = semantic[1], semantic[0]
        with self.assertRaises(ValueError):
            question.name()
        semantic[0], semantic[1] = semantic[1], semantic[0]
        rows[1]["card_id"] = rows[0]["card_id"]
        with self.assertRaises(ValueError):
            question.name()
        self.assertEqual(question.messages[0][0], wire.ANNOUNCE_CARD)

    def test_exact_name_in_filtered_results_and_no_first_row_default(self):
        hand = Clicks.__new__(Clicks)
        hand.room = SimpleNamespace(me=0)
        option = dict(api="list", args=[376], card_id=17)
        prompt = SimpleNamespace(kind="SELECT_LIST", options=[], raw_data=dict(is_card_declare=True))
        self.assertIsNone(hand.move(prompt, ("RunList", 0, 143, 0), [option]))
        prompt.raw_data["declaration_source"] = (42, 100, 145, 18, 43)
        self.assertIsNone(hand.move(prompt, ("RunList", 0, 143, 0), [option]))
        self.assertIsNone(hand.move(prompt, ("RunList", 1, 145, 0), [option]))
        self.assertEqual(hand.move(prompt, ("RunList", 0, 145, 0), [option]), dict(declare_cid=17))
        prompt.raw_data["declaration_source"] = (42, 100, 143, 19, 43)
        self.assertEqual(hand.move(prompt, ("RunList", 0, 143, 0), [option]), dict(declare_cid=17))
        prompt.raw_data["is_card_declare"] = False
        self.assertIsNone(hand.move(prompt, ("RunList", 0, 143, 0), [option]))

    def test_unique_bidirectional_mapping_in_all_filtered_results(self):
        def index(entries, card=17):
            return MasterDuelActuator._declaration_index(ref(m_GroupedDataList=group(entries)), card)
        many = [ref(cardid=100+i, dataindex=i) for i in range(50)]
        target = ref(cardid=17, dataindex=65)
        self.assertEqual(index([*many, target]), 65)
        self.assertIsNone(index(many))
        self.assertIsNone(index([target, *many, ref(cardid=17, dataindex=51)]))
        self.assertIsNone(index([target, ref(cardid=12, dataindex=65)]))
        self.assertIsNone(index([None, target]))
        partial = group([target])
        partial.fields["_size"] = 2
        self.assertIsNone(MasterDuelActuator._declaration_index(ref(m_GroupedDataList=partial), 17))

    def test_disappearing_input_cancels_typing_and_releases_control(self):
        check = Mock(side_effect=[None, RuntimeError("changed")])
        with patch("duelframe.windows.screen._key") as key, patch("time.sleep"):
            with self.assertRaisesRegex(RuntimeError, "changed"):
                replace_text(Mock(), 1, "test", entered=0, submitted=0, check=check)
            self.assertEqual([(x.args[1], x.kwargs) for x in key.call_args_list], [(17, {}), (17, {"up": True})])


class Window(unittest.TestCase):
    def setUp(self):
        self.actor = a = MasterDuelActuator.__new__(MasterDuelActuator)
        a.reader, a.win = Mock(), Mock()
        a.win.get_client_geometry.return_value = (0, 0, 800, 600)
        self.work = ref(currentListData=ref(100, listType=143))
        a.reader._get_engine_work.return_value = self.work, None
        self.panel = ref(42, m_ListType=18, m_Open=True, m_IsWaitInput=True, m_UseDecideButton=True,
                         m_InputFiled=ref(43, m_InputButtonCache=ref(44),m_TMPInputFieldCache=ref(m_AllowInput=True)),
                         m_GroupedDataList=group([ref(cardid=17, dataindex=2)]),
                         m_SelectedList=group([]), m_DecideButton=ref(40, _interactable=True))
        self.hud = ref(cardSelectionList=self.panel)
        self.worker = ref(currentViewType=56, inputting=True)
        a.reader.declaration_status.side_effect = lambda *args: MasterDuelReader.declaration_status(a.reader, *args)
        a.reader._component_is_active.return_value = a.reader._btn_visible_on_screen.return_value = True
        a.reader._is_csl_visible.return_value = True
        a._get_live_roots = Mock(return_value=(None, self.worker, self.hud, None))
        a._read_list_item_table = Mock(return_value={2: ref(35)})
        a._is_csl_vertical = Mock(return_value=True)
        source = MasterDuelReader.declaration_source(self.panel, self.work.try_get("currentListData"))
        self.prompt = SimpleNamespace(raw_data=dict(is_card_declare=True, declaration_source=source),
                                      options=[SimpleNamespace(cid=17)], min_select=1)
        self.steps = []
        self.before, self.after = Mock(), Mock()

        def click(hwnd, button, label, steps, *, check, **kwargs):
            self.before(label)
            check()
            self.steps.append(label)
            self.after(label)
            return True, ""
        a._click_button = click

    def choose(self):
        with patch("duelframe.windows.actuator._vp_center", return_value=(300, 300)), patch("time.sleep"):
            return self.actor._exec_select_list(1, self.prompt, [], False, self.steps, 17)

    def tick(self, *args):
        self.panel.fields["m_SelectedList"] = group([2])

    def test_only_the_original_declaration_can_be_confirmed(self):
        self.after.side_effect = self.tick
        self.assertTrue(self.choose()[0])
        self.assertEqual(self.steps, ["ListItem[2:17]", "ListDecide"])

    def test_selection_checks_each_tick_and_confirm_against_the_original_panel(self):
        for problem in ("", "replace", "extra"):
            with self.subTest(problem=problem):
                self.setUp()
                chosen = []
                rows = tuple((i, i, i, 100+i, 20+i) for i in range(2))
                def prompt():
                    owner = 77 if problem == "replace" and chosen else self.panel.a
                    ticks = chosen + ([9] if problem == "extra" and len(chosen) == 2 else [])
                    binding = owner, 100, tuple(ticks), rows, "same"
                    options = [SimpleNamespace(index=i, label="card", meta={"ui_idx": i}) for i in (0, 1)]
                    return SimpleNamespace(options=options, min_select=2, raw_data={"list_binding":binding})
                def tick(label):
                    if label.startswith("ListItem"):
                        chosen.append(len(chosen))
                        self.panel.fields["m_SelectedList"] = group(chosen[:])
                self.actor.reader.read_snapshot.side_effect = lambda: SimpleNamespace(prompt=prompt())
                self.actor._list_item_ticked = Mock(return_value=True)
                self.actor._read_list_item_table.return_value = {0: ref(120), 1: ref(121)}
                self.after.side_effect = tick
                with patch("duelframe.windows.actuator._vp_center", return_value=(300, 300)), patch("time.sleep"):
                    if problem:
                        with self.assertRaises(RuntimeError):
                            self.actor._exec_select_list(1, prompt(), [0, 1], False, self.steps)
                        self.assertNotIn("ListDecide", self.steps)
                    else:
                        self.assertTrue(self.actor._exec_select_list(1, prompt(), [0, 1], False, self.steps)[0])
                        self.assertEqual(self.steps, ["ListItem[0:card]", "ListItem[1:card]", "ListDecide"])

    def deck_names(self):
        names = [11, 17, 17, 18, 18, 19, 20, 21, 22, 23, 24, 25, 26, 26]
        data = self.work.try_get("currentListData")
        data.fields.update(listType=145, itemIds=array(names), itemMax=len(names))
        shown = [ref(cardid=cid, dataindex=i) for i, cid in enumerate(reversed(names))]
        # Place the two copies at UI indices 2 and 12, independently of deck order.
        shown[2], shown[11] = ref(cardid=17, dataindex=2), ref(cardid=25, dataindex=11)
        self.panel.fields.update(m_GroupedDataList=group(shown), m_Open=False, m_IsWaitInput=False)
        self.prompt.raw_data.update(declaration_source=MasterDuelReader.declaration_source(self.panel, data))
        self.prompt.options = [SimpleNamespace(cid=x.try_get("cardid")) for x in shown]
        self.actor.reader._is_csl_visible.return_value = False
        self.actor._game_name = Mock(side_effect=AssertionError("unexpected search"))
        return names

    def test_copies_of_a_single_enumerated_name_are_one_answer(self):
        self.deck_names()
        self.after.side_effect = self.tick
        self.assertTrue(self.choose()[0])
        self.assertEqual(self.steps, ["ListItem[2:17]", "ListDecide"])

    def art_names(self):
        names = self.deck_names()
        unused = list(range(len(names)))
        rows = self.panel.try_get("m_GroupedDataList").as_list(len(names))
        for row in rows:
            i = next(i for i in unused if names[i] == row.try_get("cardid"))
            unused.remove(i)
            row.fields.update(listIndexForEngine=i)
        return rows

    @patch("duelframe.windows.actuator._declaration_prints", return_value={17: 71, 18: 81, 117: 71, 118: 81})
    def test_other_prints_on_the_target_and_unrelated_rows_are_still_one_name(self, _):
        rows = self.art_names()
        for row in rows:
            if row.try_get("cardid") in (17, 18):
                row.fields["cardid"] += 100
        self.after.side_effect = self.tick
        self.assertTrue(self.choose()[0])
        self.assertEqual(self.steps, ["ListItem[2:17]", "ListDecide"])

    @patch("duelframe.windows.actuator._declaration_prints", return_value={17: 71, 117: 71})
    def test_incomplete_or_conflicting_art_binding_never_uses_a_different_row(self, _):
        rows = self.art_names()
        self.after.side_effect = self.tick
        for change in [dict(cardid=99), dict(listIndexForEngine=-1),
                       dict(listIndexForEngine=rows[0].try_get("listIndexForEngine"))]:
            with self.subTest(change=change):
                old = dict(rows[2].fields)
                rows[2].fields.update(change)
                with self.assertRaises(RuntimeError):
                    self.choose()
                self.assertEqual(self.steps, [])
                rows[2].fields.clear()
                rows[2].fields.update(old)

    @patch("duelframe.windows.actuator._declaration_prints", return_value={17: 71, 117: 71})
    def test_swapped_indices_are_invalid_even_when_every_engine_row_is_present(self, _):
        rows = self.art_names()
        a, b = rows[0].fields, rows[2].fields
        a["listIndexForEngine"], b["listIndexForEngine"] = b["listIndexForEngine"], a["listIndexForEngine"]
        with self.assertRaises(RuntimeError):
            self.choose()
        self.assertEqual(self.steps, [])

    @patch("duelframe.windows.actuator._declaration_prints", return_value={17: 71, 117: 71})
    def test_changed_engine_index_is_checked_again_at_confirmation(self, _):
        rows = self.art_names()
        rows[2].fields.update(cardid=117)
        def change(label):
            if label == "ListDecide":
                rows[2].fields.update(listIndexForEngine=rows[0].try_get("listIndexForEngine"))
        self.before.side_effect = change
        self.after.side_effect = self.tick
        with self.assertRaises(RuntimeError):
            self.choose()
        self.assertEqual(self.steps, ["ListItem[2:17]"])

    def test_deck_order_can_change_without_changing_the_name(self):
        names = self.deck_names()
        self.before.side_effect = lambda *_: names.reverse()
        self.after.side_effect = self.tick
        self.assertTrue(self.choose()[0])
        self.assertEqual(self.steps, ["ListItem[2:17]", "ListDecide"])

    def test_a_changed_or_truncated_name_list_cannot_be_confirmed(self):
        names = self.deck_names()
        self.after.side_effect = self.tick
        def change(label):
            if label == "ListDecide":
                names[0] = 12
        self.before.side_effect = change
        with self.assertRaises(RuntimeError):
            self.choose()
        self.assertEqual(self.steps, ["ListItem[2:17]"])
        names.pop()
        with self.assertRaises(RuntimeError):
            self.choose()
        self.assertEqual(self.steps, ["ListItem[2:17]"])

    def test_duplicate_disappearing_cannot_turn_into_a_unique_search_hit(self):
        self.deck_names()
        self.after.side_effect = self.tick
        def change(label):
            if label == "ListDecide":
                self.panel.try_get("m_GroupedDataList").as_list(14)[12].fields.update(cardid=99)
        self.before.side_effect = change
        with self.assertRaises(RuntimeError):
            self.choose()
        self.assertEqual(self.steps, ["ListItem[2:17]"])

    def test_simultaneous_changes_to_non_target_rows_cannot_reuse_the_same_window(self):
        names = self.deck_names()
        self.after.side_effect = self.tick
        def change(label):
            if label == "ListDecide":
                names[0] = 99
                self.panel.try_get("m_GroupedDataList").as_list(14)[13].fields.update(cardid=99)
        self.before.side_effect = change
        with self.assertRaises(RuntimeError):
            self.choose()
        self.assertEqual(self.steps, ["ListItem[2:17]"])

    def test_hidden_input_never_receives_a_search(self):
        self.panel.fields["m_GroupedDataList"] = group([])
        self.actor.reader._btn_visible_on_screen.return_value = False
        self.actor._game_name = Mock(return_value="name")
        with self.assertRaises(RuntimeError):
            self.choose()
        self.assertEqual(self.steps, [])

    def test_search_results_must_remain_unique(self):
        self.panel.fields["m_GroupedDataList"] = group([])
        self.actor._game_name = Mock(return_value="name")
        def filter_rows(*args, **kw):
            self.panel.fields.update(m_GroupedDataList=group([ref(cardid=17, dataindex=i) for i in (2, 3)]))
        with patch("duelframe.windows.screen.replace_text", side_effect=filter_rows), self.assertRaises(RuntimeError):
            self.choose()
        self.assertEqual(self.steps, ["DeclareInput", "declare_search[17]"])

    def test_automatic_text_focus_requires_no_hover_or_extra_click(self):
        self.panel.fields["m_GroupedDataList"] = group([])
        field = self.panel.try_get("m_InputFiled")
        field.fields.update(m_inputFieldActivated=True)
        self.actor._game_name = Mock(return_value="name")
        def search(*args, check, **kw):
            check()
            self.panel.fields.update(m_GroupedDataList=group([ref(cardid=17, dataindex=2)]))
        self.after.side_effect = self.tick
        with patch("duelframe.windows.screen.replace_text", side_effect=search):
            self.assertTrue(self.choose()[0])
        self.assertEqual(self.steps, ["declare_input_focused", "declare_search[17]", "ListItem[2:17]", "ListDecide"])

    def test_automatic_focus_cannot_follow_a_different_editor(self):
        for change in ({}, dict(m_inputFieldActivated=False), dict(m_TMPInputFieldCache=ref(1001, m_AllowInput=True)),
                       dict(m_TMPInputFieldCache=ref(m_AllowInput=False))):
            with self.subTest(change=change):
                self.setUp()
                self.panel.fields["m_GroupedDataList"] = group([])
                field = self.panel.try_get("m_InputFiled")
                field.fields.update(m_inputFieldActivated=True)
                self.actor._game_name = Mock(return_value="name")
                def search(*args, check, **kw):
                    check()
                    field.fields.update(change)
                    if not change:
                        self.actor.reader._btn_visible_on_screen.return_value = False
                    check()
                with patch("duelframe.windows.screen.replace_text", side_effect=search), self.assertRaises(RuntimeError):
                    self.choose()
                self.assertEqual(self.steps, ["declare_input_focused"])

    def single_name(self, kind=148):
        data = self.work.try_get("currentListData")
        data.fields.update(listType=kind, itemMax=1, itemIds=array([17]))
        self.prompt.raw_data.update(declaration_source=MasterDuelReader.declaration_source(self.panel, data))

    def test_enumerated_panel_has_a_visible_control_while_standard_list_flags_are_clear(self):
        self.panel.fields.update(m_IsWaitInput=False, m_Open=False)
        self.single_name()
        self.worker.fields.update(currentViewType=11)
        self.actor.reader._is_csl_visible.return_value = False
        self.after.side_effect = self.tick
        self.assertTrue(self.choose()[0])
        self.assertEqual(self.steps, ["ListItem[2:17]", "ListDecide"])

    def test_empty_enumerated_request_never_types_or_clicks_a_cached_name(self):
        data = self.work.try_get("currentListData")
        for kind in (145,148):
            data.fields.update(listType=kind,itemMax=0,itemIds=array([]))
            source = MasterDuelReader.declaration_source(self.panel,data)
            self.prompt.raw_data.update(declaration_source=source)
            status = self.actor.reader.declaration_status(self.worker,self.panel,data)
            self.assertFalse(MasterDuelReader.declaration_ready(source,status))
            with patch("duelframe.windows.screen.replace_text") as typed, self.assertRaises(RuntimeError):
                self.choose()
            typed.assert_not_called()
            self.before.assert_not_called()
            self.assertFalse(self.steps)

    def test_a_stale_list_without_visible_controls_is_not_an_input(self):
        self.panel.fields.update(m_IsWaitInput=False, m_Open=False)
        self.single_name()
        self.worker.fields.update(currentViewType=11)
        self.actor.reader._is_csl_visible.return_value = False
        self.actor.reader._btn_visible_on_screen.return_value = False
        with self.assertRaises(RuntimeError):
            self.choose()
        self.assertEqual(self.steps, [])

    def test_reader_and_actuator_use_the_same_live_enumerated_panel(self):
        self.panel.fields.update(m_IsWaitInput=False, m_Open=False, m_ListType=27)
        self.panel.fields.pop("m_InputFiled")
        self.single_name(148)
        self.worker.fields.update(currentViewType=11)
        reader = self.actor.reader = MasterDuelReader.__new__(MasterDuelReader)
        reader.db = Mock()
        reader.db.name_by_cid.return_value = "visible name"
        reader._get_engine_work = Mock(return_value=(self.work, None))
        reader._ctx = Mock()
        reader._is_csl_visible = Mock(return_value=False)
        reader._component_is_active = Mock(return_value=True)
        reader._btn_visible_on_screen = Mock(return_value=False)
        def read():
            return reader._build_prompt(DuelSnapshot(), ref(), self.worker, self.hud, self.work, 0, {}, {}, {})
        self.assertIsNone(read())
        reader._btn_visible_on_screen.return_value = True
        for ui in (27, 148):
            self.panel.fields["m_ListType"] = ui
            self.prompt = read()
            self.assertEqual(self.prompt.kind, "SELECT_LIST")
            self.assertTrue(self.prompt.raw_data["is_card_declare"])
            self.assertEqual(self.prompt.raw_data["declaration_source"][2:4], (148, ui))
        self.after.side_effect = self.tick
        self.assertTrue(self.choose()[0])
        self.assertEqual(self.steps, ["ListItem[2:17]", "ListDecide"])
        self.panel.fields["m_Closing"] = True
        self.assertIsNone(read())

    def test_no_confirm_for_the_next_window_even_if_its_index_matches(self):
        def swap(*args):
            self.tick()
            self.work.fields["currentListData"] = ref(101, listType=143)
        self.after.side_effect = swap
        with self.assertRaises(RuntimeError):
            self.choose()
        self.assertEqual(self.steps, ["ListItem[2:17]"])

    def test_auto_submit_does_not_touch_the_following_panel(self):
        self.panel.fields["m_UseDecideButton"] = False
        self.after.side_effect = lambda *args: self.hud.fields.update(cardSelectionList=ref(45))
        self.assertTrue(self.choose()[0])
        self.assertEqual(self.steps, ["ListItem[2:17]"])

    def test_changed_row_or_window_at_press(self):
        for change in [dict(m_ListType=10), dict(m_IsWaitInput=False, m_Closing=True),
                       dict(m_GroupedDataList=group([ref(cardid=99, dataindex=2)]))]:
            with self.subTest(change=list(change)):
                old = dict(self.panel.fields)
                self.before.side_effect = lambda *args: self.panel.fields.update(change)
                with self.assertRaises(RuntimeError):
                    self.choose()
                self.assertEqual(self.steps, [])
                self.panel.fields.update(old)

    def test_ended_input_even_with_the_same_view_blocks_both_presses(self):
        self.single_name()
        for selected in (False, True):
            self.worker.fields["inputting"] = True
            if selected:
                self.tick()
            self.before.side_effect = lambda *args: self.worker.fields.update(inputting=False)
            with self.assertRaises(RuntimeError):
                self.choose()
            self.assertEqual(self.steps, [])

    def test_unavailable_pointer_does_not_consume_a_declaration(self):
        self.actor.reader.ensure_connected.return_value = True, ""
        self.actor.win.input_available.return_value = False
        with patch("duelframe.windows.actuator.IS_WINDOWS", True), self.assertRaises(Suspended):
            self.actor.execute(declare_cid=17, wait_next=False)
        self.actor.win.left_click.assert_not_called()

    def test_already_selected_must_still_match_at_confirmation(self):
        self.tick()
        self.before.side_effect = lambda *args: self.panel.fields.update(m_SelectedList=group([2, 3]))
        with self.assertRaises(RuntimeError):
            self.choose()
        self.assertEqual(self.steps, [])
