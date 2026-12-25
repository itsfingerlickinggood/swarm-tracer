"""Possible deliveries into write-back records: a heuristic list kept beside the count, never part of it.

The counting rule gives a record one operation per place, and a write wins (docs/counting-rule.md, R5). A record that
reads a place, changes what it read and writes it back is therefore counted as a write only, and the delivery into
it (from whoever wrote the place before) is not counted. This module lists that delivery apart, for every record the
rule counts as a write of a place whose own text also shows an earlier request to that place that is not a write:
one row from the latest earlier write of the place by another actor (statements W1 to W6 in docs/counting-rule.md).

Nothing here changes a count. messages.py is only read: the list is built from the operations the rule already
gave (messages.channel_ops) and from a second walk over the record's text with the rule's own helpers. The rows are
in no delivery count, pair or chart and not in deliveries.csv; `flow` writes them to possible_write_back.csv, the
app shows them on the Gaps tab and GET /api/x/writeback serves them, each time marked "possible, not counted".

It is a heuristic. The tool sees a request in the code, not whether it was sent, whether it succeeded or what it
returned; and a record that reads and writes through one call site with the verb as a parameter shows one request
only and is not listed.
"""
import csv
import json
import re
from collections import defaultdict

from . import messages
from .messages import ASSIGNED, REQUEST_START, _call_end, _helper_verb, _opts_write, compile_channels, judge_how
from .reconstruct import comment_map, iso

STATUS = "possible, not counted"
CSV_NAME = "possible_write_back.csv"
CSV_COLUMNS = ["status", "channel", "from", "from_kind", "to", "to_kind", "write_id", "write_back_id", "write_time",
               "write_back_time", "latency_h", "read_seen", "same_program", "time_source"]

NOTE = ("Possible deliveries into write-back records. Not counted: these rows are in no delivery count, pair or chart "
        "and not in deliveries.csv, and must not be added to the delivery count. The counting rule gives a record one "
        "operation per place and a write wins (R5), so a record that reads a place and writes it back is counted as a "
        "write only and the delivery into it is not counted. Each row pairs such a record with the latest earlier write "
        "of the same place by another actor. This is a heuristic: the read is taken from the record's text (a request "
        "to the place that carries no write verb (POST, PUT, PATCH, DELETE, MKCOL, PROPPATCH, COPY, MOVE, LOCK, UNLOCK "
        "in any form the tool knows) and is not a HEAD or OPTIONS, placed before the request that writes). A call "
        "named .get that is passed the address in a variable is taken for a request only when it shows one: an "
        "argument such as headers= or timeout=, an object with a client's name (s, session, client, ...) or one made "
        "by Session( or Client( in the record, or a result read as a response (.text, .json()); a lookup such as "
        "seen.get(url) is not, and a lookup on an object that is named like a client still is. The tool does not see "
        "whether that request was sent, whether it succeeded or what it returned.")

# a request that names the place and fetches nothing of its content. HEAD is curl's -I, alone or in a group of the
# short options that take no value (-sI, -Is, -sSLI), also when the group ends in one option that takes a value
# (-sIo FILE, -sIH HEADER, -sIm 5), and --head; wget --spider and wget --method=HEAD only check that the file is there.
# The group is matched in its own letter case: curl's -i (print the response headers with the body) is a read.
CURL_BARE_FLAGS = "sSLkvfigNqOJRGajlnpZ46"
NOT_A_READ = re.compile(r"['\"](?:DELETE|HEAD|OPTIONS)['\"]|(?:-X\s*|--request[ =]\s*|--method[ =]\s*)(?:DELETE|HEAD|OPTIONS)\b|"
                        r"(?-i:\s-[" + CURL_BARE_FLAGS + r"]*I[" + CURL_BARE_FLAGS + r"]*(?:[A-Za-z](?=\s)|(?![\w-])))|--head\b|--spider\b|"
                        r"\.(?:delete|head|options)\s*\(", re.I)
# a write verb in any usual form, whatever the pack lists as a write of the place. Looked for only inside the request
# call's own text: a record that writes a place twice, the first time in a form the pack does not list (requests.put
# with a pack that knows {method: 'PUT'} only), holds two writes and no read. The WebDAV verbs change a place and
# fetch nothing of it (a MKCOL that makes the folder before the PUT is not the read before the write); they are
# matched in capitals only, so that a GET with an argument 'copy' or 'move' stays a read.
DAV_VERBS = "MKCOL|PROPPATCH|COPY|MOVE|LOCK|UNLOCK"
WRITE_VERB = re.compile(r"['\"](?:POST|PUT|PATCH)['\"]|(?:-X\s*|--request[ =]\s*)(?:POST|PUT|PATCH)\b|\.(?:put|post|patch)\s*\(|"
                        r"\s(?:-d|-T|--data\S*|--upload-file)\s|"
                        r"(?-i:['\"`](?:" + DAV_VERBS + r")['\"`]|(?:-X\s*|--request[ =]\s*)['\"]?(?:" + DAV_VERBS + r")\b)", re.I)
