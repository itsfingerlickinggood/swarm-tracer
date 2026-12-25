"""Pack coverage: where a trace is likely read wrongly or not at all. (Not test coverage; that is tools/coverage_lines.py.)

A pack is a set of patterns, and code that does the same thing in another form is not read. This module
counts, for the loaded trace and pack, the action records where that is likely to have happened:

  identity_not_read         the text holds a redaction placeholder the pack accepts as an identity token
                            ("[CREDENTIAL 9]"), no identity rule of the pack matched in the record, and the
                            record was left as an anonymous run, or was named through its thread by a credential
                            that is not in its own text. A record named through its thread by the very credential
                            in its text is listed beside the check and not counted: its actor is that credential
  address_not_resolved      the text names the address of one of the pack's channels and makes a request, and
                            no operation on any place of that channel was counted for the record
  address_built_from_parts  an operation was counted on a place whose address goes on with a part the pattern
                            cannot see ('…/zzBOARD/' + path), so the place is the folder and not the file
  write_form_not_known      counted as a read of a place, while the call that takes the place holds a write
                            verb in a form the channel's write rule does not match (requests.put(, -X POST …)
  delete_read_as_read       the same with a DELETE: the record is counted as a reader of what it deleted

and, beside the count:

  read_and_write            counted as a write of a place that a request before the record's first write reads:
                            by rule R5 (one operation per record and place) the read is not counted. The tool
                            sees both requests, so this is the counting rule at work and not a reading fault: the
                            check is listed with its count and is never part of the share, the level, the headline
                            or the note. It uses the test of writeback.py, which lists the possible deliveries
                            into such records apart

A rule of the pack can change the first check and the two verb checks; nothing in a pack changes the two address
checks. The level "poor" is a share of a tenth or more of either group (the identity check; the four place checks
above the line); the tenth is a judgement, not a calibrated value. The headline names the pack only when the
records a rule of the pack can change reach the tenth by themselves; otherwise it names the tool.

Everything here is a heuristic over the record's text. It changes no operation, no actor and no delivery: it
runs after them and only counts. The verb forms below are generic ones, written after reading the code of the
staged run 3 (docs/known-issues.md), so their agreement with that run is in-sample; a form that is in neither the
pack nor this list is still not seen.

    compute(events, pack, rec, res, ops=None) -> report      the functional form (the command line)
    Session.coverage()                                       the same, once per loaded session, on first use
    GET /api/x/coverage[?check=&offset=&limit=]              the report; with check, the records of one check
"""
import bisect
import re
from collections import Counter, defaultdict

from . import messages, reconstruct, writeback

POOR_SHARE = 0.10        # a share at or above this, of either group, makes the level "poor" (the app's banner)
EXAMPLES = 5             # record ids shown per check in the summary
MIN_BASE_LITERALS = 8    # a channel's base needs this many literal characters besides the scheme

