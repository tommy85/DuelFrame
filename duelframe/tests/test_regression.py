"""Local datasets are generated on demand. No archived games are needed here."""
from contextlib import redirect_stderr, redirect_stdout
import gzip
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from duelframe import regression as m
from duelframe.cards import Cards


class Schedule(unittest.TestCase):
    def test_all_pairs_in_both_directions_including_mirrors(self):
        for size in (1, 2, 37, 100):
            cases = list(m.ordered_pairs(size))
            decks = {f"d{i:03}" for i in range(size)}
            self.assertEqual([c["seed"] for c in cases],list(range(m.FIRST_SEED,m.FIRST_SEED+size**2)))
            self.assertEqual({tuple(c["decks"]) for c in cases},{(a,b) for a in decks for b in decks})
            for start in range(0,len(cases),size):
                for seat in (0,1):
                    self.assertEqual({x["decks"][seat] for x in cases[start:start+size]},decks)
        self.assertEqual(cases[0]["decks"],["d000","d050"])
        self.assertEqual(cases[100]["decks"],["d000","d087"])

    def test_bounds_cannot_wrap_the_driver_seeds(self):
        for size,base in ((0,0),(2,0),(1001,0),(2,-1),(1,2**31-1),(True,1)):
            with self.assertRaises(ValueError):
                list(m.ordered_pairs(size,base))

    def test_extension_preserves_the_first_matrix_and_all_later_pairings(self):
        cases = list(m.staged_pairs([100,150]))
        self.assertEqual(cases[:10000],list(m.ordered_pairs(100)))
        self.assertEqual([c["seed"] for c in cases],list(range(6000000,6022500)))
        self.assertEqual(len({tuple(c["decks"]) for c in cases}),22500)
        self.assertTrue(all(max(c["decks"]) >= "d100" for c in cases[10000:]))
        self.assertEqual(list(m.staged_pairs([2,3,5]))[:9],list(m.staged_pairs([2,3])))
        for sizes in ([],[1,1],[3,2],[False,2],[1,1001],[1,"2"]):
            with self.assertRaises(ValueError):
                list(m.staged_pairs(sizes))
        with self.assertRaises(ValueError):
            list(m.staged_pairs([1,2],2**31-m.CHOICE_OFFSET-3))


