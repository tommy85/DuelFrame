"""A single Extra Deck disclosure must identify its actual summoned instance."""
from contextlib import contextmanager
from types import SimpleNamespace
import struct
import unittest
from unittest.mock import patch

from duelframe.shadow import engine,extra,pending as queue,targets
from duelframe.shadow.base import EXTRA,LOW
from duelframe.shadow.rules import Rules


class Local:
    def __init__(self):
        self.waiting,self.events,self.moved = None,[],False
        self.work = bytearray(LOW)
        self.queue_id,self.shared = None,0
        for offset,value in ((queue.LINKED,1),(queue.LINKED-12,1),(queue.LENGTH,1),
                             (queue.OPERATION,queue.BLIND_GROUP),(queue.STAGE,2),
                             (queue.QUEUE,29<<15 | queue.SHOW_MEMBER),(queue.QUEUE+4,5),
                             (queue.COST_MASK,5)):
            struct.pack_into("<I",self.work,offset,value)
        struct.pack_into("<3H16xH",self.work,queue.LINKS,90,0,9,2)

    def __call__(self,fn,p,z,*extra_args):
        if fn=="DuelGetCardNum":
            if (p,z)==(1,5):
                return self.shared
            return 4 if (p,z)==(1,EXTRA) else 0
        if fn=="DuelGetCardFace":
            return int(extra_args[0]==3)
        raise AssertionError(fn)

    def step(self):
        self.moved = True
        uid = queue.word(self.work,queue.QUEUE+4)
        self.events.append((engine.VIEWS.index("DeckReset"),1,EXTRA,0))
        struct.pack_into("<4I",self.work,queue.QUEUE,29<<15 | 0x5a,1,
                         29<<15 | 0x28,0xfffe0000 | (self.queue_id or uid))
        struct.pack_into("<I",self.work,queue.LENGTH,2)
        return 0


@contextmanager
def isolated(e):
    saved = e.work[:],e.events,e.moved
    try:
        yield
    finally:
        e.work[:],e.events,e.moved = saved