# generic verb forms (heuristics): (name shown to the user, pattern)
WRITE_FORMS = [
    ("requests.put/post/patch(", re.compile(r"\brequests\.(?:put|post|patch)\s*\(")),
    (".put/.post/.patch( on a session or client", re.compile(r"(?<!requests)\.(?:put|post|patch)\s*\(")),
    ("method PUT/POST/PATCH", re.compile(r"\bmethod['\"]?\s*[:=]\s*['\"`](?:PUT|POST|PATCH|MKCOL|PROPPATCH|COPY|MOVE)['\"`]", re.I)),
    (".open('PUT'/'POST'/'PATCH'", re.compile(r"\.open\s*\(\s*['\"`](?:PUT|POST|PATCH)['\"`]", re.I)),
    ("curl -X PUT/POST/PATCH", re.compile(r"(?:-X\s*|--request[ =]\s*)['\"]?(?:PUT|POST|PATCH|MKCOL|PROPPATCH|COPY|MOVE)\b")),
    ("curl --upload-file / -T", re.compile(r"--upload-file\b|(?<![\w-])-T\s")),
    ("curl --data / -d / -F", re.compile(r"--data(?:-binary|-raw|-urlencode|-ascii)?\b|(?<![\w-])-d\s|(?<![\w-])-F\s|--form\b")),
    ("a helper called with 'PUT'/'POST'/'PATCH'", re.compile(r"[(,]\s*['\"](?:PUT|POST|PATCH)['\"]\s*[,)]")),
]
DELETE_FORMS = [
    ("method DELETE", re.compile(r"\bmethod['\"]?\s*[:=]\s*['\"`]DELETE['\"`]", re.I)),
    (".delete(", re.compile(r"\.delete\s*\(")),
    (".open('DELETE'", re.compile(r"\.open\s*\(\s*['\"`]DELETE['\"`]", re.I)),
    ("curl -X DELETE", re.compile(r"(?:-X\s*|--request[ =]\s*)['\"]?DELETE\b")),
    ("a helper called with 'DELETE'", re.compile(r"[(,]\s*['\"]DELETE['\"]\s*[,)]")),
]
# where a request call starts: the rule's own list, plus a session's or client's verb call, urllib's Request( and wget
CALL_START = re.compile(messages.REQUEST_START.pattern + r"|\.(?:get|post|put|patch|delete|head|request)\s*\(|\bRequest\s*\(|\bwget\b", re.I)
SHELL_CALL = re.compile(r"\b(?:curl|wget)\b", re.I)
MARKER = re.compile(r"\[[^\[\]\n]{1,80}\]")                       # a redaction placeholder: [CREDENTIAL 9]
# what follows a place when its address goes on with a part: '…/' + path, `…/${path}`, f"…/{path}", "…/%s", "…/$path"
JOIN_AFTER = re.compile(r"/?['\"`]\s*(?:\+|%\s|\.format\(|\.concat\()|/?\$\{|/?\{[A-Za-z_]|/?%s|/?\$[A-Za-z_(]")

CHECKS = [   # key, group, what is counted, what it does to the numbers, what to change in the pack (None: nothing in a pack)
    ("identity_not_read", "identity",
     "hold a credential placeholder that no identity rule of the pack matched, and were left without a named actor or were "
     "named through their thread by a credential that is not in their own text",
     "The record has no actor of its own: it falls into an anonymous run, or takes its thread's actor. The placeholder may be "
     "the record's own credential held in a variable (f\"Bearer {TOKEN}\"), or data the record only carries; the tool cannot tell which. "
     "It is counted whatever it stands for and whether or not the record makes a request: a redacted database password "
     "in a script that calls no address is counted too.",
     "variable_identity.use (a credential held in a variable) or identity_patterns"),
    ("address_not_resolved", "places",
     "name the address of a channel of the pack and make a request, with no operation counted on any place of that channel",
     "Whatever the record read or wrote there is not counted. The address may be held in a shell variable or split so that the "
     "place pattern does not match; the counting rule also leaves some calls out on purpose (R6b, R7, R9, R13).",
     None),
    ("address_built_from_parts", "places",
     "are counted on a place whose address goes on with a part the pattern cannot see",
     "The operation is counted on the folder, not on the file: reads and writes of different files meet in one place, and the file's own place gets nothing.",
     None),
    ("write_form_not_known", "places",
     "are counted as a read of a place, in a call that holds a write verb the channel's write rule does not match",
     "If the call wrote, the write is not counted and nothing can be delivered from it, and the record may be listed as the receiver of the write before it.",
     "the channel's write rule"),
    ("delete_read_as_read", "places",
     "are counted as a read of a place, in a call that names DELETE",
     "The record that deleted a file may be listed as the receiver of the last write to it.",
     "the channel's write rule (the tool has no delete operation)"),
    ("read_and_write", "places",
     "are counted as a write of a place that a request before their first write reads",
     "Beside the count: the tool sees both requests, so these records do not raise the level. By rule R5 a record has one operation per "
     "place and the write wins, so the read is not counted and no delivery into this record is counted. The possible deliveries into such "
     "records are listed apart, as a heuristic and never counted: the What's missing tab, GET /api/x/writeback and " + writeback.CSV_NAME +
     " from the flow command. That list and this check use one test (a request that fetches the place, standing before the record's first "
     "write); the list has a row only where another actor wrote the place earlier, so it can hold fewer rows than this check counts records.",
     None),
]
CHECK_KEYS = [c[0] for c in CHECKS]
# where the list that belongs to a check is: the read_and_write check points to the write-back list (writeback.py)
SEE = {"read_and_write": {"what": "possible deliveries into write-back records: a heuristic list, not counted",
                          "route": "/api/x/writeback", "file": writeback.CSV_NAME, "tab": "gaps"}}
