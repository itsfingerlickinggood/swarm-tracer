"""Event model and input adapters for agent traces.

Any CSV, JSONL or JSON file, or a folder of them, becomes a list of Event objects.

How a file is read:
- Fields are found by name (aliases below) per file, choosing the alias that most rows
  actually carry. Any role can be named explicitly with a mapping; dotted paths reach
  into nested JSON (for example meta.agent).
- A record with no text field keeps its other fields, as compact JSON, as its text, so
  any record can be searched and tagged.
- A record holding a list of chat messages (messages: [{role, content}, ...]) is
  expanded into one event per message, linked in order.
- A record with no id gets one from its file and line.
- A record that only points at another loaded record (for example a "save" event that
  references a revision that carries the text and time) is dropped as a duplicate.
- In a folder, files whose rows have neither a time nor a parent are treated as
  reference tables (for example per-page or per-user summaries) and are not loaded as
  events; the read report lists them.

- Files in a known agent-framework format (OpenTelemetry GenAI spans, OpenAI Agents SDK,
  LangSmith, Langfuse, AutoGen/AG2, CrewAI, MCP JSON-RPC logs, chat transcripts) are detected
  from their shape and read by readers.py; the read report names the format.
- A "to" field (recipient, receiver, handoff target ...) marks a record addressed to another
  actor: a logged direct message.

LAST_REPORT holds how the last load read each file, for the app to show.
"""
import csv
import datetime as dt
import json
import os
import re
import sys
from dataclasses import dataclass, field
from typing import Optional

csv.field_size_limit(sys.maxsize)

ALIASES = {
    "id": ["id", "event_id", "rev_id", "record_id", "msg_id", "message_id", "span_id", "run_id", "uuid", "guid", "key"],
    "text": ["text", "content", "body", "message", "msg", "payload", "output", "outputs", "completion", "response",
             "prompt", "input", "inputs", "value"],
    "kind": ["kind", "event_type", "type", "run_type", "role", "category"],
    "parent": ["parent_id", "parent_span_id", "parent_run_id", "reply_to", "in_reply_to", "parent", "diff_base",
               "related_event_id", "thread_parent", "caused_by"],
    "actor": ["agent_id", "agent_name", "actor", "actor_label", "label", "sender", "author", "from", "user",
              "username", "agent", "speaker", "participant", "source_agent",
              # network addresses are the weakest identity; used only when nothing else names the actor
              "ip16", "ip", "client_ip", "remote_addr"],
    "time": ["time_utc", "time_stamp", "timestamp", "created_at", "sent_at", "start_time", "time", "ts", "date",
             "datetime", "write_date", "created"],
    "tool": ["tool", "tool_name", "function", "function_name"],
    "channel": ["channel", "page_key", "page_id", "page", "thread_id", "thread", "conversation_id", "conversation",
                "room", "room_id", "topic", "session_id", "trace_id", "issue", "repo", "board"],
    "ref": ["revision_ref", "ref", "ref_id", "record_ref", "target_id"],
    # who a record is addressed to: a logged direct message or handoff (messages.py)
    "to": ["to", "recipient", "receiver", "target_agent", "to_agent", "handoff_to", "recipient_name", "addressee"],
}
TEXT_FIELDS_TO_SKIP_IN_FALLBACK = {"hunks", "source_refs", "body_sha256"}
# roles read through a chain of fields, record by record: the first non-empty wins
CHAIN_ROLES = {"actor", "parent", "channel", "time", "kind"}
WEAK_ACTOR_FIELDS = {"ip16", "ip", "client_ip", "remote_addr"}

LAST_REPORT = {"files": [], "skipped_files": [], "dropped_pointer_records": 0, "format": None, "stray_times": None}


@dataclass
class Event:
    id: str
    text: str
    kind: str = ""
    parent: Optional[str] = None
    actor: Optional[str] = None
    time: Optional[dt.datetime] = None
    tool: Optional[str] = None
    channel: Optional[str] = None
    ref: Optional[str] = None
    to: Optional[str] = None
    text_from_fields: bool = False
    raw: dict = field(default_factory=dict, repr=False)


