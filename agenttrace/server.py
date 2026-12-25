"""Local web server for the Swarm Tracer app.

    python3 -m agenttrace serve [--input FILE --pack PACK] [--port 8010]

Serves the app from agenttrace/app/ and a JSON API on 127.0.0.1 only. GET /api/routes lists every route with
its parameters (agenttrace/routeindex.py; the same list with no server running: python3 -m agenttrace routes).
A path under /api/ that no route answers gets a JSON 404 that names /api/routes.

    GET  /api/events?q=&kind=&actor=&intent=&tag=&hour=&channels=1&offset=&limit=
                                        at most 500 rows a call (pairs 500, list 1,000), whatever limit says:
                                        page with offset until the rows add up to "total" (MAX_ROWS below)

Uploaded files are written to a private temporary folder for analysis and are not sent
anywhere; a replaced upload's folder is deleted.

Safety (agenttrace/tests/test_security.py):
- binds 127.0.0.1 only; requests whose Host is not a loopback name are refused (DNS rebinding), and
  POSTs whose Origin is another site are refused (a web page cannot drive this server);
- paths that live mode and Compare read must lie under an allowed folder (allowed_roots(): SWARM_TRACER_DATA, --allow-path, the --input folder, the bundled samples) and be a
  regular file with a trace extension or a folder, with no '..' and no link out of the allowed folders; packs are names from
  agenttrace/packs only;
- request bodies are capped: uploads at MAX_UPLOAD (2 GB, SWARM_TRACER_MAX_UPLOAD), JSON at 1 MB
  (a few routes that take a file more, see X_BODY_LIMITS);
- an upload's body is received before the load lock is taken, so a slow or stalled sender holds its own connection
  and nothing else; a request body with no byte for BODY_IDLE_S seconds (120, SWARM_TRACER_UPLOAD_IDLE, read as a
  whole number from 0 to 86,400; 0 or less waits for ever) is given up: an upload or a staged file with a 400, a JSON
  body with a 400, and a body declared larger than the route's limit with the 413 that names the limit. The limit is
  on silence, not on the whole body: a sender that keeps sending a byte now and then is not given up;
- at most MAX_RECEIVING bodies (4, SWARM_TRACER_MAX_RECEIVING, 1 to 64) of /api/upload and /api/stage are received
  at once; one more is read and dropped, never stored, and answered with a 409, so the bodies still arriving take at
  most that many times the upload limit on disk. Folder batches already staged are not counted by it;
- bad input is a 4xx with a message, never a traceback; the request log has no query strings and
  the AI key is never logged;
- every response says X-Content-Type-Options: nosniff; the app's pages get a Content-Security-Policy. The AI endpoint forwards the brief, selected event traces and the chat to the
provider the user configures; the API key is used for that one request and not stored.
"""
import atexit
import contextlib
import json
import mimetypes
import os
import re
import shutil
import socket
import stat
import sys
import tempfile
import threading
import time
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import ai, extensions, insight, routeindex
from .session import Session, list_packs

PKG_DIR = os.path.dirname(os.path.abspath(__file__))
APP_DIR = os.path.join(PKG_DIR, "app")


def _env_int(name, default, lo=None, hi=None):
    """A whole number from the environment. Unset, empty or not a number: the default. With lo and hi, a value
    outside them is read as the nearest one inside (a huge idle limit made every upload fail with an overflow)."""
    try:
        n = int(os.environ.get(name) or default)
    except ValueError:
        n = default
    if lo is not None:
        n = max(lo, n)
    if hi is not None:
        n = min(hi, n)
    return n


MAX_UPLOAD = _env_int("SWARM_TRACER_MAX_UPLOAD", 2 * 1024 ** 3)   # 2 GB per upload (and per staged folder)
MAX_JSON = 1_000_000                                               # JSON request bodies
X_BODY_LIMITS = {"pack_suggest": 200 * 1024 ** 2,                  # /api/x routes that take a file, not JSON
                 "groundtruth_truth": 200 * 1024 ** 2,
                 "case": 20 * 1024 ** 2}
MAX_BATCH_FILES = 5000
MAX_ROWS = {"events": 500, "pairs": 500, "list": 1000}             # rows a call, whatever limit says (agenttrace/routeindex.py prints these)
TRACE_EXTS = (".csv", ".jsonl", ".json", ".tsv", ".txt", ".log")
LOOPBACK = {"127.0.0.1", "localhost", "::1", "[::1]"}
# 'unsafe-inline' for scripts only because core.js still has two inline onclick handlers (recordDossier's
# "Ask the AI" buttons); once those use addEventListener, drop it from script-src.
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
       "img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self'; object-src 'none'; "
       "base-uri 'none'; form-action 'self'; frame-ancestors 'none'")

STATE = {"session": Session(), "busy": False, "error": None, "lock": threading.Lock(), "upload_dir": None,
         # live mode and Compare call these on every path and pack the app sends (see live.py, compare.py)
         "path_guard": lambda p, **kw: check_data_path(p, **kw), "pack_guard": lambda p: check_pack(p)}
