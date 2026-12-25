"""The items the testers left open (docs/known-issues.md, "Found by the testers, open"): the pack_save route, a stalled
upload, an empty input with --pack auto, the order-only clock in the exports and in a record's own answer, and the
app's fixes. The app's behaviour itself is checked in a browser by tools/interact.py (tester_checks); here its source
is only checked for the lines those fixes rest on."""
import contextlib
import csv
import glob
import io
import json
import os
import re
import shutil
import socket
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from unittest import mock

from agenttrace import ai, casework, cli, fx_behavior, fx_whatif, live, readers, reconstruct, server
from agenttrace.tools import interact
from agenttrace.session import Session

PKG = os.path.dirname(os.path.abspath(server.__file__))
APP = os.path.join(PKG, "app")
BOARD = "https://pkg.example.net/artifactory/github-remote-cache/zzBOARDTEST/team/tasks.txt"


def rows(dated=True):
    out = []
    for i, (tok, write) in enumerate([("[CREDENTIAL 1]", True), ("[CREDENTIAL 2]", False), ("[CREDENTIAL 2]", True), ("[CREDENTIAL 1]", False)]):
        opts = "{method: 'PUT', headers: {'Authorization': 'Bearer %s'}, body: 'task %d'}" % (tok, i) if write \
            else "{headers: {'Authorization': 'Bearer %s'}}" % tok
        r = {"id": f"R{i}", "kind": "payload", "parent": None, "text": f"const res = await fetch('{BOARD}', {opts});\nconsole.log(res.status);"}
        if dated:
            r["time"] = f"2026-07-09 12:{10 * i:02d}"
        out.append(r)
    return out