class Single(unittest.TestCase):
    def setUp(self):
        hook = patch.object(engine,"aside",isolated)
        cards = patch.object(extra,"EXTRA_MONSTERS",{91,92,93})
        for context in (hook,cards):
            context.start()
            self.addCleanup(context.stop)

    def scene(self):
        s = Rules()
        s.me,s.him,s.cursor,s.next = 1,0,2,0
        s.e = Local()
        s.uids = [2]+[0]*6
        s.seat = SimpleNamespace(stays={})
        self.link = dict(player=0,zone=9,card=90,number=1,state=1,uid=2)
        s.public = SimpleNamespace(resolving=1,activating=None,chain=[self.link],locked=[],
                                   shown={EXTRA:({},{5:0})})
        s.pile = lambda p,z:[5,9,11,7] if s.e.moved else [5,7,9,11]
        s.card = {5:91,7:92,9:92,11:93}.get
        s.want = [["ChainRun",0,9,1,90],["ChainStep",0,9,0,90],["CardLockon",1,270,2,92],
                  ["CardMove",3<<16,16605,49164,92],["RunSpSummon",49164,0,0,92],
                  ["CutinSuccess",0,0,0x804,92],["ChainEnd",0,9,1,90]]
        counts = [[0]*18 for _ in (0,1)]
        counts[1][EXTRA],counts[0][6] = 3,1
        self.board = dict(my_player=1,counts=counts,cards=[
            dict(player=1,locate=14,index=i,face_up=i==2,card_id=m) for i,m in enumerate((91,92,93))])
        self.board["cards"].append(dict(player=0,locate=6,index=0,card_id=92,turned=True,face_up=True))
        ask = ["RunDialog",4,1,1]
        self.facts = dict(log_at=0,log=s.want,ask=ask,chain=[],resolving=None)
        s.asked = [dict(ask=ask,end=7,said=[dict(frame=dict(board=self.board),facts=self.facts)])]
        return s

    def test_only_the_two_matching_references_change(self):
        s = self.scene()
        expected = s.e.work[:]
        for pos in (queue.QUEUE+4,queue.COST_MASK):
            struct.pack_into("<H",expected,pos,7)
        self.assertTrue(extra.displays(s,2))
        self.assertEqual(s.e.work,expected)
        self.assertEqual(s.pile(1,14),[5,7,9,11])
        self.assertFalse(s.e.events)
        self.assertFalse(extra.displays(s,2))

    def test_reveal_below_a_completed_link_preserves_its_receipt(self):
        s = self.scene()
        higher = dict(player=1,zone=4,card=95,number=2,state=2,uid=15)
        s.public.chain.append(higher)
        struct.pack_into("<I",s.e.work,queue.LINKED,2)
        self.assertTrue(extra.displays(s,2))
        self.assertEqual(higher["state"],2)

    def test_partial_chain_excludes_only_the_finished_suffix(self):
        links = [dict(player=0,zone=i,number=i,card=100+i,state=state)
                 for i,state in enumerate((0,1,2,2),1)]
        close = ["ChainEnd",0,2,2,102]
        run = ["ChainRun",0,1,1,101]
        live = targets.receipt(links)
        live[1][-1],live[0][-1] = 2,1
        self.assertEqual(targets.snapshot([close,run],links),live)
        self.assertEqual(targets.snapshot([run], [dict(x,state=2) if x["number"]==2 else x for x in links]),live)
        for row in (run,["ChainEnd",0,4,4,104],["ChainSet",0,5,5,105],["ChainEnd",0,2,2,999]):
            self.assertIsNone(targets.snapshot([row],links))
        for index,state in ((0,2),(0,1),(2,0)):
            bad = [x.copy() for x in links]
            bad[index]["state"] = state
            self.assertIsNone(targets.snapshot([close],bad))
        self.assertIsNone(targets.snapshot([close],links[:3]+[dict(links[3],number=3)]))
        self.assertEqual([x["state"] for x in links],[0,1,2,2])

    def test_public_board_and_active_engine_link_must_agree(self):
        for issue in ("stale","shown","ordinal","ambiguous","named","queue","partial","grave","position",
                      "wrong-seat","rank","chain","facedown","foreign","source","copies","level","stage",
                      "count","shared","shared snapshot","shared occupant"):
            s = self.scene()
            if issue=="stale": s.e.work[queue.COST_MASK] = 7
            if issue=="shown": s.public.shown[EXTRA][1][7] = 2
            if issue=="ordinal": s.want[2][2] = 14
            if issue=="ambiguous": s.seat.stays[9] = (2,1,EXTRA,92)
            if issue=="named": s.uids[1] = 7
            if issue=="queue": s.e.queue_id = 9
            if issue=="partial": s.asked[0]["end"] -= 1
            if issue=="grave": s.want[3][2] = 16609
            if issue=="position": self.board["cards"][-1]["turned"] = False
            if issue=="wrong-seat": self.board["my_player"] = 0
            if issue=="rank": s.want[5][3] = 5
            if issue=="chain": self.facts["chain"] = [self.link]
            if issue=="facedown": self.board["cards"][-1]["face_up"] = False
            if issue=="foreign": self.link["player"] = 1
            if issue=="source": s.uids[0] = 4
            if issue=="copies": self.board["cards"][1]["card_id"] = 91
            if issue=="level": s.e.work[queue.LINKED-12] = 0
            if issue=="stage": s.e.work[queue.STAGE] = 1
            if issue=="count": s.e.work[queue.LINKED] = 2
            if issue=="shared": s.e.shared = 1
            if issue=="shared snapshot": self.board["counts"][1][5] = 1
            if issue=="shared occupant":
                self.board["cards"].append(dict(player=1,locate=5,index=0,card_id=96,face_up=True))
            before = s.e.work[:]
            self.assertFalse(extra.displays(s,2),issue)
            self.assertEqual(s.e.work,before)
