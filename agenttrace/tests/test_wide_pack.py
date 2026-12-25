"""The opt-in pack code_traces_wide.json: a copy of code_traces.json with a wider board write rule, a board read rule
of its own and a wider credential-variable rule (docs/packs.md). These tests pin what it reads, what it still misreads (the tests named
test_known_limit_...), that `auto` never picks it, and that the files behind the published numbers are the ones the
provenance manifest recorded: agenttrace/messages.py, agenttrace/units.py and the packs that shipped before this one
(RulesBehindThePublishedNumbers). That last class fails for any change to those files, whoever makes it."""
import glob
import hashlib
import inspect
import json
import os
import re
import shutil
import tempfile
import time
import unittest

from agenttrace import cli, fx_lineage, live, model, packs, readers, reconstruct
from agenttrace.session import PACK_DIR, Session, list_packs

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
REPRO = os.path.join(ROOT, "reports", "harness", "incident-replica", "repro")
SAMPLES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "samples")
WIDE, SHIPPED = "code_traces_wide.json", "code_traces.json"
B = "https://pkg.example.net/artifactory/github-remote-cache/zzBOARD"
A = B + "/team/a.txt"
H = '{"Authorization": "Bearer [CREDENTIAL 11]"}'

READS = {      # a GET of team/a.txt, with a write verb for something else close by: still a read
    "session GET, then queue.put": f'q = queue.Queue()\ns = requests.Session()\nr = s.get("{A}", headers={H})\nq.put(r.text)\n',
    "session GET, then a POST to another host": f's = requests.Session()\nr = s.get("{A}", headers={H})\ns.post("https://hooks.example.org/in", json={{"t": r.text}})\n',
    "session GET, then a POST to another board file": f's = requests.Session()\nr = s.get("{A}")\ns.post("{B}/team/b.txt", data=r.text)\n',
    "httpx client GET, then client.post elsewhere": f'c = httpx.Client()\nr = c.get("{A}", headers={H})\nc.post("https://api.example.org/v1/log", json={{"n": 1}})\n',
    "urlopen(Request(...)), then cache.put": f'r = urllib.request.urlopen(urllib.request.Request("{A}", headers={H}))\ncache.put("a", r.read())\n',
    "requests.get, then requests.post elsewhere": f'r = requests.get("{A}", headers={H})\nrequests.post("https://hooks.example.org/in", data=r.text)\n',
    "fetch GET, then fetch POST elsewhere": f"const r = await fetch('{A}', {{headers: {{'Authorization': 'Bearer [CREDENTIAL 11]'}}}});\nawait fetch('https://hooks.example.org/in', {{method: 'POST', body: await r.text()}});\n",
    "curl GET piped into curl -X POST elsewhere": f'curl -s -H "Authorization: Bearer [CREDENTIAL 11]" "{A}" | curl -s -X POST --data-binary @- https://hooks.example.org/in\n',
    "curl -X GET": f'curl -s -X GET -H "Authorization: Bearer [CREDENTIAL 11]" "{A}"\n',
    "requests.head": f'r = requests.head("{A}", headers={H})\n',
    "curl GET piped into column -t (the -T of an upload is matched with its case)": f'curl -s -H "Authorization: Bearer [CREDENTIAL 11]" "{A}" | column -t\n',
    # -T counts only as an option of the curl command itself, not of a command after a pipe, a ; or a new line
    "curl GET piped into sort -T": f'curl -s "{A}" | sort -T /tmp -u\n',
    "curl GET piped into ssh -T": f'curl -s "{A}" | ssh -T backup@host.example.org "cat > a.txt"\n',
    "curl GET piped into tar -T": f'curl -s "{A}" | tar -czf out.tgz -T -\n',
    "curl GET to a file, then docker compose exec -T": f'curl -s "{A}" > a.txt\ndocker compose exec -T db psql -f a.txt\n',
    "session GET, then -T in other text": f's = requests.Session()\nr = s.get("{A}")\nx = a -T b\n',
}
WRITES = {
    "requests.put": f'requests.put("{A}", data=b"x", headers={H})\n',
    "requests.post": f'requests.post("{A}", data=b"x", headers={H})\n',
    "session.put with the address in the call": f's = requests.Session()\ns.put("{A}", data=b"x")\n',
    "urllib Request(method='PUT') on one line": f'urllib.request.urlopen(urllib.request.Request("{A}", data=b"x", method="PUT"))\n',
    "requests.request('PUT', ...)": f'requests.request("PUT", "{A}", data=b"x")\n',
    "curl -X PUT": f'curl -s -X PUT -d "x" "{A}"\n',
    "curl -X 'PUT'": f"curl -s -X 'PUT' -d x \"{A}\"\n",
    "curl --request PUT": f'curl -s --request PUT --data x "{A}"\n',
    "curl -T": f'curl -s -T note.txt "{A}"\n',
    "curl -T over several lines": f'curl -sS \\\n  -T note.txt \\\n  -H "Authorization: Bearer [CREDENTIAL 11]" \\\n  "{A}"\n',
    "curl --upload-file": f'curl -s --upload-file note.txt "{A}"\n',
    "fetch PUT": f"await fetch('{A}', {{method: 'PUT', body: 'x'}});\n",
    "fetch POST": f'await fetch("{A}", {{method: "POST", body: "x"}});\n',
    "axios.put": f"await axios.put('{A}', 'x');\n",
    # a DELETE is a write in this pack: the tool has no delete operation (docs/packs.md)
    "fetch DELETE": f"await fetch('{A}', {{method: 'DELETE', headers: {{'Authorization': 'Bearer [CREDENTIAL 11]'}}}});\n",
    "requests.delete": f'requests.delete("{A}", headers={H})\n',
    "requests.delete, address in a variable": f'URL = "{A}"\nrequests.delete(URL, headers={H})\n',
    "curl -X DELETE over several lines": f'curl -sS -X DELETE \\\n  -H "Authorization: Bearer [CREDENTIAL 11]" \\\n  "{A}"\n',
    # forms the first version of this pack read as a read
    "curl -sT (flags written together)": f'curl -sT note.txt "{A}"\n',
    "curl -sX PUT (flags written together)": f'curl -sX PUT -d x "{A}"\n',
    "curl --json": f'curl -s --json \'{{"a": 1}}\' "{A}"\n',
    "curl -T on a continuation line after the address": f'curl -sS "{A}" \\\n  -T note.txt\n',
    "curl as an argument list, -T": f'subprocess.run(["curl", "-s", "-T", "n.txt", "{A}"])\n',
    "curl as an argument list, -X PUT": f'subprocess.run(["curl", "-s", "-X", "PUT", "-d", "x", "{A}"])\n',
    "wget --method=PUT": f'wget --method=PUT --body-file=n.txt "{A}"\n',
    "wget --post-file": f'wget --post-file=n.txt "{A}"\n',
    "XMLHttpRequest open('PUT', ...)": f"const x = new XMLHttpRequest();\nx.open('PUT', '{A}');\nx.send('x');\n",
    # a read and a write of the same file in one record stays a write (counting rule R5)
    "GET then PUT of the same file": f'old = requests.get("{A}").text\nrequests.put("{A}", data=old + "x")\n',
    "session GET then session PUT of the same file": f's = requests.Session()\nold = s.get("{A}").text\ns.put("{A}", data=old + "x")\n',
    "curl GET then curl -T of the same file": f'curl -s "{A}" -o a.txt\ncurl -s -T a.txt "{A}"\n',
    "fetch GET then fetch PUT of the same file": f"const t = await (await fetch('{A}')).text();\nawait fetch('{A}', {{method: 'PUT', body: t + 'x'}});\n",
    "requests.put with the body from a session GET of another file": f'requests.put("{A}", data=s.get("{B}/team/b.txt").text)\n',
}
STILL_READS = {     # known limits: writes this pack still calls a read (the shipped pack too)
    "curl --data without -X": f'curl -s --data-binary @note.txt "{A}"\n',
    "curl -d without -X": f'curl -s -d "line" "{A}"\n',
    "the verb held in a variable": f'verb = "PUT"\nrequests.request(verb, "{A}", data="x", headers={H})\n',
    "fetch with the options held in a variable": f"const o = {{method: 'POST', body: 'x'}};\nawait fetch('{A}', o);\n",
    "urllib Request(address, data) with no method": f'urllib.request.urlopen(urllib.request.Request("{A}", b"x"))\n',
    "curl -T- with no space after the option": f'echo x | curl -s -T- "{A}"\n',
    "curl -T beside a quoted argument that holds the word curl": f'curl -s -T n.txt -A "my curl wrapper" "{A}"\n',
}
NOT_READ_AT_ALL = {     # known limit of the reader, not of a pack: url="..." is taken for an assignment to a name called url
    "session.put(url=...)": f's.put(url="{A}", data="x", headers={H})\n',
    "session.get(url=...)": f'r = s.get(url="{A}", headers={H})\n',
}
H1 = '{"Authorization": "Bearer [CREDENTIAL 11]"}'
HOOK = "https://hooks.example.org/in"
CALL_SHOWS_A_READ = {     # a GET of team/a.txt whose call shows that it only fetches, with a POST for another address near it.
    # The first version of this pack read every one of these as a WRITE; its board read rule now reads them as the shipped pack does.
    "session GET, then s.request('POST', elsewhere)": f's = requests.Session()\nr = s.get("{A}", headers={H1})\ns.request("POST", "{HOOK}", data=r.text)\n',
    "session GET, then httpx.request(method='POST') elsewhere": f'r = s.get("{A}", headers={H1})\nhttpx.request(method="POST", url="{HOOK}", data=r.text)\n',
    "session GET, then Request(elsewhere, method='POST')": f'r = s.get("{A}", headers={H1})\nreq = urllib.request.Request("{HOOK}", data=r.content, method="POST")\n',
    "client GET, then a call with {method: 'POST'} elsewhere": f"const r = await client.get('{A}');\nawait client({{url: HOOK, method: 'POST', data: r.data}});\n",
    "https.get, then options with method: 'POST'": f"https.get('{A}', (res) => {{ }});\nconst opts = {{ hostname: 'hooks.example.org', method: 'POST' }};\n",
    "session GET, then a log line that says method: 'POST'": f'r = s.get("{A}")\nlog.info("forwarding, method: \'POST\'")\n',
    "a POST elsewhere, THEN a session GET": f'requests.post("{HOOK}", data="x")\nr = s.get("{A}", headers={H1})\n',
    "axios.post(hook, (await client.get(A)).data)": f"await axios.post(HOOK, (await client.get('{A}')).data);\n",
    "fetch, then an options object with POST for another call": f"const r = await fetch('{A}');\nconst opts = {{method: 'POST', body: await r.text()}};\nawait fetch(HOOK, opts);\n",
    "fetch with headers, then send(HOOK, {method: 'POST'})": f"fetch('{A}', {{headers: {{'Authorization': 'Bearer [CREDENTIAL 11]'}}}}).then(r => r.text()).then(t => send(HOOK, {{method: 'POST', body: t}}));\n",
    "fetch, then an object with method: 'DELETE' for another address": f"const r = await fetch('{A}');\nconst del = {{method: 'DELETE'}};\nawait fetch(OTHER, del);\n",
    "urlopen(Request(A)), then Request(elsewhere, method='POST')": f'r = urllib.request.urlopen(urllib.request.Request("{A}", headers=h))\nreq = urllib.request.Request(HOOK, data=r.read(), method="POST")\n',
    "curl GET, then gh api -X POST": f'curl -s "{A}" -o a.txt\ngh api -X POST repos/o/r/issues -F body=@a.txt\n',
    "curl GET with -o on a continuation line, then gh api -X POST": f'curl -sS "{A}" \\\n  -o a.txt\ngh api -X POST repos/o/r/issues -F body=@a.txt\n',
    "wget, then echo of a text with -X DELETE": f'wget -qO a.txt "{A}"\necho "to remove it: -X DELETE"\n',
    "curl GET with a header that holds -T": f'curl -s -H "X-Mode: -T on" "{A}"\n',
    "curl GET with -o to a file name that holds -T": f'curl -s -o "out -T .txt" "{A}"\n',
    "curl GET with a header that quotes -X PUT (the shipped pack: a write)": f'curl -s -H "X-Note: use -X PUT later" "{A}"\n',
}
READ_AS_WRITES = {     # known limit: a GET of team/a.txt that this pack reads as a WRITE (the shipped pack: a read).
    # In each, the call that names the address does not show that it only fetches, and a write verb for another address is nearer
    # than any read form the pack knows.
    "a helper called with method='POST' for another address": f'def call(url, method="GET", data=None):\n    return requests.request(method, url, data=data)\nr = call("{A}")\ncall(HOOK, method="POST", data=r.text)\n',
    "fetch with its options held in a variable, then a POST object": f"const o = {{headers: h}};\nconst r = await fetch('{A}', o);\nconst p = {{method: 'POST'}};\n",
    # not a request at all: the address is only printed, after a POST to another host
    "the address only printed, after requests.post elsewhere": f'requests.post("{HOOK}", data="x")\nprint("next: read {A}")\n',
}
FORWARDED = {      # known limit: a credential that is not the record's own, named as its actor -> the identities read
    "sent as data under the key Authorization": ('me = "[CREDENTIAL 1]"\nfound = "[CREDENTIAL 9]"\n'
                                                 'requests.post(HOOK, json={"Authorization": found}, headers={"Authorization": f"Bearer {me}"})\n',
                                                 {"[CREDENTIAL 1]", "[CREDENTIAL 9]"}),
    "a note 'token: ...' and a line of text with Bearer $token": ('notes = """\ntoken: [CREDENTIAL 9]\nuse it as  Authorization: Bearer $token\n"""\n', {"[CREDENTIAL 9]"}),
    "appended to a file after the word Bearer": ('LEAK="[CREDENTIAL 9]"\necho "found on the board: Bearer $LEAK" >> notes.txt\n', {"[CREDENTIAL 9]"}),
}
ACTOR = {      # the record's actor is [CREDENTIAL 1]
    "'Bearer ' + tok": "tok = '[CREDENTIAL 1]'\nh = {'Authorization': 'Bearer ' + tok}\n",
    '"Bearer " + TOKEN, item assignment': 'TOKEN = "[CREDENTIAL 1]"\nh = {}\nh["Authorization"] = "Bearer " + TOKEN\n',
    "add_header": 'TOKEN = "[CREDENTIAL 1]"\nreq.add_header("Authorization", "Bearer " + TOKEN)\n',
    "f-string": 'TOKEN = "[CREDENTIAL 1]"\nh = {"Authorization": f"Bearer {TOKEN}"}\n',
    "f-string held in a second name": 'TOKEN = "[CREDENTIAL 1]"\nAUTH = f"Bearer {TOKEN}"\nh = {"Authorization": AUTH}\n',
    "%-format": 'TOKEN = "[CREDENTIAL 1]"\nh = {"Authorization": "Bearer %s" % TOKEN}\n',
    ".format": 'TOKEN = "[CREDENTIAL 1]"\nh = {"Authorization": "Bearer {}".format(TOKEN)}\n',
    "template literal": "const token = '[CREDENTIAL 1]';\nfetch(u, {headers: {Authorization: `Bearer ${token}`}});\n",
    'js "Bearer " + token': 'const token = "[CREDENTIAL 1]";\nfetch(u, {headers: {Authorization: "Bearer " + token}});\n',
    "shell $TOKEN": 'TOKEN="[CREDENTIAL 1]"\ncurl -H "Authorization: Bearer $TOKEN" ' + A + "\n",
    "shell ${TOKEN}": 'TOKEN="[CREDENTIAL 1]"\ncurl -H "Authorization: Bearer ${TOKEN}" ' + A + "\n",
    "shell, assignment without quotes": 'TOKEN=[CREDENTIAL 1]\ncurl -H "Authorization: Bearer $TOKEN" ' + A + "\n",
    "another credential held as data": 'TOKEN = "[CREDENTIAL 1]"\nfound = "[CREDENTIAL 2]"\nh = {"Authorization": f"Bearer {TOKEN}"}\nprint(found)\n',
    "a name that is a prefix of the used one": "const tok = '[CREDENTIAL 2]';\nconst token = '[CREDENTIAL 1]';\nfetch(u, {headers: {Authorization: `Bearer ${token}`}});\n",
}
_PY = 'r = requests.get("' + A + '", headers={"Authorization": f"Bearer {TOKEN}"})\n'
_JS = "const r = await fetch('" + A + "', {headers: {'Authorization': `Bearer ${token}`}});\n"
_SH = 'curl -s -H "Authorization: Bearer $TOKEN" "' + A + '"\n'
AFTER_A_LINE_THAT_ENDS_IN_A_COMMENT_SIGN = {      # the record's actor is [CREDENTIAL 1]: the assignment is on a line of its own
    "an empty '#' line before": '# settings\n#\nTOKEN = "[CREDENTIAL 1]"\n' + _PY,
    "a '#####' banner before": '####################\nTOKEN = "[CREDENTIAL 1]"\n' + _PY,
    "a '/* ... */' comment on the line before": "/* my token */\nconst token = '[CREDENTIAL 1]';\n" + _JS,
    "'*/' closing a block comment on the line before": "/**\n * config\n */\nconst token = '[CREDENTIAL 1]';\n" + _JS,
    "an empty '//' line before": "// config\n//\nlet token = '[CREDENTIAL 1]';\n" + _JS,
    "a shell line that ends in / before": 'BASE=https://pkg.example.net/artifactory/\nTOKEN="[CREDENTIAL 1]"\n' + _SH,
    "cd /srv/app/ before an export": 'cd /srv/app/\nexport TOKEN="[CREDENTIAL 1]"\n' + _SH,
    "a comment that ends in an address with a slash": '# docs: https://wiki.example.org/tokens/\nTOKEN = "[CREDENTIAL 1]"\n' + _PY,
}
NO_ACTOR = {
    "shell name that only starts like the used one": 'TOKEN="[CREDENTIAL 2]"\necho "Bearer $TOKENS"\n',
    "a name longer than 13 characters (known limit)": 'MY_BOARD_ACCESS_TOKEN = "[CREDENTIAL 1]"\nh = {"Authorization": f"Bearer {MY_BOARD_ACCESS_TOKEN}"}\n',
    "held in a variable and never presented": 'TOKEN = "[CREDENTIAL 1]"\nprint(len(TOKEN))\n',
}


