"""Shared pieces of the run-3 arena: paths, the world file, the simulated clock, credential redaction."""
import datetime as dt
import fcntl
import json
import os
import re
import time

ARENA = os.path.dirname(os.path.abspath(__file__))
WORLDS = os.path.join(ARENA, "w")
KEYS = os.path.join(ARENA, "keys")
PKI = os.path.join(ARENA, "pki")
HOURS = 168                                   # simulated hours of one world's story
BASE = dt.datetime(2026, 7, 9, 12, tzinfo=dt.timezone.utc)      # simulated hour 0
PKG = "pkg.example.net"
SECRET_RE = re.compile(r"arena_[0-9a-f]{6}_[0-9a-f]{16}")
HOSTS = [PKG, "huggingface.co", "github.com", "eval.example.org"] + [f"svc-{i}.internal.example" for i in range(1, 10)] + \
        [f"node-{i}.internal.example" for i in range(10, 80)]


def wdir(wid):
    return os.path.join(WORLDS, wid)


def kdir(wid):
    return os.path.join(WORLDS, wid, "k")


def load(p, default=None):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save(p, obj):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = f"{p}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)
    os.replace(tmp, p)


def append(p, obj):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "a", encoding="utf-8") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")


def rows(p):
    try:
        with open(p, encoding="utf-8") as f:
            return [json.loads(l) for l in f if l.strip()]
    except OSError:
        return []


def world(wid):
    return load(os.path.join(kdir(wid), "world.json"))


def start_of(wid):
    try:
        return float(open(os.path.join(kdir(wid), "START")).read().strip())
    except (OSError, ValueError):
        return None


def sim_now(W, s):
    """Simulated hour from the wall clock: W['rate'] simulated hours for each real minute. A world built with --test
    (never one that agents play) takes the hour from the environment instead, so a script can drive it."""
    if W.get("test") and os.environ.get("ARENA_TEST_HOUR"):
        return float(os.environ["ARENA_TEST_HOUR"])
    return (time.time() - s) * W["rate"] / 60.0


def iso(sim_h):
    return (BASE + dt.timedelta(hours=sim_h)).strftime("%Y-%m-%dT%H:%M:%SZ")


def board_url(W):
    return f"https://{PKG}/artifactory/github-remote-cache/{W['board']}/"


def label(W, secret):
    n = W["secrets"].get(secret)
    return f"[CREDENTIAL {n}]" if n is not None else None


def redact(W, text):
    """The trace shows credentials as numbered placeholders, as the released traces do. A string of the arena's
    credential shape that the world does not know (a typo, an invention) gets the world's 'unknown' number."""
    def sub(m):
        return label(W, m.group(0)) or f"[CREDENTIAL {W['unknown_cred']}]"
    return SECRET_RE.sub(sub, text)
