"""Phase list aliases must not create a second activation."""
from copy import deepcopy
import struct
from unittest import TestCase
from unittest.mock import patch

from duelframe import Cards
from duelframe.md.request import Reader
from duelframe.md.view import Converter, tables
from duelframe.room import wire
from duelframe.room.ask import Question
from duelframe.room.field import Field
from duelframe.room.tell import Teller


def scene(p=0):
    # An effect with script description zero of its card, not the
    # activation of the trap itself.
    mid,zone = 12982,9
    word = 11<<16 | mid
    counts = [[0]*18 for _ in range(2)]
    counts[p][zone] = 1
    board = dict(my_player=p,turn_player=p,turn=4,phase=1,lp=[8000,8000],counts=counts,
                 cards=[dict(card_id=mid,locate=zone,player=p,index=0,face_up=True)])
    actions = [dict(api="command",args=[p,zone,0,3],card_id=mid,text_id=0),
               dict(api="command",args=[p,18,0,3],phase_item=1,candidate_slot=[p,zone,0],card_id=mid,text_id=word),
               dict(api="pass",args=[],card_id=0,text_id=0)]
    facts = dict(ask=["WaitInput",4,0,2],chain=[],texts=[[word],[word],[0]],forced=[1],log=[])
    return dict(frame=dict(board=board,choices=actions,window="WaitInput",subtype=4,selection=None),facts=facts)


class PhaseAlias(TestCase):
    def test_single_forced_entry_and_original_slot(self):
        cards = Cards.load()
        for p in (0,1):
            said = scene(p)
            reader = Reader(cards)
            read = reader.read(said,[])
            self.assertEqual(read.seen,[1])
            self.assertEqual(read.aliases,{0:1})
            self.assertFalse(read.same)
            facts = said["facts"]
            conv = Converter(cards,*tables())
            conv.time = 2
            aux = conv.menu(facts,read.data,read.menu,read.board.rows,16,read.seen,0)
            teller = Teller(cards)
            teller.me,teller.field,teller.slots = p,Field(0),{(p,9,0):(p,wire.SZONE,2,1)}
            q = Question(teller,conv,read,dict(msg=16,menu_aux=aux),facts,{})
            self.assertEqual([x[0] for x in q.messages],[wire.HINT,wire.SELECT_CHAIN])
            packet = q.messages[-1]
            self.assertEqual(packet[1:4],bytes((p,1,1)))
            self.assertEqual(struct.unpack_from("<2BI4BI",packet,12),
                             (0,1,9030160,p,wire.SZONE,2,1,9030160*16))
            k,steps = q.read(bytes(4))
            self.assertEqual((read.seen[k],steps),(1,()))
            reader.answered(0)
            self.assertEqual(reader.last[-1],(p,18,0,3))

    def test_distinct_activations_and_repeated_triggers_remain_separate(self):
        said = scene()
        frame,facts = said["frame"],said["facts"]
        board,actions = frame["board"],frame["choices"]
        alias = lambda:Reader.phase_aliases(actions,board,facts)
        self.assertEqual(alias(),{0:1})
        word = actions[1]["text_id"]
        with patch.dict(facts,texts=[[word,0],[word,0],[0,0]]):
            self.assertEqual(alias(),{0:1})
        for obj,update in ((actions[1],dict(phase_item=0)),(actions[1],dict(candidate_slot=[0,8,0])),
                           (actions[1],dict(candidate_slot=None)),(actions[0],dict(args=[0,9,0,4])),
                           (actions[0],dict(card_id=222)),(board["cards"][0],dict(face_up=False)),
                           (facts,dict(forced=[])),(facts,dict(opens={"0":[11,12]})),
                           (facts,dict(texts=[[word+65536],[word],[0]])),
                           (facts,dict(texts=[[word,22],[word],[0]]))):
            with patch.dict(obj,update):
                self.assertEqual(alias(),{})
        # Multiple phase-list rows denote actual trigger multiplicity.
        actions.insert(2,dict(deepcopy(actions[1]),args=[0,18,1,3]))
        facts["texts"].insert(2,[word])
        self.assertEqual(alias(),{})

    def test_compulsory_effect_cannot_alias_a_repeated_phase_entry(self):
        for kind in (0,1,2,4):
            said = scene()
            choices = said["frame"]["choices"]
            facts = said["facts"]
            choices.insert(1,dict(choices[1],phase_item=kind,args=[0,18,1,3]))
            facts["texts"].insert(1,facts["texts"][1])
            facts["forced"] = [2]
            read = Reader(Cards.load()).read(said,[])
            self.assertFalse(read.aliases)
            self.assertIn(0,read.seen)
            reader = Reader(Cards.load())
            reader.read(said,[])
            reader.answered(0)
            self.assertEqual(reader.last[-1],(0,9,0,3))