# Upload folders (real paths) whose body is still arriving: the body is received before the load lock is taken, so
# a slow sender holds nothing but its own connection. STATE["receiving"] is this same set: live mode's start refuses
# while it is non-empty (live.live_start), as it did when a receiving upload still counted as "busy".
RECEIVING = set()
STATE["receiving"] = RECEIVING
_RECEIVING_GUARD = threading.Lock()   # held to make an upload folder and note it, and to sweep the others: never across a read
# seconds without a byte before a request body is given up. 0 (or less, read as 0): wait for ever. More than a day is read as a day
BODY_IDLE_S = _env_int("SWARM_TRACER_UPLOAD_IDLE", 120, 0, 86400)
# Bodies of /api/upload and /api/stage that may be arriving at once. One more is refused (409) before a byte of it is
# stored, so the bodies still arriving take at most MAX_RECEIVING x MAX_UPLOAD on disk. STAGING holds one token for each
# /api/stage body on its way (they are not in RECEIVING: live mode waits for uploads only, as before).
MAX_RECEIVING = _env_int("SWARM_TRACER_MAX_RECEIVING", 4, 1, 64)
STAGING = set()
TOO_MANY = ("{n} uploads are still arriving, and this server receives at most {cap} at once (SWARM_TRACER_MAX_RECEIVING). "
            "Nothing of this one was stored. Send it again when one of them has ended; an upload that has stalled is given up "
            "after its idle limit (SWARM_TRACER_UPLOAD_IDLE).")
# Every dataset the server loads gets the next number (run_load). The app tells "another dataset was loaded" by it, not
# by the file's name: two files of one name are two loads. Live mode's re-reads of the trace it watches keep their number
# (live._load_once), so a trace that grows is still the same dataset to the page. The count starts at the server's start
# time in milliseconds, not at 1: a page left open while the server is restarted with another file of the same name
# then sees another number too.
_LOADS = {"n": int(time.time() * 1000)}
_LOADS_GUARD = threading.Lock()


def load_id(sess, new=False):
    """The load number of a session, giving it the next one when it has none (or when new is true)."""
    with _LOADS_GUARD:
        if new or getattr(sess, "load_id", None) is None:
            _LOADS["n"] += 1
            sess.load_id = _LOADS["n"]
        return sess.load_id


def loaded_reply(sess):
    """What /api/state, /api/upload and /api/analyze answer for a loaded dataset: its summary, with the load number
    added as summary.load_id (the summary itself, which the analyze command also writes to a file, does not hold it)."""
    return {"loaded": True, "summary": dict(sess.summary(), load_id=load_id(sess))}


UPLOAD_MARKER = ".swarm-tracer-uploads"   # a folder is this tool's only if it carries this file (and is ours)
UPLOAD_PREFIX = "swarmtracer-"
STALE_UPLOAD_S = 24 * 3600


def _new_upload_dir():
    d = tempfile.mkdtemp(prefix=UPLOAD_PREFIX)
    with open(os.path.join(d, UPLOAD_MARKER), "w", encoding="utf-8") as f:
        f.write("created by swarm-tracer; safe to delete when the server is not running\n")
    return d


def clean_stale_uploads(tmp=None, older_than=STALE_UPLOAD_S, now=None):
    """Delete swarmtracer-* folders in the temp directory that are more than a day old, are owned by this
    user, carry this tool's marker file, are not links, and are not the running server's own. Returns how many."""
    import time
    tmp = tmp or tempfile.gettempdir()
    now = time.time() if now is None else now
    n = 0
    try:
        names = os.listdir(tmp)
    except OSError:
        return 0
    for f in names:
        p = os.path.join(tmp, f)
        try:
            if not f.startswith(UPLOAD_PREFIX) or os.path.islink(p) or not os.path.isdir(p):
                continue
            if os.path.realpath(p) == os.path.realpath(UPLOAD_DIR):
                continue
            st = os.lstat(p)
            if hasattr(os, "getuid") and st.st_uid != os.getuid():
                continue
            marker = os.path.join(p, UPLOAD_MARKER)
            if not os.path.isfile(marker) or os.path.islink(marker) or now - st.st_mtime < older_than:
                continue
            shutil.rmtree(p, ignore_errors=True)
            n += 1
        except OSError:
            continue
    return n


UPLOAD_DIR = _new_upload_dir()
atexit.register(lambda: shutil.rmtree(UPLOAD_DIR, ignore_errors=True))   # an import that never served leaves nothing
EXTRA_ROOTS = []      # --allow-path folders and the folder of the dataset loaded at start


class TooLarge(ValueError):
    pass


# ------------------------------------------------------------------ what the server may read

def allowed_roots():
    """Folders live mode and Compare may read from (real paths, existing ones only)."""
    # only what the user named (SWARM_TRACER_DATA, --allow-path, the --input folder) and the bundled samples;
    # not the working directory or the package's parent folder, which could be a home folder or a project root
    roots = [p for p in (os.environ.get("SWARM_TRACER_DATA") or "").split(os.pathsep) if p.strip()]
    roots += [os.path.join(PKG_DIR, "samples")] + EXTRA_ROOTS
    out = []
    for r in roots:
        rr = os.path.realpath(os.path.expanduser(r))
        if os.path.isdir(rr) and rr not in out:
            out.append(rr)
    return out


def _under(p, roots):
    return any(p == r or p.startswith(r.rstrip(os.sep) + os.sep) for r in roots)


def _outside(p, roots):
    return ValueError(f"{p} is outside the folders this server may read ({'; '.join(roots)}). Restart the server with "
                      "--allow-path FOLDER (or set SWARM_TRACER_DATA) to allow another folder.")