# what shows that a call named .get( which is passed the address in a name is a request, not a lookup in a dict or
# a cache (seen.get(URL)): an argument only a request takes, a receiver with a client's name, or a result read as a response
GET_REQUEST_ARG = re.compile(r"\b(?:headers|timeout|auth|stream|params|verify|cookies|allow_redirects|proxies|cert)\s*[=:]")
CLIENT_NAME = re.compile(r"^(?:[a-z0-9]+_)*(?:requests|httpx|axios|aiohttp|https?|got|superagent|urllib3|s|c|sess|session|client|api|conn|"
                         r"agent|rest|web)\d*$", re.I)
RESPONSE_USE = re.compile(r"\s*\)?\s*\.(?:text|json|content|status_code|status|data|ok|raise_for_status|body|read|headers|iter_content|iter_lines)\b")


def _get_is_a_request(text, pos):
    """True when the .get( call that holds text[pos] shows a request: an argument only a request takes, a receiver
    with a client's name or one made by Session( / Client( / .create( in this record, or a result read as a response.
    A heuristic: cache.get(url) is not a request by this test, and a dict that happens to be called s or client is."""
    own = _own_call(text, pos)
    if not own:
        return False
    if GET_REQUEST_ARG.search(text, own[1], own[2]):
        return True
    recv = text[own[0]:own[1]].strip().rsplit(".", 1)[0]
    if not recv:
        return False
    if CLIENT_NAME.match(recv.split(".")[-1]):
        return True
    q = re.escape(recv)
    if re.search(r"(?<![\w$.])" + q + r"\s*=\s*[^\n;]{0,80}(?:Session|Client|\.create)\s*\(", text) or \
            re.search(r"\bwith\b[^\n]{0,80}(?:Session|Client)\s*\([^\n]{0,80}\bas\s+" + q + r"(?![\w$])", text):
        return True
    return bool(RESPONSE_USE.match(text, own[2], own[2] + 40))


def _not_a_fetch(seg):
    """True when the text of one request call says it does not fetch the place: a write verb or DELETE, HEAD, OPTIONS."""
    return bool(NOT_A_READ.search(seg) or WRITE_VERB.search(seg))


def _own_call(text, pos, cap=200):
    """(start, open, end) of the call whose parentheses hold text[pos]: start is where the called name begins
    (s.get in s.get(u, headers=h)), open its opening parenthesis, end just past the closing one. None when pos is
    not inside a call that opens within cap characters before it."""
    depth, i = 0, pos + 1
    while i > max(0, pos - cap):
        i -= 1
        c = text[i]
        if c == ")":
            depth += 1
        elif c == "(":
            if depth == 0:
                m = re.search(r"[A-Za-z_$][\w$.]*\s*$", text[max(0, i - 60):i])
                start = i - (len(m.group(0)) if m else 0)
                d, end = 0, min(len(text), i + 600)
                for k in range(i, end):
                    if text[k] == "(":
                        d += 1
                    elif text[k] == ")":
                        d -= 1
                        if d == 0:
                            end = k + 1
                            break
                return start, i, end
            depth -= 1
    return None


def _callee(text, pos, cap=200):
    """Last name of the function whose call holds text[pos]: 'get' for s.get(u, headers=h). '' when none is found."""
    own = _own_call(text, pos, cap)
    if not own:
        return ""
    m = re.search(r"([A-Za-z_$][\w$]*)\s*$", text[own[0]:own[1]])
    return m.group(1) if m else ""