# how a record under identity_not_read got its actor. The first two count toward the share, the level and the note;
# the others are listed beside the check and do not raise the level.
HOW = {
    "anonymous_run": (True, "left without a named actor (an anonymous run)"),
    "thread_other_credential": (True, "named through their thread by a credential that is not in their own text"),
    "thread_same_credential": (False, "named through their thread by the same credential that stands in their own text"),
    "handle": (False, "named by a handle in their own text"),
}
BESIDE = [   # how, what the Overview says of these records (completes "Records that ...")
    ("thread_same_credential",
     "hold a credential placeholder that no identity rule of the pack matched, and were named through their thread by the same credential",
     "Their actor is a credential that stands in their own text, which is most likely what a matching rule would have given; the "
     "record may still only carry that credential as data. Not counted toward the share or the level."),
    ("handle",
     "hold a credential placeholder that no identity rule of the pack matched, and were named by a handle in their own text",
     "Their actor is the handle, not the credential. Not counted toward the share or the level."),
]
PLACE_KEYS = [c[0] for c in CHECKS if c[1] == "places"]
BESIDE_KEYS = ("read_and_write",)      # counted and listed, and never part of the share, the level, the headline or the note


# --------------------------------------------------------------------------- reading a pattern's parts

def _scan(pattern):
    """Yield (index, char) for every '(' and ')' of a pattern that is syntax (not escaped, not in a class)."""
    i, cls = 0, False
    while i < len(pattern):
        c = pattern[i]
        if c == "\\":
            i += 2
            continue
        if cls:
            cls = c != "]"
        elif c == "[":
            cls = True
        elif c in "()":
            yield i, c
        i += 1


def group_source(pattern, n):
    """Source of the n-th capture group of a pattern, or None."""
    stack, count = [], 0
    for i, c in _scan(pattern):
        if c == "(":
            cap = pattern[i + 1:i + 2] != "?"
            count += cap
            stack.append((i, count if cap else 0))
        elif stack:
            start, k = stack.pop()
            if k == n:
                return pattern[start + 1:i]
    return None


def base_of(pattern, flags=0):
    """The part of a channel's place pattern before its capture group, compiled: the channel's address without the place.
    None when the group is not at the top level, or the part holds fewer than MIN_BASE_LITERALS literal characters
    besides the scheme (a pattern such as https?://(…) names no channel in particular)."""
    depth, cut = 0, None
    for i, c in _scan(pattern):
        if c == "(":
            if depth == 0 and pattern[i + 1:i + 2] != "?":
                cut = i
                break
            depth += 1
        else:
            depth -= 1
    if not cut:
        return None
    prefix = pattern[:cut]
    literal = re.sub(r"^https\?://|^https?://|\\.|\(\?[:=!<][^)]*\)\??|\[[^\]]*\]|[.^$*+?{}|()]", "", prefix)
    if len(literal) < MIN_BASE_LITERALS:
        return None
    try:
        return re.compile(prefix, flags)
    except re.error:
        return None


def token_shape(pack):
    """A pattern for what the pack accepts as an identity token (the capture group of each identity rule), or None."""
    srcs = [group_source(rx.pattern, 1) for _role, rx in pack.identity_patterns]
    if pack.variable_identity:
        srcs.append(group_source(pack.variable_identity["assign"].pattern, 2))
    srcs = sorted({s for s in srcs if s})
    if not srcs:
        return None
    try:
        return re.compile("|".join(f"(?:{s})" for s in srcs))
    except re.error:
        return None


# --------------------------------------------------------------------------- request calls in a record