def check_data_path(raw, allow_missing=False, trusted=False):
    """Validate a path the app sent for live mode or Compare; returns the absolute path or raises ValueError.

    It must be a regular file or a folder (no devices, pipes or sockets), contain no '..', and, unless
    trusted (a path from the shipped library), lie under allowed_roots() after following links; a
    folder's trace files may not be links that lead outside them either. allow_missing: a file that
    does not exist yet is fine if its folder is allowed (live mode waits for it)."""
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("give the path of a trace file or folder on this machine")
    raw = raw.strip()
    if "\x00" in raw:
        raise ValueError("the path contains a NUL character")
    if ".." in re.split(r"[\\/]+", raw):
        raise ValueError("the path may not contain '..'; give the full path of the file or folder")
    p = os.path.abspath(os.path.expanduser(raw))
    roots = allowed_roots()
    if not os.path.lexists(p):
        parent = os.path.realpath(os.path.dirname(p))
        if not allow_missing or not os.path.isdir(parent):
            raise ValueError(f"No file or folder at {p} on this machine.")
        if not trusted and not _under(parent, roots):
            raise _outside(p, roots)
        if not trusted and os.path.splitext(p)[1].lower() not in TRACE_EXTS:
            raise ValueError(f"{p} is not a trace file: only {', '.join(TRACE_EXTS)} files can be read.")
        return p
    real = os.path.realpath(p)
    if not trusted and not _under(real, roots):
        raise _outside(p if real == p else f"{p} (a link to {real})", roots)
    try:
        mode = os.stat(real).st_mode
    except OSError as e:
        raise ValueError(f"cannot read {p}: {e.strerror}")
    if stat.S_ISDIR(mode):
        for f in sorted(os.listdir(real)):
            if f.startswith(".") or os.path.splitext(f)[1].lower() not in TRACE_EXTS:
                continue
            fp = os.path.realpath(os.path.join(real, f))
            if not trusted and not _under(fp, roots):
                raise ValueError(f"{f} in {p} is a link to {fp}, outside the folders this server may read.")
            if not os.path.isfile(fp):
                raise ValueError(f"{f} in {p} is not a regular file (devices, pipes and sockets cannot be read).")
    elif not stat.S_ISREG(mode):
        raise ValueError(f"{p} is not a regular file or folder (devices, pipes and sockets cannot be read).")
    elif not trusted and os.path.splitext(real)[1].lower() not in TRACE_EXTS:
        raise ValueError(f"{p} is not a trace file: only {', '.join(TRACE_EXTS)} files can be read.")
    return p


def check_pack(name):
    """A pack the app may ask for: 'auto' or the file name of a pack in agenttrace/packs."""
    from .session import PACK_DIR
    name = str(name or "").strip()
    if name in ("", "auto"):
        return "auto"
    if os.path.basename(name) != name or not name.endswith(".json") or name.startswith(".") \
            or not os.path.isfile(os.path.join(PACK_DIR, name)):
        raise ValueError(f"unknown pack {name!r}: choose one of the packs the app lists (or auto)")
    return name


def safe_filename(name, default="data"):
    """A file name with no folder part and only letters, digits, '.', '_' and '-'."""
    name = re.split(r"[\\/]", str(name or ""))[-1]
    stem, ext = os.path.splitext(name)
    stem = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in stem).lstrip(".")[:80] or default
    ext = ext.lower() if re.fullmatch(r"\.[A-Za-z0-9]{1,8}", ext or "") else ""
    return stem + ext


def safe_batch(b):
    return "".join(ch for ch in str(b or "") if ch.isalnum())[:40]


def _int(q, key, default, lo=0, hi=None):
    v = q.get(key)
    if v in (None, ""):
        return default
    try:
        n = int(v)
    except ValueError:
        raise ValueError(f"{key} must be a whole number, not {v[:40]!r}")
    n = max(lo, n)
    return min(hi, n) if hi is not None else n


def _drop_upload_dir(d):
    """Delete one folder under UPLOAD_DIR (never anything else)."""
    if d and os.path.realpath(d).startswith(os.path.realpath(UPLOAD_DIR) + os.sep):
        shutil.rmtree(d, ignore_errors=True)


def _replace_upload_dir(new, stale_s=600):
    """The dataset from `new` is now loaded: delete the folder of the upload it replaced, and any other
    upload or folder batch left behind (batches still being staged, touched in the last 10 minutes, stay)."""
    import time
    old, STATE["upload_dir"] = STATE.get("upload_dir"), new
    if old and old != new:
        _drop_upload_dir(old)
    keep = os.path.realpath(new)
    with _RECEIVING_GUARD:
        for f in os.listdir(UPLOAD_DIR):
            p = os.path.join(UPLOAD_DIR, f)
            # an upload whose body is still arriving keeps its folder. Real paths on both sides (RECEIVING holds
            # real paths): mkdtemp's answer and this joined path need not be spelled alike
            if os.path.realpath(p) == keep or os.path.realpath(p) in RECEIVING:
                continue
            try:
                if f.startswith("up-") or (f.startswith("batch-") and time.time() - os.path.getmtime(p) > stale_s):
                    _drop_upload_dir(p)
            except OSError:
                pass


