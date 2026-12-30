"""Named, public choices and the following private hand entry."""
from collections import Counter
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from duelframe.cards import name_catalogue
from duelframe.shadow import display
from duelframe.shadow.base import Lost, Off
from duelframe.shadow.ledger import DECK, HAND, Ledger
from duelframe.shadow.shadow import Shadow


class RevealedSelection(unittest.TestCase):
    def example(self,n=2,player=0):
        p = 1-player
        s = Shadow.__new__(Shadow)
        s.me,s.him,s.cursor,s.next = player,p,2,0
        link = dict(number=1,player=p,zone=8,card=83,effect=12,state=1,targets=[])
        s.public = SimpleNamespace(chain=[dict(link,uid=12+p)],resolving=1,shown={DECK:[{},{}]},
                                   said=dict(text=59,mix=[]))
        s.want = [["ChainRun",257*p,8,1,83],["ChainStep",257*p,8,0,83]]
        names = [91+i for i in range(n)]
        ids = [20+2*i+p for i in range(n)]
        s.want += [["CardLockon",p,DECK|i<<8,2,mid] for i,mid in enumerate(names)]
        s.uids = [12+p,0,*ids]
        s.waiting = ("RunList",p,6,0,p)
        s.pile = lambda side,zone:ids if zone==DECK else [32+p]
        s.card = dict(zip(ids,names)).get
        choices = [dict(api="list",args=[i],card_id=mid,text_id=0,own_deck_candidate=False)
                   for i,mid in enumerate(reversed(names))]
        counts = [[0]*18,[0]*18]
        counts[p][DECK],counts[p][HAND] = n,1
        frame = dict(board=dict(my_player=player,counts=counts),window="RunList",subtype=6,
                     choices=choices,selection=dict(min=1,max=1,count=n,multi=False,picked=[]))
        ask = ["RunList",player,6,0]
        facts = dict(ask=ask,said=dict(text=246,mix=[]),locked=[],activating=None,resolving=1,
                     chain=[link],log_at=0,log=[r.copy() for r in s.want])
        s.asked = [dict(end=2+n,ask=ask,said=[dict(frame=frame,facts=facts)])]
        items = [[name,uid,DECK] for uid,name in zip(ids,names)]
        return s,items

    def test_before_play_only_the_menu_determines_the_group(self):
        for n in (2,3,5):
            for me in (0,1):
                s,items = self.example(n,me)
                request = s.asked[0]
                self.assertEqual(display.revealed_menu(s,request),s.want[2:])
                taken = []
                for i in reversed(range(n)):
                    self.assertEqual(s.before_visible_choice(items,taken),i)
                    request["said"][0]["row"] = (i+1)%n
                    self.assertEqual(s.before_visible_choice(items,taken),i)
                    taken.append(items.pop()[1])
                self.assertIsNone(s.before_visible_choice(items,taken))

    def prepared(self,i=1):
        s,items = self.example()
        s.cursor,s.next = 4,1
        packet = s.asked[0]["said"][0]
        s.public.said = packet["facts"]["said"]
        s.public.shown[DECK][s.him] = {row[1]:k for k,row in enumerate(items)}
        packet["row"] = i
        s.e = Mock()
        s.e.waiting = s.waiting = ("RunList",s.me,6,0,s.me)
        s.e.list.return_value = dict(min=1,max=1,multi=False,
                       items=[row+[0,0x8804,0] for row in reversed(items)])
        s.want.append(["CardMove",11<<16,2*DECK+s.him,2*HAND+s.him+64,0])
        calls = [("DuelListSetCardExData",i,1),("DuelListSetIndex",i)]
        return s,packet,calls

    def test_selection_matches_the_revealed_handle_without_revealing_the_hand(self):
        for i in (0,1):
            s,_,calls = self.prepared(i)
            self.assertEqual(display.selected_entry(s,calls),(4,s.uids[3-i],s.want[3-i][4]))
            self.assertEqual(s.want[-1][4],0)

    def test_only_the_matching_engine_movement_can_enter_the_hand_history(self):
        for uid in (0,21,23):
            s,_,calls = self.prepared()
            proof = display.selected_entry(s,calls)
            self.assertEqual(proof,(4,21,91))
            s.stats = Counter()
            s.seat = SimpleNamespace(known_hand_entries={})
            s.book = SimpleNamespace(about=[0]*5)
            s.uids.append(0)
            raw = ("CardMove",11<<16|uid,31,91)
            s.asked.append(dict(end=4))
            with self.assertRaises(Off):
                s.check(s.want[4],raw,proof)
            self.assertEqual(s.seat.known_hand_entries,{})
            s.asked[-1]["end"] = 5
            if uid != 21:
                with self.assertRaisesRegex(Lost,"changed instance"):
                    s.check(s.want[4],raw,proof)
                self.assertEqual(s.seat.known_hand_entries,{})
                self.assertEqual(s.uids[-1],0)
            else:
                s.check(s.want[4],raw,proof)
                self.assertEqual(s.seat.known_hand_entries,{4:(21,91)})
                self.assertEqual(s.want[4][4],0)

    def test_an_explicit_reveal_keeps_its_printing_even_when_the_name_matches(self):
        alt,base = next(iter(name_catalogue().md_artworks.items()))
        for printing,other in ((base,alt),(alt,base)):
            s,_,_ = self.prepared()
            s.seat = SimpleNamespace(known_hand_entries={4:(21,printing)})
            s.shown = {21:printing}
            s.binds = {21:set()}
            s.card,s.name = Mock(return_value=printing),Mock()
            b = s.book = Ledger(lambda *_:True)
            stay = b.new(4)
            b.about = [0,0,0,0,stay]
            self.assertEqual(b.confirm_hand_entry(4,printing,exact=True),())
            self.assertEqual(s.bind_hand_entry(4,1,21,0),printing)
            b.name[stay] = other
            self.assertFalse(b.sound([stay]))
            with self.assertRaisesRegex(Lost,"printing"):
                s.bind_hand_entry(4,1,21,0)
            self.assertEqual(s.shown[21],printing)
            s.name.assert_not_called()

    def test_no_blind_choice_disagreement_or_new_log_can_name_the_card(self):
        for problem in ("blind","wrong row","menu","another copy","another owner","destination","draw",
                        "offset","earlier link","stale uid","duplicates","another zone","another source","trigger"):
            with self.subTest(problem=problem):
                s,packet,calls = self.prepared()
                f,frame = packet["facts"],packet["frame"]
                if problem=="blind":
                    frame["choices"][0].update(api="blind",card_id=0)
                elif problem=="wrong row":
                    packet["row"] = 0
                elif problem=="menu":
                    calls[0] = ("DuelListSetCardExData",0,1)
                elif problem=="another copy":
                    s.e.list.return_value["items"][0][1] = 21
                elif problem=="another owner":
                    frame["choices"][1]["own_deck_candidate"] = True
                elif problem=="destination":
                    s.want[-1][3] -= 1
                elif problem=="draw":
                    s.want[-1][1] = 9<<16
                elif problem=="offset":
                    f["log_at"] += 1
                elif problem=="earlier link":
                    f["chain"][0]["number"] += 1
                elif problem=="stale uid":
                    s.uids[0] += 2
                elif problem=="duplicates":
                    frame["choices"][0]["card_id"] = frame["choices"][1]["card_id"]
                elif problem=="another zone":
                    s.e.list.return_value["items"][0][2] = HAND
                elif problem=="another source":
                    f["chain"][0]["card"] += 1
                else:
                    s.public.resolving = 0
                self.assertIsNone(display.selected_entry(s,calls))