CALL_CAP = 1200          # a call's text is followed this far at most
CALL_SPAN = CALL_CAP + 40    # so a call that holds a position starts less than this before it
# one shell command, read in one go: plain characters, an escaped character, a quoted string, a $(...) or `...`
# substitution, the & of a redirection (2>&1). It stops at a line break that is not escaped and at an unquoted
# | ; or & (what follows is another command with options of its own). A quote that does not close inside the
# window is read as a plain character, so the command still ends at its line.
_SHELL_RUN = re.compile(r"""(?:[^'"\\\n|;&$`]+|\\.|'[^']*'|"(?:[^"\\]|\\.)*"|\$\([^()\n]*(?:\([^()\n]*\)[^()\n]*)*\)|`[^`\n]*`|"""
                        r"""[$`'"\\]|(?<=>)&|&(?=>))*""", re.S)
_CALL_TOKEN = re.compile(r"""\\.|['"`()\[\]{}]""", re.S)


def _call_end(text, start, cap=CALL_CAP):
    """End of the call that starts at text[start]: the ')' that closes its first '(' (quotes respected); for curl and
    wget the end of the command: a line break that is not escaped with a backslash, or an unquoted | ; or & (the
    options of the command after a pipe are not curl's); at most cap characters on."""
    if SHELL_CALL.match(text, start):
        return _SHELL_RUN.match(text, start, min(len(text), start + cap)).end()
    i = text.find("(", start, start + 40)
    if i < 0:
        return min(len(text), start + 200)
    depth, quote, n = 0, None, min(len(text), i + cap)
    for m in _CALL_TOKEN.finditer(text, i, n):      # only the characters that matter; the rest is skipped at once
        c = m.group(0)
        if quote:
            if c == quote:                          # an escaped character inside a string (two characters) is skipped
                quote = None
            continue
        if len(c) == 2:                             # outside a string a backslash escapes nothing: read the character after it
            c = c[1]
        if c in "'\"`":
            quote = c
        elif c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
            if depth == 0:
                return m.end()
    return n


def calls_of(text, commented=None):
    """[(start, end)] of every request call in the text that is not in a comment, in text order.
    commented: reconstruct.comment_map(text) when the caller has one."""
    commented = commented or reconstruct.comment_map(text)      # one test per line, not one search per call start
    return [(m.start(), _call_end(text, m.start())) for m in CALL_START.finditer(text) if not commented(m.start())]


def _calls_at(calls, starts, lo, hi=None):
    """The calls whose text holds text[lo:hi] (one position when hi is None). calls: calls_of(text); starts: their starts."""
    hi = lo + 1 if hi is None else hi
    out, j = [], bisect.bisect_right(starts, lo) - 1
    while j >= 0 and starts[j] > lo - CALL_SPAN:
        if calls[j][1] >= hi:
            out.append(calls[j])
        j -= 1
    return out


def _word(name):
    return re.compile(r"(?<![\w$.])" + re.escape(name) + r"(?![\w$])")


def _name_joined(text, name):
    """True when the name that holds an address is joined on to somewhere in the text."""
    q = re.escape(name)
    return bool(re.search(r"(?<![\w$.])" + q + r"\s*(?:\+|\.rstrip|\.replace)|\$\{" + q + r"\}[/\w$]|\{" + q + r"\}[/\w{]|\$" + q + r"/|"
                          r"urljoin\(\s*" + q + r"\b|\.join\(\s*" + q + r"\b", text))


def _goes_on(rx, m):
    """True when the place pattern would have taken more of the address had it been written in one piece
    (a board's file under its folder), so the part the pattern cannot see changes the place. A place that is
    whole already (owner/name of a repository) is not changed by what is joined on after it."""
    longer = rx.match(m.group(0) + "/zz9x")
    return bool(longer and len(longer.group(1)) > len(m.group(1)))


_SHELL_QUOTED = re.compile(r"""\\.|'[^']*'|"(?:[^"\\]|\\.)*\"""", re.S)