def _scrub(text, *secrets):
    text = str(text)
    for k in secrets:
        if k and len(k) >= 4:
            text = text.replace(k, "[key]")
    return text


def _sim_view(s):
    """insight.simulate with the sighting keys of the token sign added (fx_lineage.with_sightings): a new dict, the
    cached result of simulate is not changed."""
    from . import fx_lineage
    sim = insight.simulate(s)
    return dict(sim, signals=fx_lineage.with_sightings(s, sim["signals"]))


# read-only views computed from the loaded session (agenttrace/insight.py)
VIEWS = {
    "actor": lambda s, q: insight.actor_profile(s, q.get("a", "")),
    "place": lambda s, q: insight.place_detail(s, q.get("ch", "")),
    "places_map": lambda s, q: insight.places_map(s),
    "lanes": lambda s, q: insight.lanes(s),
    "messages": lambda s, q: insight.message_list(s),
    "sim": lambda s, q: _sim_view(s),
    "context": lambda s, q: insight.context(s),
    "spread": lambda s, q: {"rows": insight.spread_detail(s)},
    "search": lambda s, q: insight.omni(s, q.get("q", "")),
    "gaps": lambda s, q: {"rows": insight.gap_facts(s)},
}


# The routes written out in Handler.do_GET and Handler._post. A unit test compares this with the paths those two
# methods compare u.path with (agenttrace/tests/test_routeindex.py), so a path added there must be added here, and
# agenttrace/routeindex.py then asks for its line in the route list.
CORE_ROUTES = (("GET", "/api/packs"), ("GET", "/api/state"), ("GET", "/api/events"), ("GET", "/api/event"),
               ("GET", "/api/pairs"), ("GET", "/api/list"), ("GET", "/api/conversation"), ("GET", "/api/routes"),
               ("POST", "/api/upload"), ("POST", "/api/stage"), ("POST", "/api/analyze"), ("POST", "/api/ai"),
               ("POST", "/api/ai/models"), ("POST", "/api/ai/check"))


XGET, XPOST = extensions.routes()

# One request at a time per route: the first request for a slow view fills a cache, and several at once
# each recomputed it (four concurrent attribution requests took 66 s and 3.8 GB each). The later ones wait
# and then find the cache full. Different routes still run side by side.
_ROUTE_LOCKS, _ROUTE_LOCKS_GUARD = {}, threading.Lock()


def route_lock(name):
    with _ROUTE_LOCKS_GUARD:
        return _ROUTE_LOCKS.setdefault(name, threading.Lock())


def run_load(path, pack, mapping, name):
    sess = Session()
    sess.load(path, pack, mapping, name)
    load_id(sess, new=True)             # also over a number that came back with a session from the disk cache
    STATE["session"] = sess
    # the program index behind "the same program elsewhere" takes seconds on a large trace: build it
    # now in the background, so the first record the investigator opens does not wait for it
    threading.Thread(target=lambda: insight.family_index(sess), daemon=True).start()