class LazyEvent(Event):
    """An Event whose text is not held in memory: it is read back from the source file through the
    on-disk record index (recindex.py) when asked for. A session restored from the cache of a very
    large file holds these instead of Events. Setting text keeps it in memory as usual."""

    @property
    def text(self):
        t = self.__dict__.get("_text")
        if t is None:
            from . import recindex
            t = recindex.fetch_text(self.__dict__.get("_src"), self.id)
        return t

    @text.setter
    def text(self, v):
        self.__dict__["_text"] = v


def _lazy_event(src, fields):
    """Unpickle a LazyEvent (cache.py writes them for large inputs): every field but the text."""
    e = LazyEvent.__new__(LazyEvent)
    e.__dict__.update(fields)
    e.__dict__["_text"] = None
    e.__dict__["_src"] = src
    return e


def parse_time(s):
    if s is None or s == "" or isinstance(s, (list, dict, bool)):
        return None
    if isinstance(s, (int, float)):
        try:
            v = float(s)                     # an integer of hundreds of digits does not fit a float
            if v > 1e12:  # milliseconds
                v /= 1000
            return dt.datetime.fromtimestamp(v, dt.timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    s = str(s).strip()
    try:
        if re.fullmatch(r"\d{13}", s):
            return dt.datetime.fromtimestamp(int(s) / 1000, dt.timezone.utc)
        if re.fullmatch(r"\d{10}(\.\d+)?", s):
            return dt.datetime.fromtimestamp(float(s), dt.timezone.utc)
        d = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
        d = d if d.tzinfo else d.replace(tzinfo=dt.timezone.utc)
        d.astimezone(dt.timezone.utc)        # year 1 or 9999 with an offset has no UTC form: not a usable time
        return d
    except (OverflowError, OSError, ValueError):
        return None


# ---- the order-only clock --------------------------------------------------------------------------------
# A trace with no time on any record cannot be ordered, so the tool finds no delivery, no replay and no alarm
# in it. When the file lists its records in the order they happened, that order can stand in for the clock:
# each record gets a time from its position. It is opt-in (--order-clock, or SWARM_TRACER_ORDER_CLOCK=1),
# because the result says who came before whom and nothing about when, how long or how fast. The year 2000
# marks the times as not real, as the step clock of the v2.3.0 measurements does (readers_public.step_clock).
ORDER_STEP_SECONDS = 60
ORDER_BASE = dt.datetime(2000, 1, 1, tzinfo=dt.timezone.utc)
ORDER_CLOCK_ENV = "SWARM_TRACER_ORDER_CLOCK"


def order_clock_on():
    """True when the user asked for the order-only clock."""
    return os.environ.get(ORDER_CLOCK_ENV, "").strip().lower() not in ("", "0", "no", "false", "off")


def apply_order_clock(events, step=ORDER_STEP_SECONDS):
    """Give every record a time from its position (record i = ORDER_BASE + i * step seconds), only when no
    record has a time: a trace with some times and some gaps is left as it is. True when the clock was set."""
    if len(events) < 2 or any(e.time for e in events):
        return False
    for i, e in enumerate(events):
        e.time = ORDER_BASE + dt.timedelta(seconds=i * step)
    return True


def get_path(obj, dotted):
    cur = obj
    for part in dotted.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return None
    return cur


def _scalar(v):
    """Lists keep their first non-empty element; dicts become compact JSON."""
    if isinstance(v, list):
        v = next((x for x in v if x not in (None, "", [])), None)
    if isinstance(v, dict):
        return json.dumps(v, ensure_ascii=False, sort_keys=True)[:2000]
    return v


def resolve_columns(rows, mapping):
    """{role: [fields]} for this file. An explicit mapping gives one field. Otherwise, for
    chain roles, every alias some rows carry, in priority order; for id and text, the first
    alias at least half the rows carry, else the best covered. The sample is spread over
    the whole file so a field used only by later rows is still seen."""
    step = max(1, len(rows) // 4000)
    sample = [r for r in rows[::step] if isinstance(r, dict)]
    n = max(1, len(sample))
    out = {}
    for role, aliases in ALIASES.items():
        if role in mapping and mapping[role]:
            out[role] = [mapping[role]]
            continue
        cover = [(a, sum(1 for r in sample if r.get(a) not in (None, "", []))) for a in aliases]
        if role in CHAIN_ROLES:
            # chains take any field some rows use, even rarely (a handful of reverts may be the
            # only rows with a parent link), so presence is checked on every row
            present = [a for a in aliases if any(isinstance(r, dict) and r.get(a) not in (None, "", []) for r in rows)]
        else:
            present = [a for a, c in cover if c >= max(1, 0.01 * n)]
        if not present:
            continue
        if role in CHAIN_ROLES:
            out[role] = present
        else:
            first = next((a for a, c in cover if c >= 0.5 * n), None)
            out[role] = [first or max(cover, key=lambda x: x[1])[0]]
    # id and text fields are not reused by other roles
    taken = {f for r in ("id", "text") for f in out.get(r, [])}
    for role in list(out):
        if role not in ("id", "text") and role not in mapping:
            out[role] = [f for f in out[role] if f not in taken]
            if not out[role]:
                del out[role]
    return out


def _fallback_text(row, cols):
    keep = {k: v for k, v in row.items() if k not in TEXT_FIELDS_TO_SKIP_IN_FALLBACK and k != cols.get("id")
            and v not in (None, "", [], {})}
    return json.dumps(keep, ensure_ascii=False, sort_keys=True)[:20000]


_SURROGATE = re.compile("[\ud800-\udfff]")


def _printable(v):
    """Text that can be written out as UTF-8: a lone surrogate (JSON can carry one as \\ud800) becomes U+FFFD,
    so no report, export or reply fails on it later."""
    return _SURROGATE.sub("\ufffd", v) if _SURROGATE.search(v) else v


def _first_tool_name(calls):
    """The function name of the first tool call of a chat message, whatever shape the field has."""
    first = calls[0] if isinstance(calls, list) and calls else calls
    fn = first.get("function") if isinstance(first, dict) else None
    name = fn.get("name") if isinstance(fn, dict) else None
    return name if isinstance(name, (str, int, float)) else None


def _events_from_row(row, cols, stem, line):
    def g(role):
        for f in cols.get(role, []):
            v = _scalar(get_path(row, f))
            if v not in (None, "", []):
                if role == "actor" and f in WEAK_ACTOR_FIELDS:
                    return f"ip {v}"
                return v
        return None

    def graw(role):
        for f in cols.get(role, []):
            v = get_path(row, f)
            if v not in (None, "", []):
                return v
        return None
    s = lambda v: None if v in (None, "") else _printable(str(v))
    rid = s(g("id")) or f"{stem}:{line}"
    msgs = row.get("messages") if isinstance(row, dict) else None
    if isinstance(msgs, list) and msgs and all(isinstance(m, dict) for m in msgs) and any("content" in m for m in msgs):
        out, prev = [], s(g("parent"))
        for i, m in enumerate(msgs):
            content = m.get("content")
            if isinstance(content, list):  # content parts
                content = " ".join(str(p.get("text", p)) if isinstance(p, dict) else str(p) for p in content)
            mid = f"{rid}#{i}"
            out.append(Event(id=mid, text="" if content is None else _printable(str(content)),
                             kind=str(m.get("role") or "message"), parent=prev,
                             actor=s(m.get("name") or m.get("role")), time=parse_time(m.get("timestamp") or g("time")),
                             tool=s(_first_tool_name(m.get("tool_calls"))),
                             channel=s(g("channel")) or rid,
                             to=s(m.get("to") or m.get("recipient")), raw={}))
            prev = mid
        return out
    text = g("text")
    fallback = text is None
    return [Event(
        id=rid,
        text=_printable(_fallback_text(row, cols) if fallback else str(text)),
        kind=s(g("kind")) or stem,
        parent=s(g("parent")),
        actor=s(g("actor")),
        time=parse_time(graw("time")),
        tool=s(g("tool")),
        channel=s(g("channel")),
        ref=s(g("ref")),
        to=s(g("to")),
        text_from_fields=fallback,
        raw={},
    )]


READ_NOTES = {}   # path -> notes about how it was read (encoding fallback, unreadable lines)


def _encoding(path):
    """utf-8 (with or without a byte-order mark) when the file is valid utf-8, else cp1252, which
    accepts every byte; the read report says so."""
    import codecs
    dec = codecs.getincrementaldecoder("utf-8")()
    name = os.path.basename(path)
    try:
        with open(path, "rb") as f:          # in chunks, so a large file is not held twice in memory
            first = True
            for chunk in iter(lambda: f.read(8 << 20), b""):
                if first and chunk[:2] in (b"\xff\xfe", b"\xfe\xff"):
                    raise ValueError(f"{name} is encoded as UTF-16 (it starts with a UTF-16 byte-order mark), which this tool "
                                     "does not read; save it as UTF-8 and load it again")
                first = False
                if b"\0" in chunk:
                    raise ValueError(f"{name} contains NUL (0x00) bytes: it is binary or UTF-16 text, not a UTF-8 "
                                     "trace file; save it as UTF-8 and load it again")
                dec.decode(chunk)
        dec.decode(b"", final=True)
        return "utf-8-sig"
    except UnicodeDecodeError:
        return "cp1252"


def _read_rows(path):
    ext = os.path.splitext(path)[1].lower()
    enc = _encoding(path)
    notes = READ_NOTES.setdefault(path, {})
    if enc != "utf-8-sig":
        notes["encoding"] = f"not valid UTF-8; read as {enc} (Windows Latin-1), so some characters may be wrong"
    if ext in (".csv", ".tsv"):
        with open(path, encoding=enc, errors="replace", newline="") as f:
            try:
                return list(csv.DictReader(f, delimiter="\t" if ext == ".tsv" else ","))
            except csv.Error as e:
                raise ValueError(f"{os.path.basename(path)} could not be read as {ext[1:].upper()}: {e}") from None
    with open(path, encoding=enc, errors="replace") as f:
        head = f.read(2048)
        f.seek(0)
        data = whole = None
        if ext == ".json" or head.lstrip().startswith("["):
            whole = True
            try:
                data = json.load(f)
            except RecursionError:
                if ext == ".json":
                    raise ValueError(f"{os.path.basename(path)} is nested too deeply to read as JSON "
                                     "(hundreds of levels); flatten it or send the records as a list") from None
                whole = False
            except ValueError as e:              # not JSON, or a number too long to read
                if ext == ".json":
                    raise ValueError(f"{os.path.basename(path)} is not valid JSON: {e}") from None
                whole = False
            # a file of another extension that starts with "[" is a JSON list only if it reads as one and holds
            # records; a log whose lines start with a bracketed time or name ("[10:00:01] agent-a ...") is read
            # line by line, as formats.md says
            if whole and ext != ".json" and not (isinstance(data, list) and any(isinstance(r, dict) for r in data)):
                whole = False
            if not whole:
                f.seek(0)
        if whole:
            if data is None or not isinstance(data, (dict, list)):
                raise ValueError(f"{os.path.basename(path)} holds a JSON {'null' if data is None else type(data).__name__}, "
                                 "not a list of records or an object that holds one")
            if isinstance(data, dict):  # {"data": [...]} or {"events": [...]}
                lists = [v for v in data.values() if isinstance(v, list) and v and isinstance(v[0], dict)]
                data = max(lists, key=len) if lists else [data]
            return [r for r in data if isinstance(r, dict)]
        rows, plain = [], []
        for n, line in enumerate(f, start=1):
            line = line.strip()
            if line:
                try:
                    obj = json.loads(line)
                except (ValueError, RecursionError):     # not JSON, or a number too long to read
                    plain.append({"line": n, "text": line})
                    continue
                if isinstance(obj, dict):
                    rows.append(obj)
                else:
                    plain.append({"line": n, "text": line})
        # a plain text log (.txt or .log): when most lines are not JSON objects, each line is one record
        if ext in (".txt", ".log") and len(plain) > len(rows):
            return plain + [{"line": 0, "text": json.dumps(r, ensure_ascii=False)} for r in rows]
        if plain:   # JSON lines that could not be read are left out, and the read report says which
            notes["unreadable_lines"] = len(plain)
            notes["unreadable_line_numbers"] = [p["line"] for p in plain[:20]]
        return rows


def load_file(path, mapping=None, rows=None):
    """Events from one file. rows, when given, are the file's rows already read (live mode reads a
    growing JSON-lines file incrementally and passes what it has read so far)."""
    rows = _read_rows(path) if rows is None else rows
    stem = os.path.splitext(os.path.basename(path))[0]
    from . import readers
    fmt = None
    if not mapping:
        # a known agent-framework format (OpenTelemetry, LangSmith, AutoGen, MCP ...) is read by its
        # own reader into fixed fields; anything else is read by field name
        try:
            fmt, rows = readers.read(rows, stem)
        except (TypeError, AttributeError, KeyError, IndexError, OverflowError) as e:
            raise ValueError(f"{os.path.basename(path)} looks like an agent-framework export, but a field in it has a "
                             f"shape its reader does not expect ({type(e).__name__}: {e}). Check the file, or name the "
                             "columns yourself with --map (or the app's column mapping) to read it by field name.") from None
    cols = dict(readers.COLUMNS) if fmt else resolve_columns(rows, mapping or {})
    events = []
    for i, r in enumerate(rows, start=1):
        events.extend(_events_from_row(r, cols, stem, i))
    renamed = _rename_repeated_ids(events)
    info = {**READ_NOTES.pop(path, {}), **({"repeated_ids": renamed} if renamed else {}), "file": os.path.basename(path), "format": readers.label(fmt), "format_key": fmt,
            "rows": len(rows), "events": len(events),
            # for a known format, where its reader took each field from
            "fields": readers.SOURCE_FIELDS.get(fmt, cols) if fmt else cols,
            "text_from_fields": sum(1 for e in events if e.text_from_fields),
            "with_time": sum(1 for e in events if e.time), "with_parent": sum(1 for e in events if e.parent)}
    return events, info


def _rename_repeated_ids(events):
    """Two records in one file with the same id would collapse into one (every lookup is by id). The
    first keeps its id; later ones become id~2, id~3, ... (a suffix no real id is likely to carry).
    Returns {"records": how many were renamed, "ids": how many distinct ids repeat, "examples": [...]}."""
    seen, repeats, examples = {}, 0, []
    taken = {e.id for e in events}
    for e in events:
        n = seen.get(e.id, 0) + 1
        seen[e.id] = n
        if n == 1:
            continue
        old = e.id
        new = f"{old}~{n}"
        while new in taken:
            n += 1
            new = f"{old}~{n}"
        seen[old] = n
        taken.add(new)
        e.id = new
        repeats += 1
        if len(examples) < 5:
            examples.append(f"{old} -> {new}")
    if not repeats:
        return None
    return {"records": repeats, "ids": sum(1 for v in seen.values() if v > 1), "examples": examples}


def _is_event_table(info):
    return info["rows"] and (info["with_time"] >= 0.5 * info["rows"] or info["with_parent"] >= 0.5 * info["rows"])


DATA_EXTS = (".jsonl", ".json", ".csv", ".tsv", ".txt", ".log")


def load(path_or_paths, mapping=None, rows=None):
    """Load one file, a list of files, or a folder. Returns events in file order, files in
    the order given (folders: event tables only, sorted by name). rows: {path: rows already read}
    for files whose rows the caller has parsed itself (see load_file)."""
    mapping = mapping or {}
    LAST_REPORT.update({"files": [], "skipped_files": [], "dropped_pointer_records": 0, "format": None, "stray_times": None})
    if isinstance(path_or_paths, (list, tuple)):
        paths, from_folder = list(path_or_paths), False
    elif os.path.isdir(path_or_paths):
        # regular files only: a pipe or device named like a trace file would block or never end
        paths = sorted(os.path.join(path_or_paths, f) for f in os.listdir(path_or_paths)
                       if os.path.splitext(f)[1].lower() in DATA_EXTS and not f.startswith(".")
                       and os.path.isfile(os.path.join(path_or_paths, f)))
        from_folder = True
    else:
        paths, from_folder = [path_or_paths], False
    rows = rows or {}
    read = [load_file(p, mapping, rows.get(p)) for p in paths]
    # in a folder, files whose rows have no time and no parent are reference tables, set aside, but
    # only when some file does look like an event log; a folder of plain logs is kept whole
    tables = [_is_event_table(info) for _, info in read]
    loaded = []
    for (evs, info), is_table in zip(read, tables):
        if from_folder and len(paths) > 1 and any(tables) and not is_table:
            LAST_REPORT["skipped_files"].append({**info, "reason": "reference table: rows have no time and no parent"})
            continue
        loaded.append((evs, info))
    # ids must be unique across files
    seen, events = set(), []
    for evs, info in loaded:
        clash = any(e.id in seen for e in evs)
        stem = os.path.splitext(info["file"])[0]
        for e in evs:
            if clash:
                e.id = f"{stem}:{e.id}"
            seen.add(e.id)
        events.extend(evs)
        LAST_REPORT["files"].append(info)
    fmts = []
    for info in LAST_REPORT["files"]:
        if info.get("format") and info["format"] not in fmts:
            fmts.append(info["format"])
    LAST_REPORT["format"] = ", ".join(fmts) or None
    # drop records that only point at another loaded record that carries the content
    by_id = {e.id: e for e in events}
    kept = []
    for e in events:
        tgt = by_id.get(e.ref) if e.ref else None
        if tgt is not None and tgt is not e and e.text_from_fields and not tgt.text_from_fields:
            LAST_REPORT["dropped_pointer_records"] += 1
            continue
        kept.append(e)
    LAST_REPORT["stray_times"] = set_aside_stray_times(kept)
    return kept


# ---- stray times ------------------------------------------------------------------------------------------
# A time field of 0 reads as 1970-01-01 and an unset one as year 1. One such record among thousands dated 2026
# makes the trace "span" 56 or 2,025 years: every chart and alarm that walks the trace hour by hour then walks
# half a million or 17 million empty hours (minutes of work and gigabytes of memory for a three-record file), and
# every share "of the span" is wrong. Records dated before 1990 or after 2100 are therefore read as undated when
# the trace also holds times inside that range, and the read report says how many and shows examples. They stay
# in every count. A time inside the range is never cleared, however far it lies from the rest: a trace that
# really spans years keeps every time, and so does a late read of an old write.
STRAY_YEARS = 5
STRAY_RANGE = (1990, 2100)
KEEP_STRAY_ENV = "SWARM_TRACER_KEEP_STRAY_TIMES"


def set_aside_stray_times(events, years=STRAY_YEARS):
    """Clear the time of the records dated before 1990 or after 2100 (a default value, not a moment: 0 reads as
    1970-01-01, an unset time as year 1) when the trace also holds times inside that range. When every time is
    outside it, they are kept if they lie within `years` of each other (a clock that counts from zero) and all
    cleared otherwise. Returns {"records": n, "years": years, "range": [1990, 2100], "examples": [...]} or None.
    SWARM_TRACER_KEEP_STRAY_TIMES=1 turns it off."""
    if os.environ.get(KEEP_STRAY_ENV, "").strip().lower() not in ("", "0", "no", "false", "off"):
        return None
    dated = []
    for e in events:
        if e.time:
            try:
                dated.append((e.time.timestamp(), e))
            except (OverflowError, OSError, ValueError):
                continue
    lo = dt.datetime(STRAY_RANGE[0], 1, 1, tzinfo=dt.timezone.utc).timestamp()
    hi = dt.datetime(STRAY_RANGE[1], 1, 1, tzinfo=dt.timezone.utc).timestamp()
    far = [(t, e) for t, e in dated if not lo <= t < hi]
    if not far:
        return None
    if len(far) == len(dated) and max(t for t, _ in far) - min(t for t, _ in far) <= years * 365.25 * 86400:
        return None
    examples = [f"{e.id}: {e.time.isoformat()}" for _, e in far[:3]]
    for _, e in far:
        e.time = None
    return {"records": len(far), "years": years, "range": list(STRAY_RANGE), "examples": examples}