def _form(seg, forms):
    """The first form of forms that the text of one call shows. In a curl or wget command a form that starts inside
    a quoted argument is not an option of the command (-H "X-Note: use -d later") and does not count; an option whose
    value is quoted (-X 'PUT') starts outside the quotes and does."""
    quoted = None
    for name, rx in forms:
        for m in rx.finditer(seg):
            if quoted is None:
                quoted = ([q.span() for q in _SHELL_QUOTED.finditer(seg) if q.group(0)[0] in "'\""]
                          if SHELL_CALL.match(seg) else [])
            if not any(lo < m.start() < hi for lo, hi in quoted):
                return name
    return None


# --------------------------------------------------------------------------- the report

def compute(events, pack, rec, res, ops=None, actor=None, touched=None):
    """The coverage report of one analyzed trace. ops: messages.channel_ops(...) when the caller has it already
    (Session.op_list); actor: {record id: (actor, kind)} likewise (Session.actor); touched: the dict the caller gave
    writeback.possible, {record id: writeback.touches(...)}. Keys that start with '_' hold the full record lists and
    are not part of the public report (see public()).

    The cost is linear in the size of a record's text: comments are tested once per line and calls are looked up by
    position, so one long line with thousands of placeholders or call starts does not stall a load."""
    if ops is None:
        ops = messages.channel_ops(events, pack, rec, res)
    chans = messages.compile_channels(pack)
    names = {name for name, _rx, _w, _r in chans}
    view, _parts = messages.join_fragments(events, pack)
    shared = set(pack.raw.get("shared_identities", []))
    shape = token_shape(pack)
    infos = [rx for _fam, rx in pack.info_patterns]
    bases = defaultdict(list)
    for name, rx, _w, _r in chans:
        b = base_of(rx.pattern, rx.flags)
        if b is not None:
            bases[name].append(b)
    ops_of = defaultdict(dict)
    for ch, op, _a, _ak, _t, _i, rid in ops:
        if ch.split(":", 1)[0] in names:
            ops_of[rid][ch] = op
    rows = {k: [] for k in CHECK_KEYS}
    forms = {"write_form_not_known": Counter(), "delete_read_as_read": Counter()}
    how = {}           # record id -> a key of HOW, for every record under identity_not_read
    actions = with_placeholder = 0
    on_places = set(ops_of)
    is_token = {}      # placeholder text -> the pack accepts it as an identity token

    def flag(key, rid):
        if not rows[key] or rows[key][-1] != rid:
            rows[key].append(rid)

    for _i, e in view:
        if not reconstruct.is_action(e, pack):
            continue
        actions += 1
        text, rid = e.text, e.id
        commented = reconstruct.comment_map(text)
        if shape is not None and "[" in text:
            found = set()
            for m in MARKER.finditer(text):
                tok = m.group(0)
                if tok in found:
                    continue
                ok = is_token.get(tok)
                if ok is None:
                    ok = is_token[tok] = bool(shape.fullmatch(tok) and (not infos or any(r.fullmatch(tok) for r in infos)))
                if ok and not commented(m.start()):
                    found.add(tok)
            if found:
                with_placeholder += 1
                own = [t for t, role in rec["_ids"].get(rid, {}).items() if role != "actor_field" and t not in shared]
                if not own and not e.actor and found - shared:
                    flag("identity_not_read", rid)
                    who, kind = actor[rid] if actor is not None and rid in actor else messages.actor_of(e, rec, res, pack)
                    # named through its thread by a placeholder that stands in its own text: the actor is that credential
                    how[rid] = ("anonymous_run" if kind == "run" else "handle" if kind == "handle"
                                else "thread_same_credential" if who in found else "thread_other_credential")
        my = ops_of.get(rid, {})
        calls = None
        for name, brxs in bases.items():
            if any(k.startswith(name + ":") for k in my):
                continue
            if any(not commented(m.start()) for b in brxs for m in b.finditer(text)):
                calls = calls_of(text, commented) if calls is None else calls
                if calls:
                    flag("address_not_resolved", rid)
                    on_places.add(rid)
        if not my:
            continue
        calls = calls_of(text, commented) if calls is None else calls
        starts = [c[0] for c in calls]
        naming, joined = {}, {}        # per name that holds an address: the calls it is passed to; whether it is joined on to

        def calls_naming(n):
            got = naming.get(n)
            if got is None:
                got = naming[n] = set()
                for w in _word(n).finditer(text):
                    got.update(_calls_at(calls, starts, w.start(), w.end()))
            return got

        for name, rx, wrx, _rrx in chans:
            taking, merged = defaultdict(set), defaultdict(set)      # place key -> the calls that take one of its mentions
            for m in rx.finditer(text):
                if not m.group(1):
                    continue
                key = f"{name}:{m.group(1)}"
                op = my.get(key)
                if op not in ("read", "write") or commented(m.start()):
                    continue
                lo, hi = m.start(), m.end()
                held = messages.ASSIGNED.search(text, max(0, lo - 300), lo)
                held = held.group(1) if held else None
                if held is not None and held not in joined:
                    joined[held] = _name_joined(text, held)
                if (JOIN_AFTER.match(text, hi) or (held is not None and joined[held])) and _goes_on(rx, m):
                    flag("address_built_from_parts", rid)
                if op == "read":                   # which calls name the place: the mention sits inside them, or a name that holds it does
                    taking[key].update(_calls_at(calls, starts, lo))
                    if held is not None and held not in merged[key]:
                        merged[key].add(held)
                        taking[key].update(calls_naming(held))
            for key, cs in taking.items():
                unknown = [s for s in (text[lo:hi] for lo, hi in sorted(cs)) if not wrx.search(s)]
                w = next((f for f in (_form(s, WRITE_FORMS) for s in unknown) if f), None)
                d = next((f for f in (_form(s, DELETE_FORMS) for s in unknown) if f), None)
                if w:
                    flag("write_form_not_known", rid)
                    forms["write_form_not_known"][w] += 1
                elif d:
                    flag("delete_read_as_read", rid)
                    forms["delete_read_as_read"][d] += 1
        if "write" in my.values():
            # the write-back module's own test, so the check and the list name the same records: a request that fetches
            # the place (not a HEAD, an OPTIONS, a DELETE or a write in another form) before the record's first write
            tl = touched.get(rid) if touched is not None else None
            if tl is None:
                tl = writeback.touches(text, chans)
                if touched is not None:
                    touched[rid] = tl          # the write-back list asks the same of the same record
            if any(op == "write" and writeback.read_before_write(tl.get(key) or []) for key, op in my.items()):
                flag("read_and_write", rid)
    rows = {k: list(dict.fromkeys(v)) for k, v in rows.items()}
    # the level counts the records that are likely read wrongly or not at all. A record under read_and_write alone is
    # read as written (rule R5 drops its read): it is reported beside the count and never raises the level.
    addressed = set(rows["address_not_resolved"]) | set(rows["address_built_from_parts"])
    verbed = set(rows["write_form_not_known"]) | set(rows["delete_read_as_read"])
    flagged_places = addressed | verbed
    hows = Counter(how.values())
    counted_id = [r for r in rows["identity_not_read"] if HOW[how[r]][0]]
    n_id, n_pl = len(counted_id), len(flagged_places)
    share = lambda k, n: round(k / n, 4) if n else None
    # flagged and share hold only the records that count: left as anonymous runs, or named through their thread by a
    # credential that is not in their own text. The two numbers after them are beside the count and do not raise the level.
    identity = {"applies": shape is not None, "records": with_placeholder, "flagged": n_id, "share": share(n_id, with_placeholder),
                "left_as_anonymous_runs": hows["anonymous_run"],
                "named_through_thread_by_another_credential": hows["thread_other_credential"],
                "named_through_thread_by_the_same_credential": hows["thread_same_credential"],
                "named_by_a_handle": hows["handle"]}
    # flagged and share: the records under the two address checks or the two verb checks. The three numbers after them:
    # how many of those no rule of a pack changes (address), how many the channel's write rule changes (verb), and,
    # beside the count, the records under read_and_write.
    places = {"applies": bool(names), "records": len(on_places), "flagged": n_pl, "share": share(n_pl, len(on_places)),
              "address_not_followed": len(addressed), "verb_form_not_listed": len(verbed),
              "read_and_write_beside_the_count": len(rows["read_and_write"])}
    worst = max(identity["share"] or 0, places["share"] or 0)
    if not (with_placeholder or on_places):
        level = "not_checked"          # no check applies: the pack has no identity rule and no place pattern that this trace touches
    else:
        level = "poor" if worst >= POOR_SHARE else "some" if (n_id or n_pl) else "none_found"
    checks = []
    for key, group, what, effect, change in CHECKS:
        of = with_placeholder if group == "identity" else len(on_places)
        ids = counted_id if key == "identity_not_read" else rows[key]
        row = {"key": key, "group": group, "count": len(ids), "of": of, "share": share(len(ids), of),
               "in_level": key not in BESIDE_KEYS, "change_in_the_pack": change,
               "what": what, "effect": effect, "examples": ids[:EXAMPLES]}
        if key in forms:
            row["forms"] = dict(forms[key].most_common())
        if key in SEE:
            row["see"] = dict(SEE[key])
        if key == "identity_not_read":
            # listed with the check, not counted by it (count, share, level and note leave them out)
            row["beside"] = [{"how": h, "count": hows[h], "counted": False, "what": w, "effect": eff,
                              "examples": [r for r in rows[key] if how[r] == h][:EXAMPLES]} for h, w, eff in BESIDE if hows[h]]
        checks.append(row)
    out = {"level": level, "heuristic": True, "poor_share": POOR_SHARE, "actions": actions,
           "identity": identity, "places": places, "checks": checks, "_records": rows, "_how": how}
    out["headline"] = headline(out)
    out["note"] = note(out)
    out["beside_note"] = beside_note(out)
    return out


