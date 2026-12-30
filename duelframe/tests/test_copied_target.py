"""A disclosed copied target constrains a class but never a hidden name."""
from copy import deepcopy
from types import SimpleNamespace as Obj
from unittest import TestCase
from unittest.mock import Mock,patch

from duelframe.cards import ATTRIBUTES,RACES
from duelframe.shadow import eligibility as rules
from duelframe.shadow.base import DECK,EXTRA,GRAVE,LARGE
from duelframe.shadow.shadow import Shadow


class CopiedTarget(TestCase):
    def setUp(self):
        self.table = {
            60:(0x21,1,1,4),61:(2,0,0,0),62:(0x21,ATTRIBUTES[2],RACES[3],6),
            63:(0x41,ATTRIBUTES[2],RACES[3],6),64:(0x41,ATTRIBUTES[2],RACES[3],5),
            65:(0x61,ATTRIBUTES[2],RACES[3],5),66:(0x41,ATTRIBUTES[1],RACES[3],5)}
        ctx = patch.multiple(rules,PRINTED=self.table,CARD_TYPES={60:1,61:2,62:1},
                             EXTRA_MONSTERS=frozenset((63,64,65,66)))
        ctx.start()
        self.addCleanup(ctx.stop)
        rules.different_level_fusion.cache_clear()
        self.addCleanup(rules.different_level_fusion.cache_clear)
        s = self.s = Shadow.__new__(Shadow)
        s.cursor,s.next,s.me,s.him,s.waiting = 6,0,0,1,None
        s.want = [["CardHappen",16389,60,12<<16,60],["RunDialog",1,4,11<<16|60,0],
                  ["LifeDamage",1,-900,513,0],["LifeDamage",1,-900,512,0],
                  ["CardMove",1<<24,31,16417,61],["DeckShuffle",1,0,0,0],
                  ["CardLockon",0,1,0,0],["ChainSet",257,2,1,60]]
        s.held_by_row = {4:7}
        s.uids = [3,0,0,0,7,0,0,0]
        s.public = Obj(chain=[],locked=[],shown={EXTRA:({}, {})},resolving=None,
                       activating=dict(player=1,zone=2,card=60,effect=12,uid=3))
        s.seat = Obj(stays={7:(2,1,GRAVE,61)},visible={},met=set(),pile_entry={7:2})
        s.arrivals = Obj(entered={2:5},movement={2:2})
        s.told = set()
        counts = [[0]*18 for _ in (0,1)]
        counts[1][2],counts[0][1] = 1,1
        counts[1][EXTRA],counts[1][DECK],counts[1][GRAVE] = 1,12,1
        def field(p,z,mid):
            return dict(player=p,locate=z,index=0,card_id=mid,level=6,face_up=True)
        self.board = dict(counts=counts,cards=[field(1,2,60),field(1,GRAVE,61),field(0,1,62)],
                          my_player=0,turn_player=1,lp=[7000,7100],turn=4,phase=2)
        ask = ["RunDialog",4,1,3]
        self.facts = dict(ask=ask,chain=[dict(number=1,player=1,zone=2,card=60,effect=12,state=0,
                          targets=[[0,1,0]],now=[1,2,0])],locked=[],activating=None,resolving=None,
                          field=[dict(at=[0,1],type=3,attribute=2)],extra=[],log_at=0,log=deepcopy(s.want),
                          happened=[dict(turn=4,player=1,zone=2,card=60,effect=12)])
        packet = dict(facts=self.facts,frame=dict(board=self.board,window="RunDialog",subtype=4))
        s.asked = [dict(ask=ask,end=8,said=[packet])]
        state = deepcopy(counts)
        def engine(op,*args):
            if op=="DuelGetCardNum": return state[args[0]][args[1]]
            if op=="DuelGetCardFace": return int(args[1]!=EXTRA)
            return dict(DuelWhichTurnNow=1,DuelGetTurnNum=4,DuelGetLP=7100,DuelGetCurrentPhase=2)[op]
        s.e = Mock(side_effect=engine,waiting=None)
        s.e.basic.return_value = [62,62,0,0,0,0,3,2,0,6,0,0]
        s.pile = lambda p,z:{(1,EXTRA):[9],(1,GRAVE):[7]}.get((p,z),[])
        s.uid = lambda p,z,i:{(1,2,0):3,(1,16,0):7,(0,1,0):4,(1,14,0):9}.get((p,z,i))
        s.card = {3:60,7:61,4:62,9:LARGE}.get
        s.loose = lambda u:u==9
        s.way = lambda u:0
        s.excluded = set()

    def test_witness_is_an_unused_different_level_non_effect_fusion(self):
        s = self.s
        self.assertEqual(rules.copied_target(s,6,8),{9:64})
        self.assertEqual(s.card(9),LARGE)
        self.assertFalse(rules.copied_target(s,5,8))
        self.assertFalse(rules.copied_target(s,6,7))
        s.waiting = ("WaitInput",9,61,0,1)
        self.assertFalse(rules.copied_target(s,6,8))
        s.e.waiting = s.waiting
        self.assertEqual(rules.copied_target(s,6,8),{9:64})

    def test_no_substitution_into_an_identified_or_previously_reserved_slot(self):
        s = self.s
        for zone in (s.seat.met,s.told):
            zone.add(9)
            self.assertFalse(rules.copied_target(s,6,8))
            zone.clear()
        with patch.dict(self.facts,extra=[[1,0,63]]):
            self.assertFalse(rules.copied_target(s,6,8))
        with patch.dict(self.facts,pile_names=[[1,GRAVE,0,61,68,3]]):
            self.assertFalse(rules.copied_target(s,6,8))
        for obj,key,val in ((s.seat.stays,7,(2,0,GRAVE,61)),(s.seat.pile_entry,7,3),
                            (s.arrivals.entered,2,4),(s.arrivals.movement,2,1)):
            with patch.dict(obj,{key:val}):
                self.assertFalse(rules.copied_target(s,6,8))
        s.book = Obj(must=lambda x:None,never={},ways={1:[]})
        s.way = lambda u:1
        self.assertFalse(rules.copied_target(s,6,8))

    def test_no_witness_without_the_same_source_cost_target_and_board(self):
        s = self.s
        for n,k in ((0,2),(1,3),(2,1),(2,2),(3,3),(4,1),(4,3),(4,4),(5,1),(6,1),(6,2),(7,3)):
            s.want[n][k] ^= 1
            self.facts["log"][n][k] ^= 1
            self.assertFalse(rules.copied_target(s,6,8),(n,k))
            s.want[n][k] ^= 1
            self.facts["log"][n][k] ^= 1
        for obj,key,bad in ((s.public.activating,"effect",11),(s.held_by_row,4,9),(self.facts,"log_at",1),
                            (self.facts["chain"][0],"targets",[[0,2,0]]),(self.facts["field"][0],"type",2),
                            (self.board["cards"][-1],"level",7),(self.board["cards"][1],"card_id",62),
                            (self.board,"my_player",1),(s.public.shown[EXTRA][1],9,0),(s.seat.visible,9,{}),
                            (s.seat.stays,9,(1,1,EXTRA,64))):
            with patch.dict(obj,{key:bad}):
                self.assertFalse(rules.copied_target(s,6,8))
        s.excluded.add((6,9))
        self.assertFalse(rules.copied_target(s,6,8))