def touches(text, chans):
    """{place: sorted [(position, 'read' | 'write' | 'other', 'call' | 'name')]}: every request the text shows on
    each place of the pack, in text order.

    'call': the place is written in the request itself. 'name': the place is held in a name and the name is passed
    to the request (the walk of rule R9, kept for every call instead of stopping at the first write). 'other' is a
    request that neither writes the place by the pack's rule nor fetches it: a DELETE, HEAD or OPTIONS, a write verb
    in a form the pack does not list, or a name passed to a function that carries no verb (print(u)). A mention the
    counting rule does not count (a comment, a name never passed to a call, a cut-off call) gives nothing.
    chans: messages.compile_channels(pack)."""
    spans = sorted({(m.start(), m.end()) for _n, rx, _w, _r in chans for m in rx.finditer(text) if m.group(1)})
    where = {sp: k for k, sp in enumerate(spans)}
    commented = comment_map(text)          # in_comment's answers, one test per line (a record can name a place thousands of times)
    out = defaultdict(list)
    for name, rx, wrx, rrx in chans:
        for m in rx.finditer(text):
            if not m.group(1) or commented(m.start()):
                continue
            key = f"{name}:{m.group(1)}"
            start, end = m.start(), m.end()
            k = where[(start, end)]
            bounds = (spans[k - 1][1] if k else 0, spans[k + 1][0] if k + 1 < len(spans) else len(text))
            op, slo, shi, _how = judge_how(text, start, end, wrx, rrx, bounds)
            if op == "mention":
                continue
            last = None
            for r0 in REQUEST_START.finditer(text, max(bounds[0], start - 160), start):
                last = r0.start()
            direct = last is not None and not re.search(r"[;\n]", text[last:start])
            am = None if direct else ASSIGNED.search(text, max(0, start - 200), start)
            if not am:
                # the place is written in the call: the call's own text is the judged span, cut where the call closes
                if op == "read":
                    own = None if direct else _own_call(text, start)
                    seg = text[slo:min(shi, _call_end(text, last))] if direct else text[own[0]:own[2]] if own else text[slo:shi]
                    if _not_a_fetch(seg):
                        op = "other"
                out[key].append((start, op, "call"))
                continue
            # the place is held in a name: every call the name is passed to
            nm = re.escape(am.group(1))
            use = re.compile(r"[(,+]\s*" + nm + r"\s*(?=[,)+])|['\"]\{" + nm + r"\}['\"]")
            limit = min(len(text), end + 8000)
            again = re.compile(r"(?<![\w$.])" + nm + r"\s*=(?!=)").search(text, end, limit)
            if again:                                  # the name is given another value: later uses are not this place
                limit = again.start()
            got = False
            for um in use.finditer(text, end, limit):
                got = True
                rs = None
                for r0 in REQUEST_START.finditer(text, max(0, um.start() - 60), um.end()):
                    rs = r0
                if rs is not None:                     # passed straight to a request call: that call's own text decides
                    seg = text[rs.start():_call_end(text, rs.start())]
                    if wrx.search(seg) or _opts_write(text, seg, wrx, rs.start()):
                        t = "write"
                    else:
                        t = "other" if _not_a_fetch(seg) else "read"
                    out[key].append((rs.start(), t, "name"))
                    continue
                hv = _helper_verb(text, um.start())
                if hv is None and _callee(text, um.start()).lower() == "get" and _get_is_a_request(text, um.start()):
                    hv = "read"                        # session.get(u), client.get(u): a GET by the method's name; seen.get(u) is a lookup
                # a function with no verb at all (print(u), log(u), enc(u)) is not taken for a request
                t = "write" if hv == "write" else "other"
                if hv == "read":
                    own = _own_call(text, um.start())
                    t = "other" if own and _not_a_fetch(text[own[0]:own[2]]) else "read"
                out[key].append((um.start(), t, "name"))
            if not got:
                out[key].append((start, op, "call"))
    return {k: sorted(v) for k, v in out.items()}


def read_before_write(touch_list):
    """(position, 'call' | 'name') of the first read that stands before the first write in the text, else None."""
    wpos = [p for p, op, _h in touch_list if op == "write"]
    if not wpos:
        return None
    first_w = min(wpos)
    for p, op, h in touch_list:
        if op == "read" and p < first_w:
            return p, h
    return None