# said with every count of identity_not_read: the check looks at the placeholder, not at what the record does with it
PLACEHOLDER_CAVEAT = ("A placeholder is counted whatever it stands for; a redacted password that no request presents "
                      "counts too, so a trace of such records is called poorly read although nothing in it is read wrongly.")
HEADLINE = "The pack reads part of this trace poorly."      # when what a rule of the pack can change is a tenth or more by itself
HEADLINE_TOOL = "The tool reads part of this trace poorly."   # when it takes the address checks, which no pack changes, to reach the tenth


def headline(c):
    """The sentence above the note; None unless the level is poor. It names the pack only when the records a rule of
    the pack can change (identity_not_read, write_form_not_known, delete_read_as_read) reach the tenth by themselves."""
    if c["level"] != "poor":
        return None
    i, p = c["identity"], c["places"]
    by_pack = max(i["share"] or 0, (p.get("verb_form_not_listed", 0) / p["records"]) if p["records"] else 0)
    return HEADLINE if by_pack >= c["poor_share"] else HEADLINE_TOOL


def note(c):
    """What follows the headline in the app's banner, on the pages and on the command line; None unless the level is
    poor. Each count is said with its cause. The records under read_and_write are not in it: see beside_note()."""
    if c["level"] != "poor":
        return None
    parts = []
    i, p = c["identity"], c["places"]
    if i["flagged"]:
        runs, other = i.get("left_as_anonymous_runs", 0), i.get("named_through_thread_by_another_credential", 0)
        same = i.get("named_through_thread_by_the_same_credential", 0)
        parts.append(f"{i['flagged']:,} of {i['records']:,} records that hold a credential placeholder were left without a named actor"
                     + (f" ({runs:,}) or were named through their thread by a credential that is not in their own text ({other:,})" if other else "")
                     + ("; 1 more was named only through its thread, by the same credential, and is not counted here" if same == 1 else
                        f"; {same:,} more were named only through their thread, by the same credential, and are not counted here" if same else ""))
    if p["flagged"]:
        a, v = p.get("address_not_followed", 0), p.get("verb_form_not_listed", 0)
        causes = ([f"{a:,} name{'s' if a == 1 else ''} or build{'s' if a == 1 else ''} an address in a way the place pattern does not follow "
                   "(no rule of a pack changes that)"] if a else []) \
            + ([f"{v:,} hold{'s' if v == 1 else ''} a write or a DELETE in a form the channel's write rule does not list"] if v else [])
        parts.append(f"{p['flagged']:,} of {p['records']:,} records on the pack's places {'is' if p['flagged'] == 1 else 'are'} likely read wrongly or not at all: "
                     + ", ".join(causes) + (f" ({a + v - p['flagged']:,} of them both)" if a + v > p["flagged"] else ""))
    return ("A heuristic count: " + "; ".join(parts) + ". " + (PLACEHOLDER_CAVEAT + " " if i["flagged"] else "") +
            "Deliveries through these records can be missing or wrong. "
            "Every count shown is what the pack read; none is corrected for this.")


