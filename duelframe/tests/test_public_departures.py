"""Public movement paths retain identity when several copies are selected."""
from types import SimpleNamespace
import unittest

from duelframe import Cards
from duelframe.room import wire
from duelframe.room.field import Card, Field
from duelframe.room.seat import PublicMove, Standing
from duelframe.room.tell import Teller
from duelframe.shadow.engine import BANISHED, DECK, GRAVE, Seat
from duelframe.shadow.ledger import aims, target_links


def slot(zone, index=0, up=True):
    return zone * 2 + index * 64 + int(up) * 16384


class Departures(unittest.TestCase):
    def test_only_uninterrupted_open_stays_are_numbered(self):
        for zone, disclosed in ((GRAVE,True), (BANISHED,True), (BANISHED,False), (DECK,False)):
            with self.subTest(zone=zone, disclosed=disclosed):
                s = Seat(SimpleNamespace(card=lambda uid: 71), SimpleNamespace(told=[]), 1, "test")
                address = slot(zone,up=disclosed)
                s.event("CardMove",84,slot(2),address,0)
                s.event("CardMove",84,address,slot(3),0)
                expected = dict(name="CardMove")
                if disclosed:
                    expected.update(log_at=1, entry=1)
                self.assertEqual(s.events, [dict(name="CardMove"),expected])
                self.assertNotIn(84,s.log[1])

    def test_offset_validation_and_duplicate_receipts(self):
        state = Standing(Cards.load())
        event = dict(log_at=15,entry=8)
        state.moved(event)
        state.moved(event)
        with self.assertRaises(ValueError):
            state.moved(dict(event,entry=9))
        move = ["CardMove",0,slot(GRAVE),slot(1),71]
        row, = state.conversion_rows(15,[move])
        self.assertEqual(row,move)
        self.assertEqual(row.entry,8)
        state.moved(event)
        self.assertFalse(state.departures)
        for bad in (slot(DECK),slot(BANISHED,up=False),slot(2)):
            state = Standing(Cards.load())
            state.moved(event)
            with self.assertRaises(ValueError):
                state.conversion_rows(15,[["CardMove",0,bad,slot(1),71]])

    def fixture(self):
        t = Teller(SimpleNamespace(md={7:70,8:80},art={},stats={70:(33,1,1,3,400,500)}))
        t.me, t.field, t.facts, t.skip = 1,Field(0),{},2
        t.board = dict(counts=[[0]*18,[0]*18], cards=[])
        return t

    def test_public_departures_distinguish_copies_with_different_status(self):
        t = self.fixture()
        a,b,c = Card(70,wire.OPEN,arrival=1), Card(70,wire.OPEN,status=8,arrival=2), Card(80,wire.OPEN,arrival=3)
        t.field.pile(0,GRAVE).extend((a,b,c))
        t.board["counts"][0][GRAVE] = 1
        t.board["cards"] = [dict(player=0,locate=GRAVE,index=0,face_up=True,card_id=7)]
        lock = ["CardLockon",0,GRAVE | 2 << 8,0,0]
        last = PublicMove(["CardMove",0,slot(GRAVE,2),slot(DECK,up=False),8])
        first = PublicMove(["CardMove",0,slot(GRAVE,1),slot(DECK,up=False),7])
        t.rows = [lock,lock,last,first]
        with self.assertRaisesRegex(ValueError,"ambiguous"):
            t.repeated_targets(0,t.rows[:2])
        first.entry, last.entry = 2,3
        self.assertEqual(t.repeated_targets(0,t.rows[:2]),{0:b,1:c})
        self.assertIs(t.leaving(first[2],70,2), b)
        with self.assertRaises(ValueError):
            t.leaving(first[2],70,3)
        t.staying.add((0,GRAVE,70,2))
        with self.assertRaises(ValueError):
            t.leaving(first[2],70,2)

    def test_targets_survive_deferred_conversion_and_separate_flip_counting(self):
        state = Standing(Cards.load())
        rows = [["DuelStart", 0, 0, 0, 0], ["CardMove", 0, slot(0), slot(GRAVE), 7],
                ["CardFlipTurn", slot(BANISHED), 1, 0, 8],
                ["CardMove", 0, slot(1), slot(GRAVE, 1), 7],
                ["CardMove", 0, slot(2), slot(GRAVE, 2), 8]]
        lock = ["CardLockon", 0, GRAVE | 2 << 8, 0, 0]
        state.hear(dict(log_at=0,log=rows))
        next_q = dict(log_at=5, log=[lock,lock], pile_refs=[[5,3],[6,4]])
        state.hear(next_q)
        state.hear(next_q)
        state.hear(dict(log_at=7, log=[]))
        observed = [r for r in state.convert.log if r[0] == "CardLockon"]
        self.assertEqual([r.target_entry for r in observed], [2,3])
        self.assertEqual([r.arrival for r in state.convert.log if r[0] == "CardMove"], [1,2,3])
        self.assertFalse(hasattr(rows[1], "arrival"))
        self.assertFalse(hasattr(lock, "target_entry"))
        with self.assertRaisesRegex(ValueError, "inconsistent"):
            state.hear(dict(next_q, pile_refs=[[5,1]]))
        with self.assertRaisesRegex(ValueError, "backwards"):
            state.hear(dict(log_at=5, log=[lock], pile_refs=[[5,3]]))
        for changed in (dict(pile_refs=[]), dict(pile_refs=[[5,3],[5,3],[6,4]]),
                        dict(log=[["CardLockon", 1, GRAVE, 0, 0], lock])):
            with self.assertRaisesRegex(ValueError, "inconsistent"):
                state.hear(dict(next_q, **changed))
        state.hear(next_q)
        self.assertEqual(state.heard, 7)
        self.assertEqual(sum(r[0]=="CardLockon" for r in state.convert.log), 2)

    def test_public_transfer_preserves_both_numbers_when_replayed(self):
        state = Standing(Cards.load())
        rows = [["DuelStart",0,0,0,0], ["CardMove",0,slot(1),slot(GRAVE),7],
                ["CardMove",0,slot(GRAVE),slot(BANISHED),7]]
        batch = dict(log_at=0,log=rows,pile_refs=[[2,1]])
        state.moved(dict(log_at=2,entry=1))
        state.hear(batch)
        state.hear(batch)
        self.assertEqual([(r.entry,r.arrival) for r in state.convert.log if r[0]=="CardMove"],[(0,1),(1,2)])
        self.assertFalse(hasattr(rows[-1],"entry"))

    def test_second_link_repromotes_a_target_of_the_previous_prompt(self):
        # One earlier choice from this same pile is still targeted by
        # link one. Link two promotes it over the three new selections.
        def lock(entry,mid):
            item = PublicMove(["CardLockon",0,GRAVE | 3<<8,0,0])
            item.target_entry,item.prior_card = entry,mid
            return item
        rows = [lock(1,8),lock(2,7),lock(3,7),["ChainSet",0,8,1,20],
                ["CardHappen",16397,22,11<<16,22],lock(4,9),["ChainSet",257,6,2,22]]
        links = [dict(number=n,targets=[[0,GRAVE,3]]) for n in (1,2)]
        shown,chain = target_links(rows,links)
        end = {(0,GRAVE):[8,7,7,9]}
        entries = {(0,GRAVE,1):2,(0,GRAVE,2):3}
        final = {}
        aimed = aims(rows,end,(),shown=shown,chain=chain,final_slots=final,departures={},final_entries=entries)
        self.assertEqual([aimed[i][0] for i in (0,1,2,5)],[8,7,7,9])
        self.assertEqual([final[i] for i in (0,1,2,5)],[(0,GRAVE,i) for i in range(4)])
        self.assertNotEqual(id(aimed[1]),id(aimed[2]))
        # Reusing one public entry for a different printing is still an error.
        rows[0].target_entry = 4
        with self.assertRaisesRegex(ValueError,"inconsistent public target printing"):
            aims(rows,end,(),shown=shown,chain=chain,departures={},final_entries=entries)
        rows[0].target_entry = 1
        rows[0].prior_card = 11
        with self.assertRaisesRegex(ValueError,"inconsistent public target printing"):
            aims(rows,end,(),shown=shown,chain=chain,departures={},final_entries=entries)
        rows[0].prior_card = 8
        rows[2].target_entry = 5
        with self.assertRaisesRegex(ValueError,"conflicting public target entry"):
            aims(rows,end,(),shown=shown,chain=chain,departures={},final_entries=entries)
        # The same identified public instance can be selected again by a later link.
        rows[2].target_entry = 3
        rows[0] = lock(4,9)
        aimed = aims(rows,end,(),shown=shown,chain=chain,departures={},final_entries=entries)
        self.assertIs(aimed[0],aimed[5])

    def test_later_link_retargets_the_first_of_two_equal_printings(self):
        t = self.fixture()
        a,b,c,d = (Card(code,wire.OPEN,arrival=i,status=status)
                   for i,code,status in ((1,90,0),(2,70,8),(3,80,0),(4,70,0)))
        pile = t.field.pile(0,GRAVE)
        pile.extend((a,b,c,d))
        t.board["counts"][0][GRAVE] = 4
        t.board["cards"] = [dict(player=0,locate=GRAVE,index=i,face_up=True,card_id=m)
                            for i,m in enumerate((9,7,8,7))]
        def lock(entry,mid):
            item = PublicMove(["CardLockon",0,GRAVE | 3<<8,0,0])
            item.target_entry,item.prior_card = entry,mid
            return item
        rows = [lock(4,7),lock(2,7),lock(3,8),["ChainSet",0,GRAVE,1,7],
                ["CardHappen",16384,22,11<<16,22],lock(4,7),["ChainSet",0,0,2,22]]
        t.rows = rows
        links = [dict(number=n,targets=[[0,GRAVE,3]]) for n in (1,2)]
        t.facts["chain"] = links
        self.assertEqual(t.repeated_targets(0,rows[:3]),{0:d,1:b,2:c})
        self.assertEqual(t.observed_order(0,GRAVE),[a,d,b,c])
        self.assertEqual(pile,[a,b,c,d])
        shown,chain = target_links(rows,links)
        slots = {}
        aimed = aims(rows,{(0,GRAVE):[9,7,8,7]},(),shown=shown,chain=chain,final_slots=slots,departures={})
        self.assertIs(aimed[0],aimed[5])
        self.assertIsNot(aimed[1],aimed[5])
        self.assertEqual([slots[i][2] for i in (0,1,2,5)],[3,1,2,3])
        for bad in ([*links,dict(number=2,targets=[[0,GRAVE,1]])],
                    [links[0],dict(links[1],player=1)],
                    [links[0],dict(links[1],zone=5)],
                    [links[0],dict(links[1],card=23)]):
            invalid,remaining = target_links(rows,bad)
            self.assertNotIn(5,invalid)
            with self.assertRaisesRegex(ValueError,"inconsistent public target printing"):
                aims(rows,{(0,GRAVE):[9,7,8,7]},(),shown=invalid,chain=remaining,departures={})
        self.assertNotIn(5,target_links(rows+[rows[6]],links)[0])
        self.assertEqual(shown,target_links(rows,[links[0],dict(links[1],player=0,zone=0,card=22)])[0])
        with self.assertRaisesRegex(ValueError,"conflicting public target entry"):
            aims(rows,{(0,GRAVE):[9,7,8,7]},(),shown=shown,chain=chain,departures={},
                 final_entries={(0,GRAVE,3):5})
        with self.assertRaisesRegex(ValueError,"inconsistent public target printing"):
            aims(rows,{(0,GRAVE):[9,7,8,7]},(),shown=shown,chain={**chain,2:[]},departures={})
        rows[5].prior_card = 8
        with self.assertRaisesRegex(ValueError,"inconsistent public target printing"):
            aims(rows,{(0,GRAVE):[9,7,8,7]},(),shown=shown,chain=chain,departures={})

    def highlighted(self, duplicate=False):
        t = self.fixture()
        t.cards.md[9] = 90
        second = 7 if duplicate else 8
        a = Card(70,wire.OPEN,arrival=1,status=8)
        b = Card(t.code(second),wire.OPEN,arrival=2)
        c = Card(90,wire.OPEN,arrival=3)
        t.field.pile(0,GRAVE).extend((b,a,c))
        t.field.promoted[0,wire.GRAVE] = [a,b,c]
        t.board["counts"][0][GRAVE] = 3
        t.board["cards"] = [dict(player=0,locate=GRAVE,index=i,face_up=True,card_id=mid)
                            for i,mid in enumerate([9,second,7])]
        top = GRAVE | 2<<8
        x,y = (PublicMove(["CardLockon",0,top,0,0]) for _ in range(2))
        x.target_entry,x.prior_card = 1,7
        y.target_entry,y.prior_card = 2,second
        later = PublicMove(["CardLockon",0,top,1,0])
        later.grave_order = ((9,0),(second,2 if duplicate else 0),(7,1 if duplicate else 0))
        t.rows = [x,y,["ChainSet",257,2,1,30],["CardLockon",1,2,0,0],
                  ["ChainSet",0,10,2,31],["ChainRun",0,10,2,31],["ChainStep",0,10,0,31],
                  later,["ChainEnd",0,10,2,31],["ChainRun",257,2,1,30],["CardDisable",0,0,1,30]]
        t.facts["chain"] = [dict(number=1,zone=2,player=1,card=30,state=1,targets=[[0,GRAVE,2]]),
                            dict(number=2,zone=10,player=0,card=31,state=2,targets=[[1,2,0]])]
        t.facts["resolving"] = 1
        if duplicate:
            t.facts["pile_names"] = [[0,GRAVE,1,7,17,2],[0,GRAVE,2,7,17,1]]
        t.out = []
        return t,a,b,c

    def test_a_higher_link_can_raise_the_first_of_two_targets_again(self):
        for duplicate in (False,True):
            t,a,b,c = self.highlighted(duplicate)
            t.CardLockon(0,*t.rows[0][1:])
            self.assertEqual(t.observed_order(0,GRAVE),[c,a,b])
            self.assertEqual([x[4] for x in t.out],[1,0])
            t.CardLockon(7,*t.rows[7][1:])
            self.assertEqual(t.observed_order(0,GRAVE),[c,b,a])
            self.assertEqual(t.field.pile(0,GRAVE),[b,a,c])
            self.assertEqual(a.status,8)
            self.assertEqual(len(t.out),2)

    def test_highlight_requires_contiguous_chain_and_the_surviving_original_slot(self):
        for issue in ("jump","repeat run","repeat end","missing declaration","wrong state","wrong layer",
                      "wrong slot","extra slot","missing slot","double step"):
            with self.subTest(issue=issue):
                t,a,b,c = self.highlighted()
                chain = t.facts["chain"]
                if issue == "jump":
                    chain[1]["number"] = 3
                    for n in (4,5,8):
                        t.rows[n][3] = 3
                if issue == "repeat run": t.rows.insert(5,t.rows[5])
                if issue == "repeat end": t.rows.insert(8,t.rows[8])
                if issue == "double step": t.rows.insert(6,t.rows[6])
                if issue == "missing declaration": del t.rows[4]
                if issue == "wrong state": chain[1]["state"] = 1
                if issue == "wrong layer": t.facts["resolving"] = 2
                if issue == "wrong slot": chain[0]["targets"] = [[0,GRAVE,1]]
                if issue == "extra slot": chain[0]["targets"].append([0,GRAVE,1])
                if issue == "missing slot": chain[0]["targets"].clear()
                with self.assertRaises(ValueError):
                    t.CardLockon(0,*t.rows[0][1:])
                self.assertFalse(t.out)

    def test_repeated_raise_requires_all_live_stays_and_the_matching_link(self):
        for issue in ("name","entry","slot","target","missing","another","run","end","face","ambiguous"):
            with self.subTest(issue=issue):
                t,a,b,c = self.highlighted(issue=="ambiguous")
                if issue == "name": t.rows[1].prior_card = 7
                if issue == "entry": t.rows[1].target_entry = 1
                if issue == "slot": t.rows[7].grave_order = ((9,0),(7,0),(8,0))
                if issue == "target": t.facts["chain"][0]["targets"] = [[0,GRAVE,0]]
                if issue == "missing": t.rows[7].grave_order = ()
                if issue == "another": t.rows.insert(8,["CardLockon",0,528,1,0])
                if issue == "run": t.rows[5][3] += 1
                if issue == "end": t.rows[8][2] += 1
                if issue == "face": t.board["cards"][1]["face_up"] = False
                if issue == "ambiguous":
                    t.facts["pile_names"] = []
                    t.rows[7].grave_order = ((9,0),(7,0),(7,0))
                with self.assertRaises(ValueError):
                    t.CardLockon(0,*t.rows[0][1:])
                self.assertEqual(t.field.pile(0,GRAVE),[b,a,c])
                self.assertFalse(t.out)

    def test_resolution_can_light_the_already_promoted_top_card(self):
        t = self.fixture()
        a,b = Card(70,wire.OPEN,arrival=1),Card(80,wire.OPEN,arrival=2)
        t.field.pile(0,GRAVE).extend((b,a))
        t.board["counts"][0][GRAVE] = 2
        t.board["cards"] = [dict(player=0,locate=GRAVE,index=i,face_up=True,card_id=c)
                            for i,c in enumerate([7,8])]
        locks = [PublicMove(["CardLockon",0,GRAVE|1<<8,0,0]) for _ in range(2)]
        for i,row in enumerate(locks):
            row.target_entry,row.prior_card = i+1,i+7
        t.rows = [*locks,["ChainSet",257,3,1,9],["CardLockon",1,3,0,0],["ChainSet",0,10,2,10],
                  ["ChainRun",0,10,2,10],["ChainStep",0,10,0,10],["CardLockon",0,GRAVE|1<<8,1,0],
                  ["ChainEnd",0,10,2,10],["ChainRun",257,3,1,9],["CardDisable",0,0,1,9]]
        self.assertEqual(t.repeated_targets(0,locks),{0:a,1:b})
        final = {}
        end = {(0,GRAVE):[7,8]}
        objects = aims(t.rows,end,(),departures={},final_slots=final)
        self.assertIs(objects[1],objects[7])
        self.assertIsNot(objects[1],objects[0])
        self.assertEqual(final[0],(0,GRAVE,0))
        self.assertEqual(final[1],(0,GRAVE,1))
        for extra in (["ChainEnd",257,3,1,9],["CardHappen",slot(GRAVE),8,0,8]):
            with self.subTest(extra=extra):
                with self.assertRaisesRegex(ValueError,"inconsistent public target printing"):
                    aims(t.rows[:7]+[extra]+t.rows[7:],end,(),departures={})
        with self.assertRaisesRegex(ValueError,"inconsistent public target printing"):
            aims(t.rows,end,(),departures={},final_entries={(0,GRAVE,1):3})
        # A stored arrival can prove a repeated highlight even when
        # the two targets have the same name.
        locks[0].prior_card = 8
        tied = aims(t.rows,{(0,GRAVE):[8,8]},(),departures={},
                    final_entries={(0,GRAVE,0):1,(0,GRAVE,1):2})
        self.assertIs(tied[7],tied[1])
        self.assertIsNot(tied[7],tied[0])

    def test_unknown_public_slots_cannot_prove_a_unique_highlight(self):
        for zone in (GRAVE,BANISHED):
            locks = [PublicMove(["CardLockon",0,zone|2<<8,0,0]) for _ in range(2)]
            for i,row in enumerate(locks):
                row.target_entry,row.prior_card = i+1,7+i
            rows = [*locks,["CardLockon",0,zone|2<<8,1,0]]
            end = {(0,zone):[0,7,8]}
            faces = {(0,zone,i):True for i in (1,2)}
            for flag in (None,True):
                faces[0,zone,0] = flag
                with self.assertRaisesRegex(ValueError,"inconsistent public target printing"):
                    aims(rows,end,(),faces,departures={})
                tied = aims(rows,end,(),faces,departures={},final_entries={(0,zone,2):2})
                self.assertIs(tied[1],tied[2])
            if zone == BANISHED:
                faces[0,zone,0] = False
                tied = aims(rows,end,(),faces,departures={})
                self.assertIs(tied[1],tied[2])

    def test_later_activations_in_the_other_grave_do_not_reorder_the_targeted_grave(self):
        t = self.fixture()
        first,second = Card(70,wire.OPEN,arrival=1),Card(80,wire.OPEN,arrival=2)
        t.field.pile(0,GRAVE).extend((first,second))
        t.board["counts"][0][GRAVE] = t.board["counts"][1][GRAVE] = 2
        t.board["cards"] = [dict(player=p,locate=GRAVE,index=i,face_up=True,card_id=c)
                            for p,names in enumerate(((7,8),(7,7))) for i,c in enumerate(names)]
        locks = [PublicMove(["CardLockon",0,GRAVE|1<<8,0,0]) for _ in range(2)]
        for i,row in enumerate(locks):
            row.target_entry,row.prior_card = i+1,7+i
        source = PublicMove(["CardHappen",slot(GRAVE,2)|1,7,11<<16,7])
        source.source_entry = 4
        move = PublicMove(["CardMove",0,slot(GRAVE,2)|1,slot(DECK,up=False)|1,8])
        move.entry = 5
        t.rows = [*locks,source,move]
        # The later source is one of two equal printings. It cannot
        # be identified by reversing the other pile's names alone.
        with self.assertRaisesRegex(ValueError,"ambiguous surviving"):
            aims(t.rows,{(0,GRAVE):[7,8],(1,GRAVE):[7,7]},(),departures={})
        self.assertEqual(t.repeated_targets(0,locks),{0:first,1:second})
        locks[0].prior_card = 8
        with self.assertRaisesRegex(ValueError,"inconsistent public target printing"):
            t.repeated_targets(0,locks)

    def test_cross_pile_move_updates_each_observed_endpoint_independently(self):
        lock = PublicMove(["CardLockon",0,GRAVE,0,0])
        lock.target_entry,lock.prior_card = 8,7
        move = PublicMove(["CardMove",0,slot(GRAVE),slot(BANISHED),7])
        move.entry,move.arrival = 8,9
        for end in ({(0,GRAVE):[]},{(0,GRAVE):[],(0,BANISHED):[7]}):
            departed = {}
            chosen = aims([lock,move],end,(),{(0,BANISHED,0):True},departures=departed)
            self.assertEqual(departed,{0:8})
            self.assertEqual(chosen[0][0],7)
        with self.assertRaisesRegex(ValueError,"inconsistent public arrival"):
            aims([lock,move],{(0,BANISHED):[8]},(),{(0,BANISHED,0):True},departures={})

    def test_unchanged_final_slot_cannot_be_rerouted_to_an_unbound_copy(self):
        locks = [PublicMove(["CardLockon",0,GRAVE | 2<<8,0,0]) for _ in range(2)]
        for i,row in enumerate(locks,1):
            row.target_entry,row.prior_card = i,7
        entries = {(0,GRAVE,0):1,(0,GRAVE,2):3}
        with self.assertRaisesRegex(ValueError,"conflicting public target entry"):
            aims(locks,{(0,GRAVE):[7,7,7]},(),departures={},final_entries=entries)

    def test_new_copy_entering_after_selection_cannot_replace_the_departed_copy(self):
        t = self.fixture()
        a,b = Card(70,wire.OPEN,arrival=1),Card(80,wire.OPEN,arrival=2)
        t.field.pile(0,GRAVE).extend((a,b))
        t.board["counts"][0][GRAVE] = 1
        t.board["cards"] = [dict(player=0,locate=GRAVE,index=0,face_up=True,card_id=8)]
        locks = [PublicMove(["CardLockon",0,GRAVE | 1 << 8,0,0]) for _ in range(2)]
        locks[0].target_entry, locks[1].target_entry = 1,2
        extra = PublicMove(["CardMove",0,slot(1),slot(GRAVE,2),8])
        extra.arrival = 3
        t.rows = [*locks, extra]
        for entry,code in ((1,7),(2,8)):
            move = PublicMove(["CardMove",0,slot(GRAVE,3-entry),slot(DECK,up=False),code])
            move.entry = entry
            t.rows.append(move)
        self.assertEqual(t.repeated_targets(0,locks),{0:a,1:b})
        t.facts = dict(pile_names=[[0,GRAVE,0,8,8,3]])
        self.assertEqual(t.repeated_targets(0,locks),{0:a,1:b})
        extra[4] = 7
        with self.assertRaisesRegex(ValueError,"arrival"):
            t.repeated_targets(0,locks)
        extra[4] = 8
        t.facts["pile_names"][0][-1] = 1
        with self.assertRaisesRegex(ValueError,"duplicate"):
            t.repeated_targets(0,locks)

    def test_departed_group_does_not_need_a_later_namesake_to_reveal_its_order(self):
        t = self.fixture()
        one,two = Card(70,wire.OPEN,arrival=1),Card(80,wire.OPEN,arrival=2)
        t.field.pile(0,GRAVE).extend((one,two))
        locks = [PublicMove(["CardLockon",0,GRAVE|256,0,0]) for _ in range(2)]
        exits = []
        for i,row in enumerate(locks):
            row.prior_card,row.target_entry = 7+i,1+i
            move = PublicMove(["CardMove",0,slot(GRAVE,1-i),slot(DECK,up=False),7+i])
            move.entry = 1+i
            exits.append(move)
        incoming = []
        for i,code in enumerate((7,7,8)):
            move = PublicMove(["CardMove",0,slot(i),slot(GRAVE,i),code])
            move.arrival = 3+i
            incoming.append(move)
        source = PublicMove(["CardHappen",slot(GRAVE,2),7,11<<16,7])
        source.source_entry = 3
        last = PublicMove(["CardMove",0,slot(GRAVE,2),slot(DECK,up=False),8])
        last.entry = 5
        t.rows = locks+[["ChainSet",0,4,1,9],*exits,["ChainEnd",0,4,1,9],*incoming,source,last]
        t.board["counts"][0][GRAVE] = 2
        t.board["cards"] = [dict(player=0,locate=GRAVE,index=i,face_up=True,card_id=7)for i in (0,1)]
        self.assertEqual(t.repeated_targets(0,locks),{0:one,1:two})
        # After the later promotion, the non-top position at 0 still
        # refers to an instance of 7, not the newly arrived 8.
        last[2] = slot(GRAVE,0)
        with self.assertRaisesRegex(ValueError,"grave position"):
            t.repeated_targets(0,locks)
        last[2] = slot(GRAVE,1)
        self.assertEqual(t.repeated_targets(0,locks),{0:one,1:two})
        last[2] = slot(GRAVE,2)
        t.me = 0
        t.board["cards"][0]["face_up"] = False
        with self.assertRaisesRegex(ValueError,"grave snapshot"):
            t.repeated_targets(0,locks)
        t.board["cards"][0]["face_up"] = True
        t.board["cards"].append(dict(t.board["cards"][0]))
        with self.assertRaisesRegex(ValueError,"grave snapshot"):
            t.repeated_targets(0,locks)
        t.board["cards"].pop()
        t.facts = dict(pile_names=[[0,GRAVE,0,7,8,3],[0,GRAVE,0,7,8,4]])
        with self.assertRaisesRegex(ValueError,"grave position"):
            t.repeated_targets(0,locks)
        t.facts.clear()
        t.cards.md[17] = 70
        t.rows.append(["CardLockon",0,GRAVE|256,1,0])
        t.board["cards"][0]["card_id"] = 17
        with self.assertRaisesRegex(ValueError,"surviving grave prints"):
            t.repeated_targets(0,locks)
        t.board["cards"][0]["card_id"] = 7
        for instance in (3,4):
            activation = PublicMove(["CardHappen",slot(GRAVE),7,11<<16,7])
            activation.source_entry = instance
            t.rows.append(activation)
        with self.assertRaisesRegex(ValueError,"grave position"):
            t.repeated_targets(0,locks)
        t.rows.pop()
        self.assertEqual(t.repeated_targets(0,locks),{0:one,1:two})
        del t.rows[-2:]
        source[4] = 17
        with self.assertRaisesRegex(ValueError,"grave reference"):
            t.repeated_targets(0,locks)
        source[4] = 7
        exits[0][4] = 17
        with self.assertRaisesRegex(ValueError,"grave reference"):
            t.repeated_targets(0,locks)
        exits[0][4] = 7
        for obj,field,change in ((source,"source_entry",1),(source,"source_entry",5),
                                 (incoming[0],"arrival",1),(last,"entry",3),
                                 (locks[1],"target_entry",1),(exits[1],"entry",1)):
            saved = getattr(obj,field)
            setattr(obj,field,change)
            with self.assertRaises(ValueError):
                t.repeated_targets(0,locks)
            setattr(obj,field,saved)
        t.facts = dict(pile_names=[[0,GRAVE,1,7,8,2]])
        with self.assertRaisesRegex(ValueError,"final grave"):
            t.repeated_targets(0,locks)
        t.facts.clear()
        t.board["cards"][0]["card_id"] = 8
        with self.assertRaises(ValueError):
            t.repeated_targets(0,locks)
        t.board["cards"][0]["card_id"] = 7
        self.assertFalse(t.departed_grave_group(0,locks,locks+exits[:1],[8],{}))
        exits[0].entry = 0
        self.assertFalse(t.departed_grave_group(0,locks,t.rows,[7,7],{}))

    def test_reversed_arrival_uses_the_matching_departure_before_the_slot(self):
        locks = [PublicMove(["CardLockon",0,GRAVE,0,0])]
        locks[0].target_entry = 1
        incoming = PublicMove(["CardMove",0,slot(1),slot(GRAVE,1),7])
        incoming.arrival = 2
        rows = [*locks,incoming]
        for entry in (1,2):
            move = PublicMove(["CardMove",0,slot(GRAVE,2-entry),slot(DECK,up=False),7])
            move.entry = entry
            rows.append(move)
        departed = {}
        aims(rows,{(0,GRAVE):[]},(),departures=departed)
        self.assertEqual(departed,{0:1})
        incoming.arrival = 3
        with self.assertRaisesRegex(ValueError,"arrival"):
            aims(rows,{(0,GRAVE):[]},(),departures={})

    def test_only_the_first_of_two_promoted_targets_leaves(self):
        state = Standing(Cards.load())
        lock = ["CardLockon",0,GRAVE | 1 << 8,0,0]
        rows = [["DuelStart",0,0,0,0],["CardMove",0,slot(0),slot(GRAVE),7],
                ["CardMove",0,slot(1),slot(GRAVE,1),8],lock,lock,
                ["CardMove",0,slot(GRAVE,1),slot(DECK,up=False),7]]
        state.moved(dict(log_at=5,entry=1))
        state.hear(dict(log_at=0,log=rows,pile_refs=[[3,1],[4,2],[5,1]]))
        tail = state.convert.log[-3:]
        self.assertEqual(tail[1].prior_card,8)
        self.assertEqual(lock[-1],0)
        final, departed = {},{}
        aimed = aims(tail,{(0,GRAVE):[8]},(),departures=departed,final_slots=final)
        self.assertEqual(aimed[1][0],8)
        self.assertEqual(departed,{0:1})
        self.assertEqual(final,{1:(0,GRAVE,0)})
        with self.assertRaisesRegex(ValueError,"surviving public target"):
            aims(tail,{(0,GRAVE):[8]},(),departures={},final_entries={(0,GRAVE,0):3})
        tail[1].prior_card = 9
        with self.assertRaisesRegex(ValueError,"surviving public target"):
            aims(tail,{(0,GRAVE):[8]},(),departures={})
        with self.assertRaisesRegex(ValueError,"inconsistent public target printing"):
            aims(tail,{(0,GRAVE):[8]},(),departures={},final_entries={(0,GRAVE,0):2})
        tail[1].prior_card = 8
        tail[0][2] += 256
        tail[1][2] += 256
        tail[2][2] += 64
        with self.assertRaisesRegex(ValueError,"surviving public target"):
            aims(tail,{(0,GRAVE):[8,8]},(),departures={})

    def test_new_banished_copy_is_hidden_either_directly_or_after_its_arrival(self):
        for turned in (False,True):
            with self.subTest(turned=turned):
                state = Standing(Cards.load())
                lock = ["CardLockon",0,BANISHED | 1 << 8,0,0]
                rows = [["DuelStart",0,0,0,0],["CardMove",0,slot(0),slot(BANISHED),7],
                        ["CardMove",0,slot(1),slot(BANISHED,1),8],lock,lock,
                        ["CardMove",0,slot(2),slot(BANISHED,2,turned),8]]
                refs = [[3,1],[4,2]]
                if turned:
                    rows.append(["CardFlipTurn",slot(BANISHED,2,False),0,0,0])
                    refs.append([6,3])
                state.hear(dict(log_at=0,log=rows,pile_refs=refs))
                tail = state.convert.log[-(3+int(turned)):]
                face = {(0,BANISHED,i):i<2 for i in range(3)}
                final,departed = {},{}
                result = aims(tail,{(0,BANISHED):[7,8,0]},(),face,final_slots=final,
                              final_entries={(0,BANISHED,int(not turned)):1+int(not turned)},departures=departed)
                self.assertEqual(result,{0:(7,True),1:(8,True)})
                self.assertEqual(final,{0:(0,BANISHED,0),1:(0,BANISHED,1)})
                self.assertEqual(departed,{})
                self.assertEqual(rows[-1][-1],0 if turned else 8)

    def test_first_of_two_targets_becomes_source_of_the_next_link(self):
        state = Standing(Cards.load())
        lock = ["CardLockon",0,GRAVE | 1 << 8,0,0]
        rows = [["DuelStart",0,0,0,0],["CardMove",0,slot(0),slot(GRAVE),7],
                ["CardMove",0,slot(1),slot(GRAVE,1),8],lock,lock,["ChainSet",0,2,1,8],
                ["CardHappen",slot(GRAVE,1),7,12 << 16,7],["ChainSet",0,GRAVE,2,7]]
        state.hear(dict(log_at=0,log=rows,pile_refs=[[3,1],[4,2],[6,1]]))
        t = self.fixture()
        a,b = Card(70,wire.OPEN,arrival=1),Card(80,wire.OPEN,arrival=2)
        t.field.pile(0,GRAVE).extend((a,b))
        t.board["counts"][0][GRAVE] = 2
        t.board["cards"] = [dict(player=0,locate=GRAVE,index=i,face_up=True,card_id=code)
                            for i,code in enumerate((8,7))]
        t.facts["chain"] = [dict(number=1,targets=[[0,GRAVE,1]]),dict(number=2,targets=[])]
        t.rows = state.convert.log[-5:]
        self.assertEqual(t.rows[3].source_entry,1)
        self.assertEqual(t.repeated_targets(0,t.rows[:2]),{0:a,1:b})

    def test_reverse_flip_after_a_different_target_was_promoted(self):
        state = Standing(Cards.load())
        lock = ["CardLockon",0,BANISHED | 1 << 8,0,0]
        rows = [["DuelStart",0,0,0,0],["CardMove",0,slot(0),slot(BANISHED),7],
                ["CardMove",0,slot(1),slot(BANISHED,1),8],lock,lock,
                ["CardFlipTurn",slot(BANISHED,0,False),0,0,0],
                ["CardHappen",slot(BANISHED,1),8,12 << 16,8]]
        state.hear(dict(log_at=0,log=rows,pile_refs=[[3,1],[4,2],[5,1],[6,2]]))
        tail = state.convert.log[-4:]
        faces = {(0,BANISHED,0):False,(0,BANISHED,1):True}
        final,departed = {},{}
        result = aims(tail,{(0,BANISHED):[0,8]},(),faces,final_slots=final,departures=departed)
        self.assertEqual((result[0], result[1]), ((7,True),(8,True)))
        self.assertEqual(departed,{0:1})
        self.assertEqual(final[1],(0,BANISHED,1))
        faces[0,BANISHED,2] = False
        with self.assertRaisesRegex(ValueError,"inconsistent banished flip"):
            aims(tail,{(0,BANISHED):[0,8,0]},(),faces,departures={})

    def test_reverse_flip_needs_a_later_promotion_in_the_affected_pile(self):
        turned = PublicMove(["CardFlipTurn",slot(BANISHED,0,False),0,0,0])
        turned.entry,turned.prior_card = 1,7
        end = {(0,BANISHED):[8,0],(1,BANISHED):[7,8],(0,GRAVE):[7,8]}
        face = {(0,BANISHED,0):True,(0,BANISHED,1):False}
        for extra in ([],[["CardHappen",slot(BANISHED,1)|1,8,12 << 16,8]],
                      [["CardHappen",slot(GRAVE,1),8,12 << 16,8]]):
            with self.assertRaisesRegex(ValueError,"inconsistent banished flip"):
                aims([turned,*extra],end,(),face,departures={})

    def test_failed_reference_does_not_change_history_or_a_later_retransmission(self):
        state = Standing(Cards.load())
        for invalid in (-1, True, 0.0):
            with self.assertRaisesRegex(ValueError, "offset"):
                state.hear(dict(log_at=invalid, log=[]))
            self.assertIsNotNone(state.arrivals)
        rows = [["DuelStart", 0, 0, 0, 0], ["CardMove", 0, slot(0), slot(GRAVE), 7],
                ["CardLockon", 0, GRAVE, 0, 0]]
        with self.assertRaisesRegex(ValueError, "origin"):
            state.hear(dict(log=rows, log_at=0, pile_refs=[[2,99]]))
        self.assertIsNone(state.heard)
        self.assertEqual(state.arrivals.count, 0)
        self.assertFalse(state.public_log)
        state.hear(dict(log=rows, log_at=0, pile_refs=[[2,1]]))
        self.assertEqual(state.arrivals.visible, {1:(0,GRAVE,7)})

    def test_departure_and_target_history_must_use_the_same_object(self):
        state = Standing(Cards.load())
        rows = [["DuelStart", 0, 0, 0, 0], ["CardMove", 0, slot(0), slot(GRAVE), 7],
                ["CardMove", 0, slot(1), slot(GRAVE,1), 7], ["CardMove", 0, slot(GRAVE,1), slot(2), 7]]
        state.moved(dict(log_at=3, entry=2))
        with self.assertRaisesRegex(ValueError, "inconsistent public departure"):
            state.hear(dict(log_at=0,log=rows,pile_refs=[[3,1]]))
        self.assertEqual(state.departures, {3:2})
        state.hear(dict(log_at=0,log=rows,pile_refs=[[3,2]]))
        self.assertEqual(state.arrivals.visible, {1:(0,GRAVE,7)})

    def test_direct_lock_before_any_departure_disambiguates_summon_history(self):
        t = self.fixture()
        a,b,c = Card(70,wire.OPEN,arrival=1), Card(70,wire.OPEN,status=8,arrival=2), Card(80,wire.OPEN,arrival=3)
        t.field.pile(0,GRAVE).extend((a,b,c))
        t.board["counts"][0][GRAVE] = 3
        t.board["cards"] = [dict(player=0,locate=GRAVE,index=i,face_up=True,card_id=m)
                            for i,m in enumerate((7,8,7))]
        t.rows = [PublicMove(["CardLockon",0,GRAVE | 2 << 8,0,0]) for _ in range(2)]
        with self.assertRaisesRegex(ValueError,"ambiguous"):
            t.repeated_targets(0,t.rows)
        t.rows[0].target_entry, t.rows[1].target_entry = 3,1
        self.assertEqual(t.repeated_targets(0,t.rows), {0:c,1:a})
        t.facts["pile_names"] = [[0, GRAVE, 2, 7, 9, 2]]
        with self.assertRaisesRegex(ValueError, "conflicting"):
            t.repeated_targets(0,t.rows)

    def test_single_target_then_group_keeps_sdk_addresses_between_promotions(self):
        t = self.fixture()
        t.out = []
        a,b,c = Card(70,wire.OPEN,arrival=1),Card(70,wire.OPEN,arrival=2),Card(80,wire.OPEN,arrival=3)
        pile = t.field.pile(0,GRAVE)
        pile.extend((a,b,c))
        locks = [PublicMove(["CardLockon",0,GRAVE | 2 << 8,0,0]) for _ in range(3)]
        for entry, row in enumerate(locks,1):
            row.target_entry = entry
        t.rows = locks[:1]
        t.CardLockon(0,*locks[0][1:])
        self.assertEqual(t.observed_order(0,GRAVE),[b,c,a])
        t.board["counts"][0][GRAVE] = 3
        t.board["cards"] = [dict(player=0,locate=GRAVE,index=i,face_up=True,card_id=m)
                            for i,m in enumerate((7,7,8))]
        t.rows = locks[1:]
        t.CardLockon(0,*locks[1][1:])
        self.assertEqual(pile,[a,b,c])
        self.assertEqual(t.observed_order(0,GRAVE),[a,b,c])
        self.assertEqual([m[4] for m in t.out if m[0]==wire.BECOME_TARGET],[0,1,2])

    def test_only_an_unambiguous_public_entry_can_promote_an_activation(self):
        t = self.fixture()
        t.out = []
        a,b = Card(70,wire.OPEN,arrival=1),Card(70,wire.OPEN,arrival=2)
        t.field.pile(0,GRAVE).extend((a,b))
        link = dict(side=0,row=[0]*23+[1])
        t.chaining(link,0,GRAVE,1,70,5,entry=1)
        self.assertEqual(t.observed_order(0,GRAVE),[b,a])
        self.assertEqual(t.out[0][5:9],bytes([0,wire.GRAVE,0,wire.OPEN]))
        with self.assertRaisesRegex(ValueError,"promotion slot"):
            t.public_promotion(0,GRAVE,0,70,1)
        self.assertIs(t.public_promotion(0,GRAVE,0,70,2),b)
        for i,code,entry in ((2,70,1),(1,80,1),(1,70,9),(1,70,True)):
            with self.assertRaisesRegex(ValueError,"promotion"):
                t.public_promotion(0,GRAVE,i,code,entry)
        b.arrival = 1
        with self.assertRaisesRegex(ValueError,"promotion"):
            t.public_promotion(0,GRAVE,1,70,1)
        b.arrival,a.position = 2,wire.CLOSED
        with self.assertRaisesRegex(ValueError,"promotion"):
            t.public_promotion(0,GRAVE,1,70,1)
        self.assertEqual(t.observed_order(0,GRAVE),[b,a])

    def test_only_an_unchanged_pile_can_contradict_a_single_target(self):
        t = self.fixture()
        t.out = []
        a,b = Card(70,wire.OPEN,arrival=1),Card(70,wire.OPEN,arrival=2)
        t.field.pile(0,GRAVE).extend((a,b))
        lock = PublicMove(["CardLockon",0,GRAVE | 1 << 8,0,0])
        lock.target_entry = 1
        for index,serial in ((1,2),(0,1)):
            t.facts = dict(pile_names=[[0,GRAVE,index,7,7,serial]])
            for after in ([],[["CardHappen",slot(GRAVE,1)|1,7,0,7]]):
                t.rows = [lock,*after]
                with self.assertRaisesRegex(ValueError,"promotion and snapshot"):
                    t.CardLockon(0,*lock[1:])
        self.assertEqual(t.out,[])
        self.assertFalse(t.field.promoted)
        for after in (["CardHappen",slot(GRAVE,1),7,0,7],["CardMove",0,slot(GRAVE,1),slot(0),7]):
            t.rows = [lock,after]
            t.CardLockon(0,*lock[1:])
            self.assertEqual(t.observed_order(0,GRAVE),[b,a])

    def test_only_equivalent_unknowns_can_supply_a_newly_revealed_card(self):
        t = self.fixture()
        a,b,seen = Card(),Card(),Card(70,wire.OPEN,arrival=1)
        t.field.pile(0,BANISHED).extend((a,b,seen))
        t.board["counts"][0][BANISHED] = 2
        t.board["cards"] = [dict(player=0,locate=BANISHED,index=i,face_up=i==1,card_id=7*i) for i in range(2)]
        t.rows = []
        address = slot(BANISHED,2,False)
        self.assertIs(t.leaving(address,70),a)
        self.assertEqual([a.code,b.code],[0,0])
        b.status = 8
        with self.assertRaises(ValueError):
            t.leaving(address,70)

    def test_the_last_hidden_cell_is_not_necessarily_the_original_cell(self):
        t = self.fixture()
        a,b,seen = Card(),Card(),Card(70,wire.OPEN,arrival=1)
        t.field.pile(0,BANISHED).extend((a,seen,b))
        t.board["counts"][0][BANISHED] = 2
        t.board["cards"] = [dict(player=0,locate=BANISHED,index=i,face_up=i==0,card_id=7*(1-i)) for i in range(2)]
        t.rows = []
        address = slot(BANISHED,2,False)
        self.assertIs(t.leaving(address,70),a)
        b.status = 8
        with self.assertRaises(ValueError):
            t.leaving(address,70)
        b.status = 0
        b.code = 70
        with self.assertRaises(ValueError):
            t.leaving(address,70)
        b.code = 0
        t.board["cards"][0]["card_id"] = 99
        with self.assertRaises(ValueError):
            t.leaving(address,70)

    def test_old_snapshot_order_is_available_until_move_commits(self):
        t = self.fixture()
        a,b,seen = Card(),Card(),Card(70,wire.OPEN,arrival=1)
        pile = t.field.pile(0,BANISHED)
        pile.extend((a,b,seen))
        t.last_piles[0,wire.REMOVED] = [seen,a,b]
        t.board["counts"][0][BANISHED] = 2
        t.board["cards"] = [dict(player=0,locate=BANISHED,index=i,face_up=i==0,card_id=7*(1-i)) for i in range(2)]
        t.out, t.me, t.skip = [],1,1
        row = ["CardMove",0,slot(BANISHED,2,False),slot(GRAVE),7]
        t.rows = [row]
        t.CardMove(0,*row[1:])
        self.assertEqual(pile,[b,seen])
        self.assertEqual(t.last_piles,{})

    def test_resolution_can_return_the_source_before_both_marked_targets(self):
        for order in ((3, 1, 2), (2, 1, 3), (1, 2, 3)):
            t = self.fixture()
            a,b,c = Card(70,wire.OPEN,arrival=1), Card(70,wire.OPEN,status=8,arrival=2), Card(80,wire.OPEN,arrival=3)
            t.field.pile(0,GRAVE).extend((a,b,c))
            locks = [PublicMove(["CardLockon",0,GRAVE | 2 << 8,0,0]) for _ in range(2)]
            locks[0].target_entry, locks[1].target_entry = 1,2
            t.rows = locks + [["ChainSet",0,GRAVE,1,8],["ChainRun",0,GRAVE,1,8],["ChainStep",0,GRAVE,0,8]]
            for i, entry in enumerate(order):
                move = PublicMove(["CardMove",0,slot(GRAVE,2-i),slot(DECK,up=False),8 if entry==3 else 7])
                move.entry = entry
                t.rows.append(move)
            self.assertEqual(t.repeated_targets(0,locks), {0:a,1:b})
            locks[0][4] = 8
            with self.assertRaisesRegex(ValueError,"inconsistent"):
                t.repeated_targets(0,locks)

    def test_departure_cannot_consume_a_surviving_target_of_the_same_link(self):
        locks = [PublicMove(["CardLockon",0,GRAVE | 2 << 8,0,0]) for _ in range(3)]
        locks[0].target_entry, locks[1].target_entry, locks[2].target_entry = 1,2,1
        exit_row = PublicMove(["CardMove", 0, slot(GRAVE,2), slot(DECK,up=False), 7])
        exit_row.entry = 2
        rows = [*locks[:2], ["ChainSet",0,1,1,8], exit_row, ["CardMove",0,slot(0),slot(GRAVE,2),8],
                locks[-1], ["ChainSet",0,2,2,8]]
        shown, chain = target_links(rows,[dict(number=n,targets=[[0,GRAVE,2]]) for n in (1,2)])
        final, departed = {}, {}
        aims(rows, {(0,GRAVE):[8,8,7]}, (), shown=shown, chain=chain, final_slots=final, departures=departed)
        self.assertEqual(departed, {1:2})
        self.assertEqual(final, {0:(0,GRAVE,2),5:(0,GRAVE,2)})
