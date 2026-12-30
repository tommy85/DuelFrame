"""Compare public SDK effect descriptions with routed YGOPro messages."""
from types import SimpleNamespace
import unittest

from duelframe import Cards
from duelframe.md.view import ACTIVATE, CANCEL, UNUSED, Converter, tables
from duelframe.room.ask import Question, Step
from duelframe.room.field import Card, Field
from duelframe.room.tell import Teller


class NativeDescriptions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cards = Cards.load()
        cls.mid = {code: mid for mid, code in cls.cards.md.items()}

    def setUp(self):
        self.teller = Teller(self.cards)
        self.teller.field, self.teller.out = Field(0), []
        self.teller.facts = {}

    def activate(self, player, zone, code, number):
        t, mid = self.teller, self.mid[code]
        t.made = [dict(row=[0] * 23 + [1], side=player, text=Converter(self.cards, *tables()).text(mid, number))]
        t.CardHappen(0, 1 << 14 | zone << 1 | player, mid, number << 16, mid)
        return t.out[-1]

    def test_summon_trigger_and_its_clone_have_different_native_chain_packets(self):
        # Both events disclose printed number 11. YGOPro names the first
        # effect when the source arrives and its clone when the opponent
        # Special Summons a different monster.
        t, code = self.teller, 33698022
        t.field.put(Card(code), 0, 2, 1)
        t.RunSpSummon(0, 1 << 14 | 2 << 1, 0, 0, self.mid[code])
        self.assertEqual(t.system_description(self.mid[code], 11, (0, 2, 0)), 0)
        t.CutinSuccess(0, 0, 0, 0, 0)
        self.assertEqual(self.activate(0, 2, code, 11), bytes.fromhex("46e630020200040201000402600e232001"))
        self.assertEqual(t.system_description(self.mid[code], 11, (0, 2, 0)), 0)
        t.field.put(Card(code), 1, 0, 1)
        t.field.put(Card(70095154), 0, 2, 1)
        t.RunSpSummon(0, 1 << 14 | 2 << 1, 0, 0, self.mid[70095154])
        t.CutinSuccess(0, 0, 0, 0, 0)
        self.assertEqual(self.activate(1, 0, code, 11), bytes.fromhex("46e630020201040001010400610e232001"))
        t.field.put(Card(code), 1, 0, 1)
        self.assertEqual(t.system_description(self.mid[code], 11, (1, 0, 0)), 0)

    def test_other_summon_must_be_face_up_and_meet_the_public_level(self):
        code, other = 33698022, 70095154
        for who, face, level in ((15025844, True, 4), (other, False, 8), (other, True, 3), (0, True, 0)):
            with self.subTest(code=who, face=face, level=level):
                t = Teller(self.cards)
                t.field, t.out = Field(0), []
                for i in (1, 2):
                    t.field.put(Card(code), 0, i, 1)
                t.RunSpSummon(0, 1 << 14 | 2 << 1, 0, 0, self.mid[code])
                t.CutinSuccess(0, 0, 0, 0, 0)
                t.field.put(Card(who), 1, 0, 1 if face else 8)
                mid = self.mid.get(who, 0)
                t.board = dict(cards=[dict(player=1, locate=0, index=0, card_id=mid, face_up=face, level=level)])
                t.RunSpSummon(0, int(face) << 14 | 1, 0, 0, mid)
                t.CutinSuccess(0, 0, 0, 0, 0)
                self.assertEqual(t.system_description(self.mid[code], 11, (0, 2, 0)), code * 16)
                self.assertEqual(t.system_description(self.mid[code], 11, (0, 1, 0)), 0)
                t.CardFlipTurn(0, 2 << 1, 0, 0, self.mid[code])
                t.CardFlipTurn(0, 1 << 14 | 2 << 1, 1, 0, self.mid[code])
                self.assertEqual(t.system_description(self.mid[code], 11, (0, 2, 0)), 0)

    def test_a_departed_source_cannot_retain_a_summon_trigger(self):
        t, code = self.teller, 33698022
        x = Card(code)
        t.field.put(x, 0, 2, 1)
        t.RunSpSummon(0, 1 << 14 | 4, 0, 0, self.mid[code])
        t.CutinSuccess(0, 0, 0, 0, 0)
        t.rows = [["CardMove", 0, 1 << 14 | 4, 1 << 14 | 32, self.mid[code]]]
        t.CardMove(0, *t.rows[0][1:])
        self.assertNotIn(x, t.summon_source)

    def test_union_uses_the_native_literal_for_each_zone(self):
        t, code = self.teller, 67159705
        mid = self.mid[code]
        t.field.put(Card(code), 0, 1, 1)
        self.assertEqual(self.activate(0, 1, code, 11), bytes.fromhex("4699c60004000401010004012c04000001"))
        for zone, text in ((1, 1068), (7, 1152)):
            question = Question.__new__(Question)
            question.tell, question.convert = t, SimpleNamespace(window=False)
            question.now = SimpleNamespace(semantic=[[0, 0, code, [0, zone, 0]]])
            question.aux, question.actions = [[0] * 7], [dict(api="command")]
            question.facts = dict(texts=[[10 << 16 | mid]])
            self.assertEqual(question.lines(0), [(text, ())])
        self.assertEqual(t.system_description(mid, 11, None), 0)
        self.assertEqual(t.system_description(mid, 11, (0, 13, 0)), 0)
        self.assertEqual(t.system_description(mid, 11, (0, 2, 1)), 0)

    def test_opened_union_effects_keep_their_zone_order_and_follow_up(self):
        code = 67159705
        mid = self.mid[code]
        question = Question.__new__(Question)
        question.tell, question.convert = self.teller, Converter(self.cards, *tables())
        question.convert.window = False
        question.now = SimpleNamespace(semantic=[[0, 0, code, [0, 7, 0]]], seen=[0])
        question.aux, question.actions = [[0] * 7], [dict(api="command")]
        release, destroy = 10 << 16 | mid, 11 << 16 | mid
        question.facts = dict(texts=[[0, 0]], opens={"0": [release, destroy]})
        self.assertEqual(question.lines(0), [(1152, (Step("option", release),)),
                                             (code * 16 + 2, (Step("option", destroy),))])
        question.now.semantic[0][3] = None
        self.assertEqual(question.lines(0)[0][0], 0)

    def test_only_enabled_grave_effect_has_the_native_activation_bytes(self):
        # A face-up Warrior without any equipped monster permits only
        # Turpin's equip effect. The other enabled line is Cancel.
        code = 89809665
        mid = self.mid[code]
        q = Question.__new__(Question)
        q.tell, q.convert = self.teller, Converter(self.cards, *tables())
        q.tell.me = 0
        q.tell.slots = {(0,16,15):(0,16,15,1)}
        q.convert.window = False
        q.now = SimpleNamespace(semantic=[[11, ACTIVATE, code, (0,16,15)]], seen=[6])
        q.aux, q.actions = [[0] * 7], [dict(api="command",card_id=mid,args=[0,16,16,3])]
        q.ops = [ACTIVATE]
        summon, equip = 10 << 16 | mid, 11 << 16 | mid
        q.facts = dict(texts=[[0, 0]], opens={})
        for enabled in ([equip, UNUSED], [UNUSED, equip]):
            q.facts["opens"]["6"] = enabled
            effects = q.commands(ACTIVATE)
            self.assertEqual(effects, [(0, code * 16 + 1, ())])
            self.assertEqual(q.listed(effects, "I", lambda k, text: (text,)),
                             bytes.fromhex("01 01635a05 00100f 1130a655"))
            self.assertEqual(q.command(b"\x05\0\0\0", [[]]*5 + [effects], {}), (0, ()))
        q.facts["opens"]["6"] = [summon, UNUSED]
        self.assertEqual(q.lines(0), [(code * 16, ())])
        q.facts["opens"]["6"] = [equip, UNUSED, summon]
        self.assertEqual(q.commands(ACTIVATE), [(0, code * 16, (Step("option", summon),)),
                                              (0, code * 16 + 1, (Step("option", equip),))])
        for offered in ([equip], [UNUSED], [UNUSED, UNUSED], [equip, UNUSED, UNUSED],
                        [UNUSED, 10 << 16 | self.mid[67159705]], [mid, UNUSED]):
            q.facts["opens"]["6"] = offered
            self.assertEqual(q.lines(0), [(0, ())])

    def test_a_pair_of_unnamed_triggers_has_two_wire_indices(self):
        # A Link Summon's material can trigger on going to the grave,
        # then on another monster being tributed to negate that summon.
        code, slot = 1855886, (1,16,5)
        mid = self.mid[code]
        v = Converter(self.cards, *tables())
        v.window = False
        rows = [dict(api="list",args=[k],card_id=mid,text_id=(10+k)<<16 | mid,
                     candidate_slot=list(slot)) for k in (0,1)]
        rows.append(dict(api="pass",args=[],card_id=0,text_id=0))
        semantic = [(16,ACTIVATE,code,slot,None,"list",(k,)) for k in (0,1)]
        semantic.append((16,CANCEL,0,None,None,"pass",()))
        data = dict(prompt="RunList",subtype=39,me=1,actions=rows)
        seen = [0,1,2]
        def valid():
            return v.unlabelled_triggers(data,semantic,[("same",),("same",),("pass",)],seen)
        self.assertTrue(valid())
        t = self.teller
        t.me, t.slots = 1,{slot:(1,16,5,5)}
        now = SimpleNamespace(semantic=semantic,seen=seen,data=data,same={},menu=[[0]*6 for _ in rows])
        q = Question(t,v,now,dict(msg=16,menu_aux=[[0]*7 for _ in rows]),dict(texts=[[0] for _ in rows]),{})
        # The two action records from the native core are byte-identical.
        native = bytes.fromhex("1001027f0000880000000000" + "00008e511c000110050500000000"*2)
        message, = q.messages
        self.assertEqual(message[:4],native[:4])
        self.assertEqual(message[12:],native[12:])
        for index,selection in ((0,0),(1,1),(-1,2)):
            self.assertEqual(q.read(index.to_bytes(4,"little",signed=True)),(selection,()))
        # The two original buttons have different consequences. The
        # first searches the deck and the second pays a graveyard cost.
        self.assertEqual([rows[q.read(k.to_bytes(4,"little"))[0]]["text_id"]>>16
                          for k in (0,1)],[10,11])
        rows[0]["text_id"],rows[1]["text_id"] = rows[1]["text_id"],rows[0]["text_id"]
        self.assertFalse(valid())
        rows[0]["text_id"],rows[1]["text_id"] = rows[1]["text_id"],rows[0]["text_id"]
        for key,value in (("text_id",rows[0]["text_id"]),("text_id",15<<16|mid),
                          ("text_id",11<<16|mid+1),("candidate_slot",[1,16,4]),
                          ("args",[0]),("api","command")):
            saved = rows[1][key]
            rows[1][key] = value
            self.assertFalse(valid(),key)
            rows[1][key] = saved
        seen[1] = 0
        self.assertFalse(valid())
        seen[1] = 1
        data["prompt"] = "WaitInput"
        self.assertFalse(valid())
        data["prompt"] = "RunList"
        rows[1]["candidate_slot"] = [1,16,4]
        semantic[1] = (16,ACTIVATE,code,(1,16,4),None,"list",(1,))
        self.assertFalse(valid())

    def test_plain_activation_and_the_face_up_effect_remain_distinct(self):
        t, code = self.teller, 80604091
        t.field.put(Card(code), 0, 8, 1)
        self.assertEqual(self.activate(0, 8, code, 11), bytes.fromhex("46bbebcd0400080101000801b0bbde4c01"))
        conv = Converter(self.cards, *tables())
        self.assertIsNone(conv.text(self.mid[code], 0))
        self.assertIsNone(conv.listed(10805153, 11))
        self.assertEqual(conv.listed(10805153, 12), 0)
        self.assertEqual(conv.listed(18789533, 11), conv.listed(18789533, 12))
