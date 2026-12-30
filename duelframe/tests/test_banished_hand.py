"""Numeric hand transfers require each public exit, in compacted order."""
from collections import Counter
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from duelframe.shadow import payments
from duelframe.shadow.base import EXTRA, HAND, OUT
from duelframe.shadow.shadow import Shadow


class BanishedHand(unittest.TestCase):
    def setUp(self):
        s = self.s = Shadow.__new__(Shadow)
        s.me,s.him,s.cursor,s.next = 0,1,2,1
        s.stats,s.stack = Counter(),[]
        self.piles = {HAND:[3,5,7,9],OUT:[11]}
        self.prompt = ("RunDialog",13,753,0x413014b,1)
        self.command = ("WaitInput",8,92,0,1)
        s.public = SimpleNamespace(chain=[dict(state=1,number=1,uid=13,player=1,card=92,zone=8)],
                                   activating=None,locked=[],resolving=1,said=dict(text=348,mix=[]))
        s.pile = lambda p,z:list(self.piles[z])
        s.card = lambda u:92 if u==13 else 0
        s.uid = lambda p,z,i:13 if (p,z,i)==(1,8,0) else 0
        s.e = Mock(side_effect=lambda fn,*a:len(self.piles[a[1]]) if fn=="DuelGetCardNum" else 1)
        s.waiting = s.e.waiting = self.prompt
        s.want = [["ChainRun",257,8,1,92],["ChainStep",257,8,0,92],
                  ["CardMove",0,219,99,0],["CardMove",0,27,163,0],["CardMove",0,91,227,0],
                  ["CardMove",0,16403,91,81],["ChainEnd",257,8,1,92]]
        s.asked = [dict(end=0),dict(end=7)]
        s.uids = [0]*len(s.want)
        s.uids[0] = 13
        s.up = lambda p,i:False
        s.whose = lambda i:{2:9,3:3,4:7}.get(i,0)

    def advance(self,reply):
        s = self.s
        s.stack.append(SimpleNamespace(next=s.next,cursor=s.cursor,n=1,waiting=s.waiting,ways=[reply]))
        if s.waiting == self.command:
            uid = self.piles[HAND].pop(reply[0][3])
            s.uids[s.cursor] = uid
            self.piles[OUT].append(uid)
            s.cursor += 1
        s.public.said = dict(text=70,mix=[])
        s.waiting = s.e.waiting = self.command

    def test_count_and_all_compacted_indices_are_determined_before_any_exchange(self):
        s = self.s
        answer = [("DuelDlgSetResult",3)]
        self.assertEqual(s.ways(),[answer])
        self.advance(answer)
        s.public.said = dict(text=275,mix=[])
        s.e.slots.side_effect = lambda:[(1,HAND,i) for i in range(len(self.piles[HAND]))]
        s.e.side_effect = lambda fn,*a:len(self.piles[a[1]]) if fn=="DuelGetCardNum" else 4096 if fn=="DuelComGetCommandMask" else 1
        for i in (3,0,1):
            answer = [("DuelComDoCommand",1,HAND,i,12)]
            self.assertEqual(s.ways(),[answer])
            self.advance(answer)
        self.assertIsNone(payments.banished_hand(s,choosing=True))
        self.assertEqual(self.piles,{HAND:[5],OUT:[11,9,3,7]})
        self.assertEqual(s.stats["banished hand slot confirmed by departure"],3)

    def test_extra_deck_exits_are_separate_and_dont_reveal_names(self):
        s = self.s
        s.public.said = dict(text=275,mix=[])
        s.want[5:5] = [["CardMove",0,1|EXTRA<<1,291,0]]
        self.assertIsNone(payments.banished_hand(s))
        s.asked[1]["end"] += 1
        self.assertEqual(payments.banished_hand(s),3)
        self.assertEqual(s.ways(),[[("DuelDlgSetResult",3)]])

    def test_open_hand_exit_stays_anonymous_when_banished_face_down(self):
        s = self.s
        original = s.e.side_effect
        s.want[4][2] |= 1<<14
        s.e.side_effect = lambda fn,*a:0 if fn=="DuelGetHandCardOpen" else original(fn,*a)
        self.assertIsNone(payments.banished_hand(s))
        s.e.side_effect = lambda fn,*a:int(a==(1,2)) if fn=="DuelGetHandCardOpen" else original(fn,*a)
        self.assertEqual(payments.banished_hand(s),3)
        self.advance([("DuelDlgSetResult",3)])
        self.advance([("DuelComDoCommand",1,HAND,3,12)])
        self.advance([("DuelComDoCommand",1,HAND,0,12)])
        self.assertIsNone(payments.banished_hand(s,choosing=True))
        s.e.side_effect = lambda fn,*a:int(a==(1,1)) if fn=="DuelGetHandCardOpen" else original(fn,*a)
        self.assertEqual(payments.banished_hand(s,choosing=True),(1,HAND,1))
        s.want[4][4] = 30
        self.assertIsNone(payments.banished_hand(s,choosing=True))

    def prefix(self, events, uids, upper):
        s = self.s
        s.want[:0] = events
        s.uids[:0] = uids
        before = s.whose
        s.whose = lambda i:before(i-len(events))
        s.cursor += len(events)
        s.asked[1]["end"] = len(s.want)
        s.public.chain.append(dict(upper,number=2,state=2))

    def test_an_upper_links_face_up_placement_is_not_a_new_activation(self):
        s = self.s
        self.prefix([["ChainRun",0,2,2,90],["ChainStep",0,2,0,90],
                     ["CardMove",0,30,16400,93],["CardHappen",16400,93,0,93],
                     ["DeckShuffle",0,0,0,0],["ChainEnd",0,2,2,90]],
                    [20,0,22,22,0,20],dict(player=0,zone=2,uid=20,card=90))
        s.public.activating = dict(player=0,zone=8,uid=22,card=93,effect=0)
        s.uid = lambda *slot:{(1,8,0):13,(0,8,0):22}.get(slot,0)
        s.card = {13:92,22:93}.get
        self.assertEqual(payments.banished_hand(s),3)
        for zone in (HAND,OUT):
            self.piles[zone].append(22)
            self.assertIsNone(payments.banished_hand(s))
            self.piles[zone].pop()
        s.public.activating["uid"] = 23
        self.assertIsNone(payments.banished_hand(s))
        s.public.activating["uid"] = 22
        for i in (0,2,3,5):
            s.uids[i] += 2
            self.assertIsNone(payments.banished_hand(s))
            s.uids[i] -= 2
        for n,k in ((0,3),(1,2),(2,3),(3,1),(4,1),(5,4)):
            s.want[n][k] ^= 1
            self.assertIsNone(payments.banished_hand(s))
            s.want[n][k] ^= 1
        s.public.activating["effect"] = 12
        self.assertIsNone(payments.banished_hand(s))

    def test_source_was_itself_paid_for_the_next_link(self):
        s = self.s
        self.prefix([["ChainSet",257,8,1,92],["CardHappen",16403,94,11<<16,94],
                     ["CardMove",1<<24,16401,16417,92],["ChainSet",257,9,2,94],
                     ["ChainRun",257,9,2,94],["ChainStep",257,9,0,94],["ChainEnd",257,9,2,94]],
                    [13,15,13,15,15,0,15],dict(player=1,zone=9,uid=15,card=94,effect=11))
        s.seat = SimpleNamespace(stays={13:(1,1,16,92)})
        s.arrivals = SimpleNamespace(entered={1:3})
        s.uid = lambda *slot:{(1,16,0):13,(1,9,0):15}.get(slot,0)
        self.assertEqual(payments.banished_hand(s),3)
        self.assertEqual(s.ways(),[[("DuelDlgSetResult",3)]])
        for i in (0,1,2,3,4,6,7):
            s.uids[i] += 2
            self.assertIsNone(payments.banished_hand(s))
            s.uids[i] -= 2
        for n,k in ((0,3),(1,1),(1,2),(1,3),(1,4),(2,1),(2,2),(2,3),(3,2),(4,4),(6,3)):
            s.want[n][k] ^= 1
            self.assertIsNone(payments.banished_hand(s))
            s.want[n][k] ^= 1
        s.arrivals.entered[1] = 2
        self.assertIsNone(payments.banished_hand(s))

    def test_do_not_attach_a_later_exit_or_a_previous_link_to_the_question(self):
        s = self.s
        self.assertTrue(payments.hand_exit_prompt(s))
        s.asked[1]["end"] = s.cursor
        self.assertFalse(payments.hand_exit_prompt(s))
        s.asked[1]["end"] = 7
        self.advance([("DuelDlgSetResult",3)])
        self.assertTrue(payments.hand_exit_prompt(s))
        s.cursor += 1
        self.assertFalse(payments.hand_exit_prompt(s))
        s.cursor -= 1
        self.advance([("DuelComDoCommand",1,HAND,3,12)])
        self.assertTrue(payments.hand_exit_prompt(s))
        s.want[2] = ["ChainEnd",257,8,1,92]
        self.assertFalse(payments.hand_exit_prompt(s))

    def test_reject_other_prompts_wrong_source_hand_or_receipt(self):
        s = self.s
        for i,j in ((0,3),(1,1),(1,4),(2,1),(2,2),(3,3),(4,4),(6,3),(6,4)):
            s.want[i][j] ^= 1
            self.assertIsNone(payments.banished_hand(s),(i,j))
            self.assertEqual(s.ways(),[],(i,j))
            s.want[i][j] ^= 1
        s.asked[0]["end"] = 2
        self.assertEqual(s.ways(),[])
        s.asked[0]["end"] = 0
        s.uids[0] = 0
        self.assertEqual(s.ways(),[])
        s.uids[0] = 13
        self.piles[HAND][1] = 13
        self.assertEqual(s.ways(),[])
        self.piles[HAND][1] = 5
        for spec in (0x412014c,0x414014b,0x421014b+65536,0x211014b):
            s.waiting = s.e.waiting = ("RunDialog",13,753,spec,1)
            self.assertIsNone(payments.banished_hand(s))
        s.waiting = s.e.waiting = self.prompt
        self.piles[HAND].reverse()
        self.assertIsNone(payments.banished_hand(s))
        self.assertEqual(s.ways(),[])
        self.piles[HAND].reverse()
        self.advance([("DuelDlgSetResult",4)])
        self.assertIsNone(payments.banished_hand(s,choosing=True))
        self.s.stack[0].ways = [[("DuelDlgSetResult",3)]]
        self.advance([("DuelComDoCommand",1,HAND,3,12)])
        s.e.slots.return_value = [(1,HAND,0)]
        read = s.e.side_effect
        s.e.side_effect = lambda fn,*a:4096 if fn=="DuelComGetCommandMask" else read(fn,*a)
        self.assertEqual(s.ways(),[[("DuelComDoCommand",1,HAND,0,12)]])
        s.up = lambda p,i:True
        self.assertEqual(s.ways(),[])
        s.up = lambda p,i:False
        known = s.whose
        s.whose = lambda i:5 if i==2 else known(i)
        self.assertEqual(s.ways(),[])
        s.whose = known
        s.stack[-1].ways = [[("DuelComDoCommand",1,HAND,2,12)]]
        self.assertIsNone(payments.banished_hand(s,choosing=True))
        self.assertEqual(s.ways(),[])