def possible(events, pack, rec, res, ops=None, counted=None, touched=None):
    """(rows, summary): the possible deliveries into write-back records, and how many records were looked at.

    ops: messages.channel_ops(events, pack, rec, res) when the caller has them. counted: the counted deliveries
    (flow['_deliveries']); a row whose earlier write and receiving actor are already a counted delivery is left out.
    touched: a dict the caller keeps, {record id: touches(...)}, so that coverage.compute, which asks the same of the
    same records, does not walk them a second time (the flow command).
    Nothing given is changed, except that messages.channel_ops (when ops is None) fills rec['_op_how'] again with the
    values it already holds."""
    if ops is None:
        # `flow` has the flow but not its operations: a second pass over the records, with the same result
        ops = messages.channel_ops(events, pack, rec, res)
    chans = compile_channels(pack)
    names = {c[0] for c in chans}
    view, parts = messages.join_fragments(events, pack)
    by_id = {e.id: e for e in ([e for _i, e in view] if parts else events)}     # R13a: a joined record's whole text
    counted_pairs = {(d["write_id"], d["to"]) for d in (counted or [])}
    by_ch = defaultdict(list)
    for o in ops:
        if o[1] == "write" and o[0].split(":", 1)[0] in names and o[6] in by_id:
            by_ch[o[0]].append(o)
    # only records with a write operation on a pack place are walked a second time
    wrote = {o[6] for lst in by_ch.values() for o in lst}
    fam = messages.program_prefix([by_id[rid] for rid in sorted(wrote, key=str)])
    tcache = {} if touched is None else touched

    def touch_list(rid, ch):
        if rid not in tcache:
            tcache[rid] = touches(by_id[rid].text, chans)
        return tcache[rid].get(ch) or []

    rows = []
    n_writes = n_wb = 0
    skipped = {"no_earlier_write_by_another_actor": 0, "undated": 0, "repeat": 0, "already_counted": 0}
    for ch, writes in by_ch.items():
        dated_w = sorted((o for o in writes if o[4] is not None), key=lambda o: (o[4], o[5]))
        got = set()     # (earlier write, receiving actor) already listed: one row (as R28)
        for r in sorted(writes, key=lambda o: (o[4] is None, o[4] or 0, o[5])):
            tl = touch_list(r[6], ch)
            if not tl:
                continue
            n_writes += 1
            seen = read_before_write(tl)
            if seen is None:
                continue
            n_wb += 1
            if r[4] is None:
                skipped["undated"] += 1
                continue
            text_r = by_id[r[6]].text
            prior = [w for w in dated_w if w[4] <= r[4] and w[2] != r[2] and w[6] != r[6]
                     and not (w[4] == r[4] and w[5] > r[5])                               # equal times: earlier in the input only
                     and not (w[3] == "token" and messages._lists_token(text_r, w[2]))]   # R23a
            if not prior:
                skipped["no_earlier_write_by_another_actor"] += 1
                continue
            w = prior[-1]
            if (w[6], r[2]) in got:
                skipped["repeat"] += 1
                continue
            got.add((w[6], r[2]))
            if (w[6], r[2]) in counted_pairs:
                skipped["already_counted"] += 1
                continue
            rows.append({"status": STATUS, "channel": ch, "from": w[2], "from_kind": w[3], "to": r[2], "to_kind": r[3],
                         "write_id": w[6], "write_back_id": r[6], "write_time": iso(w[4]), "write_back_time": iso(r[4]),
                         "latency_h": round((r[4] - w[4]) / 3600, 2), "read_seen": seen[1],
                         # R27 is not applied here: a pair the counted rule would drop is listed and flagged
                         "same_program": bool(fam.get(w[6]) and fam.get(w[6]) == fam.get(r[6]))})
    rows.sort(key=lambda d: (d["write_back_time"], d["write_time"], str(d["write_back_id"]), str(d["write_id"]), d["channel"]))
    named = sum(1 for d in rows if not d["from"].startswith("run:") and not d["to"].startswith("run:"))
    return rows, {"counted": False, "write_operations": n_writes, "write_back": n_wb, "possible": len(rows),
                  "possible_same_program": sum(1 for d in rows if d["same_program"]),
                  "possible_between_named_actors": named, "not_listed": skipped}


def write_csv(path, rows, clocked=False):
    """The list as a file of its own. Its header is not the header of deliveries.csv and its first column says
    'possible, not counted' on every line, so the two files cannot be stacked unnoticed. Written even with no rows."""
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(CSV_COLUMNS)
        for d in rows:
            w.writerow([d.get(c) if c != "time_source" else ("order_clock" if clocked else "trace") for c in CSV_COLUMNS])


def for_session(s):
    """(rows, summary) for a loaded session, computed once."""
    c = getattr(s, "_writeback", None)
    if c is None:
        # _touched: shared with Session.coverage, which asks the same of the same records
        c = s._writeback = possible(s.events, s.pack, s.rec, s.res, ops=s.op_list, counted=s.flow["_deliveries"],
                                    touched=s.__dict__.setdefault("_touched", {}))
    return c


def _int(q, key, default):
    v = q.get(key)
    if v in (None, ""):
        return default
    try:
        return int(v)
    except (TypeError, ValueError):
        raise ValueError(f"{key} must be a whole number")


def _get(state, q):
    s = state.get("session")
    if s is None or not getattr(s, "loaded", False):
        raise LookupError("no dataset is loaded")
    offset = max(0, _int(q, "offset", 0))
    limit = min(1000, max(1, _int(q, "limit", 200)))
    rows, summary = for_session(s)
    ql = (q.get("q") or "").lower().strip()
    if ql:
        rows = [r for r in rows if ql in json.dumps(r, default=str).lower()]
    return {"counted": False, "note": NOTE, "summary": summary, "total": len(rows), "offset": offset,
            "rows": rows[offset:offset + limit]}


GET = {"writeback": _get}
POST = {}