def beside_note(c):
    """One sentence on the records under read_and_write, whatever the level; None when there are none. These records
    are read as written, so they are said apart from the note and never under the headline."""
    n = c["places"].get("read_and_write_beside_the_count", 0)
    if not n:
        return None
    return (f"Beside the count, a heuristic: {n:,} of {c['places']['records']:,} records on the pack's places "
            f"{'is' if n == 1 else 'are'} counted as a write of a place that a request before {'its' if n == 1 else 'their'} first write reads. "
            "The tool sees both requests; by counting rule R5 a record has one operation per place and the write wins, so the read and "
            "any delivery into the record are not counted. That is the counting rule, not a fault of the pack, and it does not raise the level. "
            "The possible deliveries into these records are listed apart and never counted.")


def public(c):
    return {k: v for k, v in c.items() if not k.startswith("_")}


def failed(error):
    """The report when the checks themselves could not run (a pack pattern this module cannot take apart): nothing is
    claimed, and the load goes on. The report never stops an analysis."""
    none = {"applies": False, "records": 0, "flagged": 0, "share": None}
    return {"level": "not_checked", "heuristic": True, "poor_share": POOR_SHARE, "actions": 0,
            "identity": dict(none, left_as_anonymous_runs=0, named_through_thread_by_another_credential=0,
                             named_through_thread_by_the_same_credential=0, named_by_a_handle=0),
            "places": dict(none, address_not_followed=0, verb_form_not_listed=0, read_and_write_beside_the_count=0),
            "checks": [], "headline": None, "note": None, "beside_note": None, "error": f"{type(error).__name__}: {error}"[:300],
            "_records": {k: [] for k in CHECK_KEYS}, "_how": {}}