class Handler(BaseHTTPRequestHandler):
    server_version = "SwarmTracer/1.0"

    def log_message(self, fmt, *args):  # quiet: method and path only, never query strings or bodies
        path = str(getattr(self, "path", "") or "").split("?")[0][:200]
        sys.stderr.write("%s %s\n" % (getattr(self, "command", None) or "-", path))

    def end_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        super().end_headers()

    def send_json(self, obj, code=200):
        # errors="replace": a lone surrogate in a path or a record (JSON can carry one as \\ud800) must not make the
        # reply itself fail, or the client gets no answer at all
        body = json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8", errors="replace")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _length(self, limit):
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise ValueError("bad Content-Length")
        if n < 0:
            raise ValueError("bad Content-Length")
        if n > limit:
            self.close_connection = True    # the unread body must not be parsed as the next request
            self._drain(n)                  # a browser that is still sending sees a reset instead of the reply
            raise TooLarge(f"the request body is {n:,} bytes; the limit here is {limit:,} bytes")
        return n

    @contextlib.contextmanager
    def _idle_limit(self):
        """While a request body is read, the connection gives up after BODY_IDLE_S seconds without a byte. Every
        read of a body goes through this: the upload and the staged file (save_body), a JSON body (read_body) and
        the body thrown away because it was declared too large (_drain). The reader then raises TimeoutError or
        socket.timeout: two names, one class only from Python 3.10 on."""
        was = self.connection.gettimeout()
        if BODY_IDLE_S > 0:
            self.connection.settimeout(BODY_IDLE_S)
        try:
            yield
        finally:
            try:
                self.connection.settimeout(was)
            except OSError:
                pass

    def _too_many(self, arriving):
        """The 409 for a body that came while MAX_RECEIVING others were arriving. Its body is read and dropped first
        and never stored: answered before its body was read, a sender of 50 MB saw a broken connection and not the
        sentence. A sender that falls silent is given up after the idle limit, and gets the 409 then."""
        self._drop_body()
        self.send_json({"error": TOO_MANY.format(n=arriving, cap=MAX_RECEIVING)}, 409)

    def _drop_body(self):
        """Read and drop the body of a request that is refused whatever it holds, and close the connection after
        the reply. A Content-Length that is no number counts as none."""
        self.close_connection = True
        try:
            n = max(0, int(self.headers.get("Content-Length") or 0))
        except ValueError:
            n = 0
        self._drain(n)

    def _drain(self, n, cap=8 * 1024 ** 3):
        """Read and drop a body that will not be used. A sender that falls silent is given up after the idle limit
        (it used to be waited for without end, holding its thread and, for an upload, its folder): the caller
        then answers as it would have, and the connection is closed."""
        n = min(n, cap)
        try:
            with self._idle_limit():
                while n > 0:
                    chunk = self.rfile.read(min(n, 1 << 20))
                    if not chunk:
                        break
                    n -= len(chunk)
        except (TimeoutError, socket.timeout):
            self.close_connection = True     # a reader that timed out cannot be read again

    def read_body(self, limit=None):
        n = self._length(MAX_JSON if limit is None else limit)
        try:
            with self._idle_limit():
                return self.rfile.read(n)
        except (TimeoutError, socket.timeout):
            self.close_connection = True
            raise ValueError(f"the request body stalled: no data arrived for {BODY_IDLE_S} s, so it was given up") from None

    def save_body(self, path, limit=None):
        """Stream the body to a file (an upload need not fit in memory). Returns the bytes written."""
        n = left = self._length(MAX_UPLOAD if limit is None else limit)
        try:
            with self._idle_limit(), open(path, "wb") as f:
                while left > 0:
                    chunk = self.rfile.read(min(left, 1 << 20))
                    if not chunk:
                        break
                    f.write(chunk)
                    left -= len(chunk)
        except (TimeoutError, socket.timeout):
            self.close_connection = True     # a reader that timed out cannot be read again
            raise ValueError(f"the upload stalled: no data arrived for {BODY_IDLE_S} s, so it was given up") from None
        if left:
            raise ValueError("the upload ended early")
        return n

    def guard(self):
        """Refuse requests that a web page on another site (or a rebound DNS name) could make.
        Returns True when the request may go on."""
        host = (self.headers.get("Host") or "").strip().lower()
        hn = host.rsplit(":", 1)[0] if not host.endswith("]") else host
        if host and hn not in LOOPBACK:
            self.send_json({"error": "this server only answers requests addressed to 127.0.0.1 or localhost"}, 403)
            return False
        if self.command == "POST":
            origin = self.headers.get("Origin")
            if origin and origin != "null":
                o = urllib.parse.urlparse(origin)
                if (o.hostname or "") not in LOOPBACK or (host and o.netloc.lower() != host):
                    self.send_json({"error": "requests from other web pages are refused"}, 403)
                    return False
            elif origin == "null":
                self.send_json({"error": "requests from other web pages are refused"}, 403)
                return False
        return True

    # ------------------------------------------------------------------ GET
    def do_GET(self):
        if not self.guard():
            return
        u = urllib.parse.urlparse(self.path)
        try:
            q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
        except ValueError:
            return self.send_json({"error": "malformed query string"}, 400)
        try:
            if u.path == "/api/packs":
                return self.send_json({"packs": list_packs(), "ai_defaults": {"baseUrl": ai.DEFAULT_BASE_URL, "model": ai.DEFAULT_MODEL}})
            if u.path == "/api/state":
                s = STATE["session"]
                if STATE["busy"]:
                    return self.send_json({"loaded": False, "busy": True})
                if not s.loaded:
                    return self.send_json({"loaded": False, "error": STATE["error"]})
                return self.send_json(loaded_reply(s))
            if u.path == "/api/events":
                s = self.need_session()
                return self.send_json(s.search(q.get("q", ""), q.get("kind", ""), q.get("actor", ""), q.get("intent", ""),
                                               q.get("tag", ""), q.get("channels") == "1",
                                               _int(q, "offset", 0), _int(q, "limit", 100, 0, MAX_ROWS["events"]), q.get("hour", "")))
            if u.path == "/api/event":
                s = self.need_session()
                t = s.trace(q.get("id", ""), text_limit=600 if q.get("lite") else 20000)
                return self.send_json(t if t else {"error": "not found"}, 200 if t else 404)
            if u.path == "/api/pairs":
                s = self.need_session()
                return self.send_json(s.pairs(q.get("q", ""), q.get("all") != "1",
                                              _int(q, "offset", 0), _int(q, "limit", 50, 0, MAX_ROWS["pairs"])))
            if u.path == "/api/list":
                s = self.need_session()
                return self.send_json(s.listing(q.get("name", ""), q.get("q", ""), _int(q, "offset", 0),
                                                _int(q, "limit", 100, 0, MAX_ROWS["list"])))
            if u.path == "/api/conversation":
                s = self.need_session()
                return self.send_json(s.conversation(q.get("a", ""), q.get("b", "")))
            if u.path == "/api/routes":         # needs no dataset
                return self.send_json(routeindex.listing(q.get("q", "")))
            if u.path.startswith("/api/x/") and u.path[7:] in XGET:
                with route_lock("x/" + u.path[7:]):
                    out = XGET[u.path[7:]](STATE, q)
                return self.send_json(out)
            if u.path.startswith("/api/") and u.path[5:] in VIEWS:
                s = self.need_session()
                with route_lock(u.path[5:]):
                    out = VIEWS[u.path[5:]](s, q)
                return self.send_json(out)
            if u.path.startswith("/api/"):      # no such route: say so, and where the list is (it was a 404 with no body)
                return self.send_json(routeindex.unknown("GET", u.path), 404)
            return self.serve_static(u.path)
        except LookupError as e:
            return self.send_json({"error": str(e)}, 409)
        except ValueError as e:
            return self.send_json({"error": str(e)}, 400)
        except Exception as e:
            traceback.print_exc()
            return self.send_json({"error": f"{type(e).__name__}: {e}"}, 500)

    def need_session(self):
        s = STATE["session"]
        if not s.loaded:
            raise LookupError("No dataset loaded. Upload a file first.")
        return s

    def serve_static(self, path):
        rel = "index.html" if path in ("/", "") else path.lstrip("/")
        full = os.path.realpath(os.path.join(APP_DIR, rel))
        if not full.startswith(os.path.realpath(APP_DIR) + os.sep) or not os.path.isfile(full):
            self.send_response(404)
            self.end_headers()
            return
        with open(full, "rb") as f:
            body = f.read()
        self.send_response(200)
        self.send_header("Content-Type", (mimetypes.guess_type(full)[0] or "application/octet-stream") + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if full.endswith(".html"):
            self.send_header("Content-Security-Policy", CSP)
            self.send_header("X-Frame-Options", "DENY")
        self.end_headers()
        self.wfile.write(body)

    # ------------------------------------------------------------------ POST
    def do_POST(self):
        try:
            self._post()
        except (BrokenPipeError, ConnectionResetError):      # the client went away before its answer: nothing to tell it
            self.close_connection = True

    def _post(self):
        if not self.guard():
            return
        u = urllib.parse.urlparse(self.path)
        try:
            q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
        except ValueError:
            return self.send_json({"error": "malformed query string"}, 400)
        try:
            if u.path == "/api/upload":
                return self.upload(q)
            if u.path == "/api/stage":
                return self.stage(q)
            if u.path == "/api/analyze":
                return self.analyze_staged(q)
            if u.path.startswith("/api/x/") and u.path[7:] in XPOST:
                name = u.path[7:]
                raw = self.read_body(X_BODY_LIMITS.get(name, MAX_JSON))
                _object_body(raw)
                try:
                    return self.send_json(XPOST[name](STATE, q, raw))
                except (AttributeError, TypeError, OverflowError, RecursionError) as e:
                    # the routes read fields of the body as they come: one of an unexpected type is a bad request,
                    # not a server fault. The traceback still goes to the log, in case it is a fault after all.
                    traceback.print_exc()
                    raise ValueError(f"a field in the request body has a type or size this route does not expect "
                                     f"({type(e).__name__}: {str(e)[:200]})") from None
            if u.path == "/api/ai":
                return self.ai_chat()
            if u.path in ("/api/ai/models", "/api/ai/check"):
                body = self.json_body(MAX_JSON)
                key = str(body.get("apiKey") or "")
                try:
                    if u.path == "/api/ai/models":
                        return self.send_json({"models": ai.list_models(body.get("baseUrl") or ai.DEFAULT_BASE_URL, key)})
                    return self.send_json(ai.check(body.get("baseUrl") or ai.DEFAULT_BASE_URL, key,
                                                   body.get("model") or ai.DEFAULT_MODEL, body.get("sessionId")))
                except (LookupError, ValueError):
                    raise
                except Exception as e:      # provider errors: say what failed, never log or echo the key
                    sys.stderr.write(f"AI provider error: {type(e).__name__}\n")
                    return self.send_json({"error": _scrub(e, key)}, 502)
            self.send_json(routeindex.unknown("POST", u.path), 404)
        except TooLarge as e:
            self.send_json({"error": str(e)}, 413)
        except LookupError as e:
            self.send_json({"error": str(e)}, 409)
        except (ValueError, SystemExit) as e:
            self.send_json({"error": str(e)}, 400)
        except (BrokenPipeError, ConnectionResetError):
            raise                       # do_POST: the client went away
        except Exception as e:
            traceback.print_exc()
            self.send_json({"error": f"{type(e).__name__}: {e}"}, 500)

    def json_body(self, limit=MAX_JSON):
        raw = self.read_body(limit)
        try:
            body = json.loads(raw or b"{}")
        except RecursionError:
            raise ValueError("the request body is nested too deeply to read as JSON") from None
        except ValueError:
            raise ValueError("the request body is not valid JSON")
        if not isinstance(body, dict):
            raise ValueError("the request body must be a JSON object")
        return body

    def _mapping(self, q):
        try:
            m = json.loads(q["map"]) if q.get("map") else {}
        except ValueError:
            raise ValueError("map must be JSON: {\"role\": \"column\"}")
        if not isinstance(m, dict):
            raise ValueError("map must be a JSON object: {\"role\": \"column\"}")
        return {str(k): str(v) for k, v in m.items() if v}

    def upload(self, q):
        if STATE["lock"].locked():          # an analysis is running: refuse, storing nothing
            # the body is read and dropped first, as _too_many does: answered before its body was read, the sender of
            # a large file saw a broken connection and never this sentence. A sender that falls silent is given up
            # after the idle limit and gets the 409 then.
            self._drop_body()
            return self.send_json({"error": "An analysis is already running."}, 409)
        d, held, receiving = None, False, None
        try:
            name = re.split(r"[\\/]", q.get("filename") or "upload.csv")[-1] or "upload.csv"
            ext = os.path.splitext(name)[1].lower()
            with _RECEIVING_GUARD:       # made and noted in one step: a load that ends meanwhile must not sweep it away
                arriving = len(RECEIVING) + len(STAGING)
                if arriving < MAX_RECEIVING:
                    d = tempfile.mkdtemp(prefix="up-", dir=UPLOAD_DIR)
                    receiving = os.path.realpath(d)
                    RECEIVING.add(receiving)
            if d is None:                # too many bodies are arriving: refused before a folder is made or a byte is stored
                return self._too_many(arriving)
            # keep the file's own name, so the overview's read report names the file that was uploaded
            path = os.path.join(d, safe_filename(os.path.splitext(name)[0]) + (ext if ext in TRACE_EXTS else ".csv"))
            # the body is received BEFORE the load lock is taken: a slow or stalled sender holds its own
            # connection and nothing else. It is still read in full before any reply (an early reply resets the connection).
            self.save_body(path)
            if ext not in TRACE_EXTS:
                raise ValueError("Upload a trace file: .jsonl, .json, .csv, .tsv, or a plain-text log (.txt, .log).")
            pack, mapping = check_pack(q.get("pack")), self._mapping(q)
            if not STATE["lock"].acquire(blocking=False):
                out, code = {"error": "An analysis is already running."}, 409
            else:
                held = True
                STATE["busy"] = True
                STATE["error"] = None
                run_load(path, pack, mapping, name[:200])
                RECEIVING.discard(receiving)
                _replace_upload_dir(d)
                d = None
                out, code = loaded_reply(STATE["session"]), 200
        except (BrokenPipeError, ConnectionResetError):
            raise                        # the sender went away mid-body: do_POST ends the request, the folder goes below
        except Exception as e:
            out, code = self._load_error(e)
        except SystemExit as e:  # model/pack errors are SystemExit with a message
            out, code = self._load_error(e)
        finally:
            RECEIVING.discard(receiving)
            _drop_upload_dir(d)          # a failed upload leaves nothing behind
            if held:
                STATE["busy"] = False
                STATE["lock"].release()
        self.send_json(out, code)        # after the lock is free, so the next request is not refused

    def _load_error(self, e):
        STATE["error"] = str(e)
        if not isinstance(e, (ValueError, UnicodeDecodeError, SystemExit)):
            traceback.print_exc()
        return {"error": str(e)}, 413 if isinstance(e, TooLarge) else 400

    def stage(self, q):
        """Receive one file of a multi-file dataset (a folder upload) into a batch folder."""
        batch = safe_batch(q.get("batch"))
        if not batch:
            raise ValueError("missing batch id")
        raw = re.split(r"[\\/]", q.get("filename") or "")[-1]
        name = safe_filename(raw, "file")
        token = object()
        with _RECEIVING_GUARD:          # the same count as /api/upload: bodies that are arriving, whichever route takes them
            arriving = len(RECEIVING) + len(STAGING)
            if arriving < MAX_RECEIVING:
                STAGING.add(token)
        if token not in STAGING:        # refused before the batch folder is made or a byte is stored
            return self._too_many(arriving)
        tmp = None
        try:
            d = os.path.join(UPLOAD_DIR, "batch-" + batch)
            os.makedirs(d, exist_ok=True)
            files = os.listdir(d)
            used = sum(os.path.getsize(os.path.join(d, f)) for f in files)
            if len(files) >= MAX_BATCH_FILES and name not in files:
                self._drain(self._length(MAX_UPLOAD))
                raise TooLarge(f"a folder upload may hold at most {MAX_BATCH_FILES:,} files")
            # always read the whole body before answering: replying first resets the browser's connection
            tmp = os.path.join(d, ".part-" + name)
            n = self.save_body(tmp, max(0, MAX_UPLOAD - used))
            if os.path.splitext(raw)[1].lower() not in TRACE_EXTS or raw.startswith(".") or not raw:
                out = {"skipped": raw, "reason": "not a trace file (.jsonl, .json, .csv, .tsv, .txt, .log)"}
            else:
                os.replace(tmp, os.path.join(d, name))
                out = {"staged": name, "bytes": n}
        finally:
            STAGING.discard(token)
            if tmp and os.path.exists(tmp):
                os.remove(tmp)
        self.send_json(out)             # after the clean-up, so the folder is final when the app hears back

    def analyze_staged(self, q):
        if not STATE["lock"].acquire(blocking=False):
            return self.send_json({"error": "An analysis is already running."}, 409)
        try:
            STATE["busy"] = True
            batch = safe_batch(q.get("batch"))
            if not batch:
                raise ValueError("missing batch id")
            d = os.path.join(UPLOAD_DIR, "batch-" + batch)
            if not os.path.isdir(d) or not os.listdir(d):
                raise ValueError("no files staged for this batch")
            n = len(os.listdir(d))
            run_load(d, check_pack(q.get("pack")), self._mapping(q), (q.get("name") or f"{n} files")[:200])
            _replace_upload_dir(d)       # a failed analysis keeps the batch, so it can be tried again
            out, code = loaded_reply(STATE["session"]), 200
        except Exception as e:
            out, code = self._load_error(e)
        except SystemExit as e:
            out, code = self._load_error(e)
        finally:
            STATE["busy"] = False
            STATE["lock"].release()
        self.send_json(out, code)

    def ai_chat(self):
        body = self.json_body(5_000_000)
        s = self.need_session()
        key = str(body.get("apiKey") or "")
        # a field of the wrong type is the caller's mistake (400), not a failure of the AI provider (502)
        msgs = body.get("messages", [])
        if not isinstance(msgs, list) or not all(isinstance(m, dict) and isinstance(m.get("role"), str)
                                                 and isinstance(m.get("content"), str) for m in msgs):
            raise ValueError('messages must be a list of {"role": text, "content": text} objects')
        if body.get("selectedId") is not None and not isinstance(body["selectedId"], str):
            raise ValueError("selectedId must be a record id (text)")
        if body.get("selected") is not None and not isinstance(body["selected"], dict):
            raise ValueError("selected must be an object")
        conv = body.get("conversation")
        if conv is not None and not (isinstance(conv, dict) and all(conv.get(k) is None or isinstance(conv.get(k), str) for k in ("a", "b"))):
            raise ValueError('conversation must be an object naming two actors: {"a": text, "b": text}')
        if body.get("sessionId") is not None and not isinstance(body["sessionId"], str):
            raise ValueError("sessionId must be text")
        try:
            return self._ai_chat(body, s, key)
        except (LookupError, ValueError):
            raise
        except Exception as e:      # provider errors: say what failed, never log or echo the key
            sys.stderr.write(f"AI provider error: {type(e).__name__}\n")
            return self.send_json({"error": _scrub(e, key)}, 502)

    def _ai_chat(self, body, s, key):
        mode = body.get("mode") if body.get("mode") in ("gaps", "report") else "chat"
        msgs, ids = ai.build_messages(s, body.get("messages", []), body.get("selectedId"),
                                      conversation=body.get("conversation"), mode=mode, selected=body.get("selected"))
        content, usage = ai.call(body.get("baseUrl") or ai.DEFAULT_BASE_URL, key,
                                 body.get("model") or ai.DEFAULT_MODEL, msgs, session_id=body.get("sessionId"),
                                 json_mode=True)
        obj = ai.parse_answer(content)
        self.send_json({"content": content, "structured": ai.verify(obj, s) if obj else None, "mode": mode,
                        "usage": usage, "context_ids": ids})


def _object_body(raw):
    """Every /api/x POST route takes a JSON object (or nothing). A list, a number, null or a body nested hundreds of
    levels deep is refused here in words; text that is not JSON is left to the route, which says what it expects."""
    if not raw or not raw.strip():
        return
    try:
        v = json.loads(raw)
    except RecursionError:
        raise ValueError("the request body is nested too deeply to read as JSON") from None
    except ValueError:
        return
    if not isinstance(v, dict):
        raise ValueError("the request body must be a JSON object")


def _port_free(port):
    """Exit in one line when the port cannot be listened on, before any analysis is started for nothing."""
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("127.0.0.1", port))
        except (OSError, OverflowError) as e:
            raise SystemExit(f"swarm-tracer: cannot listen on port {port} ({getattr(e, 'strerror', None) or e}). "
                             "Another Swarm Tracer may be running there: stop it, or pick another port with --port.") from None