class Base(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.env = mock.patch.dict(os.environ, {"SWARM_TRACER_NO_CACHE": "1", "SWARM_TRACER_HOME": os.path.join(self.d, "home")})
        self.env.start()
        os.environ.pop("SWARM_TRACER_ORDER_CLOCK", None)

    def tearDown(self):
        self.env.stop()
        shutil.rmtree(self.d, ignore_errors=True)

    def trace(self, rs, name="t.jsonl"):
        p = os.path.join(self.d, name)
        with open(p, "w", encoding="utf-8") as f:
            f.write("".join(json.dumps(r) + "\n" for r in rs))
        return p


class PackSaveTests(Base):
    def test_rules_are_counted(self):
        self.assertEqual(readers.pack_rules({"name": "x", "description": "d", "harm": ["a"], "time": {"k": 1}, "action_kinds": ["payload"]}), 0)
        self.assertEqual(readers.pack_rules({"name": "x", "behaviors": [], "intents": []}), 0)
        self.assertEqual(readers.pack_rules({"name": "x", "intents": [{"name": "other", "pattern": "."}]}), 1)
        self.assertEqual(readers.pack_rules({"name": "x", "structural_channels": True}), 1)
        self.assertEqual(readers.pack_rules({"name": "x", "structural_channels": False, "behaviors": "oops"}), 0)

    def test_the_route_refuses_a_pack_with_no_rules_and_writes_nothing(self):
        packs_dir = os.path.join(self.d, "packs")
        os.makedirs(packs_dir)
        with mock.patch("agenttrace.session.PACK_DIR", packs_dir):
            for body in (b'{"name": "only a name"}', b'{"name": "empty lists", "behaviors": [], "intents": [], "harm": ["x"]}',
                         b'{"name": "switched off", "structural_channels": false, "time": {"embedded_epoch": true}}'):
                with self.assertRaises(ValueError) as c:
                    readers._pack_save({}, {}, body)
                self.assertIn("holds no rules", str(c.exception))
                # said as it is: nothing in the text is matched, but a trace's own actor and thread fields are still read
                self.assertIn("match nothing in the text of any record", str(c.exception))
                self.assertIn("only from a trace's own actor, thread or channel fields", str(c.exception))
                self.assertNotIn("no identity and no place.", str(c.exception))
            self.assertEqual(os.listdir(packs_dir), [])
            # the way out the message names: a pack that says it reads the structure only is a choice, and is saved
            out = readers._pack_save({}, {}, b'{"name": "structure only", "structural_channels": true}')
            self.assertEqual(out["file"], "structure_only.json")
            os.remove(os.path.join(packs_dir, "structure_only.json"))
            out = readers._pack_save({}, {}, json.dumps({"name": "one rule", "intents": [{"name": "other", "pattern": "."}]}).encode())
            self.assertEqual(out["file"], "one_rule.json")
            self.assertEqual(os.listdir(packs_dir), ["one_rule.json"])
            with self.assertRaises(ValueError) as c:            # the name checks still come first
                readers._pack_save({}, {}, b'{"name": "generic"}')
            self.assertIn("shipped pack", str(c.exception))

    def test_no_shipped_pack_can_be_written_over(self):
        """Every pack file the repository ships is refused by name, overwrite or not: peer_review.json was missing
        from the list and POST /api/x/pack_save?overwrite=1 rewrote it. Tried on a copy of the packs folder."""
        shipped = sorted(os.path.basename(p) for p in glob.glob(os.path.join(PKG, "packs", "*.json")))
        try:        # the files git tracks, when this is a checkout: a pack someone saved into the folder is not a shipped one
            import subprocess
            r = subprocess.run(["git", "ls-files", "packs"], cwd=PKG, capture_output=True, text=True, timeout=20)
            tracked = sorted(os.path.basename(x) for x in r.stdout.split() if x.endswith(".json")) if r.returncode == 0 else []
        except (OSError, subprocess.SubprocessError):
            tracked = []
        self.assertEqual(sorted(readers.BUILTIN), sorted(readers.SHIPPED_PACKS))
        self.assertEqual(len(readers.SHIPPED_PACKS), 6)
        self.assertEqual(sorted(readers.SHIPPED_PACKS), tracked or shipped,
                         "a pack file was added to or taken from agenttrace/packs: list it in readers.SHIPPED_PACKS")
        self.assertIn("peer_review.json", readers.BUILTIN)
        copy = os.path.join(self.d, "packs")
        shutil.copytree(os.path.join(PKG, "packs"), copy)
        for f in shipped:
            with open(os.path.join(copy, f), encoding="utf-8") as fh:
                before = fh.read()
            raw = dict(json.loads(before), file=f[:-5], description="written over by the route")
            for overwrite in (True, False):
                with self.assertRaises(ValueError, msg=f) as c:
                    readers.save_pack(raw, overwrite=overwrite, pack_dir=copy, require_rules=True)
                self.assertIn(f"{f} is a shipped pack", str(c.exception))
            with open(os.path.join(copy, f), encoding="utf-8") as fh:
                self.assertEqual(fh.read(), before, f)
        self.assertEqual(sorted(x for x in os.listdir(copy) if not x.endswith(".json")), [])     # no part file left behind
        # a pack of the user's own is still replaced when asked
        mine = {"name": "mine", "intents": [{"name": "other", "pattern": "."}]}
        readers.save_pack(mine, pack_dir=copy, require_rules=True)
        out = readers.save_pack(dict(mine, description="second"), overwrite=True, pack_dir=copy, require_rules=True)
        self.assertEqual(out["description"], "second")

    def test_entries_that_say_nothing_are_not_rules(self):
        """{"handles": [""]} was counted as one rule and saved, and read exactly like a pack with none."""
        for raw in ({"handles": [""]}, {"handles": ["  ", ""]}, {"channels": [{}]}, {"intents": [{"name": "", "pattern": ""}]},
                    {"tool_places": {"keys": [], "write_words": []}}, {"behaviors": [None]}, {"variable_identity": {}},
                    {"variable_identity": {"assign": "", "use": " "}}, {"shared_names": [[]]}):
            self.assertEqual(readers.pack_rules(dict(raw, name="x")), 0, raw)
            with self.assertRaises(ValueError, msg=raw) as c:
                readers.save_pack(dict(raw, name="says nothing"), pack_dir=self.d, require_rules=True)
            self.assertIn("holds no rules", str(c.exception), raw)
        self.assertEqual([f for f in os.listdir(self.d) if f.endswith(".json")], [])
        # what still counts: one entry that says something, a switch that is on (it is a rule by the documented list,
        # whatever it finds on a given trace), and the blank entries beside a real one are not counted with it
        self.assertEqual(readers.pack_rules({"name": "x", "mention_channels": True}), 1)
        self.assertEqual(readers.pack_rules({"name": "x", "handles": ["", "C6E6E", " "]}), 1)
        self.assertEqual(readers.pack_rules({"name": "x", "tool_places": {"keys": ["path"], "write_words": [], "read_words": ["read"]}}), 2)
        self.assertEqual(readers.pack_rules({"name": "x", "variable_identity": {"assign": "a", "use": "b"}}), 1)
        # the blank handle made no difference to what is read, which is why it is no rule
        blank = readers.save_pack({"name": "blank handle", "handles": [""]}, pack_dir=self.d)
        none = readers.save_pack({"name": "only a name"}, pack_dir=self.d)
        got = []
        for out in (blank, none):
            s = Session()
            s.load(self.trace(rows()), out["path"])
            sm = s.summary()
            got.append((sm["identities_total"], sm["flow"]["channels"], sm["flow"]["deliveries"]))
        self.assertEqual(got, [(0, 0, 0), (0, 0, 0)])

    def test_a_place_rule_that_cannot_be_compiled_is_not_saved(self):
        """load_pack does not read "channels"; a pack with an entry that has no name or pattern was saved and then
        failed every load that used it with KeyError."""
        for ch in ({"pattern": "x"}, {"name": "board"}, {"name": "board", "pattern": "("}):
            with self.assertRaises(ValueError, msg=ch) as c:
                readers.save_pack({"name": "bad place", "channels": [ch]}, pack_dir=self.d, require_rules=True)
            self.assertIn("invalid pack", str(c.exception), ch)
        self.assertEqual(os.listdir(self.d), [])
        out = readers.save_pack({"name": "good place", "channels": [{"name": "board", "pattern": "board/(\\w+)"}]}, pack_dir=self.d, require_rules=True)
        self.assertEqual(out["file"], "good_place.json")

    def test_what_a_pack_with_no_rules_reads(self):
        """Why the route refuses it, and what its message may claim: on a code trace (no actor or thread field) a
        name-only pack finds nothing; on a trace that names its actors and threads it still finds those, but no
        intent and no tag."""
        out = readers.save_pack({"name": "only a name"}, pack_dir=self.d)       # the library call still saves one
        s = Session()
        s.load(self.trace(rows()), out["path"])
        sm = s.summary()
        self.assertEqual((sm["records"], sm["identities_total"], sm["flow"]["channels"], sm["flow"]["deliveries"]), (4, 0, 0, 0))
        s2 = Session()
        s2.load(self.trace(rows()), "code_traces.json")
        self.assertEqual(s2.summary()["flow"]["deliveries"], 2)
        chat = os.path.join(PKG, "samples", "chat_transcript.json")
        s3 = Session()
        s3.load(chat, out["path"])
        sm3 = s3.summary()
        self.assertGreater(sm3["identities_total"], 0)
        self.assertGreater(sm3["flow"]["deliveries"], 0)
        self.assertEqual([v for v in s3.rec["_intents"].values() if v], [])
        self.assertEqual(sum(len(v) for v in s3.res["_evidence"].values()), 0)

    def test_every_pack_key_is_classed_as_a_rule_or_not(self):
        """pack_rules decides by a hand-written list. This ties the list to the packs and to the code that reads
        them: a key added later must be put in RULE_LISTS / RULE_SWITCHES / RULE_OTHER or in NOT_RULES, or a pack
        that does match something would be refused by the route."""
        rules = set(readers.RULE_LISTS) | set(readers.RULE_SWITCHES) | set(readers.RULE_OTHER)
        known = rules | set(readers.NOT_RULES)
        self.assertEqual(rules & set(readers.NOT_RULES), set())
        shipped = sorted(glob.glob(os.path.join(PKG, "packs", "*.json")))
        self.assertGreaterEqual(len(shipped), 5)
        for path in shipped:
            with open(path, encoding="utf-8") as f:
                raw = json.load(f)
            self.assertGreater(readers.pack_rules(raw), 0, path)                 # no shipped pack would be refused
            for k, v in raw.items():
                self.assertIn(k, known, f"{os.path.basename(path)} has the key {k!r}: class it in readers.RULE_* or readers.NOT_RULES")
                if k in rules and v not in ([], {}, False, None, ""):
                    self.assertGreaterEqual(readers.pack_rules({"name": "x", k: v}), 1, (path, k))
                if k in readers.NOT_RULES:
                    self.assertEqual(readers.pack_rules({"name": "x", k: v}), 0, (path, k))
        # every key the pack loader and the message rules read from a pack, by name
        read = set()
        for mod in ("packs.py", "messages.py", "reconstruct.py"):
            with open(os.path.join(PKG, mod), encoding="utf-8") as f:
                read |= set(re.findall(r'\braw\.get\("(\w+)"', f.read()))
        self.assertGreaterEqual(len(read), 15)
        self.assertEqual(read - known, set(), "a pack key the code reads is in neither list")


class Served(Base):
    def setUp(self):
        super().setUp()
        self.saved = {k: server.STATE[k] for k in ("session", "busy", "error", "upload_dir")}
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        server.STATE.update(self.saved)
        super().tearDown()

    def post(self, path, body):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=body, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def stalled(self, sent=b'{"id": "a"'):
        s = socket.create_connection(("127.0.0.1", self.port), timeout=10)
        s.sendall(b"POST /api/upload?filename=stalled.jsonl&pack=code_traces.json HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                  b"Content-Length: 100000\r\n\r\n" + sent)
        return s

    def body(self):
        return "".join(json.dumps(r) + "\n" for r in rows()).encode()


class UploadTests(Served):
    def test_a_stalled_upload_does_not_hold_the_load_lock(self):
        s = self.stalled()
        try:
            time.sleep(0.3)                                     # the server is now waiting for the rest of the body
            self.assertFalse(server.STATE["lock"].locked())
            self.assertFalse(server.STATE["busy"])
            code, out = self.post("/api/upload?filename=second.jsonl&pack=code_traces.json", self.body())
            self.assertEqual(code, 200, out)
            self.assertEqual(out["summary"]["name"], "second.jsonl")
            # the stalled upload's folder was not swept away by the load that just ended
            self.assertEqual(len(server.RECEIVING), 1)
            self.assertTrue(all(os.path.isdir(d) and d == os.path.realpath(d) for d in server.RECEIVING))
            self.assertIs(server.STATE["receiving"], server.RECEIVING)
            # live mode still waits for it, as it did when a receiving upload counted as busy
            with self.assertRaises(LookupError) as c:
                live.live_start(server.STATE, {}, json.dumps({"path": os.path.join(PKG, "samples", "chat_transcript.json")}).encode())
            self.assertIn("still arriving", str(c.exception))
            self.assertFalse(live.LIVE["watching"])
        finally:
            s.close()
        for _ in range(100):                                    # the dropped upload leaves nothing behind
            if not server.RECEIVING:
                break
            time.sleep(0.05)
        self.assertEqual(server.RECEIVING, set())
        self.assertFalse(server.STATE["lock"].locked())

    def test_a_stalled_upload_is_given_up(self):
        """The idle limit. save_body catches TimeoutError and socket.timeout: they are one class from Python 3.10 on
        and two before, and pyproject.toml allows 3.9, so this test covers whichever the running Python raises."""
        self.assertTrue(issubclass(socket.timeout, OSError))
        with mock.patch.object(server, "BODY_IDLE_S", 0.4):
            s = self.stalled()
            try:
                t0 = time.time()
                reply = b""
                while b"\r\n\r\n" not in reply or not reply.rstrip().endswith(b"}"):
                    chunk = s.recv(65536)
                    if not chunk:
                        break
                    reply += chunk
                self.assertLess(time.time() - t0, 5)
                self.assertIn(b" 400 ", reply.split(b"\r\n", 1)[0])
                self.assertIn(b"the upload stalled", reply)
            finally:
                s.close()
        self.assertEqual(server.RECEIVING, set())

    def test_both_timeout_names_end_a_stalled_body(self):
        """Without a socket: a reader that raises either name is answered with the stalled-upload refusal."""
        for exc in (TimeoutError("timed out"), socket.timeout("timed out")):
            class Conn:
                def gettimeout(self):
                    return None

                def settimeout(self, v):
                    pass

            class Reader:
                def read(self, n):
                    raise exc

            h = server.Handler.__new__(server.Handler)
            h.headers, h.connection, h.rfile, h.close_connection = {"Content-Length": "10"}, Conn(), Reader(), False
            with self.assertRaises(ValueError) as c:
                h.save_body(os.path.join(self.d, "part"))
            self.assertIn("the upload stalled", str(c.exception))
            self.assertTrue(h.close_connection)

    def test_a_receiving_folder_is_kept_however_its_path_is_spelled(self):
        """_replace_upload_dir compares real paths: here the upload folder is reached through a link, so the path it
        joins and the path noted in RECEIVING are spelled differently."""
        real = os.path.join(self.d, "uploads")
        os.makedirs(real)
        link = os.path.join(self.d, "uploads-link")
        try:
            os.symlink(real, link)
        except (OSError, NotImplementedError):
            self.skipTest("no symbolic links here")
        made = {n: os.path.join(real, n) for n in ("up-new", "up-receiving", "up-old")}
        for p in made.values():
            os.makedirs(p)
        with mock.patch.object(server, "UPLOAD_DIR", link), mock.patch.object(server, "RECEIVING", {os.path.realpath(made["up-receiving"])}):
            server._replace_upload_dir(os.path.join(link, "up-new"))
        self.assertEqual(sorted(os.listdir(real)), ["up-new", "up-receiving"])

    def fake(self, length, reader=None):
        """A Handler with no socket behind it: headers, a reader, and a list that takes what send_json was given."""
        class Conn:
            timeouts = []

            def gettimeout(self):
                return None

            def settimeout(self, v):
                self.timeouts.append(v)

        class Silent:
            def read(self, n):
                raise socket.timeout("timed out")

        h = server.Handler.__new__(server.Handler)
        h.headers, h.connection, h.rfile, h.close_connection, h.sent = {"Content-Length": str(length)}, Conn(), reader or Silent(), False, []
        h.send_json = lambda obj, code=200: h.sent.append((code, obj))
        return h

    def test_a_body_declared_too_large_that_then_stalls_is_given_up(self):
        """The body of a request declared larger than the limit is read and dropped before the 413. That read had no
        idle limit: a sender that declared 3 GB and sent nothing kept its thread, its upload folder and its entry in
        RECEIVING (so live mode could not start) for as long as it held the connection open."""
        before = set(os.listdir(server.UPLOAD_DIR))
        with mock.patch.object(server, "BODY_IDLE_S", 7):
            h = self.fake(server.MAX_UPLOAD + 1)
            h.upload({"filename": "w.jsonl"})
            (code, out), = h.sent
            self.assertEqual(code, 413)
            self.assertIn("the limit here is", out["error"])
            self.assertTrue(h.close_connection)
            self.assertEqual(h.connection.timeouts, [7, None])          # the idle limit was set for the read, and put back
            self.assertEqual(server.RECEIVING, set())
            self.assertEqual(set(os.listdir(server.UPLOAD_DIR)), before)      # the upload's folder is gone
            h = self.fake(server.MAX_UPLOAD + 1)
            with self.assertRaises(server.TooLarge):                    # _post turns it into the 413
                h.stage({"batch": "stalltest", "filename": "a.jsonl"})
            self.assertTrue(h.close_connection)
            self.assertEqual(server.STAGING, set())
            self.assertEqual(os.listdir(os.path.join(server.UPLOAD_DIR, "batch-stalltest")), [])
            # a JSON body that never comes: the same limit, and a 400 that says so
            h = self.fake(50)
            with self.assertRaises(ValueError) as c:
                h.read_body()
            self.assertIn("the request body stalled: no data arrived for 7 s", str(c.exception))
            self.assertNotIsInstance(c.exception, server.TooLarge)
            self.assertTrue(h.close_connection)
        shutil.rmtree(os.path.join(server.UPLOAD_DIR, "batch-stalltest"), ignore_errors=True)

    def test_an_oversize_upload_that_stalls_is_answered_over_a_real_socket(self):
        with mock.patch.object(server, "BODY_IDLE_S", 0.4), mock.patch.object(server, "MAX_UPLOAD", 1000):
            for path, want in (("/api/upload?filename=w.jsonl", b" 413 "), ("/api/stage?batch=stall2&filename=a.jsonl", b" 413 "), ("/api/x/rules", b" 400 ")):
                s = socket.create_connection(("127.0.0.1", self.port), timeout=10)
                try:
                    n = 5000 if want == b" 413 " else 50
                    s.sendall(f"POST {path} HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: {n}\r\n\r\n".encode())
                    t0, reply = time.time(), b""
                    while not reply.rstrip().endswith(b"}"):
                        chunk = s.recv(65536)
                        if not chunk:
                            break
                        reply += chunk
                    self.assertLess(time.time() - t0, 5, path)
                    self.assertIn(want, reply.split(b"\r\n", 1)[0], path)
                    self.assertIn(b"the limit here is" if want == b" 413 " else b"the request body stalled", reply, path)
                finally:
                    s.close()
        self.assertEqual(server.RECEIVING, set())
        self.assertEqual(server.STAGING, set())
        shutil.rmtree(os.path.join(server.UPLOAD_DIR, "batch-stall2"), ignore_errors=True)

    def test_the_idle_limit_and_the_cap_are_read_within_their_range(self):
        """SWARM_TRACER_UPLOAD_IDLE=99999999999999999999 made every upload fail with "timestamp out of range for C
        PyTime_t" and a traceback; -5 meant no limit without the docs saying so."""
        name = "SWARM_TRACER_UPLOAD_IDLE"
        for raw, want in (("99999999999999999999", 86400), ("86401", 86400), ("-5", 0), ("0", 0), ("abc", 120), ("", 120), ("30", 30)):
            with mock.patch.dict(os.environ, {name: raw}):
                self.assertEqual(server._env_int(name, 120, 0, 86400), want, raw)
        with mock.patch.dict(os.environ):
            os.environ.pop(name, None)
            self.assertEqual(server._env_int(name, 120, 0, 86400), 120)
        for raw, want in (("0", 1), ("-3", 1), ("1000", 64), ("x", 4), ("7", 7)):
            with mock.patch.dict(os.environ, {"SWARM_TRACER_MAX_RECEIVING": raw}):
                self.assertEqual(server._env_int("SWARM_TRACER_MAX_RECEIVING", 4, 1, 64), want, raw)
        with open(server.__file__, encoding="utf-8") as f:
            src = f.read()
        self.assertIn('BODY_IDLE_S = _env_int("SWARM_TRACER_UPLOAD_IDLE", 120, 0, 86400)', src)        # the constants are read that way
        self.assertIn('MAX_RECEIVING = _env_int("SWARM_TRACER_MAX_RECEIVING", 4, 1, 64)', src)
        self.assertTrue(0 <= server.BODY_IDLE_S <= 86400 and 1 <= server.MAX_RECEIVING <= 64)
        # a value the socket can take: the largest one does not overflow
        s = socket.socket()
        try:
            s.settimeout(86400)
        finally:
            s.close()

    def test_no_more_bodies_are_received_at_once_than_the_cap(self):
        """Before, any number of uploads could be arriving at once, each up to the upload limit on disk. One more than
        MAX_RECEIVING is refused before a folder is made or a byte stored."""
        before = set(os.listdir(server.UPLOAD_DIR))
        full = {os.path.join(self.d, f"up-{i}") for i in range(server.MAX_RECEIVING)}
        with mock.patch.object(server, "RECEIVING", full):
            h = self.fake(10)
            h.upload({"filename": "w.jsonl"})
            (code, out), = h.sent
            self.assertEqual(code, 409)
            self.assertIn(f"receives at most {server.MAX_RECEIVING} at once (SWARM_TRACER_MAX_RECEIVING)", out["error"])
            self.assertIn("Nothing of this one was stored", out["error"])
            h = self.fake(10)
            h.stage({"batch": "captest", "filename": "a.jsonl"})
            self.assertEqual(h.sent[0][0], 409)
            # the refused body is read and dropped before the answer (a sender still sending would see a broken
            # connection, not the sentence), and the connection is closed after it
            for call, q in ((server.Handler.upload, {"filename": "w.jsonl"}), (server.Handler.stage, {"batch": "captest", "filename": "a.jsonl"})):
                body = io.BytesIO(b"x" * 5000)
                h = self.fake(5000, body)
                call(h, q)
                self.assertEqual((h.sent[0][0], body.tell(), h.close_connection), (409, 5000, True))
            self.assertEqual(server.RECEIVING, full)                    # the refusal took no slot and freed none
        self.assertEqual(set(os.listdir(server.UPLOAD_DIR)), before)    # no up- folder, no batch folder
        # staged files being received count too, and one slot below the cap is enough
        with mock.patch.object(server, "STAGING", {object() for _ in range(server.MAX_RECEIVING)}):
            h = self.fake(10)
            h.upload({"filename": "w.jsonl"})
            self.assertEqual(h.sent[0][0], 409)
        with mock.patch.object(server, "MAX_RECEIVING", 2):
            a, b = self.stalled(), self.stalled()
            try:
                for _ in range(100):
                    if len(server.RECEIVING) == 2:
                        break
                    time.sleep(0.05)
                self.assertEqual(len(server.RECEIVING), 2)
                code, out = self.post("/api/upload?filename=third.jsonl&pack=code_traces.json", self.body())
                self.assertEqual(code, 409, out)
                self.assertIn("2 uploads are still arriving", out["error"])
                self.assertEqual(len(server.RECEIVING), 2)
                a.close()
                for _ in range(100):
                    if len(server.RECEIVING) == 1:
                        break
                    time.sleep(0.05)
                code, out = self.post("/api/upload?filename=third.jsonl&pack=code_traces.json", self.body())       # a slot is free again
                self.assertEqual(code, 200, out)
            finally:
                a.close()
                b.close()
        for _ in range(100):
            if not server.RECEIVING:
                break
            time.sleep(0.05)
        self.assertEqual(server.RECEIVING, set())

    def test_every_load_has_its_own_number_and_a_live_reread_keeps_it(self):
        """The app tells "another dataset was loaded" by summary.load_id, not by the file's name: two different files
        both called trace.jsonl are two loads. The number is added by the server's replies only: the summary the
        analyze command writes to a file does not hold it."""
        one = "".join(json.dumps(r) + "\n" for r in rows()).encode()
        two = "".join(json.dumps(r) + "\n" for r in rows()[:3]).encode()
        code, a = self.post("/api/upload?filename=trace.jsonl&pack=code_traces.json", one)
        self.assertEqual(code, 200, a)
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/api/state", timeout=20) as r:
            st = json.loads(r.read())
        code, b = self.post("/api/upload?filename=trace.jsonl&pack=code_traces.json", two)
        self.assertEqual(code, 200, b)
        self.assertEqual((a["summary"]["name"], b["summary"]["name"]), ("trace.jsonl", "trace.jsonl"))
        self.assertIsInstance(a["summary"]["load_id"], int)
        self.assertEqual(st["summary"]["load_id"], a["summary"]["load_id"])           # /api/state says the same number, every time
        self.assertGreater(b["summary"]["load_id"], a["summary"]["load_id"])
        code, c = self.post("/api/upload?filename=trace.jsonl&pack=code_traces.json", two)      # the same bytes again: still another load
        self.assertGreater(c["summary"]["load_id"], b["summary"]["load_id"])
        sess = server.STATE["session"]
        self.assertNotIn("load_id", sess.summary())
        self.assertEqual({k: v for k, v in c["summary"].items() if k != "load_id"}, json.loads(json.dumps(sess.summary(), default=str)))
        self.assertEqual(server.loaded_reply(sess)["summary"]["load_id"], c["summary"]["load_id"])
        # live mode: the first analysis of the watched trace is a new load, its re-reads keep the number
        feed = self.trace(rows()[:2], "feed.jsonl")
        state = {"session": sess, "busy": False, "error": None, "lock": threading.Lock()}
        keep = dict(live.LIVE)
        os.environ["SWARM_TRACER_RULES"] = os.path.join(self.d, "rules.json")
        try:
            live.LIVE.update({"path": feed, "pack": "code_traces.json", "mapping": {}, "interval": 1, "watching": True, "session": None, "sig": None,
                              "pending": None, "loads": 0, "error": None, "note": None, "inc": None, "incremental": None, "reanalyze_s": 0,
                              "reanalyze_auto": False, "pending_records": 0, "records_read": 0, "read_offset": 0, "last_analysis": 0.0,
                              "analysis_s": None, "facts": None, "rules_now": None, "rules_fp": None, "events": [], "seq": 0,
                              "session_at_start": sess, "stop": None, "guard": None})
            self.assertTrue(live.check(state))
            first = state["session"]
            n1 = server.loaded_reply(first)["summary"]["load_id"]
            self.assertGreater(n1, c["summary"]["load_id"])
            with open(feed, "a", encoding="utf-8") as f:
                f.write("".join(json.dumps(r) + "\n" for r in rows()[2:]))
            self.assertTrue(live.check(state))
            self.assertIsNot(state["session"], first)
            self.assertEqual(len(state["session"].events), 4)
            self.assertEqual(server.loaded_reply(state["session"])["summary"]["load_id"], n1)
        finally:
            live.live_stop(state, {}, b"", quiet=True)
            live.LIVE.clear()
            live.LIVE.update(keep)
            os.environ.pop("SWARM_TRACER_RULES", None)

    def test_an_upload_during_an_analysis_is_still_refused(self):
        self.assertTrue(server.STATE["lock"].acquire(blocking=False))
        try:
            code, out = self.post("/api/upload?filename=x.jsonl&pack=code_traces.json", self.body())
            self.assertEqual((code, out["error"]), (409, "An analysis is already running."))
        finally:
            server.STATE["lock"].release()


class EmptyInputTests(Base):
    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            cli.main(list(argv))
        return out.getvalue(), err.getvalue()

    def test_auto_takes_the_general_pack_for_an_empty_input(self):
        p = self.trace([], "empty.jsonl")
        for cmd, made in (("analyze", "summary.json"), ("flow", "flow.json")):
            o = os.path.join(self.d, "out_" + cmd)
            out, err = self.run_cli(cmd, p, "--out", o)                     # --pack auto is the default
            self.assertIn("pack: generic.json (the input has no records", err)
            self.assertTrue(os.path.isfile(os.path.join(o, made)))
        with open(os.path.join(self.d, "out_analyze", "summary.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["records"], 0)
        with open(os.path.join(self.d, "out_flow", "deliveries.csv"), encoding="utf-8") as f:
            self.assertEqual(len(f.read().splitlines()), 1)                # the header only
        # the same outputs as with the pack named
        o2 = os.path.join(self.d, "named")
        self.run_cli("flow", p, "--pack", "generic.json", "--out", o2)
        with open(os.path.join(o2, "flow.json"), encoding="utf-8") as a, open(os.path.join(self.d, "out_flow", "flow.json"), encoding="utf-8") as b:
            self.assertEqual(json.load(a), json.load(b))

    def test_claims_and_sample_take_it_too_and_serve_still_refuses(self):
        """claims and sample share the pack lookup, so they stop refusing as well: the same answer as with the pack
        named. The app's own loader (serve, upload) still refuses a file with no records, in its own words."""
        p = self.trace([], "empty.jsonl")
        report = os.path.join(PKG, "claims", "swarm_traces_report.json")
        got = {}
        for name, extra in (("auto", []), ("named", ["--pack", "generic.json"])):
            o = os.path.join(self.d, "claims_" + name)
            out, err = self.run_cli("claims", p, "--claims", report, "--out", o, *extra)
            self.assertEqual("pack: generic.json (the input has no records" in err, name == "auto")
            with open(os.path.join(o, "claims.json"), encoding="utf-8") as f:
                got[name] = json.load(f)
        self.assertEqual(got["auto"], got["named"])
        self.assertTrue(all(r["records"] == 0 for r in got["auto"]))
        out, err = self.run_cli("sample", p, "--out", os.path.join(self.d, "labels.csv"))
        self.assertIn("pack: generic.json (the input has no records", err)
        with self.assertRaises(ValueError) as c:
            Session().load(p, "auto")
        self.assertIn("the file has no records", str(c.exception))


class OrderClockExportTests(Base):
    def session(self, dated):
        if not dated:
            os.environ["SWARM_TRACER_ORDER_CLOCK"] = "1"
        s = Session()
        s.load(self.trace(rows(dated)), "code_traces.json")
        return s

    def test_exports_say_the_times_are_not_real(self):
        s = self.session(dated=False)
        self.assertTrue(s.order_clock)
        note = reconstruct.ORDER_CLOCK_NOTE
        r = fx_whatif.export(s, "timeline_csv")
        self.assertEqual((r["order_clock"], r["note"]), (True, note))
        head = [ln for ln in r["content"].splitlines() if ln.startswith("#")]
        self.assertTrue(any("TIMES ARE NOT REAL" in ln and "order-only clock" in ln for ln in head))
        body = list(csv.DictReader(ln for ln in r["content"].splitlines() if not ln.startswith("#")))
        self.assertEqual({x["time_source"] for x in body}, {"order_clock"})
        ts = list(csv.DictReader(io.StringIO(fx_whatif.export(s, "timesketch_csv")["content"])))
        self.assertIn("TIMES ARE NOT REAL", ts[0]["message"])
        self.assertEqual({x["timestamp_desc"] for x in ts[1:]}, {"Position in the file (order-only clock, not a real time)"})
        stix = json.loads(fx_whatif.export(s, "stix")["content"])
        (n,) = [o for o in stix["objects"] if o["type"] == "note"]
        self.assertIn(note, n["content"])
        self.assertTrue(n["x_swarm_tracer_custody"]["order_clock"])
        det = json.loads(fx_whatif.export(s, "detections")["content"])["custody"]
        self.assertEqual((det["order_clock"], det["time_note"]), (True, note))
        # the fingerprint names the inputs, the pack and the tool: the clock is told beside it, not folded into it
        os.environ.pop("SWARM_TRACER_ORDER_CLOCK")
        plain = Session()
        plain.load(s.path, "code_traces.json")
        self.assertFalse(plain.order_clock)
        self.assertEqual(fx_whatif.custody(plain)["fingerprint"], fx_whatif.custody(s)["fingerprint"])
        self.assertNotIn("time_note", fx_whatif.custody(plain))
        d = casework.get_case_export({"session": s}, {"format": "json"})["dossier"]
        self.assertEqual((d["order_clock"], d["data_notes"]), (True, [note]))
        page = casework.get_case_export({"session": s}, {"format": "html"})["html"]
        self.assertLess(page.index("How this trace was read"), page.index("Key numbers of the dataset"))
        self.assertNotIn("time (UTC)", page)
        self.assertIn("position in the file (order-only clock, not a real time)", page)
        st = fx_behavior.story(s)
        self.assertEqual((st["order_clock"], st["notes"]), (True, [note]))
        self.assertIn("placed by their position in the file", st["opening"][0])
        self.assertNotIn("are dated", st["opening"][0])
        self.assertIn("> **How this trace was read.** " + note, st["markdown"])
        self.assertNotIn("times are UTC", st["markdown"])
        # one record's own answer (the Inspector, /api/event) and what the assistant is told about it
        self.assertEqual({s.trace(e.id)["time_source"] for e in s.events}, {"order_clock"})
        self.assertIn("(not a real time: the record's position in the file, order-only clock)", ai.event_context(s, "R1"))
        self.assertNotIn("(time field)", ai.event_context(s, "R1"))

    def test_a_dated_trace_exports_as_before(self):
        s = self.session(dated=True)
        self.assertFalse(s.order_clock)
        r = fx_whatif.export(s, "timeline_csv")
        self.assertEqual(sorted(r), ["bytes", "content", "count", "custody", "filename", "mime"])
        self.assertNotIn("NOT REAL", r["content"])
        body = list(csv.DictReader(ln for ln in r["content"].splitlines() if not ln.startswith("#")))
        self.assertEqual({x["time_source"] for x in body}, {"time field"})
        ts = list(csv.DictReader(io.StringIO(fx_whatif.export(s, "timesketch_csv")["content"])))
        self.assertEqual({x["timestamp_desc"] for x in ts[1:]}, {"Record time"})
        self.assertNotIn("order_clock", fx_whatif.custody(s))
        d = casework.get_case_export({"session": s}, {"format": "json"})["dossier"]
        self.assertNotIn("order_clock", d)
        self.assertNotIn("data_notes", d)
        page = casework.get_case_export({"session": s}, {"format": "html"})["html"]
        self.assertNotIn("How this trace was read", page)
        self.assertIn("time (UTC)", page)
        st = fx_behavior.story(s)
        self.assertNotIn("order_clock", st)
        self.assertNotIn("notes", st)
        self.assertIn("actions are dated, from 2026-07-09", st["opening"][0])
        self.assertIn("times are UTC and may be estimated", st["markdown"])
        self.assertNotIn("How this trace was read", st["markdown"])
        self.assertEqual({s.trace(e.id)["time_source"] for e in s.events}, {"time field"})
        self.assertIn("(time field)", ai.event_context(s, "R1"))

    def demo(self, clock):
        """The bundled demo swarm as shipped (its times are estimated from timestamps in the code), or a copy with
        nothing in it to date a record by, read with the order-only clock."""
        src = os.path.join(PKG, "samples", "demo_swarm", "demo_swarm.jsonl")
        if clock:
            os.environ["SWARM_TRACER_ORDER_CLOCK"] = "1"
            dst = os.path.join(self.d, "undated.jsonl")
            self.assertEqual(interact.undated_copy(src, dst), 1462)
            src = dst
        s = Session()
        s.load(src, "auto")
        self.assertEqual(bool(s.order_clock), clock)
        return s

    def test_no_export_gives_a_position_in_the_file_as_a_time(self):
        """Left open by the first round: dead_drops.csv had no mark at all, the story spoke of "dated" actions,
        "UTC" and "2.3 h later", the case file's key numbers said "dated records", and the brief the assistant is
        given named no clock. Checked on the demo swarm without its timestamps (1,462 records, 154 dead drops)."""
        s = self.demo(clock=True)
        note = reconstruct.ORDER_CLOCK_NOTE
        from agenttrace import fx_lineage
        r = fx_lineage.drops_csv(s)
        self.assertEqual(sorted(r), ["csv", "filename", "note", "order_clock", "rows"])
        self.assertEqual((r["order_clock"], r["note"]), (True, note))
        body = list(csv.DictReader(io.StringIO(r["csv"])))
        self.assertEqual(len(body), r["rows"])
        self.assertGreater(len(body), 100)
        self.assertEqual(list(body[0])[-1], "time_source")
        self.assertEqual({x["time_source"] for x in body}, {"order_clock"})       # every line says so, also once cut out of the file
        md = fx_behavior.story(s)["markdown"]
        self.assertIn(note, md)
        md = md.replace(note, "")                           # the note itself names the words that mean nothing here
        self.assertNotIn("UTC", md)
        self.assertEqual(re.findall(r"\bdated\b", md), [])
        self.assertEqual(re.findall(r"\d h (?:later|earlier)", md), [])
        self.assertNotRegex(md, r"\bhours?\b|\bh after\b")
        self.assertIn("later in the file", md)
        self.assertIn("stretch of 60 records in file order", md)
        labels = [k[0] if isinstance(k, (list, tuple)) else k.get("label") for k in casework.key_numbers(s)]
        self.assertIn("records placed by file order (none carries a time)", labels)
        self.assertIn("span (positions in the file, not times)", labels)
        self.assertIn("harmful actions placed by file order", labels)
        self.assertEqual([x for x in labels if re.search(r"\bdated\b", x) or x == "span"], [])
        tr = casework.time_range(s, s.events[0].id)
        self.assertEqual(tr["source"], "order_clock")
        self.assertIn("order-only clock: one minute per record, not a real time", tr["text"])
        self.assertNotIn("UTC", tr["text"])
        self.assertNotIn("time field", tr["text"])
        # pinned items in the case file: no "UTC" beside a position, and the actor's active span says what it is
        actor = next(a for a in s.summary()["actors"] if a.get("first"))["actor"] if s.summary().get("actors") else None
        items = [{"kind": "record", "key": s.events[0].id}] + ([{"kind": "actor", "key": actor}] if actor else [])
        casework.post_case({"session": s}, {}, json.dumps({"items": items}).encode())
        page = casework.get_case_export({"session": s}, {"format": "html"})["html"]
        page = re.sub(r"(exported|opened|pinned|updated|created|added)[^<]{0,40}UTC", "", page)       # this machine's own times are real
        self.assertNotRegex(page, r"2000-01-0\d \d\d:\d\d(:\d\d)? UTC")
        self.assertEqual(re.findall(r"\bdated\b", page), [])
        self.assertIn("ORDER-ONLY CLOCK (read this before using any time below): " + note, ai.brief(s))

    def test_the_html_report_of_the_analyze_command_does_not_say_utc_beside_a_position(self):
        out = os.path.join(self.d, "out")
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertFalse(cli.main(["analyze", self.trace(rows(dated=False)), "--pack", "code_traces.json", "--order-clock", "--out", out]))
        with open(os.path.join(out, "report.html"), encoding="utf-8") as f:
            page = f.read()
        self.assertIn("Times in this report are not real.", page)
        self.assertIn("Span 2000-01-01 00:00 to 2000-01-01 00:03 (positions in the file, not times).", page)
        self.assertNotRegex(page, r"2000-01-01 00:0\d UTC")
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertFalse(cli.main(["analyze", self.trace(rows(dated=True), "dated.jsonl"), "--pack", "code_traces.json", "--out", out + "2"]))
        with open(os.path.join(out + "2", "report.html"), encoding="utf-8") as f:
            page = f.read()
        self.assertIn("Span 2026-07-09 12:00 to 2026-07-09 12:30 UTC.", page)
        self.assertNotIn("positions in the file", page)

    def test_the_same_exports_of_a_trace_with_times_are_unchanged(self):
        s = self.demo(clock=False)
        from agenttrace import fx_lineage
        r = fx_lineage.drops_csv(s)
        self.assertEqual(sorted(r), ["csv", "filename", "rows"])
        self.assertEqual(r["csv"].splitlines()[0], "place,place_type,writer,writes,first_write,first_write_record,status,reader,read_time,"
                                                   "read_record,picked_up_write_record,wait_hours")
        self.assertNotIn("order_clock", r["csv"])
        md = fx_behavior.story(s)["markdown"]
        self.assertIn("948 actions are dated, from 2026-07-03 00:08 to 2026-07-04 11:53 UTC", md)
        self.assertNotRegex(md, r"in the file|file order|position")
        labels = [k[0] if isinstance(k, (list, tuple)) else k.get("label") for k in casework.key_numbers(s)]
        self.assertEqual(labels[:3], ["records", "dated records", "span"])
        self.assertIn("harmful actions dated", labels)
        tr = casework.time_range(s, s.events[0].id)
        self.assertEqual((tr["source"], tr["text"]), ("estimated", "estimated 00:08 (likely 00:04–00:11)"))
        self.assertNotIn("ORDER-ONLY CLOCK", ai.brief(s))
        # the server allowing the clock changes nothing for a trace that has times
        os.environ["SWARM_TRACER_ORDER_CLOCK"] = "1"
        s2 = Session()
        s2.load(s.path, "auto")
        self.assertFalse(s2.order_clock)
        self.assertEqual(fx_behavior.story(s2)["markdown"], md)
        self.assertEqual(fx_lineage.drops_csv(s2), r)

    def test_an_undated_trace_carries_its_note_into_the_case_file_and_the_story(self):
        s = Session()                                           # no order clock: nothing can be ordered, and the exports say why
        s.load(self.trace(rows(dated=False)), "code_traces.json")
        d = casework.get_case_export({"session": s}, {"format": "json"})["dossier"]
        self.assertEqual(d["data_notes"], [reconstruct.UNDATED_NOTE])
        self.assertIn(reconstruct.UNDATED_NOTE.split(",")[0], fx_behavior.story(s)["markdown"])


class AppSourceTests(unittest.TestCase):
    """The app has no JS test runner in the unit suite: its behaviour is checked in a browser by
    `python3 -m agenttrace.tools.interact` (Runner.tester_checks, which needs Chrome). The two one-line fixes are
    pinned here as written; for the rest only what a merge must not lose is checked, loosely."""
    def read(self, *parts):
        with open(os.path.join(APP, *parts), encoding="utf-8") as f:
            return f.read()

    def test_a_delayed_redraw_checks_that_its_view_is_still_there(self):
        core = self.read("core.js")
        fn = core[core.index("function onResize("):core.index("// ------", core.index("function onResize("))]
        self.assertRegex(fn, r"setTimeout\(\(\) => \{ if \(host\.isConnected\) draw\(\); \}, 120\)")
        self.assertNotIn("setTimeout(draw, 120)", fn)

    def test_a_dataset_change_drops_the_inspector_answer_still_on_its_way(self):
        core = self.read("core.js")
        fn = core[core.index("function setSummary("):core.index("// one search box")]
        self.assertRegex(fn, r"INS\.seq = \(INS\.seq \|\| 0\) \+ 1;")

    def test_forensics_filters_have_a_listener_for_another_dataset(self):
        js = self.read("views", "fx_lineage.js")
        for state in ("CR", "C2", "DR"):
            self.assertRegex(js, r'addEventListener\("datasetchange",[^\n]*\b%s\b' % state, state)

    def test_a_unit_in_the_address_is_taken_out_once_applied(self):
        core = self.read("core.js")
        self.assertIn("function takeUnitLink()", core)
        self.assertGreaterEqual(len(re.findall(r"takeUnitLink\(\);", core)), 2)   # a fresh load of the link, and a change of the address

    def test_the_reading_notes_are_shown_open_where_times_are_drawn(self):
        core = self.read("core.js")
        self.assertIn("function dataNotes(", core)
        ov, tl = self.read("views", "overview.js"), self.read("views", "timeline.js")
        self.assertIn("dataNotes(s)", ov[:ov.index("How the data was read")])        # above the collapsed block, not only in it
        self.assertIn("dataNotes(s)", tl)
        self.assertNotIn("(estimated times, UTC)", tl)                              # the captions go through timesWord()
        self.assertIn(".datanote", self.read("app.css"))
        self.assertIn("position in the file (order-only clock)", core)              # the Inspector's line for one record

    def test_another_dataset_is_told_by_the_load_number(self):
        """Two files of one name are two datasets (every staged world is trace.jsonl). The browser check is
        tools.interact.state_checks; the server side is UploadTests.test_every_load_has_its_own_number..."""
        core = self.read("core.js")
        fn = core[core.index("function setSummary("):core.index("// one search box")]
        self.assertRegex(fn, r"S\.summary\.name !== s\.name \|\| \(S\.summary\.load_id \?\? null\) !== \(s\.load_id \?\? null\)")
        self.assertNotRegex(fn, r"changed = !!S\.summary && S\.summary\.name !== s\.name;")
        self.assertIn("load_id", core[core.index("function watchDataset("):core.index("function watchDataset(") + 1500])
        with open(interact.__file__, encoding="utf-8") as f:
            src = f.read()
        self.assertIn("def state_checks(", src)
        self.assertIn("results.append(state_checks(", src)                          # and a quick run includes it
        self.assertNotIn("pack_save", src[src.index("def state_checks("):src.index("def totals(")])

    def test_the_top_bar_wraps_its_marks_instead_of_widening_the_page(self):
        css = self.read("app.css")
        self.assertIn("grid-template-columns:minmax(0,1fr)", css)                  # the page's one column cannot grow past the window
        self.assertRegex(css, r"\.ribbon\.marked\{flex-wrap:wrap")
        self.assertRegex(css, r"\.ribbon\.marked>\.rbnote,\.ribbon\.marked>\.rbcover\{order:20")
        core = self.read("core.js")
        ribbon = core[core.index("function drawRibbon("):core.index("function status(")]
        self.assertRegex(ribbon, r'classList\.toggle\("marked", !!\(notes \|\| cover\)\)')
        self.assertEqual(interact.WINDOWS, ((1280, 800), (390, 844)))

    def test_no_view_says_utc_beside_a_time_of_the_trace_under_the_order_clock(self):
        """Every tab gets the line above its pane (drawClockStrip), and the word after a time of the trace comes from
        utcWord(). What may still say UTC outright: times of this machine (a file loaded, an item pinned, a report
        made, a live event seen) and comments."""
        core = self.read("core.js")
        self.assertIn("const utcWord = () => (orderClock() ?", core)
        self.assertIn("function drawClockStrip()", core)
        self.assertRegex(core[core.index("function render("):core.index("function render(") + 2500], r"drawClockStrip\(\)")
        self.assertIn(".clockstrip", self.read("app.css"))
        allowed = {"casework.js": 1, "fx_validation.js": 1, "fx_whatif.js": 4, "live.js": 2, "overview.js": 1}
        left = {}
        for path in sorted(glob.glob(os.path.join(APP, "views", "*.js"))):
            for ln in open(path, encoding="utf-8").read().splitlines():
                if "UTC" in ln and not re.search(r"getUTC|setUTC|Date\.UTC|toUTCString|utcWord\(\)|orderClock\(\)|timesWord\(|order_clock", ln):
                    left[os.path.basename(path)] = left.get(os.path.basename(path), 0) + 1
        self.assertEqual(left, allowed, "a view writes UTC without asking orderClock(): use utcWord() beside a time of the trace")
        early = self.read("views", "early.js")
        self.assertRegex(early, r"orderClock\(\) \?[^\n]*Times are UTC")              # the false sentence is not shown for such a trace
        ev = self.read("views", "events.js")
        self.assertIn("position_in_file_not_a_time", ev)
        self.assertIn("time_utc", ev)                                               # the header of a trace with times, as before

    def test_the_timeline_caption_of_a_trace_with_times_is_the_earlier_one(self):
        tl = self.read("views", "timeline.js")
        self.assertIn('"UTC (estimated times)"', tl)
        self.assertRegex(tl, r'orderClock\(\) \? `\(\$\{timesWord\(\)\}\)` : "UTC \(estimated times\)"')

    def test_the_note_in_the_top_bar_is_not_one_of_the_counted_items(self):
        """The top bar's counted items carry the class rb; the two the Count-by check of tools/interact.py reads
        (units, messages) also rbkey, and it reads them by that class. The note's own class must not be rb: a tool
        that still reads "#ribbon .rb" by position would read every count one place off."""
        core = self.read("core.js")
        ribbon = core[core.index("function drawRibbon("):core.index("function status(")]
        self.assertIn("data-gonotes", ribbon)
        self.assertRegex(ribbon, r'<span class="rbnote">')
        self.assertNotRegex(ribbon, r'class="rb rbnote"|class="rbnote rb"')
        with open(interact.__file__, encoding="utf-8") as f:
            src = f.read()
        self.assertIn("'#ribbon .rb.rbkey'", src)
        self.assertRegex(ribbon, r'i === 2 \|\| i === 4 \? " rbkey"')                 # units and messages, with or without the clock item
        self.assertIn("def tester_checks(self):", src)
        self.assertIn("r.tester_checks", src)                                       # and it is run with the scripted checks


if __name__ == "__main__":
    unittest.main()