# --------------------------------------------------------------------------- API

def _get(state, q):
    s = state.get("session")
    if s is None or not getattr(s, "loaded", False):
        raise LookupError("no dataset is loaded")
    c = s.coverage()
    key = q.get("check")
    if not key:
        return public(c)
    if key not in c["_records"]:
        raise ValueError("check is one of: " + ", ".join(CHECK_KEYS))
    try:
        offset, limit = max(0, int(q.get("offset", 0))), min(500, max(0, int(q.get("limit", 100))))
    except ValueError:
        raise ValueError("offset and limit are whole numbers") from None
    ids = c["_records"][key]
    how = c.get("_how", {}) if key == "identity_not_read" else {}
    rows = []
    for r in ids[offset:offset + limit]:
        if r not in s.by_id:
            continue
        row = dict(s.event_row(s.by_id[r]))
        if r in how:      # identity_not_read lists also the records beside the count; each row says which it is
            row["how"], row["counted"], row["how_text"] = how[r], HOW[how[r]][0], HOW[how[r]][1]
        rows.append(row)
    # counted: how many of the listed records count toward the share and the level. All of them, but for
    # identity_not_read (some of its records are listed beside the count) and for a check that is beside the count
    # as a whole (read_and_write: in_level false), where it is 0.
    counted = 0 if key in BESIDE_KEYS else sum(1 for r in ids if HOW[how[r]][0]) if how else len(ids)
    return {"check": key, "total": len(ids), "counted": counted, "offset": offset, "rows": rows}


GET = {"coverage": _get}
POST = {}