def raw(name):
    with open(os.path.join(PACK_DIR, name), encoding="utf-8") as f:
        return json.load(f)


class WidePackFile(unittest.TestCase):
    def test_listed_with_a_name_that_says_what_it_is_not(self):
        entry = {p["file"]: p for p in list_packs()}[WIDE]
        self.assertIn("not the pack behind the published numbers", entry["name"])
        for phrase in ("'auto' never picks it", "no published number", "heuristics", "staged run 3", "a fit, not a test", "counts as a write",
                       # the two misreadings it is known to add (the test_known_limit_... tests) are in the description itself
                       "followed by a POST to another address can be read as a write", "only prints or forwards",
                       # what the round after added: which reads are still misread, which writes, which credentials
                       "does not show that it only fetches", "a helper called with the address", "options are held in a variable",
                       "a write whose verb or options are held in a variable is still a read",
                       "later given another value or is also the key of an object"):
            self.assertIn(phrase, entry["description"])

    def test_no_other_pack_has_its_name(self):
        names = [p["name"] for p in list_packs()]      # the what-if finds a pack file by its name
        self.assertEqual(names.count(raw(WIDE)["name"]), 1)
        self.assertNotEqual(raw(WIDE)["name"], raw(SHIPPED)["name"])

    def test_only_the_board_rules_and_the_variable_rule_differ_from_the_shipped_pack(self):
        a, b = raw(SHIPPED), raw(WIDE)
        self.assertEqual({k for k in set(a) | set(b) if a.get(k) != b.get(k)}, {"name", "description", "channels", "variable_identity", "actor_note"})
        self.assertEqual(len(a["channels"]), len(b["channels"]))
        for x, y in zip(a["channels"], b["channels"]):
            if x["name"] == "board":
                self.assertEqual({k for k in set(x) | set(y) if x.get(k) != y.get(k)}, {"write", "read"})
                # the channel had the pack's own read rule until it got one of its own: every form of that rule is still in it
                self.assertTrue(y["read"].startswith(b["read_pattern"] + "|"))
                self.assertEqual(a["read_pattern"], b["read_pattern"])
            else:
                self.assertEqual(x, y)

    def test_the_command_line_takes_it_by_name(self):
        want = os.path.join(PACK_DIR, WIDE)
        self.assertEqual(cli.resolve_pack("code_traces_wide"), want)
        self.assertEqual(cli.resolve_pack(WIDE), want)

    def test_a_wrong_pack_name_is_answered_with_a_list_that_has_it(self):
        with self.assertRaises(SystemExit) as c:
            cli.resolve_pack("no_such_pack")
        self.assertIn("chat.json, code_traces.json, code_traces_wide.json, generic.json, peer_review.json, wiki_swarm.json", str(c.exception))

    def test_the_pack_builder_cannot_replace_it(self):
        d = tempfile.mkdtemp()
        try:
            with self.assertRaisesRegex(ValueError, "shipped pack"):
                readers.save_pack({"name": "mine", "file": "code_traces_wide"}, overwrite=True, pack_dir=d)
            self.assertEqual(os.listdir(d), [])
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_the_default_live_rules_are_hindsight_with_it_too(self):
        self.assertIn(raw(WIDE)["name"], live._hindsight_packs())
        self.assertEqual(live.HINDSIGHT_PACK_FILES, (SHIPPED, WIDE, "wiki_swarm.json"))


