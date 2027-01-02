"""A single public operation, independent of any particular card name."""
from types import SimpleNamespace as Item
from unittest import TestCase
from unittest.mock import patch

from duelframe import Cards
from duelframe.md.request import DECK, HAND, GRAVE, DETACHED, XYZ
from duelframe.room import resolution as g, wire
from duelframe.room.ask import Question
from duelframe.room.seat import Seat


class Operation(TestCase):
    def setUp(self):
        lookup = patch.object(g,"scripts",return_value={"resolution_groups":{"600":[[3,519,2],[3,506,2]]}})
        self.addCleanup(lookup.stop)
        self.table = lookup.start().return_value["resolution_groups"]["600"]
        self.t = Item(code=lambda x:x*10,kind=lambda x:XYZ,me=1,conversion_version=wire.CONVERSION_VERSION,
                      resolving=1,applied_link=1,running_link=(1,2,600),chain_cards={1:(1,2,600,9)},
                      negated=set(),disabled=set())

    def window(self, stack, *, order=(), moves=(), at=5, deck=(), grave=()):
        chain = dict(number=1,player=1,state=1,zone=2,card=60,effect=9,now=[1,2,0])
        field = dict(at=[1,2],current_id=60,negated=False,under=list(stack))
        card = dict(player=1,locate=2,index=0,card_id=60,face_up=True,overlay=len(stack))
        hint = g.ADD if deck else g.DETACH
        if order or deck:
            rows = [dict(api="list",args=[i],text_id=0,own_deck_candidate=bool(deck)) for i in range(len(order or deck))]
            for r,d in zip(rows,order or deck):
                if deck:
                    r["card_id"]=d
                else:
                    r.update(card_id=stack[d-1],material_slot=[1,2,d])
            semantic = [(15,0,r["card_id"]*10,None,None,"list",(i,)) for i,r in enumerate(rows)]
            num = 6 if deck else 39
            ask = ["RunList",1,num,0]
            selection = dict(count=len(rows),min=1,max=1,multi=False,picked=[])
        else:
            num = 9
            ask = ["WaitInput",num,60,-1]
            rows = [dict(api="target",args=[1,2,0,12],card_id=60,text_id=0)]
            semantic = [(15,0,600,None,(1,2,0),"target",(1,2,0,12))]
            selection = None
        data = dict(prompt=ask[0],subtype=num,actions=rows,selection=selection,me=1,cards=[card],
                    counts=[[0]*18 for _ in range(2)])
        data["counts"][1][GRAVE]=len(grave)
        data["cards"].extend(dict(player=1,locate=GRAVE,index=i,card_id=mid,face_up=True)
                             for i,mid in enumerate(grave))
        if deck:
            hand = (2,3,4,7) if at==6 else (2,3,4)
            data["cards"].extend(dict(player=1,locate=HAND,index=i,card_id=mid)
                                 for i,mid in enumerate(hand))
            data["counts"][1][HAND]=len(hand)
            data["counts"][1][DECK]=40-len(hand)
        q = Question.__new__(Question)
        q.actions,q.tell,q.me,q.leave,q.finish,q.messages,q.asked = rows,self.t,0,None,None,[],False
        q.now = Item(data=data,semantic=semantic,seen=list(range(len(rows))))
        q.facts = dict(ask=ask,said=dict(text=51 if deck else DETACHED,mix=[]),chain=[chain],
                       resolving=1,field=[field],log=list(moves),log_at=at)
        q.hint = lambda:hint
        q.convert = Item(listed=lambda c,e:3,aim=((600,"3",1,1),2 if deck else 1,hint),going=False)
        return q

    def test_submitted_singleton_in_own_deck_keeps_a_deck_address(self):
        first = self.window((),deck=(7,))
        first.now.chosen = []
        for player in (0,1):
            first.now.data["me"] = first.facts["ask"][1] = player
            for version,receipt,ok in ((14,"Submitted",False),(15,"ManualInput",False),(15,"Submitted",True)):
                seat = Seat(Cards.load(),[],[])
                seat.teller.conversion_version = version
                seat.teller.code = self.t.code
                self.assertIsNone(seat.teller.field)
                seat.seq,seat.given,seat.open = 10,(9,0),seat.stand()
                seat.now,seat.facts = first.now,first.facts
                seat.said = dict(seq=9,frame=dict(choices=first.actions),facts=first.facts)
                with patch("duelframe.room.seat.fusion.accepted"),patch("duelframe.room.seat.xyz_materials.summon_command"):
                    seat.settle([dict(name=receipt,request=9,choice=0)])
                self.assertEqual(bool(seat.deck_prefix),ok)
            q = self.window((),deck=(8,9))
            self.t.cards = Item(art={})
            q.now.data["me"] = player
            q.now.chosen,q.now.before = [(0,None,70)],1
            self.assertIsNone(g.deck_pick_address(seat.deck_prefix,q.now,q.facts,seat.teller))
            seat.teller.field = Item(first=player)
            seat.teller.me = player
            address = g.deck_pick_address(seat.deck_prefix,q.now,q.facts,seat.teller)
            self.assertEqual(address,((0,None,70),(0,wire.DECK,0,8)))
            with patch.dict(q.facts,log_at=7):
                self.assertIsNone(g.deck_pick_address(seat.deck_prefix,q.now,q.facts,seat.teller))
            q.places = {(None,70):(0,132,2,2)}
            q.places.update([address])
        q.another([0,1],[(80,0,1,0,8),(90,0,1,1,8)],q.now.data["selection"],None)
        self.assertEqual(q.messages[-1][-9:],bytes((1,70,0,0,0,0,wire.DECK,2,8)))
        seat.said = dict(seq=10,duel="deck",armed=True,events=[],facts=q.facts,
                         frame=dict(window="RunList",choices=q.actions))
        seat.asked,seat.replies = q,[]
        q.read = lambda response:(0,())
        q.used_deck_prefix = True
        seat.open = seat.stand()
        def take(i):
            seat.given = (10,i)
            return i
        with patch.object(seat,"take",take):
            self.assertEqual(seat.answered(bytes([1,0])),0)
        self.assertEqual(seat.hear(dict(seat.said,seq=11,events=[dict(name="RunList")])),0)
        self.assertEqual(seat.given,(11,0))
        self.assertEqual(seat.news(),[])
        first.actions[0]["own_deck_candidate"] = False
        self.assertIsNone(g.first_deck_pick(first.now,first.facts,self.t,0))

    def test_selected_material_keeps_its_own_address_across_renumbered_lists(self):
        initial = self.window((8,9,8),order=[3])
        initial.now.data["subtype"] = initial.facts["ask"][2] = 6
        initial.now.chosen = []
        proof = g.MaterialPrefix.accepted(initial.now,initial.facts,self.t)
        self.assertIsNotNone(proof)
        q = self.window((8,9,8),order=[1,2])
        q.now.chosen,q.now.before = [(0,None,80)],1
        q.finish = 2
        self.t.cards = Item(art={})
        rows = [0,1]
        cards = [(80,0,132,2,0),(90,0,132,2,1)]
        q.places = {(0,None,80):cards[0][1:]}
        q.material_prefix = proof
        with patch.object(g.xyz,"material_place",return_value=(0,132,2,2)):
            q.another(rows,cards,q.now.data["selection"],2)
            self.assertEqual(q.messages[-1][-9:],bytes((1,80,0,0,0,0,132,2,2)))
            with self.assertRaisesRegex(ValueError,"still selectable"):
                proof.place(q,rows,[cards[0],(80,0,132,2,2)])
            for obj,change in ((q.facts,dict(log_at=8)),(q.facts,dict(log=[["ChainEnd",257,2,1,60]])),
                               (q.facts["chain"][0],dict(effect=8)),(q.facts["field"][0],dict(under=[9,8,8])),
                               (q.actions[0],dict(material_slot=[1,3,1]))):
                with patch.dict(obj,change):
                    self.assertIsNone(proof.place(q,rows,cards))
        self.assertTrue(q.used_material_prefix)
        q.material_prefix = None
        with self.assertRaisesRegex(ValueError,"confirmed material"):
            q.another(rows,cards,q.now.data["selection"],2)
        initial.now.chosen = [(0,None,80)]
        self.assertIsNone(g.MaterialPrefix.accepted(initial.now,initial.facts,self.t))

    def test_explicit_material_identifies_the_host_among_other_stacks(self):
        q = self.window((8,9),order=[1])
        q.now.data["subtype"] = q.facts["ask"][2] = 6
        q.now.chosen = []
        q.now.data["cards"].append(dict(q.now.data["cards"][0],locate=4))
        q.facts["field"].append(dict(q.facts["field"][0],at=[1,4]))
        effect = g.Effect.current(q.facts,1)
        self.assertIsNone(effect.stack(q.now.data,q.facts))
        self.assertIsNotNone(g.MaterialPrefix.accepted(q.now,q.facts,self.t))
        q.actions[0]["material_slot"][1] = 4
        self.assertIsNone(g.MaterialPrefix.accepted(q.now,q.facts,self.t))

    def test_submitted_second_material_keeps_its_first_list_index(self):
        initial = self.window((8,9,8),order=[1,3])
        initial.now.data["subtype"] = initial.facts["ask"][2] = 6
        initial.now.chosen = []
        proof = g.MaterialPrefix.accepted(initial.now,initial.facts,self.t,1)
        self.assertIsNotNone(proof)
        self.assertIsNone(g.MaterialPrefix.accepted(initial.now,initial.facts,self.t,2))
        q = self.window((8,9,8),order=[1,2])
        q.now.chosen,q.now.before = [(1,None,80)],1
        q.finish = 2
        self.t.cards = Item(art={})
        rows,cards = [0,1],[(80,0,132,2,0),(90,0,132,2,1)]
        q.places = {(1,None,80):(0,132,2,2)}
        with patch.object(g.xyz,"material_place",return_value=(0,132,2,2)):
            self.assertEqual(proof.place(q,rows,cards),(80,0,132,2,2))
        q.another(rows,cards,q.now.data["selection"],2)
        self.assertEqual(q.messages[-1][-9:],bytes((1,80,0,0,0,0,132,2,2)))

    def test_forced_material_needs_a_submitted_row_and_survives_exact_reoffer(self):
        q = self.window((8,9,8),order=[3])
        q.now.data["subtype"] = q.facts["ask"][2] = 6
        q.now.chosen = []
        for version,event,ok in ((14,"Submitted",False),(15,"ManualInput",False),(15,"Submitted",True)):
            seat = Seat(Cards.load(),[],[])
            seat.teller.conversion_version = version
            seat.teller.me,seat.teller.code = self.t.me,self.t.code
            seat.seq,seat.given,seat.open = 10,(9,0),seat.stand()
            seat.now,seat.facts = q.now,q.facts
            seat.said = dict(seq=9,frame=dict(choices=q.actions),facts=q.facts)
            with patch("duelframe.room.seat.fusion.accepted"),patch("duelframe.room.seat.xyz_materials.summon_command"):
                seat.settle([dict(name=event,request=9,choice=0)])
            self.assertEqual(bool(seat.material_prefix),ok)
        seat.said = dict(seq=10,duel="xyz",armed=True,events=[],facts=q.facts,
                         frame=dict(window="RunList",choices=q.actions))
        seat.given,seat.used_material_prefix = (10,0),True
        again = dict(seat.said,seq=11,events=[dict(name="RunList")])
        self.assertEqual(seat.hear(again),0)
        self.assertEqual(seat.given,(11,0))
        self.assertIsNotNone(seat.material_prefix)
        self.assertEqual(seat.news(),[])

    def opened(self, stack=(8,8,9)):
        q = self.window(stack,at=4,moves=[["ChainStep",257,2,0,60]])
        start = g.Host.first(q.now,q.facts,self.t)
        self.assertEqual(start,g.Host(g.Effect(1,2,60,1,9),5,stack,(0,0,0,0)))
        return start

    def offer(self, start, order):
        q = self.window(start.stack,order=order)
        cards = [(mid*10,0,wire.MZONE|wire.OVERLAY,2,i) for i,mid in enumerate(start.stack)]
        rows = sorted(range(len(order)),key=order.__getitem__)
        return q,start.question(q,rows,cards)

    def move(self,d,mid,index=0):
        return ["CardMove",0,1<<14 | d<<6 | 5,1<<14 | index<<6 | 33,mid]

    def test_same_name_positions_reordered_menu_reverse_reply_and_confirmed_movement(self):
        for reply in (bytes((2,1,0)),bytes((2,0,1))):
            q,ask = self.offer(self.opened(),[3,1,2])
            self.assertEqual(q.messages[0],bytes.fromhex("02030007020000"))
            self.assertEqual(q.messages[1],bytes.fromhex("0f0000020203500000000084020050000000008402015a00000000840202"))
            self.assertEqual(ask(reply),(1,()))
            self.assertEqual(q.resolution.depths,(1,2))
            nxt = self.window((8,9),moves=[self.move(1,8)],grave=(8,))
            row,plan = q.resolution.advance(nxt.now,nxt.facts,self.t)
            self.assertEqual(row,0)
            self.assertEqual(plan.depths,(1,))
            after = self.window((8,9),at=6,order=(2,1),grave=(8,))
            row,plan = plan.advance(after.now,after.facts,self.t)
            self.assertEqual(row,1)
            self.assertFalse(plan.need_list)

    def test_three_of_four_rebases_after_every_move(self):
        self.table[0][2]=3
        q,ask = self.offer(self.opened((8,8,9,8)),[1,2,3,4])
        for bad in ([2,1,0],[3,1,1,2],[3,1,0,4],[3,1,2]):
            with self.assertRaises(ValueError):
                ask(bytes(bad))
        self.assertEqual(ask(bytes((3,3,0,2))),(0,()))
        plan=q.resolution
        grave=[]
        for at,d,stack,mid in [(5,1,(8,9,8),8),(6,2,(8,8),9)]:
            grave.append(mid)
            nxt = self.window(stack,at=at,moves=[self.move(d,mid,len(grave)-1)],grave=grave)
            _,plan=plan.advance(nxt.now,nxt.facts,self.t)
            ask = self.window(stack,at=at+1,order=tuple(range(len(stack),0,-1)),grave=grave)
            row,plan=plan.advance(ask.now,ask.facts,self.t)
            self.assertEqual(ask.actions[row]["material_slot"],[1,2,2])

    def test_unbound_and_legacy_choices_stay_single(self):
        start = self.opened()
        for attr,value in (("conversion_version",3),("applied_link",None),("negated",{1}),("disabled",{1}),
                           ("chain_cards",{1:(1,2,600,7)}),("running_link",(0,2,600))):
            with self.subTest(attr=attr), patch.object(self.t,attr,value):
                self.assertIsNone(self.offer(start,[1,2,3])[1])
        self.assertIsNone(self.offer(start,[1,2,2])[1])
        self.assertIsNone(self.offer(start,[1,2])[1])
        self.table.clear()
        self.assertIsNone(self.offer(start,[1,2,3])[1])

    def test_no_continuation_after_conflicting_public_fact(self):
        q,ask=self.offer(self.opened(),[1,2,3])
        ask(bytes([2,0,2]))
        for move in (self.move(2,8), self.move(1,9), self.move(1,8)[:2]+[5,33,8]):
            nxt=self.window((8,9),moves=[move])
            with self.assertRaises(ValueError):
                q.resolution.advance(nxt.now,nxt.facts,self.t)
        for grave in ((),(8,8),(9,)):
            nxt=self.window((8,9),moves=[self.move(1,8)],grave=grave)
            with self.assertRaises(ValueError):
                q.resolution.advance(nxt.now,nxt.facts,self.t)
        nxt=self.window((8,9),moves=[self.move(1,8)],grave=(8,))
        _,plan=q.resolution.advance(nxt.now,nxt.facts,self.t)
        after=self.window((8,9),at=6,order=(1,2),grave=(8,))
        after.facts["chain"][0]["effect"]+=1
        with self.assertRaises(ValueError):
            plan.advance(after.now,after.facts,self.t)

    def test_only_matching_submissions_keep_a_plan(self):
        for seq,choice,kind in ((10,1,"Submitted"),(10,0,"Submitted"),(11,1,"Submitted"),(10,1,"Picked")):
            seat=Seat(Cards.load(),[],[])
            seat.seq,seat.given,seat.open=seq,(9,1),seat.stand()
            src=seat.open.resolution=self.opened()
            seat.settle([dict(name=kind,request=9,choice=choice)])
            self.assertEqual(seat.standing.resolution,src if (seq,choice,kind)==(10,1,"Submitted") else None)

    def deck_search(self):
        last = g.Detaching(self.opened((8,9)),(2,))
        q = self.window((8,),moves=[self.move(2,9)],deck=(7,6,7,5),grave=(9,))
        # The server lists the deck in a different order than the client.
        rows = [3,1,0,2]
        cards = [(q.actions[i]["card_id"]*10,0,wire.DECK,k,8) for k,i in enumerate(rows)]
        q.read = last.question(q,rows,cards)
        return q

    def test_hold_until_distinct_group_is_complete_including_an_undo(self):
        q = self.deck_search()
        self.assertEqual(q.messages[0],bytes.fromhex("020300fa010000"))
        self.assertEqual(q.messages[-1][:7],bytes([26,0,0,0,2,2,4]))
        self.assertIsNone(q.read(bytes([1,3])))
        self.assertFalse(hasattr(q,"resolution"))
        self.assertEqual(len(q.messages),1)
        self.assertEqual(q.messages[0],bytes.fromhex(
            "1a00000002020232000000000100083c00000000010108014600000000010208"))
        # Index 2 is the already chosen card, undo it before clicking in MD.
        self.assertIsNone(q.read(bytes([1,2])))
        self.assertEqual(q.messages[0][:7],bytes([26,0,0,0,2,2,4]))
        self.assertIsNone(q.read(bytes([1,0])))
        self.assertEqual(q.read(bytes([1,1])),(3,()))
        self.assertEqual(q.resolution.choices,(5,7))

    def test_never_infer_creation_order_in_a_concealed_deck(self):
        self.table[1][2]=3
        self.assertIsNone(self.deck_search().read)

    def test_confirm_deck_move_reveal_and_reordered_remaining_offers(self):
        self.t.conversion_version=4
        q = self.deck_search()
        q.read(bytes([1,2]))
        self.assertEqual(q.read(bytes([1,0])),(0,()))
        move = ["CardMove",11<<16,1 | DECK<<1,1 | HAND<<1 | 3<<6,7]
        shown = ["CardLockon",1,HAND | 3<<8,2,7]
        nxt = self.window((8,),at=6,moves=[move,shown],deck=(6,5),grave=(9,))
        self.assertEqual(q.resolution.advance(nxt.now,nxt.facts,self.t),(1,None))
        for bad in (dict(hand_size=4), dict(deck_size=36), dict(hand_size=4,deck_size=36)):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                q.resolution._replace(**bad).advance(nxt.now,nxt.facts,self.t)
        nxt.now.data["counts"][1][DECK]=1
        self.assertIsNone(g.own_deck(nxt.now,nxt.facts,self.t))
        nxt.now.data["counts"][1][DECK]=36
        nxt.now.data["cards"][-1]["card_id"]=8
        with self.assertRaises(ValueError):
            q.resolution.advance(nxt.now,nxt.facts,self.t)
        for changes in (dict(at=7),dict(deck=(7,6,5)),dict(deck=(5,)),dict(moves=[move]),
                        dict(moves=[[move[0],0,*move[2:]],shown]),
                        dict(moves=[[*move[:3],move[3]+16384,7],shown]),
                        dict(moves=[[*move[:3],move[3]+64,7],["CardLockon",1,HAND | 4<<8,2,7]]),
                        dict(moves=[move,shown[:-1]+[6]]),dict(moves=[move[:-1]+[6],shown])):
            with self.subTest(changes=changes):
                data = dict(at=6,moves=[move,shown],deck=(6,5),grave=(9,))
                nxt=self.window((8,),**{**data,**changes})
                with self.assertRaises(ValueError):
                    q.resolution.advance(nxt.now,nxt.facts,self.t)

    def test_group_is_applied_in_native_order_without_changing_the_chosen_set(self):
        for first,second in ((2,0),(0,1)):
            q = self.deck_search()
            self.assertIsNone(q.read(bytes([1,first])))
            self.assertEqual(q.read(bytes([1,second])),(3,()))
            self.assertEqual(q.resolution.choices,(5,7))
            move = ["CardMove",11<<16,1 | DECK<<1,1 | HAND<<1 | 3<<6,5]
            shown = ["CardLockon",1,HAND | 3<<8,2,5]
            nxt = self.window((8,),at=6,moves=[move,shown],deck=(7,7,6),grave=(9,))
            nxt.now.data["cards"][-1]["card_id"]=5
            self.assertEqual(q.resolution.advance(nxt.now,nxt.facts,self.t),(0,None))

    def test_unseen_rows_or_a_second_host_cannot_supply_a_group(self):
        start=self.opened()
        for other in (dict(at=[1,3],under=[0]),dict(at=[1,3],under=[99])):
            q=self.window(start.stack,order=(1,2,3))
            q.facts["field"].append(other)
            self.assertIsNone(start.rows(q.now,q.facts,self.t))
        q=self.window(start.stack,order=(1,2,3))
        q.facts["field"][0]["under"][1]=0
        self.assertIsNone(start.rows(q.now,q.facts,self.t))
        q=self.window((8,),deck=(7,6))
        q.actions[0]["own_deck_candidate"]=False
        self.assertIsNone(g.own_deck(q.now,q.facts,self.t))

    def test_exact_reoffer_keeps_every_answer_and_moves_the_pending_receipt(self):
        q = self.deck_search()
        q.read(bytes([1,0]))
        q.read(bytes([1,1]))
        seat = Seat(Cards.load(),[],[])
        seat.seq,seat.given,seat.open=9,(9,3),seat.stand()
        seat.standing.resolution = g.Detaching(self.opened(),(2,))
        seat.open.resolution=q.resolution
        seat.said = dict(duel="test",seq=9,armed=True,events=[dict(name="CardMove")],
                         frame=dict(window="RunList",subtype=6,choices=q.actions),facts=q.facts)
        again=dict(seat.said,seq=10,events=[dict(name="RunList")])
        for changed in (dict(seq=11),dict(armed=False),dict(duel="next"),dict(facts=dict(q.facts,log=[])),
                        dict(events=[dict(name="ManualInput")]),dict(events=[dict(name="Gap")]),
                        dict(frame=dict(again["frame"],choices=q.actions[::-1]))):
            self.assertFalse(g.repeated(seat.said,dict(again,**changed),seat.given))
        self.assertEqual(seat.hear(again),3)
        self.assertEqual(seat.news(),[])
        self.assertEqual(seat.given,(10,3))
        seat.seq=11
        seat.settle([dict(name="Submitted",request=10,choice=3)])
        self.assertEqual(seat.standing.resolution,q.resolution)

    def test_opening_does_not_change_a_legacy_recording_version(self):
        seat=Seat(Cards.load(),[],[])
        seat.open=seat.stand()
        seat.facts=dict(log_at=0,log=[["DuelStart"]],field=[])
        seat.now=Item(board={})
        seat.teller.conversion_version=2
        with patch.object(seat.open.convert.__class__,"events"),patch("duelframe.room.seat.Teller") as make:
            self.assertEqual(seat.opening()[0].conversion_version,2)
            make.return_value.hear.assert_called_once()