class LocalFixtures(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.decks = self.base/"decks"
        self.decks.mkdir()
        self.root = self.base/"set"
        cards = Cards.load()
        codes = list(dict.fromkeys(c for c in cards.md.values() if c > 0))[:2]
        for name,code in zip(("b.ydk","a.YDK"),codes):
            (self.decks/name).write_text(f"#main\n{code}\n#extra\n!side\n",encoding="utf-8-sig")
        self.manifest = m.prepare(self.decks,self.root,2,100)
        self.case = self.manifest["cases"][0]
        self.args = SimpleNamespace(folder=self.root,action="replay",check="files",seeds=None,deck=None,
                                    history=False,smoke=False,failed=None,pair=None)

    def test_an_extra_card_in_the_main_deck_is_rejected_before_the_matrix_is_created(self):
        cards = Cards.load()
        extra = next(code for code in cards.md.values() if cards.stats[cards.art.get(code,code)][0] & 0x2000)
        (self.decks/"b.ydk").write_text(f"#main\n{extra}\n#extra\n!side\n")
        out = self.base/"wrong-section"
        with self.assertRaisesRegex(ValueError,"wrong deck section"):
            m.prepare(self.decks,out,2,100)
        self.assertFalse(out.exists())

    def test_preparation_is_stable_and_existing_inputs_are_not_overwritten(self):
        self.assertEqual(m.load(self.root),self.manifest)
        self.assertEqual([d["name"] for d in self.manifest["decks"]],["a","b"])
        with self.assertRaises(FileExistsError):
            m.prepare(self.decks,self.root,2)
        self.assertEqual(m.load(self.root),self.manifest)
        (self.root/"library"/"d001.json").write_text("{}")
        with self.assertRaisesRegex(ValueError,"library changed"):
            m.load(self.root)

    def test_truncated_duplicate_or_relabelled_case_is_rejected(self):
        index = self.root/"matrix.json"
        for variant in ("short","duplicate","swapped"):
            data = json.loads(json.dumps(self.manifest))
            if variant == "short":
                data["cases"].pop()
            if variant == "duplicate":
                data["cases"][1] = data["cases"][0]
            if variant == "swapped":
                data["cases"][0]["decks"].reverse()
            index.write_text(json.dumps(data))
            with self.assertRaises(ValueError):
                m.load(self.root)

    def test_cli_extension_is_separate_and_ignores_prior_recordings(self):
        add, dest = self.base/"add", self.base/"extended"
        add.mkdir()
        cards = Cards.load()
        codes = list(dict.fromkeys(c for c in cards.md.values() if c>0))[:2]
        (add/"00.ydk").write_text(f"#main\n{codes[0]}\n{codes[1]}\n#extra\n!side\n")
        before = (self.root/"matrix.json").read_bytes()
        with redirect_stdout(StringIO()):
            self.assertEqual(m.main(["extend",str(dest),"--from",str(self.root),"--ydk",str(add)]),0)
        manifest = m.load(dest)
        self.assertEqual((self.root/"matrix.json").read_bytes(),before)
        self.assertEqual(manifest["stages"],[2,3])
        self.assertEqual(manifest["decks"][:2],self.manifest["decks"])
        self.assertEqual(manifest["cases"][:4],self.manifest["cases"])
        self.assertEqual(manifest["decks"][2]["name"],"00")
        self.assertFalse((dest/"sdk").exists())
        self.args.added = True
        self.assertEqual([c["seed"] for c in m.select(manifest,self.args)],list(range(104,109)))
        with self.assertRaisesRegex(ValueError,"extended schedule"):
            m.select(self.manifest,self.args)
        self.args.added, self.args.smoke = False, True
        sample = m.select(manifest,self.args)
        for side in range(2):
            self.assertEqual({c["decks"][side] for c in sample},{"d000","d001","d002"})
        game = self.base/"game"
        plugin = game/"masterduel_Data/Plugins/x86_64/duel.dll"
        plugin.parent.mkdir(parents=True)
        plugin.write_bytes(b"local fixture")
        out = self.base/"subset"
        self.args.folder,self.args.action,self.args.out = dest,"generate",out
        self.args.game,self.args.agent,self.args.cards,self.args.jobs = game,None,None,1
        new = manifest["cases"][4:6]
        with patch.object(m,"measure",side_effect=lambda _,case:dict(case,ok=True)), redirect_stdout(StringIO()):
            self.assertEqual(m.run(self.args,manifest,new),0)
        subset = m.load(out)
        self.assertTrue(subset["subset"])
        self.assertEqual(m.input_digest(subset),m.input_digest(manifest))
        self.assertEqual([x["decks"] for x in subset["cases"]],[x["decks"] for x in new])
        subset["cases"][0]["decks"].reverse()
        (out/"matrix.json").write_text(json.dumps(subset))
        with self.assertRaisesRegex(ValueError,"invalid or duplicate"):
            m.load(out)
        index = dest/"matrix.json"
        for bad in ([1,3],[2,2,3],[],[2,4],None):
            index.write_text(json.dumps(dict(manifest,stages=bad)))
            with self.assertRaises(ValueError):
                m.load(dest)

    def test_extension_refuses_a_duplicate_build_or_partial_parent(self):
        add, dest = self.base/"new", self.base/"extended"
        add.mkdir()
        deck = (self.root/"ydk/d001.ydk").read_text("utf-8-sig")
        (add/"a.ydk").write_text("#turn:second\n"+deck)
        with self.assertRaisesRegex(ValueError,"duplicate deck"):
            m.prepare(add,dest,previous=self.root)
        self.assertFalse(dest.exists())
        parent = dict(self.manifest,cases=[self.case],subset=True)
        (self.root/"matrix.json").write_text(json.dumps(parent))
        with self.assertRaisesRegex(ValueError,"complete schedule"):
            m.prepare(add,dest,previous=self.root)

    def test_filters_preserve_exact_seed_and_opponent(self):
        def selected(**criteria):
            with patch.multiple(self.args,**criteria):
                return [r["seed"] for r in m.select(self.manifest,self.args)]
        self.case["history"] = ["earlier"]
        self.assertEqual(selected(history=True),[100])
        self.assertEqual(selected(pair=["d000","d001"]),[100])
        self.assertEqual(selected(deck="d000"),[100,101,102])
        self.assertEqual(selected(smoke=True),[100,101])
        self.assertEqual(selected(seeds=[103,100]),[100,103])
        with self.assertRaisesRegex(ValueError,"unknown seed"):
            selected(seeds=[104])
        report = self.base/"result.jsonl"
        data = [dict(**c,ok=c["seed"]!=103,inputs=m.input_digest(self.manifest)) for c in self.manifest["cases"]]
        report.write_text("".join(json.dumps(x)+"\n" for x in data))
        self.assertEqual(selected(failed=report),[103])
        data[0]["inputs"] = "different decks"
        report.write_text("".join(json.dumps(x)+"\n" for x in data))
        with self.assertRaisesRegex(ValueError,"schedule"):
            selected(failed=report)
        data[0]["inputs"] = m.input_digest(self.manifest)
        data[0]["decks"] = ["d001","d001"]
        report.write_text(json.dumps(data[0])+"\n")
        with self.assertRaisesRegex(ValueError,"schedule"):
            selected(failed=report)

    def recording(self):
        path = self.root/"games"/"100.jsonl.gz"
        path.parent.mkdir(exist_ok=True)
        entries = [dict(**self.case,first=True,choices=100+m.CHOICE_OFFSET,room=True)]
        entries.extend(dict(seat=p,seq=1,facts={"log":[],"log_at":0},row=0,
                            frame=dict(board=dict(my_player=p),choices=[{}])) for p in range(2))
        end = dict(end=True,turn=1,lp=[100,0],result=1,finish=1,rooms=[])
        for seat in range(2):
            board = dict(my_player=seat,turn=1,lp=[100,0])
            end["rooms"].append(dict(terminal=dict(board=board,result=1,finish=1,log_at=0,log=[]),
                                     tail=dict(through_end=True,questions=1,rows=0,stats={})))
        entries.append(end)
        def write():
            with gzip.open(path,"wt",encoding="utf-8") as f:
                for row in entries:
                    print(json.dumps(row),file=f)
        write()
        return path,entries,write

    def test_original_failure_is_kept_but_never_passes_generation(self):
        path,rows,write = self.recording()
        self.assertEqual(m.result_of(path,self.case,generated=True)["result"],1)
        rows[-1]["rooms"][1]["behind"] = 1
        write()
        self.assertEqual(m.result_of(path,self.case)["result"],1)
        with self.assertRaises(ValueError):
            m.result_of(path,self.case,generated=True)
        rows[-1]["rooms"][1]["terminal"]["board"]["my_player"] = 0
        write()
        with self.assertRaisesRegex(ValueError,"outcome"):
            m.result_of(path,self.case)

    def test_missing_answers_and_accounting_mismatches_fail(self):
        for mode in ("missing","short","ManualInput","Gap","SubmitError","seed","extra","negative","invalid","bool"):
            path,rows,write = self.recording()
            if mode=="missing":
                rows[1].pop("row")
            if mode=="short":
                rows[-1]["rooms"][0]["tail"]["questions"] = 0
            if mode in ("ManualInput","Gap","SubmitError"):
                rows[2]["events"] = [dict(name=mode)]
            if mode=="extra":
                rows[2]["copies"] = ["list",[0]]
            if mode in ("negative","invalid","bool"):
                rows[2]["row"] = {"negative":-1,"invalid":1,"bool":False}[mode]
            if mode=="seed":
                rows[0]["seed"] += 1
            write()
            with self.assertRaises(ValueError):
                m.result_of(path,self.case,generated=True)

    def test_automatic_answers_must_match_the_unpicked_menu(self):
        path,rows,write = self.recording()
        question = rows[1]
        question.pop("row")
        menu = dict(min=1,max=1,count=2,multi=True,picked=[])
        question["frame"].update(window="RunList",selection=menu,choices=[dict(api="pick",args=[0])])
        question["copies"] = ["multi",[0]]
        write()
        self.assertEqual(m.result_of(path,self.case,generated=True)["result"],1)
        for key,value in (("min",0),("max",0),("multi",False),("picked",[1]),("count",1)):
            with patch.dict(menu,{key:value}):
                self.assertRaises(ValueError,m.validate_answer,question)
        question["copies"] = ["multi",[0,1]]
        self.assertRaises(ValueError,m.validate_answer,question)
        menu.update(min=2,max=2)
        self.assertRaises(ValueError,m.validate_answer,question)
        options = question["frame"]["choices"]
        options.append(dict(api="list",args=[1]))
        self.assertRaises(ValueError,m.validate_answer,question)
        options[1]["api"] = "pick"
        m.validate_answer(question)
        menu["max"] = 3
        m.validate_answer(question)
        options.append(options[1])
        self.assertRaises(ValueError,m.validate_answer,question)

    def test_duplicate_frames_and_skipped_public_events_fail(self):
        for mode in ("repeat","jump","missing_log","terminal"):
            path,rows,write = self.recording()
            if mode == "repeat":
                rows.insert(1,dict(rows[1]))
            if mode == "jump":
                rows[2]["seq"] += 1
            if mode == "missing_log":
                rows[1]["facts"]["log_at"] = 1
            if mode == "terminal":
                rows[-1]["rooms"][1]["terminal"]["log_at"] = 1
            write()
            with self.assertRaises(ValueError):
                m.result_of(path,self.case)

    def test_sdk_parallel_report_keeps_every_failure_and_schedule_digest(self):
        selected = self.manifest["cases"][:3]
        reports = []
        self.args.check = "sdk"
        self.args.seeds = [c["seed"] for c in selected]
        for jobs in (1,2):
            self.args.jobs = jobs
            self.args.out = self.base/f"run-{jobs}.jsonl"
            with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
                self.assertEqual(m.run(self.args,self.manifest,selected),1)
            report = list(map(json.loads,self.args.out.read_bytes().splitlines()))
            self.assertEqual(len(report),len(selected))
            self.assertTrue(all(not c["ok"] and "missing" in c["failure"] for c in report))
            self.assertEqual([c["seed"] for c in m.select(self.manifest,SimpleNamespace(
                seeds=None,failed=self.args.out))],self.args.seeds)
            reports.append(sorted(report,key=lambda c:c["seed"]))
        self.assertEqual(*reports)

    def test_worker_death_and_refused_submissions_preserve_the_failed_seeds(self):
        self.args.check,self.args.jobs,self.args.out = "sdk",2,self.base/"aborted.jsonl"
        selected = self.manifest["cases"][:3]
        finished,crashed = m.Future(),m.Future()
        finished.set_result(dict(selected[0],ok=True))
        crashed.set_exception(RuntimeError("lost worker"))
        with patch.object(m,"ProcessPoolExecutor") as pool, redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            pool.return_value.__enter__.return_value.submit.side_effect = [
                finished,crashed,RuntimeError("pool stopped")]
            self.assertEqual(m.run(self.args,self.manifest,selected),1)
        report = list(map(json.loads,self.args.out.read_bytes().splitlines()))
        self.assertEqual(len(report),3)
        self.assertEqual(sorted(r["failure"] for r in report if not r["ok"]),
                         ["worker RuntimeError: lost worker","worker RuntimeError: pool stopped"])
        self.args.failed = self.args.out
        self.assertEqual(m.select(self.manifest,self.args),selected[1:])

    def test_files_check_pins_both_journals_to_the_same_duel_and_seat(self):
        path,rows,write = self.recording()
        self.case.update(m.result_of(path,self.case),native=m.sha(path),sdk=[])
        (self.root/"sdk").mkdir()
        for p in (0,1):
            journal = self.root/"sdk"/f"100-{p}.jsonl.gz"
            with gzip.open(journal,"wt") as f:
                print(json.dumps(dict(duel=m.duet(100,p),terminal_version=1)),file=f)
                print(json.dumps(dict(over="Lose" if p else "Win")),file=f)
            self.case["sdk"].append(m.sha(journal))
        self.assertTrue(m.measure(self.args,self.case)["ok"])
        journal.write_bytes((self.root/"sdk"/"100-0.jsonl.gz").read_bytes())
        self.case["sdk"][1] = m.sha(journal)
        result = m.measure(self.args,self.case)
        self.assertFalse(result["ok"])
        self.assertIn("wrong SDK journal",result["failure"])