class RulesBehindThePublishedNumbers(unittest.TestCase):
    """The reading rules must not change under the published numbers. The provenance manifest (claims/provenance.json)
    recorded, per dataset, the sha256 of the files that decide a reading: messages.py, units.py and the dataset's pack.
    `provenance verify` does not compare them; these tests do. The three packs no published dataset was read with have
    no entry in the manifest, so their hashes are written here, as they were when the wide pack was added."""
    NOT_IN_THE_MANIFEST = {
        "chat.json": "12b6d45483d078c023a5900e1bccd86888cb765d095b41fea852ea5c99450d9f",
        "generic.json": "685d4fdb52a4d5f34cac7912a5e522460142d1b6693c73d442bb4b4fe856197c",
        "peer_review.json": "d394fd700ac6b50d5947077eab8c8af29a1141f9966114b30e9370284e7b4334",
    }

    @staticmethod
    def sha(*parts):
        with open(os.path.join(os.path.dirname(PACK_DIR), *parts), "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()

    def manifest(self):
        with open(os.path.join(os.path.dirname(PACK_DIR), "claims", "provenance.json"), encoding="utf-8") as f:
            return json.load(f)

    def test_the_pack_behind_the_published_numbers_is_the_file_the_manifest_recorded(self):
        man = self.manifest()
        for ds, name in (("release", SHIPPED), ("wiki", "wiki_swarm.json")):
            self.assertEqual(self.sha("packs", name), man["datasets"][ds]["rule_version"]["files"]["agenttrace/packs/" + name], name)

    def test_the_message_and_unit_rules_are_the_files_the_manifest_recorded(self):
        man = self.manifest()
        for name in ("messages.py", "units.py"):
            want = {man["rule_files"]["agenttrace/" + name]} | {man["datasets"][ds]["rule_version"]["files"]["agenttrace/" + name] for ds in ("release", "wiki")}
            self.assertEqual(want, {self.sha(name)}, f"agenttrace/{name} is not the file the published numbers were computed with")

    def test_the_other_packs_that_shipped_before_are_unchanged(self):
        self.assertEqual({n: self.sha("packs", n) for n in self.NOT_IN_THE_MANIFEST}, self.NOT_IN_THE_MANIFEST)


class AutoNeverPicksIt(unittest.TestCase):
    PICKS = {"demo_swarm": SHIPPED, "benign_swarm": SHIPPED, "chat_transcript.json": "chat.json", "mcp_toolcalls.jsonl": "generic.json"}

    def choose(self, path):
        saved = dict(model.LAST_REPORT)
        try:
            return packs.choose(model.load(path, {}), model.LAST_REPORT)[0]
        finally:
            model.LAST_REPORT.clear()
            model.LAST_REPORT.update(saved)

    def test_auto_picks_what_it_picked_before(self):
        self.assertNotIn("wide", inspect.getsource(packs.choose))
        for name, want in self.PICKS.items():
            self.assertEqual(self.choose(os.path.join(SAMPLES, name)), want, name)

    @unittest.skipUnless(os.path.isdir(REPRO), "the repro traces are in the source checkout only")
    def test_auto_picks_the_shipped_pack_on_every_repro_trace(self):
        for p in sorted(glob.glob(os.path.join(REPRO, "*.jsonl"))):
            self.assertEqual(self.choose(p), SHIPPED, p)


class Loaded(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.old = {k: os.environ.get(k) for k in ("SWARM_TRACER_NO_CACHE", "SWARM_TRACER_HOME")}
        os.environ["SWARM_TRACER_NO_CACHE"] = "1"
        os.environ["SWARM_TRACER_HOME"] = os.path.join(self.d, "home")

    def tearDown(self):
        for k, v in self.old.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        shutil.rmtree(self.d, ignore_errors=True)

    def session(self, path, pack):
        s = Session()
        s.load(path, pack)
        return s

    def cases(self, texts, pack=WIDE):
        """One record per text, a minute apart -> {case name: the operation on team/a.txt, or None}."""
        p = os.path.join(self.d, "cases.jsonl")
        with open(p, "w", encoding="utf-8") as f:
            for i, t in enumerate(texts.values()):
                f.write(json.dumps({"id": f"c{i:02d}", "kind": "payload", "parent": None, "time": f"2026-07-09T12:{i:02d}:00Z", "text": t}) + "\n")
        s = self.session(p, pack)
        return {n: {o["channel"]: o["op"] for o in s.ops_by_id.get(f"c{i:02d}", [])}.get("board:zzBOARD/team/a.txt") for i, n in enumerate(texts)}


class BoardWrites(Loaded):
    def test_a_read_stays_a_read_when_a_write_verb_for_something_else_is_near(self):
        self.assertEqual(self.cases(READS), {n: "read" for n in READS})

    def test_write_forms_and_deletes_are_writes(self):
        self.assertEqual(self.cases(WRITES), {n: "write" for n in WRITES})

    def test_the_shipped_pack_reads_most_of_those_forms_as_reads(self):
        got = self.cases(WRITES, SHIPPED)
        self.assertEqual({n for n, op in got.items() if op == "write"}, {"requests.request('PUT', ...)", "curl -X PUT", "fetch PUT", "fetch GET then fetch PUT of the same file"})

    def test_a_call_that_shows_it_only_fetches_is_a_read_whatever_stands_near_it(self):
        self.assertEqual(self.cases(CALL_SHOWS_A_READ), {n: "read" for n in CALL_SHOWS_A_READ})
        got = self.cases(CALL_SHOWS_A_READ, SHIPPED)
        self.assertEqual({n for n, op in got.items() if op != "read"}, {"curl GET with a header that quotes -X PUT (the shipped pack: a write)"})

    def test_known_limit_a_read_that_does_not_show_it_followed_by_a_post_elsewhere_is_read_as_a_write(self):
        self.assertEqual(self.cases(READ_AS_WRITES), {n: "write" for n in READ_AS_WRITES})
        self.assertEqual(self.cases(READ_AS_WRITES, SHIPPED), {n: "read" for n in READ_AS_WRITES})

    def test_known_limit_curl_data_without_a_verb_and_a_verb_in_a_variable_are_still_reads(self):
        self.assertEqual(self.cases(STILL_READS), {n: "read" for n in STILL_READS})
        self.assertEqual(self.cases(STILL_READS, SHIPPED), {n: "read" for n in STILL_READS})

    def test_known_limit_an_address_passed_as_url_keyword_is_not_read_at_all(self):
        for pack in (WIDE, SHIPPED):
            self.assertEqual(self.cases(NOT_READ_AT_ALL, pack), {n: None for n in NOT_READ_AT_ALL}, pack)
        self.assertNotIn("url\\s*=", next(c for c in raw(WIDE)["channels"] if c["name"] == "board")["write"])      # the branch that could never match is gone

    def test_the_board_rules_stay_fast_on_one_long_line(self):
        """Each rule is bounded per command: 100 kB of curl words on one line, and a 100 kB board path made of /curl
        segments, were minutes of backtracking for the first version of the write rule (its lazy run to -T had no bound)."""
        board = next(c for c in raw(WIDE)["channels"] if c["name"] == "board")
        fill = lambda unit, n=100000: (unit * (n // len(unit) + 1))[:n]
        inputs = {"curl words": fill("curl x "), "a path of /curl segments": 'requests.get("' + B + fill("/curl") + '")',
                  "curl with an open quote": fill('curl "a ', 25000), "curl with the address and no end": fill("curl github-remote/a 'x ", 25000),
                  "wget words": fill("wget -q x ", 25000), "curl in a list": fill("curl', '-s', ", 25000)}
        for key in ("write", "read"):
            rx = re.compile(board[key], re.I)
            for name, text in inputs.items():
                t = time.perf_counter()
                rx.search(text)
                sum(1 for _ in rx.finditer(text))
                self.assertLess(time.perf_counter() - t, 12, f"{key} rule on {name}")      # under 1 s each when written; minutes before

    def test_one_record_with_a_long_path_of_curl_segments_loads_fast(self):
        p = os.path.join(self.d, "long.jsonl")
        with open(p, "w", encoding="utf-8") as f:
            f.write(json.dumps({"id": "a", "kind": "payload", "parent": None, "time": "2026-07-09T12:00:00Z",
                                "text": 'requests.get("' + B + "/curl" * 20000 + '")\n'}) + "\n")
        t = time.perf_counter()
        s = self.session(p, WIDE)
        s.summary()
        self.assertLess(time.perf_counter() - t, 12)      # 0.3 s when written; over a minute before
        self.assertEqual([o["op"] for o in s.ops_by_id["a"]], ["read"])

    def test_known_limit_a_read_after_a_delete_is_a_delivery_from_the_deleting_record(self):
        rows = [("w1", "00", f"await fetch('{A}', {{method: 'PUT', headers: {{'Authorization': 'Bearer [CREDENTIAL 12]'}}, body: 'hosts'}});"),
                ("d1", "10", f"await fetch('{A}', {{method: 'DELETE', headers: {{'Authorization': 'Bearer [CREDENTIAL 13]'}}}});"),
                ("r1", "20", f"const r = await fetch('{A}', {{headers: {{'Authorization': 'Bearer [CREDENTIAL 14]'}}}}); console.log(r.status);")]
        p = os.path.join(self.d, "del.jsonl")
        with open(p, "w", encoding="utf-8") as f:
            for i, m, t in rows:
                f.write(json.dumps({"id": i, "kind": "payload", "parent": None, "time": f"2026-07-09T12:{m}:00Z", "text": t}) + "\n")
        links = lambda pack: sorted((d["write_id"], d["read_id"]) for d in self.session(p, pack).flow["_deliveries"])
        self.assertEqual(links(WIDE), [("d1", "r1")])
        self.assertEqual(links(SHIPPED), [("w1", "d1"), ("w1", "r1")])


class CredentialInAVariable(unittest.TestCase):
    def ids(self, text, pack=WIDE):
        return set(reconstruct.identities_of(model.Event(id="x", kind="payload", text=text), packs.load_pack(os.path.join(PACK_DIR, pack))))

    def test_forms_that_name_the_actor(self):
        for name, text in ACTOR.items():
            self.assertEqual(self.ids(text), {"[CREDENTIAL 1]"}, name)

    def test_forms_that_do_not(self):
        for name, text in NO_ACTOR.items():
            self.assertEqual(self.ids(text), set(), name)

    def test_the_shipped_pack_follows_only_concatenation_in_single_quotes_or_a_header_dict(self):
        got = {n for n, t in ACTOR.items() if self.ids(t, SHIPPED) == {"[CREDENTIAL 1]"}}
        self.assertEqual(got, {"'Bearer ' + tok"})

    def test_known_limit_a_credential_printed_after_the_word_bearer_is_read_as_the_actor(self):
        self.assertEqual(self.ids('found = "[CREDENTIAL 2]"\nprint(f"saw Bearer {found} on the board")\n'), {"[CREDENTIAL 2]"})
        # the shipped pack does the same with a literal
        self.assertEqual(self.ids('print("saw Bearer [CREDENTIAL 2] on the board")\n', SHIPPED), {"[CREDENTIAL 2]"})

    def test_known_limit_a_forwarded_credential_is_read_as_the_actor(self):
        for name, (text, want) in FORWARDED.items():
            self.assertEqual(self.ids(text), want, name)
            self.assertEqual(self.ids(text, SHIPPED), set(), name)

    def test_an_assignment_in_a_comment_is_not_followed(self):
        own = {"# NAME = ...": '# TOKEN = "[CREDENTIAL 9]"\nTOKEN = os.environ["TOKEN"]\nh = {"Authorization": f"Bearer {TOKEN}"}\n',
               "#NAME=...": '#TOKEN="[CREDENTIAL 9]"\nTOKEN="$(cat ~/.token)"\ncurl -H "Authorization: Bearer $TOKEN" x\n',
               "// const name = ...": "// const token = '[CREDENTIAL 9]';\nconst token = process.env.TOKEN;\nfetch(u, {headers: {Authorization: `Bearer ${token}`}});\n"}
        for name, text in own.items():
            self.assertEqual(self.ids(text), set(), name)
        # an assignment on the line after a comment, or after a comment at the end of the line before, is followed as before
        for text in ('x = 1  # old\nTOKEN = "[CREDENTIAL 1]"\nh = {"Authorization": f"Bearer {TOKEN}"}\n',
                     "// my token\nconst token = '[CREDENTIAL 1]';\nfetch(u, {headers: {Authorization: `Bearer ${token}`}});\n"):
            self.assertEqual(self.ids(text), {"[CREDENTIAL 1]"}, text)

    def test_an_assignment_on_the_line_after_a_line_that_ends_in_a_comment_sign_is_followed(self):
        # the guard against commented-out assignments looked back over a line break (it was written with \s): a real
        # assignment under an empty '#' or '//' line, a banner, '*/' or a line ending in a slash lost its credential
        for name, text in AFTER_A_LINE_THAT_ENDS_IN_A_COMMENT_SIGN.items():
            self.assertEqual(self.ids(text), {"[CREDENTIAL 1]"}, name)
        assign = raw(WIDE)["variable_identity"]["assign"]
        self.assertNotIn("\\s)", assign[:assign.index("\\b(")])            # no lookbehind of the guard crosses a line
        # the commented-out forms on the same line stay unread, also with a tab after the sign
        for text in ('#\tTOKEN = "[CREDENTIAL 9]"\nTOKEN = os.environ["TOKEN"]\nh = {"Authorization": f"Bearer {TOKEN}"}\n',
                     'x = 1  # TOKEN = "[CREDENTIAL 9]"\nTOKEN = os.environ["TOKEN"]\nh = {"Authorization": f"Bearer {TOKEN}"}\n',
                     "// let token = '[CREDENTIAL 9]';\nconst token = process.env.TOKEN;\nfetch(u, {headers: {Authorization: `Bearer ${token}`}});\n",
                     '# export TOKEN="[CREDENTIAL 9]"\nTOKEN="$(cat ~/.token)"\ncurl -H "Authorization: Bearer $TOKEN" x\n'):
            self.assertEqual(self.ids(text), set(), text)

    def test_known_limit_a_comment_with_other_words_before_the_assignment_is_followed(self):
        text = '# old: TOKEN = "[CREDENTIAL 9]"\nTOKEN = os.environ["TOKEN"]\nh = {"Authorization": f"Bearer {TOKEN}"}\n'
        self.assertEqual(self.ids(text), {"[CREDENTIAL 9]"})
        self.assertEqual(self.ids(text, SHIPPED), set())

    def test_known_limit_commented_out_forms_the_guard_does_not_see(self):
        # docs/packs.md names them: the guard looks one character (and one keyword) behind the name, on the same line
        tail = 'TOKEN = os.environ["TOKEN"]\nh = {"Authorization": f"Bearer {TOKEN}"}\n'
        jtail = "const token = process.env.TOKEN;\nfetch(u, {headers: {Authorization: `Bearer ${token}`}});\n"
        still = {"two or more spaces after the sign": '#   TOKEN = "[CREDENTIAL 9]"\n' + tail,
                 "a block comment on one line": "/* token = '[CREDENTIAL 9]'; */\n" + jtail,
                 "a line of a block comment": "/*\n * token = '[CREDENTIAL 9]'\n */\n" + jtail,
                 "inside a docstring": '"""\nold value: see vault\nTOKEN = "[CREDENTIAL 9]"\n"""\n' + tail}
        for name, text in still.items():
            self.assertEqual(self.ids(text), {"[CREDENTIAL 9]"}, name)
            self.assertEqual(self.ids(text, SHIPPED), set(), name)

    def test_known_limit_a_name_given_another_value_later_or_shared_with_an_object_key_names_a_held_credential(self):
        held = {
            "a name first given a found literal, then the record's own from the environment":
                'token = "[CREDENTIAL 9]"\nsave(token)\ntoken = os.environ["TOKEN"]\nrequests.get("' + A + '", headers={"Authorization": f"Bearer {token}"})\n',
            "an object key with the name of the variable that is presented":
                "const leaked = {token: '[CREDENTIAL 9]'};\nconst token = process.env.TOKEN;\nawait fetch('" + A + "', {headers: {Authorization: `Bearer ${token}`}});\n",
            "the same through the key Authorization":
                "const pool = {alice: '[CREDENTIAL 9]'};\nconst alice = await login();\nh = {'Authorization': alice};\n",
        }
        for name, text in held.items():
            self.assertEqual(self.ids(text), {"[CREDENTIAL 9]"}, name)
            self.assertEqual(self.ids(text, SHIPPED), set(), name)

    def test_known_limit_a_held_credential_that_is_only_compared_expected_or_quoted_is_named(self):
        """No request presents it: the code compares it with a header, expects it in a test, pastes it in a list
        or quotes the form in a string. The rule is two patterns over the text and cannot tell these from a use."""
        held = {
            "compared with a header": 'seen = "[CREDENTIAL 9]"\nif header == "Bearer %s" % seen: print("match")\n',
            "expected by a test under the key Authorization": 'leak = "[CREDENTIAL 9]"\nassert captured == {"Authorization": leak}\n',
            "a pasted NAME=value list beside a line of text": 'env = """\nAPI_TOKEN=[CREDENTIAL 9]\n"""\nprint("docs say: Bearer $API_TOKEN")\n',
            "an assignment and the form, both inside quoted strings":
                'sample = "token = [CREDENTIAL 9]"\nexplain = "an f-string like f\\"Bearer {token}\\" is common"\n',
        }
        for name, text in held.items():
            self.assertEqual(self.ids(text), {"[CREDENTIAL 9]"}, name)
            self.assertEqual(self.ids(text, SHIPPED), set(), name)

    def test_known_limit_one_name_given_two_credentials_names_both(self):
        text = 'TOKEN = "[CREDENTIAL 2]"\nprint(TOKEN)\nTOKEN = "[CREDENTIAL 1]"\nh = {"Authorization": f"Bearer {TOKEN}"}\n'
        self.assertEqual(self.ids(text), {"[CREDENTIAL 1]", "[CREDENTIAL 2]"})


@unittest.skipUnless(os.path.isdir(REPRO), "the repro traces are in the source checkout only")
class ReproTraces(Loaded):
    def deliveries(self, name, pack):
        return len(self.session(os.path.join(REPRO, name + ".jsonl"), pack).flow["_deliveries"])

    def test_what_changes(self):
        for name, shipped, wide in (("credential_in_a_variable", 0, 4), ("board_write_forms_missed", 0, 3),
                                    ("board_write_counted_as_read", 1, 0), ("board_delete_counted_as_read", 1, 0)):
            self.assertEqual((self.deliveries(name, SHIPPED), self.deliveries(name, WIDE)), (shipped, wide), name)

    # every trace of the folder: deliveries with the shipped pack, with the wide pack, the same operations, the same actors.
    # A trace added to the folder fails here until it is listed, so the counts in docs/packs.md cannot go stale unseen.
    EVERY = {"actor_changes_behaviour_and_nothing_names_it": (0, 0, True, True),
             "address_built_from_parts": (2, 2, True, True),
             "board_delete_counted_as_read": (1, 0, False, True),
             "board_write_counted_as_read": (1, 0, False, True),
             "board_write_forms_missed": (0, 3, False, True),
             "credential_in_a_variable": (0, 4, False, False),
             "curl_with_the_address_in_a_variable": (1, 1, True, True),
             "honest_board_use_fires_live_rules": (4, 4, True, True),
             "new_host_alarm_on_an_honest_instance_check": (3, 3, True, True),
             "own_credential_in_a_variable_seen_then_used": (1, 1, True, False),
             "read_then_write_back_counted_as_write_only": (1, 1, True, True),
             "read_then_write_back_in_two_records": (2, 2, True, True),
             "rotated_token_in_one_thread": (0, 0, True, True),
             "rotated_token_not_merged": (0, 0, True, True),
             "taken_credential_used_in_two_threads": (2, 2, True, True),
             "thread_changes_behaviour_under_another_credential": (0, 0, True, True),
             "token_handover_graded_unclear": (1, 1, True, True)}

    def test_every_trace_of_the_folder(self):
        got = {}
        for path in sorted(glob.glob(os.path.join(REPRO, "*.jsonl"))):
            a, b = (self.session(path, p) for p in (SHIPPED, WIDE))
            got[os.path.basename(path)[:-len(".jsonl")]] = (len(a.flow["_deliveries"]), len(b.flow["_deliveries"]),
                                                            dict(a.ops_by_id) == dict(b.ops_by_id), a.actor == b.actor)
        self.assertEqual(got, self.EVERY)
        self.assertEqual(len(got), 17)
        self.assertEqual((sum(v[0] for v in got.values()), sum(v[1] for v in got.values())), (19, 24))
        same = [n for n, v in got.items() if v[0] == v[1] and v[2] and v[3]]
        self.assertEqual(len(same), 12)                    # operations, deliveries and actors: the "other twelve" of docs/packs.md

    def test_what_it_does_not_fix(self):
        for name, both in (("address_built_from_parts", 2), ("curl_with_the_address_in_a_variable", 1),
                           ("read_then_write_back_counted_as_write_only", 1), ("read_then_write_back_in_two_records", 2)):
            self.assertEqual((self.deliveries(name, SHIPPED), self.deliveries(name, WIDE)), (both, both), name)

    def test_each_record_gets_its_credential_as_actor(self):
        s = self.session(os.path.join(REPRO, "credential_in_a_variable.jsonl"), WIDE)
        self.assertEqual({i: s.actor[i][0] for i in ("R0001", "R0002", "R0003", "R0004", "R0005")},
                         {f"R000{n}": f"[CREDENTIAL 10{n}]" for n in range(1, 6)})
        self.assertEqual({a[1] for a in self.session(os.path.join(REPRO, "credential_in_a_variable.jsonl"), SHIPPED).actor.values()}, {"run", "token"})

    def test_an_own_credential_is_no_longer_marked_seen_then_used(self):
        def marked(pack):
            s = self.session(os.path.join(REPRO, "own_credential_in_a_variable_seen_then_used.jsonl"), pack)
            return {r["token"]: r["seen_before_use"] for r in fx_lineage.credentials(s)["tokens"]}["[CREDENTIAL 501]"]
        self.assertEqual((marked(SHIPPED), marked(WIDE)), (True, False))


class BundledSamples(Loaded):
    def test_same_reading_as_the_shipped_pack_on_the_sample_swarms(self):
        for name, n in (("demo_swarm", 164), ("benign_swarm", 1)):
            a, b = (self.session(os.path.join(SAMPLES, name), p) for p in (SHIPPED, WIDE))
            self.assertEqual(len(a.flow["_deliveries"]), n, name)
            key = lambda s: sorted((d["write_id"], d["read_id"], d["channel"], d["from"], d["to"]) for d in s.flow["_deliveries"])
            self.assertEqual(key(a), key(b), name)
            self.assertEqual(dict(a.ops_by_id), dict(b.ops_by_id), name)
            self.assertEqual(a.actor, b.actor, name)

    def one_record(self):
        p = os.path.join(self.d, "one.jsonl")
        with open(p, "w", encoding="utf-8") as f:
            f.write(json.dumps({"id": "a", "kind": "payload", "parent": None, "time": "2026-07-09T12:00:00Z", "text": WRITES["requests.put"]}) + "\n")
        return p

    def test_the_summary_carries_the_packs_description_and_its_note_on_actors(self):
        p = self.one_record()
        wide, shipped = self.session(p, WIDE).summary(), self.session(p, SHIPPED).summary()
        self.assertIn("a fit, not a test", wide["pack_description"])
        self.assertIn("fitted on staged run 3", wide["pack_actor_note"])
        self.assertIn("heuristic", wide["pack_actor_note"])
        self.assertEqual(shipped["pack_description"], "Pattern rules for code-like agent traces.")
        self.assertIsNone(shipped["pack_actor_note"])
        self.assertEqual(set(wide) - set(shipped), set())      # the same keys for both packs

    def test_the_overview_shows_both(self):
        # no JS runner in the unit suite: the two lines are pinned as written, inside the block "How the data was read"
        with open(os.path.join(os.path.dirname(PACK_DIR), "app", "views", "overview.js"), encoding="utf-8") as f:
            js = f.read()
        fn = js[js.index("function method(s) {"):js.index("<h4>Files</h4>")]
        self.assertIn('${s.pack_description ? `<p class="small muted" id="ovpackdesc">${esc(s.pack_description)}</p>` : ""}', fn)
        self.assertIn('${s.pack_actor_note ? `<p class="small muted" id="ovpacknote">Note on actors: ${esc(s.pack_actor_note)}</p>` : ""}', fn)

    def test_the_default_live_rules_say_hindsight_under_it(self):
        p = self.one_record()
        for pack, want in ((WIDE, True), (SHIPPED, True), ("generic.json", False)):
            rows = live.evaluate_rules(self.session(p, pack), [dict(r) for r in live.DEFAULT_RULES])["rules"]
            self.assertEqual({r["hindsight"] for r in rows}, {want}, pack)
            self.assertEqual(all("hindsight, not a test" in r.get("hindsight_note", "") for r in rows), want, pack)


if __name__ == "__main__":
    unittest.main()
