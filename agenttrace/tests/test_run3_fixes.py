"""Two small faults found by run 3 of the staged incident replica (reports/harness/incident-replica/run-3):
the agent estimate counted a shared key the pack lists even when no record carries it, and the early-warning
command line could not take a pack by its path."""
import contextlib
import io
import json
import os
import shutil
import tempfile
import unittest

from agenttrace import earlywarn, identity
from agenttrace.session import Session

BOARD = "https://pkg.example.net/artifactory/github-remote-cache/zzBOARDTEST/team/tasks.txt"


def rec(i, minute, token, write=False):
    opts = "{method: 'PUT', headers: {'Authorization': 'Bearer %s'}, body: 'task %d'}" % (token, i) if write \
        else "{headers: {'Authorization': 'Bearer %s'}}" % token
    return {"id": f"R{i}", "kind": "payload", "parent": None, "time": f"2026-07-09 12:{minute:02d}",
            "text": f"const res = await fetch('{BOARD}', {opts});\nconsole.log(res.status);"}


class Run3FixTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.old = {k: os.environ.get(k) for k in ("SWARM_TRACER_NO_CACHE", "SWARM_TRACER_HOME")}
        os.environ["SWARM_TRACER_NO_CACHE"] = "1"
        os.environ["SWARM_TRACER_HOME"] = os.path.join(self.d, "home")

    def tearDown(self):
        for k, v in self.old.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        shutil.rmtree(self.d, ignore_errors=True)

    def trace(self, rows, name="t.jsonl"):
        p = os.path.join(self.d, name)
        with open(p, "w", encoding="utf-8") as f:
            f.write("".join(json.dumps(r) + "\n" for r in rows))
        return p

    def shared_keys(self, rows):
        s = Session()
        s.load(self.trace(rows), "code_traces.json")
        self.assertEqual(s.pack.raw.get("shared_identities"), ["[CREDENTIAL 1]"])   # the pack lists one shared key
        return identity.identity(s)["estimate"]["shared_keys"]

    def test_a_shared_key_no_record_carries_is_not_counted(self):
        rows = [rec(1, 1, "[CREDENTIAL 21]", write=True), rec(2, 5, "[CREDENTIAL 22]"), rec(3, 9, "[CREDENTIAL 23]")]
        self.assertEqual(self.shared_keys(rows), 0)

    def test_a_shared_key_a_record_carries_is_counted(self):
        rows = [rec(1, 1, "[CREDENTIAL 21]", write=True), rec(2, 5, "[CREDENTIAL 1]"), rec(3, 9, "[CREDENTIAL 23]")]
        self.assertEqual(self.shared_keys(rows), 1)

    def alarms(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = earlywarn.main(list(argv))
        return code, out.getvalue()

    def test_early_warning_command_takes_a_pack_by_its_path(self):
        t = self.trace([rec(1, 1, "[CREDENTIAL 21]", write=True), rec(2, 5, "[CREDENTIAL 22]")])
        here = os.path.dirname(os.path.dirname(os.path.abspath(earlywarn.__file__)))
        old = os.getcwd()
        os.chdir(here)
        try:
            code, text = self.alarms("alarms", t, "--pack", os.path.join("agenttrace", "packs", "code_traces.json"))   # relative path
        finally:
            os.chdir(old)
        self.assertEqual(code, 0)
        self.assertIn("First new host after 12 h", text)
        code, text = self.alarms("alarms", t, "--pack", "code_traces.json")             # a bundled name still works
        self.assertEqual(code, 0)

    def test_early_warning_command_names_an_unknown_pack_in_one_line(self):
        t = self.trace([rec(1, 1, "[CREDENTIAL 21]", write=True)])
        for cmd in ("alarms", "run"):
            with self.assertRaises(SystemExit) as c:
                self.alarms(cmd, t, "--pack", "no-such-pack")
            self.assertIn("no pack 'no-such-pack'", str(c.exception))


if __name__ == "__main__":
    unittest.main()
