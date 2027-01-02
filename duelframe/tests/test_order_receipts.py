"""Deck ordering receipts apply to the complete group on that branch."""
import ctypes
import itertools
import unittest
from collections import Counter
from types import SimpleNamespace
from unittest.mock import Mock

from duelframe.cards import matches_listing, name_catalogue
from duelframe.md_prompts import order_menu, order_size
from duelframe.shadow.base import CARD_TYPES, DECK, EXTRA, EXTRA_MONSTERS, HAND, HIGH, Lost
from duelframe.shadow.ledger import Ledger
from duelframe.shadow.shadow import Shadow


class OrderReceipts(unittest.TestCase):
    def test_all_known_artworks_accept_the_generic_label_only_in_the_listing_direction(self):
        table = name_catalogue()
        self.assertTrue(table.md_artworks)
        for physical,original in table.md_artworks.items():
            self.assertEqual(table.name_code(physical),table.name_code(original))
            self.assertTrue(matches_listing(physical,original))
            self.assertTrue(matches_listing(physical,physical))
            self.assertFalse(matches_listing(original,physical))
            self.assertFalse(matches_listing(physical,0))
        self.assertFalse(matches_listing(0,0))
        self.assertFalse(matches_listing(1,True))

    def test_scope_of_the_list_types_and_remaining_cards(self):
        for count in range(1,33):
            self.assertTrue(order_menu(6+count, {"text":245}))
            self.assertTrue(order_size(6+count,count))
            self.assertFalse(order_size(6+count,count-1))
            self.assertFalse(order_size(6+count,count+1,remainder=True))
            self.assertFalse(order_menu(6+count, {"text":246}))
        for kind in (6,39,138):
            self.assertFalse(order_menu(kind, {"text":245}))
            self.assertFalse(order_size(kind,kind-6))
        for kind in (10,11):
            for n in range(2,kind-6):
                self.assertTrue(order_size(kind,n,remainder=True))
                self.assertFalse(order_size(kind,n))
        self.assertFalse(order_size(9,2,remainder=True))
        self.assertFalse(order_size(10,1,remainder=True))

    def test_known_draw_constrains_the_prior_hand_before_a_later_reveal(self):
        for early in (False,True):
            book = Ledger(lambda name,kind: True)
            old,draw = book.new(0),book.new(1)
            book.about = [old,draw]
            if early:
                self.assertEqual(book.confirm_hand_entry(1,71),())
            a,b = book.mix(2,[old,draw])
            book.learn(b,72)
            if not early:
                self.assertEqual(book.confirm_hand_entry(1,71),((2,2,1),))
                # The shadow has not reached this shuffle. It must
                # not exchange the same objects again on the next call.
                self.assertEqual(book.crossed,[])
            self.assertEqual(book.of[old],book.of[b])
            self.assertEqual(book.of[draw],book.of[a])
            self.assertIs(book.confirm_hand_entry(1,72),False)
            self.assertEqual(book.confirmed_names[draw],71)

    def test_known_draw_precedes_its_hand_shuffle_and_cannot_change_class(self):
        book = Ledger(lambda name,kind: name!=71 or kind!="b")
        old,draw = book.new(0),book.new(1)
        book.about = [old,draw]
        _,b = book.mix(2,[old,draw])
        book.need(b,"b")
        self.assertEqual(book.confirm_hand_entry(1,71),((2,2,1),))
        self.assertEqual(book.of[b],book.of[old])
        single = Ledger(lambda name,kind: name!=71 or kind!="b")
        only = single.new(0)
        single.about = [only]
        single.need(only,"b")
        self.assertIs(single.confirm_hand_entry(0,71),False)
        self.assertEqual(single.confirmed_names,{})

    def test_disclosed_entry_can_leave_before_a_later_anonymous_shuffle(self):
        for exact,excluded in ((True,False),(False,False),(True,True)):
            book = Ledger(lambda *_:True)
            old,entry,unknown = [book.new(i) for i in range(3)]
            book.about = [old,entry,unknown]
            played,held,other = book.mix(3,[old,entry,unknown])
            book.learn(played,71)
            wrong,anonymous = book.mix(4,[held,other])
            book.learn(wrong,72)
            if excluded:
                book.excluded[played] = {entry}
            changes = book.confirm_hand_entry(1,71,exact=exact)
            if exact and not excluded:
                self.assertEqual(changes,((3,2,1),))
                self.assertEqual(book.of[entry],book.of[played])
                # A second visible selection of the same printing can
                # now be reconciled without rewriting the first entry.
                second = book.new(5)
                book.about.extend([0,0,second])
                a,b = book.mix(6,[anonymous,second])
                book.learn(a,71)
                book.learn(b,73)
                self.assertEqual(book.confirm_hand_entry(5,71,exact=True),((6,4,3),))
                self.assertEqual(book.of[second],book.of[a])
                self.assertEqual(book.of[entry],book.of[played])
            else:
                self.assertEqual(changes,((4,2,3),))
                self.assertEqual(book.of[entry],book.of[anonymous])
            self.assertEqual(book.crossed,[])

    def test_matching_exit_cannot_displace_another_confirmed_print(self):
        book = Ledger(lambda *_:True)
        old,entry,unknown = [book.new(i) for i in range(3)]
        book.about = [old,entry,unknown]
        self.assertEqual(book.confirm_hand_entry(0,71,exact=True),())
        played,held,other = book.mix(3,[old,entry,unknown])
        book.learn(played,71)
        wrong,anonymous = book.mix(4,[held,other])
        book.learn(wrong,72)
        self.assertEqual(book.confirm_hand_entry(1,71,exact=True),((4,2,3),))
        self.assertEqual(book.of[old],book.of[played])
        self.assertEqual(book.of[entry],book.of[anonymous])

    def example(self,n,below=False):
        s = Shadow.__new__(Shadow)
        s.me,s.him,s.cursor,s.next = 1,0,4,1
        s.want = [["DeckShuffle",0,0,0,0],["ChainRun",257,3,1,77],
                  ["ChainStep",257,3,0,77],["RunDialog",1,4,439 if below else 438,0]]
        s.uids = [0,7,0,0]
        s.seat = SimpleNamespace(deck_orders={},order_pins=set(),known_hand_entries={})
        link = dict(number=1,player=1,zone=3,card=77,effect=11,state=1)
        s.public = SimpleNamespace(shown={DECK:[{},{}]},said=dict(text=245,mix=[]),
                                   resolving=1,chain=[dict(link,uid=7)])
        s.waiting = ("RunList",1,n+6,0,1)
        s.e = Mock(waiting=s.waiting)
        deck = list(range(2,2*n+12,2))
        # Repeated names, different physical copies.
        models = sorted(set(CARD_TYPES)-EXTRA_MONSTERS)[:2]
        s.card = {u:models[i%2] for i,u in enumerate(deck)}.__getitem__
        s.pile = lambda p,z:deck.copy()
        items = [[s.card(u),u,DECK,0,0x8804,0] for u in deck[:n]]
        s.e.list.return_value = dict(multi=1,min=n,max=n,items=items)
        counts = [[0]*18 for _ in range(2)]
        counts[0][DECK] = len(deck)
        menu = dict(window="RunList",subtype=n+6,board=dict(my_player=1,counts=counts),
                    selection=dict(multi=True,min=n,max=n,count=n,picked=[]),
                    choices=[dict(api="pick",args=[i],own_deck_candidate=False,card_id=m[0]) for i,m in enumerate(items)])
        order = list(reversed(range(n)))
        calls = [("DuelListSetCardExData",i,j) for j,i in enumerate(order,1)]+[("DuelListSetIndex",n)]
        facts = dict(ask=list(s.waiting[:4]),said=s.public.said,log_at=3,log=s.want[3:],
                     resolving=1,chain=[link])
        first = dict(frame=menu,facts=facts)
        last = dict(row=0,frame=dict(choices=[dict(api="multi",args=order)]))
        s.asked = [dict(ask=facts["ask"],end=4,said=[first,last])]
        return s,calls,deck

    def test_confirmed_orders_follow_each_copy_for_different_counts_and_both_ends(self):
        for n in (1,2,3,4,5,6,8,32):
            for below in (True,False):
                with self.subTest(n=n,below=below):
                    s,calls,deck = self.example(n,below)
                    s.remember_order(calls)
                    prefix = deck[:n][::-1]
                    new = deck[n:]+prefix if below else prefix+deck[n:]
                    s.want.extend([["ChainEnd",257,3,1,77],["TurnChange",0,0,0,0]])
                    s.cursor += 2
                    point = SimpleNamespace(cursor=5)
                    names = [s.card(u) for u in new[:2]]
                    self.assertEqual(s.retained_deck_order(0,new,names,point),
                                     (n if below else 0,set(prefix)))
                    wrong = new.copy()
                    wrong[0],wrong[-1] = wrong[-1],wrong[0]
                    self.assertIsNone(s.retained_deck_order(0,wrong,names,point))

    def test_a_draw_consumes_exactly_the_ordered_top_then_a_shuffle_clears_it(self):
        s,calls,deck = self.example(4)
        s.remember_order(calls)
        s.want.extend([["ChainEnd",257,3,1,77],["CardMove",9<<16,30,26,0],["TurnChange",0,0,0,0]])
        s.cursor = len(s.want)
        point = SimpleNamespace(cursor=s.cursor-1)
        s.uids.extend([0,deck[3],0])
        remaining = deck[:3][::-1]+deck[4:]
        names = [s.card(u) for u in remaining[:2]]
        self.assertEqual(s.retained_deck_order(0,remaining,names,point),(0,set(deck[:3])))
        s.uids[5] = deck[1]  # Two cards with the same name.
        self.assertIsNone(s.retained_deck_order(0,remaining,names,point))
        s.want += [["DeckShuffle",0,0,0,0],["PhaseChange",0,1,0,0]]
        s.cursor = len(s.want)
        point.cursor = s.cursor-1
        self.assertEqual(s.retained_deck_order(0,remaining,[97,98],point),(0,set()))

    def test_alternate_illustration_uses_the_original_menu_name_without_changing_the_instance(self):
        s,calls,deck = self.example(2)
        alt,original = next(iter(name_catalogue().md_artworks.items()))
        first_uid = deck[0]
        s.card = lambda u: alt if u == first_uid else original
        for m,r in zip(s.e.list.return_value["items"],s.asked[0]["said"][0]["frame"]["choices"]):
            m[0] = r["card_id"] = original
        s.remember_order(calls)
        self.assertEqual(s.seat.deck_orders[4][1],((deck[0],alt),(deck[1],original)))
        s.want.extend([["ChainEnd",257,3,1,77],["TurnChange",0,0,0,0]])
        s.cursor += 2
        point = SimpleNamespace(cursor=5)
        self.assertIsNone(s.retained_deck_order(0,deck,[original,original],point))
        deck[0],deck[1] = deck[1],deck[0]
        self.assertEqual(s.retained_deck_order(0,deck,[original,original],point),(0,set(deck[:2])))

    def test_stock_cannot_rename_the_only_two_ordered_cards_to_force_a_third_name(self):
        for submitted in (False, True):
            for seen in (False, True):
                s,calls,deck = self.example(2)
                del deck[2:]
                s.asked[0]["said"][0]["frame"]["board"]["counts"][0][DECK] = 2
                s.public.shown[EXTRA] = [{},{}]
                s.held,s.widened,s.stay,s.stats = set(),set(),{},Counter()
                s.shown = {u:s.card(u) for u in deck} if seen else {}
                s.name,s.release,s.real = Mock(),Mock(),lambda u:0
                if submitted:
                    s.remember_order(calls)
                    s.waiting = None
                self.assertEqual(set(s.reserved_order()),set(deck))
                s.want += [["CardLockon",0,DECK,2,max(CARD_TYPES)+1]]
                s.stock(len(s.want))
                self.assertEqual(s.stats["no card left to name"],1)
                s.name.assert_not_called()
                s.release.assert_not_called()
                s.want[-1][4] = s.card(deck[0])
                s.stock(len(s.want))
                self.assertEqual(s.held,{deck[0]})

    def test_saved_engine_branch_restores_the_order_after_an_exit_and_shuffle(self):
        s,calls,deck = self.example(2)
        s.waiting = tuple(s.waiting)
        s.serial,s.names,s.here = itertools.count(),[],{}
        s.turned,s.book = [],SimpleNamespace(about=[0]*6)
        s.size = HIGH + 64
        buf = ctypes.create_string_buffer(s.size)
        s.at = ctypes.addressof(buf)
        s.want.extend([["CardMove",9<<16,30,26,0],["DeckShuffle",0,0,0,0]])
        s.uids.extend([0,0])
        blank = s.keep()
        s.remember_order(calls)
        s.waiting = None
        known = s.keep()
        self.assertEqual(s.seat.order_pins,set(deck[:2]))
        s.check(s.want[4],("CardMove",9<<16|deck[1],30,26))
        self.assertEqual(s.seat.order_pins,{deck[0]})
        s.check(s.want[5],("DeckShuffle",0,0,0))
        self.assertFalse(s.seat.order_pins)
        self.assertFalse(s.seat.deck_orders)
        self.assertEqual(s.seat.known_hand_entries,{4:(deck[1],s.card(deck[1]))})
        s.back(known)
        self.assertFalse(s.seat.known_hand_entries)
        self.assertEqual(s.seat.order_pins,set(deck[:2]))
        self.assertEqual(list(s.seat.deck_orders),[4])
        s.back(blank)
        self.assertFalse(s.seat.deck_orders)
        self.assertFalse(s.seat.order_pins)

    def test_known_draw_has_the_same_identity_on_entry_and_rebinding(self):
        art = name_catalogue().md_artworks
        original = Counter(art.values()).most_common(1)[0][0]
        alt,different = [k for k,v in art.items() if v == original][:2]
        s,calls,deck = self.example(2)
        first,other = deck[:2]
        faces = {first:original,other:original}
        s.card = faces.get
        s.name = Mock(side_effect=faces.__setitem__)
        for m,r in zip(s.e.list.return_value["items"],s.asked[0]["said"][0]["frame"]["choices"]):
            m[0] = r["card_id"] = original
        s.remember_order(calls)
        s.waiting = None
        s.want += [["CardMove",9<<16,30,26,0],["DeckShuffle",0,0,0,0]]
        s.uids += [0,0]
        s.book = SimpleNamespace(about=[0,0,0,0,1,0],of=[0,1],first=[None,4],
                                 label=Mock(return_value=0),must=Mock(return_value="m"),confirm_hand_entry=Mock(return_value=()))
        s.waive,s.binds,s.told,s.released,s.turned = set(),{other:set()},set(),{},[]
        s.shown = {other:original}
        s.suits = Mock(return_value=True)
        s.check(s.want[4],("CardMove",9<<16|other,30,26))
        s.check(s.want[5],("DeckShuffle",0,0,0))
        self.assertEqual(s.real(other),original)
        self.assertIsNone(s.binding())
        s.name.assert_not_called()
        s.book.label.return_value = max(CARD_TYPES)+1
        with self.assertRaisesRegex(Lost,"changed name"):
            s.enter(4,1,other)
        with self.assertRaisesRegex(Lost,"changed name"):
            s.binding()
        s.name.assert_not_called()
        s.book.label.return_value = alt
        self.assertIsNone(s.binding())
        s.name.assert_called_once_with(other,alt)
        self.assertEqual(s.real(other),alt)
        self.assertEqual(s.card(first),original)
        self.assertEqual(s.shown[other],alt)
        self.assertEqual(s.seat.known_hand_entries[4],(other,alt))
        s.book.label.return_value = different
        with self.assertRaisesRegex(Lost,"changed name"):
            s.binding()
        self.assertEqual(s.shown[other],alt)
        s.uids[4] = first
        with self.assertRaisesRegex(Lost,"changed instance"):
            s.binding()

    def test_an_ordered_draw_with_refined_art_can_return_to_the_bottom(self):
        s,calls,deck = self.example(2)
        alt,original = next(iter(name_catalogue().md_artworks.items()))
        first,other = deck[:2]
        faces = {first:original,other:original}
        s.card = faces.get
        for m,r in zip(s.e.list.return_value["items"],s.asked[0]["said"][0]["frame"]["choices"]):
            m[0] = r["card_id"] = original
        s.remember_order(calls)
        s.waiting = None
        s.want.extend([["CardMove",9<<16,30,26,0],["CardMove",1<<26,26,30,alt],["TurnChange",0,0,0,0]])
        s.cursor = len(s.want)
        s.uids += [other,other,0]
        faces[other] = alt
        new = [first,*deck[2:],other]
        point = SimpleNamespace(cursor=6)
        self.assertIsNone(s.retained_deck_order(0,new,[original],point))
        s.seat.known_hand_entries[4] = other,alt
        self.assertEqual(s.retained_deck_order(0,new,[original],point),(1,{first}))
        s.seat.known_hand_entries[4] = first,alt
        self.assertIsNone(s.retained_deck_order(0,new,[original],point))

    def test_unsupported_or_different_choice_cannot_reserve_any_slot(self):
        for bad in ("uid","zone","side","opposite","window","receipt","unselected","direction","row","partial",
                    "size","old","foreign","candidate_slot","candidate_pile","origin","chain"):
            with self.subTest(bad=bad):
                s,calls,deck = self.example(2)
                menu = s.e.list.return_value
                row = menu["items"][0]
                first,last = s.asked[0]["said"]
                if bad == "uid":
                    row[1] = deck[2]
                elif bad == "zone":
                    row[2] = HAND
                elif bad == "side":
                    row[4] &= ~0x8000
                elif bad == "opposite":
                    first["frame"]["choices"][0]["own_deck_candidate"] = True
                elif bad == "window":
                    s.waiting = ("RunList",1,9,0,1)
                elif bad == "receipt":
                    calls[1] = calls[0]
                elif bad == "unselected":
                    del last["row"]
                elif bad == "direction":
                    s.want[-1][3] = 440
                elif bad == "row":
                    last["frame"]["choices"][0]["args"].reverse()
                elif bad == "partial":
                    first["frame"]["selection"]["picked"] = [0]
                elif bad == "old":
                    first["facts"].update(log_at=s.cursor,log=[])
                elif bad == "foreign":
                    first["facts"]["log"] = [["RunDialog",0,4,438,0]]
                elif bad in ("candidate_slot","candidate_pile","origin"):
                    first["frame"]["choices"][0][bad] = [1,DECK]
                elif bad == "chain":
                    first["facts"]["chain"][0]["card"] += 1
                else:
                    menu["min"] = 0
                s.remember_order(calls)
                self.assertEqual(s.seat.deck_orders,{})
