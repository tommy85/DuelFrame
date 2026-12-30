"""Reproducible one-opponent coverage, including the seat that plays second."""
from contextlib import redirect_stdout
import gzip
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from duelframe import regression as m
from duelframe.cards import Cards,EXTRA_MONSTER_TYPES


def labels(count):
    return [dict(label=f"theme{i}",sourceID=f"input{i}",key=f"key{i}") for i in range(count)]


class Rotation(TestCase):
    def test_each_input_plays_once_on_each_side_in_a_linear_schedule(self):
        for size in (6,7,42,6400):
            decks = labels(size)
            pairs = list(m.one_each(decks))
            self.assertEqual(pairs,list(m.one_each(decks)))
            names = {f"d{i:04}" for i in range(size)}
            self.assertEqual([c["seed"] for c in pairs],list(range(6100000,6100000+size)))
            self.assertEqual([c["first"] for c in pairs],[i%2==0 for i in range(size)])
            self.assertEqual(len({frozenset(c["decks"]) for c in pairs}),size)
            self.assertTrue(all(len(set(c["decks"]))==2 for c in pairs))
            for side in (0,1):
                self.assertEqual({c["decks"][side] for c in pairs},names)
                self.assertEqual({c["decks"][side ^ int(not c["first"])] for c in pairs},names)

    def test_cannot_repeat_an_opponent_or_exceed_the_seed_range(self):
        for size,base in ((5,100),(6,0),(6,2**31-m.CHOICE_OFFSET-5),(6,True)):
            with self.assertRaises(ValueError):
                list(m.one_each(labels(size),base))
        for field in ("sourceID","key","label"):
            decks = labels(8)
            for d in decks:
                d[field] = "same"
            with self.assertRaises(ValueError):
                list(m.one_each(decks))


class Local(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.root = self.base/"plan"
        self.ydk = self.base/"input"
        self.ydk.mkdir()
        cards = Cards.load()
        main = list(dict.fromkeys(cards.name_code(mid) for mid,code in cards.md.items()
                                  if code>0 and not cards.stats[cards.art.get(code,code)][0]&EXTRA_MONSTER_TYPES))[:8]
        for i,code in enumerate(main):
            (self.ydk/f"d{i:04}.ydk").write_text(f"#main\n{code}\n#extra\n!side\n")
        self.meta = self.base/"entries.json"
        tags = [dict(slot=i,id=f"d{i:04}",sourceID=f"item{i}",label=f"label{i}") for i in range(8)]
        self.meta.write_text(json.dumps(tags))

    def plan(self):
        with redirect_stdout(StringIO()):
            self.assertEqual(m.main(["prepare-pairs",str(self.root),"--ydk",str(self.ydk),
                                     "--metadata",str(self.meta)]),0)
        return m.load(self.root)

    def test_printed_schedule_and_partial_regeneration_retain_the_turn(self):
        plan = self.plan()
        self.assertEqual(plan["schema"],m.PAIRED)
        text = StringIO()
        with redirect_stdout(text):
            m.main(["list",str(self.root),"--seed","6100001"])
        self.assertEqual(text.getvalue().split(),["6100001",*plan["cases"][1]["decks"],"False"])
        original = m.input_digest(plan)
        plan["cases"] = plan["cases"][1:2]
        plan["subset"] = True
        (self.root/"matrix.json").write_text(json.dumps(plan))
        reread = m.load(self.root)
        self.assertEqual(m.input_digest(reread),original)
        self.assertIs(reread["cases"][0]["first"],False)

    def test_driver_receives_the_declared_seat_order(self):
        plan = self.plan()
        args = SimpleNamespace(wine=None,python="test-python",out=self.root,game=self.base)
        (self.root/"logs").mkdir()
        with patch.object(m.subprocess,"run",return_value=SimpleNamespace(returncode=0)) as run:
            for c in plan["cases"][:2]:
                m.run_driver(args,c,self.root/"ignored",None)
                command = run.call_args.args[0]
                self.assertEqual(command[-4],str(c["first"]))
                self.assertEqual([Path(x).stem for x in command[-8:-6]],c["decks"])

    def test_checksum_and_seat_tampering_are_rejected(self):
        plan = self.plan()
        for key,value in (("first",True),("first",0),("decks",["d0001","d0001"]),("seed",6100000)):
            bad = json.loads(json.dumps(plan))
            bad["cases"][1][key] = value
            (self.root/"matrix.json").write_text(json.dumps(bad))
            with self.assertRaises(ValueError):
                m.load(self.root)
        plan["decks"][1]["key"] = "wrong"
        (self.root/"matrix.json").write_text(json.dumps(plan))
        with self.assertRaises(ValueError):
            m.load(self.root)

    def test_new_metadata_cannot_silently_move_the_ids(self):
        tags = json.loads(self.meta.read_text())
        for field,value in (("slot",1),("id","d0002"),("key","wrong")):
            with patch.dict(tags[0],{field:value}),self.assertRaises(ValueError):
                m.prepare(self.ydk,self.root,paired=True,metadata=tags)
            self.assertFalse(self.root.exists())

    def test_paired_plan_is_not_a_matrix_extension(self):
        self.plan()
        with self.assertRaises(ValueError):
            m.prepare(self.ydk,self.base/"extended",previous=self.root)

    def test_second_player_survives_generation_subset_file_check_and_report(self):
        plan = self.plan()
        game = self.base/"game"
        dll = game/"masterduel_Data/Plugins/x86_64/duel.dll"
        dll.parent.mkdir(parents=True)
        dll.write_bytes(b"fixture")
        output = self.base/"run"
        args = SimpleNamespace(action="generate",folder=self.root,out=output,agent=None,
                               cards=None,game=game,jobs=1,failed=None,seeds=None)

        def emit(args,c,path,port):
            self.assertIs(c["first"],False)
            with gzip.open(path,"wt") as journal:
                print(json.dumps(dict(c,choices=c["seed"]+m.CHOICE_OFFSET,room=True)),file=journal)
                end = dict(end=True,turn=1,lp=[150,0],result=1,finish=1,rooms=[])
                for seat in (0,1):
                    board = dict(my_player=seat,turn=1,lp=end["lp"])
                    print(json.dumps(dict(seat=seat,seq=1,row=0,facts=dict(log_at=0,log=[]),
                                          frame=dict(board=board,choices=[{}]))),file=journal)
                    end["rooms"].append(dict(terminal=dict(board=board,result=1,finish=1,log_at=0,log=[]),
                                             tail=dict(through_end=True,questions=1,rows=0,stats={})))
                print(json.dumps(end),file=journal)

        with patch.object(m,"run_driver",side_effect=emit),redirect_stdout(StringIO()):
            self.assertEqual(m.run(args,plan,[plan["cases"][1]]),0)
        partial = m.load(output)
        self.assertTrue(partial["subset"])
        self.assertIs(partial["cases"][0]["first"],False)
        report = self.base/"replay.jsonl"
        args.action,args.folder,args.check,args.out = "replay",output,"files",report
        with redirect_stdout(StringIO()):
            self.assertEqual(m.run(args,partial,partial["cases"]),0)
        for path in (output/"results.jsonl",report):
            record = json.loads(path.read_text())
            self.assertIs(record["first"],False)
            args.failed = path
            path.write_text(json.dumps(dict(record,ok=False)))
            self.assertEqual(m.select(plan,args),[plan["cases"][1]])
            path.write_text(json.dumps(dict(record,first=True,ok=False)))
            with self.assertRaisesRegex(ValueError,"schedule"):
                m.select(plan,args)
