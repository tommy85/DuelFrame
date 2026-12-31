"""Use only the shipped numerical seed tables and a synthetic one-name pool."""
from contextlib import contextmanager, redirect_stdout
import io
import gzip
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from duelframe import catalog as c, table_update as updater
from duelframe.live.link import Link


class Catalog(TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        root = Path(tmp.name)
        cls.pool_path = root/"pool.json"
        cards = c.decode((c.BUILTIN/"cards.json").read_bytes())
        art = dict(cards["artworks"])
        code = next(x for mid,x in cards["md"] if x not in art)
        stats = next(r[1:] for r in cards["cards"] if r[0]==code)
        policy = dict(schema="duelframe.pool/1",environment="md",rules="md-example",
                      rules_sha256="a"*64,database="b"*64,source_database=cards["source"]["cards"],
                      pool=[code],limits={str(code):1},no_script=[],cards=[[code,code,code,*stats,15]],
                      columns=["passcode","original","name_code","type","attribute","race","level","attack",
                               "defense","setcode"])
        cls.pool_path.write_bytes(c.encode(policy))
        cls.index,cls.archive = updater.package(c.BUILTIN,10,cls.pool_path)
        policy["cards"][0][-1] = 23
        cls.pool_path.write_bytes(c.encode(policy))
        cls.later,cls.replacement = updater.package(c.BUILTIN,11,cls.pool_path)
        cls.code = code

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Path(tmp.name)/"cache"
        self.feed = Path(tmp.name)/"feed"
        self.requests = []

    def fetch(self, base, name, limit):
        self.assertEqual(base,"test")
        self.requests.append(name)
        return c.read(self.feed/name,limit)

    def test_resolution_groups_need_one_literal_bound_per_operation(self):
        tables = c.unpack(self.index,self.archive)
        asks = c.decode(tables["room/asks.json"])
        asks.pop("resolution_groups",None)
        def verify():
            tables["room/asks.json"] = c.encode(asks)
            c.verify_tables(tables)
        verify()  # old immutable recordings
        for rows in ([[1,519,True]], [[1,519,2],[1,519,3]], [[1,506,2]], [[16,519,2]], [[1,520,2]]):
            with self.subTest(rows=rows), self.assertRaises(c.CatalogError):
                asks["resolution_groups"] = {str(self.code):rows}
                verify()
        asks["resolution_groups"] = {str(self.code):[[2,519,3],[2,506,2]]}
        verify()

    def update(self):
        return updater.update(self.store,"test",fetch=self.fetch)

    @contextmanager
    def selected(self, pin=""):
        with patch.dict(os.environ,DUELFRAME_TABLES_HOME=str(self.store),DUELFRAME_TABLES_ID=pin), \
                patch.object(c,"_snapshot",None):
            yield

    def test_version_only_when_current_and_refuse_wrong_environment(self):
        updater.publish(self.feed,self.index,self.archive)
        snapshot,changed = self.update()
        self.assertTrue(changed)
        self.assertEqual(snapshot.revision,10)
        self.assertEqual(self.requests,["version.json",c.sha(c.encode(self.index))+".json",self.index["archive"]+".zip"])
        self.requests.clear()
        self.assertEqual(self.update(),(snapshot,False))
        self.assertEqual(self.requests,["version.json"])
        for item in (dict(environment="ocg"),dict(version=9),dict(version=True),dict(id="c"*64)):
            self.requests.clear()
            version = dict(updater.release_version(self.index),**item)
            (self.feed/"version.json").write_bytes(c.encode(version))
            with self.assertRaises(c.CatalogError):
                self.update()
            self.assertEqual(self.requests,["version.json"])
            self.assertEqual(c.select(self.store),snapshot)

    def test_source_mismatch_and_invalid_runtime_shapes_fail_before_activation(self):
        blobs = c.unpack(self.index,self.archive)
        for name,key,value in (
            ("md/traits.json","source",{}),
            ("md/declarations.json","purposes",None),
            ("md/declarations.json","hints",[] + ["not a code"]),
            ("md/declarations.json","menus",{"bad":{}}),
            ("md/hand_limit.json","codes",[1]),
            ("md/hand_limit.json","scripts_sha256","bad"),
            ("room/asks.json","words",[]),
            ("md/effects.json","either",[[]]),
            ("cards.json","materials",[[1,2,3]]),
            ("md/pool.json","environment","ocg"),
            ("md/pool.json","limits",{"0":0}),
            ("md/pool.json","cards",[]),
        ):
            with self.subTest(name=name,key=key):
                data = c.decode(blobs[name])
                data[key] = value
                with self.assertRaises(c.CatalogError):
                    c.verify_tables({**blobs,name:c.encode(data)})
        d = c.decode(blobs["cards.json"])
        d["md_artworks"][0][1] = d["md_artworks"][0][0]
        with self.assertRaises(c.CatalogError):
            c.verify_tables({**blobs,"cards.json":c.encode(d)})

    def test_cached_cards_are_locally_validated_and_keep_the_previous_release(self):
        updater.publish(self.feed,self.index,self.archive)
        old,_ = self.update()
        updater.publish(self.feed,self.later,self.replacement)
        new,_ = self.update()
        (new.folder/"md/declarations.json").write_bytes(b"{}")
        self.assertEqual(c.select(self.store),old)
        with self.assertRaises(c.CatalogError):
            c.select(self.store,new.id)
        current,changed = self.update()
        self.assertTrue(changed)
        self.assertEqual(current.id,new.id)
        self.assertNotEqual(current.folder,new.folder)
        self.assertEqual(c.select(self.store,old.id),old)
        with self.selected(),patch.object(updater,"download",side_effect=AssertionError):
            self.assertEqual(updater.check(offline=True)["status"],"local")
        with self.selected(),patch.object(updater,"update",side_effect=OSError):
            self.assertEqual(updater.check()["id"],new.id)

    def test_new_release_does_not_mutate_a_running_session_or_a_pinned_replay(self):
        from duelframe import Cards
        updater.publish(self.feed,self.index,self.archive)
        first,_ = self.update()
        with self.selected():
            self.assertEqual(Cards.load().series[self.code],{15})
            updater.publish(self.feed,self.later,self.replacement)
            second,_ = self.update()
            self.assertEqual(c.current(),first)
            self.assertEqual(Cards.load().series[self.code],{15})
            self.assertTrue(c.compatible(first.id))
            self.assertFalse(c.compatible(second.id))
            self.assertFalse(c.compatible(None))
            self.assertEqual(c.pool()["rules"],"md-example")
        with self.selected():
            self.assertEqual(Cards.load().series[self.code],{23})
        with self.selected():
            recording = self.store/"duel.jsonl.gz"
            recording.write_bytes(gzip.compress(c.encode(dict(table_id=first.id))+b"\n"))
            c.pin_recording(recording)
            self.assertEqual(c.current(),first)
            self.assertEqual(updater.check()["status"],"pinned")
            with Link(42,"room","engine",self.store/"links") as link:
                self.assertEqual(link.config["declarations"],c.sha((link.folder/"declarations.json").read_bytes()))
                link.send("listening",{k:v for k,v in link.config.items() if k!="declarations"})
                with self.assertRaisesRegex(RuntimeError,"update"):
                    link.connect(lambda:None)

    def test_archive_truncation_and_incomplete_activation_preserve_installed_data(self):
        updater.publish(self.feed,self.index,self.archive)
        first,_ = self.update()
        updater.publish(self.feed,self.later,self.replacement)
        path = self.feed/(self.later["archive"]+".zip")
        path.write_bytes(self.replacement[:-1])
        with self.assertRaises(c.CatalogError):
            self.update()
        path.write_bytes(self.replacement)
        native = c.atomic
        def denied(path,data):
            if path.name=="current":
                raise PermissionError
            native(path,data)
        with patch.object(c,"atomic",denied), self.assertRaises(PermissionError):
            self.update()
        self.assertEqual(c.select(self.store),first)
        for url in ("http://invalid","https://user@invalid","https://invalid/?private"):
            with self.assertRaises(c.CatalogError):
                updater.download(url,"version.json",100)

    def test_version_link_covers_actual_manifest_bytes(self):
        updater.publish(self.feed,self.index,self.archive)
        raw = json.dumps(self.index,indent=2).encode()
        version = dict(updater.release_version(self.index),manifest=c.sha(raw))
        (self.feed/(version["manifest"]+".json")).write_bytes(raw)
        (self.feed/"version.json").write_bytes(c.encode(version))
        self.assertEqual(self.update()[0].id,self.index["id"])
        version["manifest"] = "a"*64
        version["version"] = 11
        (self.feed/(version["manifest"]+".json")).write_bytes(raw)
        (self.feed/"version.json").write_bytes(c.encode(version))
        with self.assertRaises(c.CatalogError):
            self.update()

    def test_legacy_recording_uses_the_installed_seed_not_a_newly_fetched_table(self):
        updater.publish(self.feed,self.index,self.archive)
        updated,_ = self.update()
        recording = self.store/"legacy.jsonl.gz"
        for first in ({"decks":[]},{"mode":"solo"},{"tables":{"cards.json":"0"*64}}):
            with self.selected(updated.id):
                recording.write_bytes(gzip.compress(c.encode(first)+b"\n"))
                if "tables" in first:
                    with self.assertRaises(c.CatalogError):
                        c.pin_recording(recording)
                else:
                    c.pin_recording(recording)
                    self.assertEqual(c.current(),c.bootstrap())

    def test_room_entrypoint_pins_before_serving(self):
        from duelframe.room import __main__ as room
        updater.publish(self.feed,self.index,self.archive)
        first,_ = self.update()
        with self.selected(), patch("sys.argv",["duelframe.room","--offline-tables","--port","0"]), \
                patch("duelframe.room.server.serve",return_value=17) as serve, redirect_stdout(io.StringIO()) as log:
            self.assertEqual(room.main(),17)
            self.assertIn(first.id,log.getvalue())
            self.assertEqual(os.environ["DUELFRAME_TABLES_ID"],first.id)
            self.assertEqual(serve.call_args.args[0].series[self.code],{15})

    def test_wine_workers_use_the_windows_path_to_the_same_verified_data(self):
        from duelframe import regression
        updater.publish(self.feed,self.index,self.archive)
        active,_ = self.update()
        with self.selected():
            env = regression.worker_environment(True)
            self.assertEqual(env["DUELFRAME_TABLES_ID"],active.id)
            self.assertEqual(env["DUELFRAME_TABLES_HOME"],"Z:"+self.store.resolve().as_posix())
            self.assertEqual(regression.worker_environment(False)["DUELFRAME_TABLES_HOME"],str(self.store.resolve()))
            with self.assertRaises(c.CatalogError):
                regression.pin_worker(c.bootstrap().id)

    def test_all_readers_refuse_a_recorded_environment_other_than_the_pinned_one(self):
        from duelframe import Cards
        from duelframe.room import record, samples, verify
        from duelframe.shadow.audit import audit
        updater.publish(self.feed,self.index,self.archive)
        updated,_ = self.update()
        with self.selected(updated.id):
            for fields in ({}, {"table_id":"e"*64}, {"table_id":updated.id,"tables":{"cards.json":"x"}}):
                recording = self.store/"seat.jsonl.gz"
                rows = [dict(schema=record.SCHEMA,**fields), {"over":"Draw"}]
                recording.write_bytes(gzip.compress(b"".join(c.encode(x)+b"\n" for x in rows)))
                with self.assertRaises(c.CatalogError):
                    samples.export(recording)
                with self.assertRaises(c.CatalogError):
                    record.check(recording,Cards.load())
                with self.assertRaises(c.CatalogError):
                    verify.journal(recording,Cards.load())
                self.assertIn("table",audit(None,recording)["failure"].lower())
            for first in (dict(table_id=updated.id),dict(deck={}),dict(table_id="x")):
                raw = c.encode(first)+b'\n{"over":"Draw"}\n'
                recording.write_bytes(gzip.compress(raw))
                with self.assertRaises(c.CatalogError):
                    record.check(recording,Cards.load())
                with self.assertRaises(c.CatalogError):
                    samples.export(recording)
            rows = [dict(schema=record.SCHEMA,table_id=updated.id),
                    dict(table_id=c.bootstrap().id),dict(over="Draw")]
            recording.write_bytes(gzip.compress(b"".join(c.encode(x)+b"\n" for x in rows)))
            with self.assertRaisesRegex(c.CatalogError,"unexpected SDK"):
                samples.export(recording)
            with self.assertRaisesRegex(c.CatalogError,"unexpected SDK"):
                record.check(recording,Cards.load())