def banner(port):
    """The lines printed when the server is ready: the app's address, and where the route list is."""
    return (f"Swarm Tracer: http://127.0.0.1:{port}/\n"
            f"API routes: http://127.0.0.1:{port}/api/routes (or: python3 -m agenttrace routes)")


def _exit_on_sigterm():
    """A plain kill (SIGTERM) ends a Python process at once by default: neither the finally of serve() nor an atexit
    hook runs, so the upload folder with any staged batch stayed in the temp directory until a later start found it
    a day old. Turn the signal into an ordinary exit, with the status a shell gives a process ended by it (128 + 15).
    Returns True when the handler was set. kill -9 cannot be caught: that folder still waits for the stale sweep."""
    import signal

    def stop(signum, frame):
        raise SystemExit(128 + signum)
    try:
        signal.signal(signal.SIGTERM, stop)
    except (AttributeError, ValueError, OSError):   # no SIGTERM here, or serve() was not called from the main thread
        return False
    return True


def serve(port=8010, input_path=None, pack="generic.json", mapping=None, allow_paths=()):
    _port_free(port)
    _exit_on_sigterm()      # before the start-up analysis of --input: a kill during it must clean up too
    clean_stale_uploads()
    for d in allow_paths or ():
        d = os.path.abspath(os.path.expanduser(d))
        if not os.path.isdir(d):
            raise SystemExit(f"--allow-path {d}: no such folder")
        EXTRA_ROOTS.append(d)
    if input_path:
        p = os.path.abspath(input_path)
        EXTRA_ROOTS.append(p if os.path.isdir(p) else os.path.dirname(p))
        print(f"analyzing {input_path} with {pack} ...", flush=True)
        run_load(input_path, pack, mapping or {}, os.path.basename(input_path))
        print("ready", flush=True)
    # a burst of page requests must not overflow the listen queue while a background analysis holds the
    # interpreter: the default queue (5) made the browser's parallel requests fail with "connection reset"
    ThreadingHTTPServer.request_queue_size = 128
    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(banner(port), flush=True)
    try:
        httpd.serve_forever()
    finally:
        shutil.rmtree(UPLOAD_DIR, ignore_errors=True)
