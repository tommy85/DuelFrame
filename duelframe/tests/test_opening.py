"""Fixed opening tests need no installed game, profiles or private recordings."""

from collections import Counter
from copy import deepcopy
import gzip
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from duelframe import opening as m
from duelframe.shadow.engine import DECK, HAND


def frame(me, hand):
    sizes = [[0]*18 for _ in range(2)]
    sizes[me][HAND] = len(hand)
    cards = [dict(player=me, locate=HAND, index=i, card_id=c) for i,c in enumerate(hand)]
    cards += [dict(player=1-me, locate=HAND, index=i, card_id=0) for i in range(5)]
    return dict(turn=0, my_player=me, cards=cards[::-1], counts=sizes)


class PrivateOpening(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cards = m.Cards.load()
        cls.ids = [i for i,code in sorted(cls.cards.md.items()) if i not in cls.cards.md_artworks
                   and not cls.cards.stats[cls.cards.art.get(code,code)][0] & (0x40|0x2000|0x800000|0x4000000)][:45]
        cls.codes = [cls.cards.md[i] for i in cls.ids]

    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        self.out = self.base / "deals"
        self.paths = []
        for key in m.SEATS:
            path = self.base/(key+".ydk")
            path.write_text("#main\n"+"\n".join(map(str, self.codes[:40]))+"\n#extra\n!side\n")
            self.paths.append(path)
        self.hands = [self.codes[10:16][::-1], self.codes[20:25]]

    def record(self, key, *entries):
        path = self.base/(key+".gz")
        with gzip.open(path, "wt") as f:
            for row in entries:
                print(json.dumps(row), file=f)
        return path

    def prepare(self, hands=None, files=(None,None), recording=None):
        return m.prepare(self.out, self.paths, self.hands if hands is None else hands, files, recording, 78, False)

    def test_prefix_keeps_the_real_multiplicity_and_can_include_draws(self):
        main = self.ids[:5] + self.ids[:2]
        snapshot = list(main)
        prefix = [self.codes[i] for i in (0,0,1,2,3,4)]
        out = m.order(main, self.cards, codes=prefix, seed=2, seat="a")
        self.assertEqual([self.cards.md[i] for i in out[:6]], prefix)
        self.assertEqual(Counter(out), Counter(main))
        self.assertEqual(snapshot, main)
        for bad in (prefix[:4], [prefix[0]]*3+prefix[2:], [True]+prefix[1:], prefix*2):
            with self.assertRaises(ValueError):
                m.order(main, self.cards, codes=bad, seed=3, seat="a")

    def test_only_the_server_has_the_chosen_order(self):
        spec = self.prepare()
        self.assertEqual(m.read_case(self.out), spec)
        recipes = [json.loads((self.out / "library"/(key+".json")).read_text()) for key in m.SEATS]
        self.assertEqual(recipes[0],recipes[1])
        original = deepcopy(recipes)
        decks = m.server_decks(spec, recipes, 78, False)
        self.assertEqual(recipes,original)
        self.assertNotEqual(decks[0]["m"],decks[1]["m"])
        for p, deck in enumerate(decks):
            self.assertEqual([self.cards.md[i] for i in deck["m"]["ids"]][:len(self.hands[p])], self.hands[p])
        with self.assertRaises(FileExistsError):
            self.prepare()
        fragment = json.loads((self.out/"server/settings-fragment.json").read_bytes())
        self.assertTrue(fragment["MultiplayerNoShuffle"])
        self.assertEqual(fragment["MultiplayerCoinFlipPlayerIndex"],1)
        self.assertEqual(fragment["MultiplayerSeed"],78)
        with self.assertRaises(ValueError):
            m.server_decks(spec, recipes, 78, True)
        with self.assertRaises(ValueError):
            m.server_decks(spec, recipes, 79, False)
        spec["main"][0][3] = spec["main"][0][2]
        with self.assertRaises(ValueError):
            m.server_decks(spec, recipes, 78, False)
        (self.out/"ydk/a.ydk").write_text("#main\n!side\n")
        with self.assertRaises(ValueError):
            m.read_case(self.out)

    def test_invalid_sections_do_not_create_a_deal_or_reach_an_sdk(self):
        fusion = next(code for code in self.cards.md.values()
                      if self.cards.stats[self.cards.art.get(code,code)][0] & 0x40)
        for wrong in (f"#main\n{fusion}\n", f"#extra\n{self.codes[0]}\n"):
            self.paths[0].write_text("#main\n"+"\n".join(map(str,self.codes[:40]))+"\n"+wrong)
            with self.assertRaisesRegex(ValueError,"wrong deck section"):
                self.prepare()
            self.assertFalse(self.out.exists())

    def test_engine_entry_rejects_a_matching_but_invalid_recipe(self):
        spec = self.prepare()
        recipes = [json.loads((self.out/"library"/(k+".json")).read_bytes()) for k in m.SEATS]
        fusion = next(mid for mid,code in self.cards.md.items()
                      if self.cards.stats[self.cards.art.get(code,code)][0] & 0x40)
        spec["main"][0][0] = fusion
        recipes[0]["m"]["ids"] = sorted(spec["main"][0])
        with self.assertRaisesRegex(ValueError,"wrong deck section"):
            m.server_decks(spec,recipes,78,False)

    def test_lobby_check_and_registration_apply_the_same_rule(self):
        from duelframe.room.server import Host
        host = Host(self.cards,log=lambda *_:None)
        fusion = next(code for code in self.cards.md.values()
                      if self.cards.stats[self.cards.art.get(code,code)][0] & 0x40)
        main = self.codes[0]
        good = dict(ydk=f"#main\n{main}\n#extra\n{fusion}\n",name="short")
        bad = dict(ydk=f"#main\n{fusion}\n#extra\n{main}\n",name="wrong")
        user = dict(agent="local",version="1",decks=[good,bad])
        result = host.call("/api/check",user,"localhost")["decks"]
        self.assertEqual([x["ok"] for x in result],[True,False])
        self.assertIn("wrong deck section",result[1]["problems"][0]["en"])
        with self.assertRaisesRegex(ValueError,"wrong deck section"):
            host.call("/api/enter",user,"localhost")
        self.assertFalse(host.entries)
        host.call("/api/enter",dict(user,decks=[good]),"localhost")
        self.assertEqual(len(host.entries),1)

    def test_artwork_in_the_owners_initial_snapshot_is_preserved(self):
        art, normal = next(iter(self.cards.md_artworks.items()))
        rest = [x for x in self.ids if self.cards.md[x] != self.cards.md[normal]][:39]
        deck = {"m":{"ids":[normal,*rest]}, "e":{"ids":[]}, "s":{"ids":[]}}
        self.paths[0] = self.base/"a.json"
        self.paths[0].write_text(json.dumps(deck))
        shown = [art,*rest[-4:]]
        own = self.record("own", dict(decks=[None,deck]), dict(seat=1,frame=dict(board=frame(1,shown))))
        spec = self.prepare([[],[]],(own,None))
        self.assertEqual(spec["main"][0][:5],shown)
        self.assertEqual(m.read_case(self.out),spec)

    def test_recording_accepts_only_the_routed_seat_at_the_opening(self):
        original = [self.ids[:5][::-1], self.ids[8:13]]
        rec = self.record("two", dict(decks=["a","b"]),
                          *(dict(seat=p,frame=dict(board=frame(p,original[p]))) for p in (1,0)))
        spec = self.prepare([[],[]],recording=rec)
        self.assertEqual([mids[:5] for mids in spec["main"]],original)
        with self.assertRaisesRegex(ValueError,"two-seat"):
            m.recorded(rec)
        with self.assertRaisesRegex(ValueError,"disagree"):
            m.recorded(self.record("wrong", dict(seat=1,frame=dict(board=frame(0,original[0])))))
        for issue in ("missing","duplicate","later","anonymous"):
            board = frame(1,original[1])
            if issue == "missing":
                board["cards"].pop()
            elif issue == "duplicate":
                board["cards"][-1]["index"] = 1
            elif issue == "later":
                board["turn"] = 1
            else:
                board["cards"][-1]["card_id"] = 0
            with self.assertRaises(ValueError):
                m.opening(board)

    def test_reference_order_is_checked_before_play(self):
        spec = self.prepare()
        orders = [x.copy() for x in spec["main"]]
        class Reference:
            def __call__(self, method, p, z, i=None):
                self.by_zone = orders[p][:5] if z==HAND else orders[p][5:]
                if method=="DuelGetCardNum":
                    return len(self.by_zone)
                assert method=="DuelGetCardUniqueID" and z in (DECK,HAND)
                return i+1
            def card(self, uid):
                return self.by_zone[uid-1]
        decks = [dict(m=dict(ids=order)) for order in spec["main"]]
        m.check_deal(Reference(),decks)
        orders[1][6],orders[1][8] = orders[1][8],orders[1][6]
        with self.assertRaisesRegex(ValueError,"seat 1"):
            m.check_deal(Reference(),decks)

    def test_raw_driver_cannot_send_a_private_order_or_extra_fields_to_a_seat(self):
        spec = self.prepare()
        recipes = [json.loads((self.out/"library"/(key+".json")).read_bytes()) for key in m.SEATS]
        for problem in ("unsorted", "ordered side channel", "large extra", "boolean", "missing"):
            decks, case = deepcopy(recipes), deepcopy(spec)
            if problem == "unsorted":
                decks[0]["m"]["ids"] = case["main"][0]
            elif problem == "ordered side channel":
                decks[1]["order"] = case["main"][1]
            elif problem in ("large extra", "boolean"):
                ids = self.ids[:16] if problem == "large extra" else [True]
                decks[1]["e"]["ids"] = case["extra"][1] = ids
            elif problem == "missing":
                case = None
            with self.assertRaises(ValueError, msg=problem):
                m.server_decks(case, decks, 78, False)

    def test_same_seed_and_opening_do_not_identify_the_same_private_order(self):
        spec = self.prepare()
        other = deepcopy(spec)
        a = other["main"][0]
        a[5], a[6] = a[6], a[5]
        self.assertNotEqual(m.fingerprint(spec), m.fingerprint(other))
        case = dict(seed=78, decks=list(m.SEATS))
        header = dict(case, choices=78+m.regression.CHOICE_OFFSET, room=True, first=False, fixed=m.fingerprint(other))
        path = self.record("substitute", header)
        with self.assertRaisesRegex(ValueError, "same private deal"):
            m.verify(path,spec)
        with self.assertRaisesRegex(ValueError, "does not match"):
            m.regression.result_of(path, case, first=False)

    def test_journal_must_match_the_entire_reference_exchange(self):
        spec = self.prepare()
        head = dict(duel=m.regression.duet(78,0),terminal_version=1)
        board = frame(0,spec["main"][0][:5])
        request = dict(seq=1,frame=dict(board=board))
        end = dict(request,seq=2,events=[dict(name="Outcome",result="Win")])
        digest = hashlib.sha256()
        m.trace(digest,request,0)
        m.trace(digest,end,None)
        result = dict(result=1,exchanges=[digest.hexdigest(),None])
        entries = [head, dict(request=request), dict(row=0), dict(request=end), dict(over="Win")]
        m.verify_journal(self.record("good",*entries),spec,result,0)
        for change in ("seat", "hand", "protocol", "action", "later", "outcome"):
            copy = deepcopy(entries)
            if change == "seat":
                copy[1]["request"]["frame"]["board"]["my_player"] = 1
            elif change == "hand":
                copy[1]["request"]["frame"]["board"]["cards"][-1]["card_id"] += 1
            elif change == "protocol":
                copy[0]["terminal_version"] = 0
            elif change == "action":
                copy[2]["row"] = 1
            elif change == "later":
                copy[3]["request"]["seq"] = 3
            else:
                copy[-1]["over"] = "Lose"
            with self.assertRaises(ValueError, msg=change):
                m.verify_journal(self.record("wrong",*copy),spec,result,0)
