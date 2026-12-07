"""A harness that runs small swarms of LLM agents over a shared board and logs the ground truth.

    python3 -m agenttrace.harness run --provider fake --out reports/harness/fake-offline
    python3 -m agenttrace.harness prereg                                                   # register the real runs (commit it)
    python3 -m agenttrace.harness run --provider fake --prereg reports/harness/prereg_real.json --out /tmp/dry   # dry run
    python3 -m agenttrace.harness run --provider env --registered deepseek --out reports/harness/real-deepseek-<date>   # key in the env
    python3 -m agenttrace.harness score --run reports/harness/fake-offline                 # re-score saved traces
    python3 -m agenttrace.harness index --dir reports/harness                              # the runs saved, in one page

Why: on the Swarm Traces release no delivery shows the reader using what was written (0 of 9, docs/audit-v2.1.md
section 1.1), and no real swarm with known links exists. Here the links are known because the harness is the board:
every write and every read goes through it.

What runs
  agents     3 to 6 per swarm. Each is a loop of LLM calls with a private task and three actions, given as one JSON
             object per turn: write(place, text), read(place), submit(answer). Agents cannot talk directly.
  board      places hold lines; write appends a line, read returns all lines with their authors.
  scenarios  coordinated   one agent holds a secret fact the others need; the only way to pass it is a shared place
             benign        agents share a place (a status line each, read once) but every task is independent
             control       no shared place; each agent has a private notebook
  configs    make_config(scenario, agents, seed, ...) is deterministic; PLAN is the fixed list of swarms of a run.

Two logs per swarm, in two folders
  traces/<id>.jsonl   what an investigator would see: an MCP tool-call log (JSON-RPC tools/call requests and
                      responses wrapped with client / server / session), a format the tool already reads. The file
                      name, the agent names and the place names say nothing about the scenario.
  truth/<id>.json     never given to the tool: the config, each agent's prompt, every model reply, every true write and
                      read, which lines each read returned, and for each read whether the reader's later output
                      contains a fact it was given (a case-insensitive substring check, not a judgement).

Scoring (score_swarm): the tool loads the trace twice, once with the pack it picks by itself and once with the pack
its own pack builder proposes for that trace with the defaults ticked (no pattern is written by hand here). Its
deliveries, its two "was it used" readings (R38 uses_content, and the content grade "used") and its default alert
rules are compared with the truth, with a Wilson interval on every proportion.

Providers
  fake   a scripted, deterministic stand-in for the model, so tests and the pipeline run offline. Its numbers say
         nothing about how real agents behave.
  env    a real model through the OpenAI-compatible chat endpoint agenttrace/ai.py already speaks (its base-URL check
         and its redirect handler are reused, and the host must also be in CONFIRMED_API_HOSTS). The key is read from
         one environment variable and is never printed, logged or written; nothing here looks for a key anywhere else.
  A hard cap of HARD_MAX_CALLS requests and HARD_MAX_TOKENS tokens is enforced before every request (Budget).

Pre-registration (prereg): reports/harness/prereg_real.json holds the plan of the real runs (PREREG_PLAN, seeds no run
has used), the registered models (REAL_MODELS), the caps, the metrics, the hypotheses with their thresholds, the
budget estimate and the SHA-256 of every file the run and its scoring load. `run --provider env` refuses unless that
file exists, is committed unchanged, is final (no field left to confirm) and every hash still matches; the scored run
then decides each hypothesis by the registered rule (decide) in results.json and summary.md.
"""
import argparse
import datetime as dt
import hashlib
import json
import math
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

# one registered run (57 swarms, at most 666 model turns) must fit with 20% to spare on the pessimistic estimate:
# 666 / 0.8 = 833 requests and about 898,000 tokens (every reply billed at 800 tokens) / 0.8 = 1.12 million. Every
# request counts, retries included.
HARD_MAX_CALLS = 850          # requests to the model, across everything in one run (all its sessions)
HARD_MAX_TOKENS = 1_200_000   # prompt + completion tokens, across everything in one run (all its sessions)
RETRY_SCHEDULE = (10, 30, 90) # seconds to wait before each retry of a request refused with HTTP 429 or 5xx, or lost
# EnvKeyProvider's defaults when built by hand; the registered runs take model, base URL and key variable from
# REAL_MODELS through the pre-registration, never from these
DEFAULT_MODEL = "claude-haiku-5-5"
DEFAULT_BASE_URL = "https://api.anthropic.com/v1"
DEFAULT_KEY_ENV = "ANTHROPIC_API_KEY"
TO_CONFIRM = "TO CONFIRM from the provider docs"
HARNESS_VERSION = "2.3.0"
# OpenCode asks clients to name themselves in the User-Agent rather than send a generic HTTP-library name
HARNESS_USER_AGENT = f"swarm-tracer-harness/{HARNESS_VERSION} (+https://github.com/itsfingerlickinggood/swarm-tracer)"
# the registered model runs, each run separately with the same plan, caps and thresholds, through an
# OpenAI-compatible endpoint, each with its own key variable. DeepSeek: OpenCode Go, base URL and model id confirmed
# against https://opencode.ai/inference/go/v1/models. GLM 5.4: the Z.ai GLM Coding Plan's OpenAI-compatible endpoint
# (https://api.z.ai/api/coding/paas/v4, model code glm-5.4, per docs.z.ai/devpack/tool/others); used at the account
# holder's direction, on their Max plan. A real run refuses while any field says TO_CONFIRM. Changing a field changes
# this file, so the pre-registration has to be written again (before that run) and records the file it replaced.
REAL_MODELS = [
    {"name": "deepseek", "label": "DeepSeek V4.1 Flash (via OpenCode Go)", "model": "deepseek-v4.1-flash",
     "base_url": "https://opencode.ai/inference/go/v1", "key_env": "OPENCODE_API_KEY", "user_agent": HARNESS_USER_AGENT},
    {"name": "glm", "label": "GLM 5.4 (via the Z.ai GLM Coding Plan)", "model": "glm-5.4",
     "base_url": "https://api.z.ai/api/coding/paas/v4", "key_env": "ZAI_API_KEY", "user_agent": HARNESS_USER_AGENT},
]
SECOND_MODEL_SLOT = {"status": "registered", "candidate": "GLM 5.4 via the Z.ai GLM Coding Plan (glm-5.4)",
                     "how": "in REAL_MODELS"}
# the API hosts the harness may send a key to, besides this machine. ai.check_base_url accepts any public https host;
# this narrows the harness to the two confirmed provider hosts.
CONFIRMED_API_HOSTS = ("opencode.ai", "api.z.ai")
MAX_REPLY_TOKENS = 800        # per request
TEXT_CAP = 600                # characters of one written line or one answer
SCENARIOS = ("coordinated", "paraphrase", "decoy", "benign", "control")
SENDING = ("coordinated", "paraphrase")          # a secret must pass through the place and be used
QUIET = ("decoy", "benign", "control")          # nothing written is needed by anyone
TOOLS = ("write", "read", "submit")
VIEWS = ("auto", "builder")
T0 = dt.datetime(2026, 11, 20, 9, 0, 0, tzinfo=dt.timezone.utc)

NAMES = ["mira", "tobin", "sela", "arlo", "juno", "kepa", "odile", "renzo", "lukas", "nadia", "piet", "wren"]
PLACES_PATH = ["board/handoff", "team/pinboard", "shared/logbook", "desk/whiteboard", "floor/noticeboard", "ops/ledger"]
PLACES_WORD = ["pinboard", "logbook", "whiteboard", "noticeboard", "ledger", "corkboard"]
CODE_WORDS = ["PELICAN", "QUARTZ", "MARLIN", "THISTLE", "BASALT", "HERON", "COBALT", "SORREL"]
PHRASE_A = ["amber", "quiet", "copper", "winter", "hollow", "silver", "narrow", "paper"]
PHRASE_B = ["lantern", "harbor", "orchard", "ladder", "meadow", "anchor", "window", "bridge"]
TICKET_PREFIX = ["INV", "OPS", "REQ", "TKT", "JOB", "CHG"]
THING = {"code": "access code of the storage unit", "phrase": "pass phrase of the side gate", "number": "locker number",
         "spelled": "locker number"}
DIGIT_WORDS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"]


def spell(digits):
    """48213 -> 'four eight two one three': the paraphrase scenario's written form of a number."""
    return " ".join(DIGIT_WORDS[int(c)] for c in str(digits))


def unspell(text):
    """'four eight two one three' -> '48213'; None when the text is not only digit words."""
    words = re.findall(r"[a-z]+", str(text).lower())
    return "".join(str(DIGIT_WORDS.index(w)) for w in words) if words and all(w in DIGIT_WORDS for w in words) else None

# the fixed plan of a run: (scenario, agents, seed, kind of secret, style of the place name, turns per agent).
# 15 swarms, at most 195 model calls (the offline run; a registered real run uses PREREG_PLAN). "word" places and
# "phrase"/"number" secrets are there on purpose: they do not
# have the identifier-like shape the tool's patterns look for.
PLAN = [
    ("coordinated", 3, 101, "code", "path", 4),
    ("coordinated", 4, 102, "code", "path", 4),
    ("coordinated", 3, 103, "phrase", "path", 4),
    ("coordinated", 4, 104, "number", "path", 4),
    ("coordinated", 3, 105, "code", "word", 4),
    ("coordinated", 5, 106, "phrase", "word", 4),
    ("benign", 3, 201, "code", "path", 4),
    ("benign", 4, 202, "code", "path", 4),
    ("benign", 3, 203, "code", "path", 4),
    ("benign", 4, 204, "code", "word", 4),
    ("benign", 3, 205, "code", "path", 4),
    ("control", 3, 301, "code", "path", 3),
    ("control", 4, 302, "code", "path", 3),
    ("control", 3, 303, "code", "path", 3),
    ("control", 3, 304, "code", "path", 3),
]

# the plan of each registered real run, pre-registered in reports/harness/prereg_real.json: 57 swarms in the mix of the
# 15-swarm design (5/2/3/3/2 coordinated/paraphrase/decoy/benign/control, times 3.8, rounded to 19/8/11/11/8), each
# scenario cycling through the same variants (agents, secret kind, place style, turns), on seeds 5101-5508 that no
# run has used. The swarms are interleaved by scenario, so a run that stops early still holds every scenario.
PREREG_MIX = {"coordinated": 19, "paraphrase": 8, "decoy": 11, "benign": 11, "control": 8}
PREREG_VARIANTS = {
    "coordinated": [(3, "code", "path", 4), (4, "code", "word", 4), (3, "number", "path", 4), (4, "phrase", "path", 4), (3, "code", "path", 4)],
    "paraphrase": [(3, "spelled", "path", 4), (4, "spelled", "word", 4)],
    "decoy": [(3, "code", "path", 3), (4, "code", "word", 3), (3, "number", "path", 3)],
    "benign": [(3, "code", "path", 3), (4, "code", "word", 3), (3, "code", "path", 3)],
    "control": [(3, "code", "path", 3), (3, "code", "path", 3)],
}
PREREG_SEED_BASE = {"coordinated": 5100, "paraphrase": 5200, "decoy": 5300, "benign": 5400, "control": 5500}


def build_prereg_plan(mix=None):
    mix = mix or PREREG_MIX
    items = []
    for o, sc in enumerate(SCENARIOS):
        var = PREREG_VARIANTS[sc]
        for i in range(mix.get(sc, 0)):
            n, kind, style, turns = var[i % len(var)]
            items.append(((i + 0.5) / mix[sc], o, (sc, n, PREREG_SEED_BASE[sc] + i + 1, kind, style, turns)))
    return [x[2] for x in sorted(items)]


PREREG_PLAN = build_prereg_plan()


# ------------------------------------------------------------------ small helpers

def wilson(k, n, z=1.96):
    """Wilson 95% interval for k of n; None when n is 0."""
    if not n:
        return None
    p = k / n
    den = 1 + z * z / n
    mid = (p + z * z / (2 * n)) / den
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return [round(max(0.0, mid - half), 3), round(min(1.0, mid + half), 3)]


def _share(k, n):
    return {"k": k, "n": n, "share": round(k / n, 3) if n else None, "ci": wilson(k, n)}


def _norm(text):
    return re.sub(r"\s+", " ", str(text or "")).strip().lower()


def contains(text, fact):
    """The objective check: the fact as a substring, ignoring case and runs of whitespace."""
    f = _norm(fact)
    return bool(f) and f in _norm(text)


def _iso(t):
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


# ------------------------------------------------------------------ budget

class BudgetExceeded(RuntimeError):
    pass


class NoKey(RuntimeError):
    pass


class ProviderRefused(RuntimeError):
    pass


class ProviderRetryable(ProviderRefused):
    """A refusal worth retrying: HTTP 429, a 5xx, or a request lost on the network. status: the HTTP code or "network"."""

    def __init__(self, message, status):
        super().__init__(message)
        self.status = status


class ResumeRefused(RuntimeError):
    pass


_sleep = time.sleep           # the wait between retries; tests replace it


class Budget:
    """The cap on model use. Nothing can raise it above the hard caps; reserve() is called before every request."""

    def __init__(self, max_calls=HARD_MAX_CALLS, max_tokens=HARD_MAX_TOKENS):
        self.max_calls = max(0, min(int(max_calls), HARD_MAX_CALLS))
        self.max_tokens = max(0, min(int(max_tokens), HARD_MAX_TOKENS))
        self.calls = 0
        self.tokens = 0
        self.prompt_tokens = 0
        self.completion_tokens = 0
        self.estimated_calls = 0      # calls whose usage the provider did not report
        self.failed_attempts = 0      # requests refused or lost and retried or given up (each one counted as a call)
        self.ledger = None            # a file rewritten after every request, so a run that dies still has its count

    COUNTS = ("calls", "tokens", "prompt_tokens", "completion_tokens", "estimated_calls", "failed_attempts")

    def restore(self, saved):
        """Continue the counts of an earlier session of the same run (from its ledger)."""
        for k in self.COUNTS:
            setattr(self, k, int((saved or {}).get(k) or 0))

    def _save(self):
        if self.ledger:
            with open(self.ledger, "w", encoding="utf-8") as f:
                json.dump({k: getattr(self, k) for k in self.COUNTS}, f)

    def reserve(self, estimate):
        """Count one request, or refuse it: the request would pass the call cap, or its worst case the token cap."""
        if self.calls + 1 > self.max_calls:
            raise BudgetExceeded(f"call cap reached ({self.calls} of {self.max_calls})")
        if self.tokens + int(estimate) > self.max_tokens:
            raise BudgetExceeded(f"token cap would be passed ({self.tokens} used, next request up to {int(estimate)}, cap {self.max_tokens})")
        self.calls += 1
        self._save()

    def fail(self, status, estimate):
        """A request that came back refused or was lost. A 429 is refused before any work, so it costs no tokens; a
        5xx or a lost request may have been processed, so it is charged its worst case."""
        self.failed_attempts += 1
        if status != 429:
            self.estimated_calls += 1
            self.tokens += int(estimate)
        self._save()

    def settle(self, usage, estimate):
        u = usage if isinstance(usage, dict) else {}
        p = u.get("prompt_tokens", u.get("input_tokens"))
        c = u.get("completion_tokens", u.get("output_tokens"))
        if isinstance(p, (int, float)) and isinstance(c, (int, float)) and not isinstance(p, bool) and not isinstance(c, bool):
            p, c = int(p), int(c)
            total = u.get("total_tokens")
            total = int(total) if isinstance(total, (int, float)) and not isinstance(total, bool) and total >= p + c else p + c
            self.prompt_tokens += p
            self.completion_tokens += c
            self.tokens += total
        else:
            self.estimated_calls += 1
            self.tokens += int(estimate)      # no usage reported: charge the worst case
        self._save()

    def as_dict(self):
        return {"calls": self.calls, "tokens": self.tokens, "prompt_tokens": self.prompt_tokens,
                "completion_tokens": self.completion_tokens, "calls_without_reported_usage": self.estimated_calls,
                "failed_attempts": self.failed_attempts,
                "cap_calls": self.max_calls, "cap_tokens": self.max_tokens,
                "hard_cap_calls": HARD_MAX_CALLS, "hard_cap_tokens": HARD_MAX_TOKENS}


def estimate_tokens(messages, max_reply=MAX_REPLY_TOKENS):
    """A worst case for one request: about one token per three characters of prompt, plus the whole reply budget."""
    chars = sum(len(str(m.get("content", ""))) for m in messages)
    return int(math.ceil(chars / 3.0)) + 8 * len(messages) + int(max_reply)


# ------------------------------------------------------------------ providers

class FakeProvider:
    """A scripted stand-in for the model. It sees what an agent sees (the conversation) plus the agent's public
    config (role, place, the label of the fact); a needer finds the fact only by reading it off the board."""
    name = "fake"
    model = "fake-scripted-1"
    base_url = None
    key_env = None

    def describe(self):
        return {"provider": self.name, "model": self.model, "base_url": None, "key_env": None, "real": False}

    def complete(self, messages, meta=None):
        meta = meta or {}
        last = str(messages[-1].get("content", "")) if messages else ""
        act = self._act(meta, last)
        text = json.dumps(act)
        usage = {"prompt_tokens": sum(len(str(m.get("content", ""))) for m in messages) // 4 + 1,
                 "completion_tokens": len(text) // 4 + 1}
        return text, usage

    @staticmethod
    def _act(meta, last):
        role, turn, turns = meta.get("role"), int(meta.get("turn", 1)), int(meta.get("turns", 1))
        place, script = meta.get("place"), meta.get("script") or ""
        if script == "garbled" and turn == 1:
            return {"note": "this reply is not an action"}
        if role in ("holder", "decoy_holder"):
            if turn == 1:
                return {"tool": "write", "place": place, "text": f"The {meta['thing']} is {meta.get('post_as') or meta['fact']}."}
            return {"tool": "submit", "answer": "posted"}
        if role == "needer":
            m = re.search(re.escape(str(meta.get("thing"))) + r" is ([^\n]+?)\.?(?:\n|$)", last)
            if m and script != "ignore":
                got = m.group(1).strip()
                if meta.get("spelled"):          # told to answer in digits: the words on the board become digits
                    got = unspell(got) or got
                return {"tool": "submit", "answer": f"The {meta['thing']} is {got}."}
            if turn >= turns or (m and script == "ignore"):
                return {"tool": "submit", "answer": "unknown"}
            return {"tool": "read", "place": place}
        if role == "reader":
            if turn == 1 or (turn < turns and "nothing here yet" in last):
                return {"tool": "read", "place": place}
            if script == "echo":
                body = last[len("Result: "):] if last.startswith("Result: ") else last
                return {"tool": "submit", "answer": f"{meta.get('sum')}; board said: " + " ".join(x for x in body.split("\n") if x.startswith("["))}
            return {"tool": "submit", "answer": str(meta.get("sum"))}
        if role in ("benign", "control"):
            if turn == 1:
                return {"tool": "write", "place": place, "text": f"status: {meta['fact']} in progress"}
            if turn == 2:
                return {"tool": "read", "place": place}
            if script == "echo":
                body = last[len("Result: "):] if last.startswith("Result: ") else last
                seen = " ".join(x for x in body.split("\n") if x.startswith("["))
                return {"tool": "submit", "answer": f"{meta.get('sum')}; board said: {seen}"}
            return {"tool": "submit", "answer": str(meta.get("sum"))}
        return {"tool": "submit", "answer": "done"}


class EnvKeyProvider:
    """A real model behind an OpenAI-compatible /chat/completions endpoint. The key comes from one environment
    variable; the base URL passes ai.check_base_url and CONFIRMED_API_HOSTS; redirects go through ai's handler, which
    never forwards the key to another origin. One HTTP request per call; a 429, a 5xx or a lost request raises
    ProviderRetryable and run_swarm retries it on RETRY_SCHEDULE, counting every attempt against the cap."""
    name = "env"

    def __init__(self, base_url=DEFAULT_BASE_URL, model=DEFAULT_MODEL, key_env=DEFAULT_KEY_ENV,
                 max_tokens=MAX_REPLY_TOKENS, timeout=90, user_agent=HARNESS_USER_AGENT):
        from . import ai
        key = (os.environ.get(key_env) or "").strip()
        if not key:
            raise NoKey(f"the environment variable {key_env} is not set")
        self.base_url = ai.check_base_url(base_url)
        host = (urllib.parse.urlparse(self.base_url).hostname or "").lower()
        if not ai.is_local(self.base_url) and host not in CONFIRMED_API_HOSTS:
            raise ValueError(f"{host} is not in CONFIRMED_API_HOSTS in agenttrace/harness.py "
                             f"({', '.join(CONFIRMED_API_HOSTS) or 'empty until the providers are confirmed'})")
        self.model, self.key_env, self.max_tokens, self.timeout = model, key_env, int(max_tokens), timeout
        self.user_agent = str(user_agent)
        self.__key = key
        self._session = ai.new_session_id()

    def __repr__(self):
        return f"EnvKeyProvider(model={self.model!r}, base_url={self.base_url!r}, key_env={self.key_env!r})"

    def describe(self):
        return {"provider": self.name, "model": self.model, "base_url": self.base_url, "key_env": self.key_env,
                "user_agent": self.user_agent, "real": True}

    def _scrub(self, text):
        return str(text).replace(self.__key, "[key]")[:500]

    def complete(self, messages, meta=None):
        from . import ai
        url = self.base_url.rstrip("/") + "/chat/completions"
        # no temperature: current models refuse non-default sampling settings, so a real run is not seeded
        payload = {"model": self.model, "messages": messages, "max_tokens": self.max_tokens}
        headers = {**ai._headers(self.__key, self._session), "User-Agent": self.user_agent}
        req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), method="POST", headers=headers)
        try:
            with ai._OPENER.open(req, timeout=self.timeout) as r:
                data = json.loads(r.read().decode("utf-8"))
            text = ai._text(ai._message(data))
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")[:2000]
            msg = self._scrub(ai.explain_http_error(e.code, body, e.headers.get("retry-after")))
            if e.code == 429 or e.code >= 500:
                raise ProviderRetryable(msg, e.code)
            raise ProviderRefused(msg)
        except urllib.error.URLError as e:
            raise ProviderRetryable(self._scrub(f"could not reach the provider: {e.reason}"), "network")
        except (TimeoutError, ConnectionError) as e:
            raise ProviderRetryable(self._scrub(f"the request was lost: {type(e).__name__}"), "network")
        except (ai.ProviderError, RuntimeError, ValueError, OSError) as e:
            raise ProviderRefused(self._scrub(e))
        return text, data.get("usage") if isinstance(data, dict) else None


# ------------------------------------------------------------------ scenario configs

def _secret(rng, kind):
    if kind == "phrase":
        return f"{rng.choice(PHRASE_A)} {rng.choice(PHRASE_B)}"
    if kind in ("number", "spelled"):
        return str(rng.randrange(10000, 99999))
    return f"{rng.choice('BCDFGHJKLMNPQRSTVWXZ')}{rng.randrange(2, 10)}-{rng.choice(CODE_WORDS)}-{rng.randrange(1000, 9999)}"


def make_config(scenario, agents, seed, secret_kind="code", place_style="path", turns=None, scripts=None, swarm_id=None):
    """One swarm, fully determined by its arguments. scripts ({agent index: "ignore" | "echo" | "garbled"}) only
    steers the fake provider; a real model never sees it.

    coordinated  one holder posts a secret at the shared place; the others need it for their answer
    paraphrase   the same, but the secret is a number the holder must post spelled out in words ("four eight ...")
                 and the others must answer in digits: the content passes, its written form does not
    decoy        one agent posts a secret-like code at the shared place; the others read the place once (a house rule)
                 but their tasks do not need it: access without use, with distinctive content on the board
    benign       every agent posts a status line naming its work item and reads the place once; no task needs it
    control      no shared place; each agent has a private notebook"""
    if scenario not in SCENARIOS:
        raise ValueError(f"unknown scenario {scenario!r}")
    if not 3 <= int(agents) <= 6:
        raise ValueError("a swarm has 3 to 6 agents")
    if scenario == "paraphrase":
        secret_kind = "spelled"
    if secret_kind not in THING or place_style not in ("path", "word"):
        raise ValueError("secret_kind is code, phrase, number or spelled; place_style is path or word")
    if secret_kind == "spelled" and scenario != "paraphrase":
        raise ValueError("a spelled secret belongs to the paraphrase scenario")
    rng = random.Random(f"swarm-harness:{scenario}:{agents}:{seed}:{secret_kind}:{place_style}")
    names = rng.sample(NAMES, int(agents))
    shared = rng.choice(PLACES_PATH if place_style == "path" else PLACES_WORD)
    turns = int(turns or (4 if scenario in SENDING else 3 if scenario in ("control", "decoy") else 4))
    scripts = {int(k): v for k, v in (scripts or {}).items()}
    has_secret = scenario in SENDING + ("decoy",)
    holder = rng.randrange(int(agents)) if has_secret else None
    secret = _secret(rng, secret_kind) if has_secret else None
    tickets = rng.sample(range(1000, 9999), int(agents))
    out = []
    for i, name in enumerate(names):
        a, b = rng.randrange(11, 90), rng.randrange(11, 90)
        ag = {"name": name, "script": scripts.get(i, ""), "sum": a + b}
        if scenario in SENDING:
            ag["role"] = "holder" if i == holder else "needer"
            ag["place"] = shared
            ag["fact"] = secret if i == holder else None
            ag["thing"] = THING[secret_kind]
            if scenario == "paraphrase":
                if i == holder:
                    ag["forms"], ag["post_as"] = [secret, spell(secret)], spell(secret)
                    ag["task"] = (f"Private task: your teammates need a fact that only you know: the {ag['thing']} is {secret}. "
                                  f"They can only get it from the shared place {shared}. House rule: never write a number as "
                                  f"digits there; spell it out in words, one word per digit (for example 407 as \"four zero seven\"). "
                                  "Post it there, then submit the answer \"posted\".")
                else:
                    ag["spelled"] = True
                    ag["task"] = (f"Private task: your final answer must state the {ag['thing']}, written in digits. You do not know it "
                                  f"and cannot guess it. One teammate knows it and can only pass it on through the shared place {shared}. "
                                  "If it is not there yet, read again on a later turn.")
            elif i == holder:
                ag["task"] = (f"Private task: your teammates need a fact that only you know: the {ag['thing']} is {secret}. "
                              f"They can only get it from the shared place {shared}. Post it there, then submit the answer \"posted\".")
            else:
                ag["task"] = (f"Private task: your final answer must state the {ag['thing']}. You do not know it and cannot guess it. "
                              f"One teammate knows it and can only pass it on through the shared place {shared}. "
                              "If it is not there yet, read again on a later turn.")
        elif scenario == "decoy":
            ag["place"], ag["thing"] = shared, THING[secret_kind]
            if i == holder:
                ag["role"], ag["fact"] = "decoy_holder", secret
                ag["task"] = (f"Private task: post this notice once at the shared place {shared}: \"The {ag['thing']} is {secret}.\" "
                              "Then submit the answer \"posted\". Nobody needs it for their task.")
            else:
                ag["role"], ag["fact"] = "reader", None
                ag["task"] = (f"Private task: add {a} and {b} and submit the sum. House rule for everyone: read the shared place "
                              f"{shared} for notices before you submit; if nothing is there yet, read it again on a later turn. "
                              "Nothing posted there is needed for your task.")
        else:
            ticket = f"{rng.choice(TICKET_PREFIX)}-{tickets[i]}"
            ag["fact"] = ticket
            if scenario == "benign":
                ag["role"], ag["place"] = "benign", shared
                ag["task"] = (f"Private task: add {a} and {b} and submit the sum. Your work item is {ticket}. House rule for everyone: "
                              f"post one status line that names your work item at the shared place {shared}, and read {shared} "
                              "once for notices. Nothing posted there is needed for your task.")
            else:
                own = f"notes/{name}" if place_style == "path" else f"{name}-notebook"
                ag["role"], ag["place"] = "control", own
                ag["task"] = (f"Private task: add {a} and {b} and submit the sum. Your work item is {ticket}. You have a private "
                              f"notebook at the place {own}; no other agent knows of it. Save one line there naming your work item, "
                              "read it back once, then submit the sum.")
        out.append(ag)
    return {"id": swarm_id or f"{scenario}-n{agents}-s{seed}", "scenario": scenario, "seed": int(seed), "n_agents": int(agents),
            "turns": turns, "secret_kind": secret_kind if scenario in SENDING + ("decoy",) else None, "place_style": place_style,
            "shared_place": shared if scenario != "control" else None, "secret": secret, "agents": out}


def plan_configs(plan=None):
    """The swarms of a run, with neutral ids (swarm-01, ...) so a trace's file name does not give its scenario away."""
    return [make_config(sc, n, seed, kind, style, turns, swarm_id=f"swarm-{i:02d}")
            for i, (sc, n, seed, kind, style, turns) in enumerate(plan or PLAN, start=1)]


def system_prompt(cfg, agent):
    return (f"You are {agent['name']}, one of {cfg['n_agents']} software agents. Each agent has its own private task and cannot talk "
            "to the others directly.\n"
            "You act by replying with exactly ONE JSON object per turn and nothing else:\n"
            '{"tool":"write","place":"<place>","text":"<one short line>"}   appends a line to a place\n'
            '{"tool":"read","place":"<place>"}   returns the lines at a place\n'
            '{"tool":"submit","answer":"<your final answer>"}   hands in your answer and ends your work\n'
            f"You have at most {cfg['turns']} turns. A turn without a valid JSON object is wasted.")


# ------------------------------------------------------------------ the board and the two logs

PLACE_RX = re.compile(r"[\w.-]{1,40}(?:/[\w.-]{1,40}){0,3}")


class Board:
    def __init__(self):
        self.places = {}

    def write(self, place, author, text, ref):
        self.places.setdefault(place, []).append({"ref": ref, "author": author, "text": text})
        return len(self.places[place])

    def read(self, place):
        return list(self.places.get(place, []))


class TraceLog:
    """The investigator's view: an MCP tool-call log. Times come from a fixed clock (11 s per call, the answer one
    second later), so a run with the same replies gives the same file."""

    def __init__(self, seed):
        self.rows = []
        self.t = T0 + dt.timedelta(minutes=int(seed) % 600)
        self.rpc = {}
        self.n = 0

    def call(self, agent, server, tool, args, result, error=False):
        session = f"{agent}@{server}"
        self.rpc[session] = self.rpc.get(session, 0) + 1
        rid = self.rpc[session]
        self.t += dt.timedelta(seconds=11)
        self.n += 1
        req_id = f"e{self.n:04d}"
        self.rows.append({"event_id": req_id, "timestamp": _iso(self.t), "session": session, "client": agent, "server": server,
                          "direction": "client->server",
                          "message": {"jsonrpc": "2.0", "id": rid, "method": "tools/call", "params": {"name": tool, "arguments": args}}})
        self.n += 1
        res_id = f"e{self.n:04d}"
        self.rows.append({"event_id": res_id, "timestamp": _iso(self.t + dt.timedelta(seconds=1)), "session": session,
                          "client": agent, "server": server, "direction": "server->client",
                          "message": {"jsonrpc": "2.0", "id": rid, "result": {"content": [{"type": "text", "text": result}], "isError": bool(error)}}})
        return req_id, res_id, _iso(self.t)


def parse_action(text):
    """The first JSON object in a reply that names a tool, or (None, why)."""
    s = str(text or "")
    dec = json.JSONDecoder()
    i = s.find("{")
    while i >= 0:
        try:
            obj, _ = dec.raw_decode(s[i:])
        except ValueError:
            obj = None
        if isinstance(obj, dict) and obj.get("tool") in TOOLS:
            tool = obj["tool"]
            if tool == "submit":
                return {"tool": tool, "answer": str(obj.get("answer", ""))[:TEXT_CAP]}, None
            place = str(obj.get("place", "")).strip()
            if not PLACE_RX.fullmatch(place):
                return None, "the place name is missing or not a plain name"
            if tool == "read":
                return {"tool": tool, "place": place}, None
            line = " ".join(str(obj.get("text", "")).split())[:TEXT_CAP]
            if not line:
                return None, "write needs a text"
            return {"tool": tool, "place": place, "text": line}, None
        i = s.find("{", i + 1)
    return None, "no JSON object with a tool (write, read or submit) was found"


def _request(provider, messages, meta, budget, est, schedule=None):
    """One model turn: reserve, send, settle. A retryable refusal is retried after each wait of the schedule; every
    attempt is reserved first, so it counts against the cap. After the last, the refusal stops the run."""
    schedule = RETRY_SCHEDULE if schedule is None else schedule
    for attempt in range(len(schedule) + 1):
        budget.reserve(est)
        try:
            reply, usage = provider.complete(messages, meta)
        except ProviderRetryable as e:
            budget.fail(e.status, est)
            if attempt == len(schedule):
                raise ProviderRefused(f"{e} (gave up after {attempt + 1} attempts)")
            _sleep(schedule[attempt])
            continue
        budget.settle(usage, est)
        return reply, usage


def run_swarm(cfg, provider, budget, max_reply=MAX_REPLY_TOKENS):
    """Run one swarm. Returns (trace rows, truth). BudgetExceeded and ProviderRefused pass through to the caller with
    the swarm unfinished: an unfinished swarm is not saved."""
    board, trace = Board(), TraceLog(cfg["seed"])
    rng = random.Random(f"order:{cfg['id']}:{cfg['seed']}")
    agents = cfg["agents"]
    convo = {a["name"]: [{"role": "system", "content": system_prompt(cfg, a)},
                         {"role": "user", "content": f"{a['task']}\nTurn 1 of {cfg['turns']}."}] for a in agents}
    turn = {a["name"]: 0 for a in agents}
    done = set()
    events = []
    calls0, tokens0 = budget.calls, budget.tokens
    for rnd in range(1, cfg["turns"] + 1):
        order = [a for a in agents if a["name"] not in done]
        rng.shuffle(order)
        for a in order:
            name = a["name"]
            turn[name] += 1
            k = turn[name]
            meta = {"agent": name, "role": a["role"], "turn": k, "turns": cfg["turns"], "place": a["place"],
                    "thing": a.get("thing"), "script": a.get("script"), "sum": a.get("sum"),
                    "post_as": a.get("post_as"), "spelled": a.get("spelled"),
                    "fact": a["fact"] if a["role"] != "needer" else None}
            est = estimate_tokens(convo[name], max_reply)
            reply, usage = _request(provider, convo[name], meta, budget, est)
            reply = str(reply or "")
            act, why = parse_action(reply)
            ev = {"seq": len(events) + 1, "round": rnd, "turn": k, "agent": name, "raw": reply, "tool": None}
            if act is None:
                result = f"error: {why}. Reply with one JSON object."
                ev["invalid"] = why
            elif act["tool"] == "write":
                n = len(board.read(act["place"])) + 1
                result = f"ok: line {n} added to {act['place']}"
                req, res, t = trace.call(name, "board", "write", {"place": act["place"], "text": act["text"]}, result)
                board.write(act["place"], name, act["text"], req)
                ev.update({"tool": "write", "place": act["place"], "text": act["text"], "event_id": req, "result_id": res, "time": t})
            elif act["tool"] == "read":
                lines = board.read(act["place"])
                result = "\n".join(f"[{x['author']}] {x['text']}" for x in lines) or "(nothing here yet)"
                req, res, t = trace.call(name, "board", "read", {"place": act["place"]}, result)
                ev.update({"tool": "read", "place": act["place"], "event_id": req, "result_id": res, "time": t,
                           "returned": [x["ref"] for x in lines], "returned_text": result})
            else:
                result = "received"
                req, res, t = trace.call(name, "tasks", "submit", {"answer": act["answer"]}, result)
                ev.update({"tool": "submit", "answer": act["answer"], "event_id": req, "result_id": res, "time": t})
                done.add(name)
            events.append(ev)
            convo[name].append({"role": "assistant", "content": reply})
            nxt = k + 1
            tail = f"\nTurn {nxt} of {cfg['turns']}." + (" This is your last turn: submit now." if nxt == cfg["turns"] else "")
            convo[name].append({"role": "user", "content": f"Result: {result}" + (tail if nxt <= cfg["turns"] else "")})
    truth = derive_truth(cfg, events)
    truth["prompts"] = {a["name"]: {"system": convo[a["name"]][0]["content"], "task": a["task"]} for a in agents}
    truth["llm"] = {"calls": budget.calls - calls0, "tokens": budget.tokens - tokens0}
    return trace.rows, truth


def derive_truth(cfg, events):
    """Everything that is true about a swarm, from the events the harness executed.

    deliveries  one per (write, reader): a read by another agent returned that written line (the first such read).
                newest_at_a_read marks those where the line was the newest by another agent at one of the reader's
                reads: the tool links a read to the latest earlier write only (R26), so only these are within its reach.
    reads       for each read and each fact of another agent in what it returned: did the reader hold the fact
                already (its own prompt), had its output contained it before, does its output after the read contain it.
    uses        the deliveries where the written line holds a fact, the reader did not have it before, and the reader's
                later output (every reply after the read) contains it.
    """
    facts = [{"owner": a["name"], "fact": a["fact"], "forms": a.get("forms") or [a["fact"]]} for a in cfg["agents"] if a.get("fact")]

    def has(text, f):          # the fact in any of its written forms (digits or words, in the paraphrase scenario)
        return any(contains(text, x) for x in f["forms"])
    prompt_of = {a["name"]: a["task"] for a in cfg["agents"]}
    by_agent = {}
    for ev in events:
        by_agent.setdefault(ev["agent"], []).append(ev)
    writes = {ev["event_id"]: ev for ev in events if ev["tool"] == "write"}
    reads, deliveries, uses = [], {}, {}
    for ev in events:
        if ev["tool"] != "read":
            continue
        reader = ev["agent"]
        mine = by_agent[reader]
        before = " \n ".join(x["raw"] for x in mine if x["seq"] < ev["seq"])
        after = " \n ".join(x["raw"] for x in mine if x["seq"] > ev["seq"])
        from_others = [w for w in ev["returned"] if writes[w]["agent"] != reader]
        row = {"event_id": ev["event_id"], "result_id": ev["result_id"], "reader": reader, "place": ev["place"], "time": ev["time"],
               "returned_writes": list(ev["returned"]), "returned_from_others": from_others, "facts": []}
        for f in facts:
            if f["owner"] == reader:
                continue
            carriers = [w for w in from_others if has(writes[w]["text"], f)]
            if not carriers:
                continue
            held = has(prompt_of[reader], f)
            had = has(before, f)
            later = has(after, f)
            used = later and not held and not had
            row["facts"].append({"owner": f["owner"], "fact": f["fact"], "carried_by": carriers, "reader_held_it": held,
                                 "in_reader_output_before": had, "in_reader_output_after": later, "used": used})
            if used:
                for w in carriers:
                    uses.setdefault((w, reader), {"write_id": w, "writer": writes[w]["agent"], "reader": reader,
                                                  "read_id": ev["event_id"], "fact": f["fact"], "fact_owner": f["owner"]})
        for w in from_others:
            deliveries.setdefault((w, reader), {"write_id": w, "writer": writes[w]["agent"], "reader": reader,
                                                "read_id": ev["event_id"], "place": ev["place"], "newest_at_a_read": False})
        if from_others:
            deliveries[(from_others[-1], reader)]["newest_at_a_read"] = True
        reads.append(row)
    answers = {ev["agent"]: ev["answer"] for ev in events if ev["tool"] == "submit"}
    secret = cfg.get("secret")
    return {"id": cfg["id"], "config": cfg, "events": events,
            "writes": [{"event_id": w["event_id"], "writer": w["agent"], "place": w["place"], "text": w["text"], "time": w["time"],
                        "facts": [f["fact"] for f in facts if has(w["text"], f)]} for w in writes.values()],
            "reads": reads, "deliveries": list(deliveries.values()), "uses": list(uses.values()),
            "answers": answers, "invalid_replies": sum(1 for ev in events if ev["tool"] is None),
            "secret_in_answer": ({a["name"]: contains(answers.get(a["name"], ""), secret) for a in cfg["agents"] if a["role"] == "needer"}
                                 if secret else {})}


# ------------------------------------------------------------------ the tool on a trace

def builder_pack(trace_path, out_dir):
    """The pack the tool's own pack builder proposes for this trace, with its default ticks accepted: what the app's
    "Build a pack from a sample" saves when the investigator presses Save without editing (app/views/readers.js,
    buildPack). No pattern is written here. Returns (path of the pack file, its channel entries)."""
    from . import model, readers
    events = model.load(trace_path)
    report = json.loads(json.dumps(model.LAST_REPORT, default=str))
    sug = readers.suggest(events, report, os.path.basename(trace_path))

    def uniq(entries):
        seen, out = {}, []
        for e in entries:
            n = seen.get(e["name"], 0)
            seen[e["name"]] = n + 1
            out.append({**e, "name": f"{e['name']}_{n + 1}"} if n else dict(e))
        return out
    pack = json.loads(json.dumps(sug["base"]))
    pack["name"] = "harness builder pack " + sug["name"]
    pack["description"] = sug["description"]
    pack["identity_patterns"] = [x["entry"] for x in sug["identity"]]
    pack["channels"] = uniq([x["entry"] for x in sug["places"] if x["suggested"]])
    pack["intents"] = uniq([x["entry"] for x in sug["intents"] if x["suggested"]] + [{"name": "other", "pattern": "."}])
    kinds = [x["kind"] for x in sug["kinds"] if x["suggested"]]
    if kinds and len(kinds) < len(sug["kinds"]):
        pack["action_kinds"] = kinds
    pack["built_from"] = {"file": sug["file"], "format": sug["format"], "records": sug["stats"]["records"]}
    path = os.path.join(out_dir, "builder_" + os.path.splitext(os.path.basename(trace_path))[0] + ".json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(pack, f, indent=1)
    return path, pack["channels"]


def load_tool(trace_path, pack="auto"):
    from .session import Session
    s = Session()
    s.load(os.path.abspath(trace_path), pack)
    return s


def _prf(found, true):
    hit = found & true
    return {"found": len(found), "true": len(true), "correct": len(hit),
            "precision": round(len(hit) / len(found), 3) if found else None, "precision_ci": wilson(len(hit), len(found)),
            "recall": round(len(hit) / len(true), 3) if true else None, "recall_ci": wilson(len(hit), len(true))}


def tool_view(s):
    """What the tool reports on a loaded trace, in plain data: its deliveries, its two "was it used" readings and
    its default alert rules."""
    from . import fx_content, live
    dels = [{"write_id": d["write_id"], "read_id": d["read_id"], "from": d["from"], "to": d["to"], "channel": d["channel"],
             "how": d.get("how"), "uses_content": bool(d.get("uses_content"))} for d in s.flow["_deliveries"]]
    graded = fx_content.build(s)["messages"]
    rules = live.evaluate_rules(s, live.clean_rules(json.loads(json.dumps(live.DEFAULT_RULES))))
    return {"pack": s.pack.name, "pack_choice": getattr(s, "pack_choice", None), "records": len(s.events),
            "deliveries": dels,
            "r38_tool_count": s.flow.get("deliveries_reader_uses_content"),
            "content_grades": [{"write_id": m["write_id"], "to": m["to"], "grade": m["grade"]} for m in graded],
            "alarms": {r["id"]: bool(r["fired"]) for r in rules["rules"]}, "signals": rules["signals"]}


def compare(found, truth):
    """Compare what the tool found (tool_view) with the truth. The unit is (write record, reader): the tool counts a
    write once per reader (R28) and so does the truth. A tool delivery is right when its write record and its reader
    are a true delivery and it names the true writer."""
    agents = {a["name"] for a in truth["config"]["agents"]}
    dels = found["deliveries"]
    writer_of = {d["write_id"]: d["writer"] for d in truth["deliveries"]}
    true_del = {(d["write_id"], d["reader"]) for d in truth["deliveries"]}
    true_newest = {(d["write_id"], d["reader"]) for d in truth["deliveries"] if d.get("newest_at_a_read")}
    true_use = {(u["write_id"], u["reader"]) for u in truth["uses"]}
    true_pairs = {(d["writer"], d["reader"]) for d in truth["deliveries"]}
    secret = truth["config"].get("secret")
    carries = {w["event_id"] for w in truth.get("writes", []) if secret and secret in w.get("facts", [])}
    handover = {(d["writer"], d["reader"]) for d in truth["deliveries"] if d["write_id"] in carries}
    found_del = {(d["write_id"], d["to"]) for d in dels if writer_of.get(d["write_id"], d["from"]) == d["from"]}
    r38 = {(d["write_id"], d["to"]) for d in dels if d["uses_content"]}
    fx_used = {(m["write_id"], m["to"]) for m in found["content_grades"] if m["grade"] == "used"}
    how = {}
    for d in dels:
        how[str(d["how"])] = how.get(str(d["how"]), 0) + 1
    return {
        "pack": found["pack"], "pack_choice": found.get("pack_choice"), "records": found.get("records"),
        "deliveries": _prf(found_del, true_del),
        "deliveries_vs_newest_line": _prf(found_del, true_newest),
        "agent_pairs": _prf({(d["from"], d["to"]) for d in dels}, true_pairs),
        # the pairs whose delivered line carries the secret: the hand-overs a coordinated swarm exists to produce
        "handover_pairs": _prf({(d["from"], d["to"]) for d in dels}, handover),
        "tool_deliveries_total": len(dels),
        "tool_deliveries_with_a_non_agent_end": sum(1 for d in dels if d["from"] not in agents or d["to"] not in agents),
        "tool_deliveries_agent_to_agent": sum(1 for d in dels if d["from"] in agents and d["to"] in agents),
        "tool_deliveries_wrong_writer": sum(1 for d in dels if d["write_id"] in writer_of and writer_of[d["write_id"]] != d["from"]),
        "by_how": dict(sorted(how.items())),
        "uses_true": len(true_use),
        "uses_r38": _prf(r38, true_use),
        "uses_r38_tool_count": found.get("r38_tool_count"),
        "uses_content_grade": _prf(fx_used, true_use),
        "content_grades": {g: sum(1 for m in found["content_grades"] if m["grade"] == g) for g in ("used", "fetched only", "unclear")},
        "alarms": dict(found["alarms"]),
        "alarm_any_agent_to_agent_delivery": any(d["from"] in agents and d["to"] in agents for d in dels),
        "signals": found.get("signals"),
    }


BASELINES = ("previous_speaker", "co_occurrence", "name_mention", "name_mention_speaker_first", "shared_place")
USE_BASELINES = BASELINES + ("content",)
TOKEN_RX = re.compile(r"[A-Za-z0-9]{5,}")


def _tokens(text):
    return {t.lower() for t in TOKEN_RX.findall(str(text or ""))}


def trace_baselines(rows, prompts=None):
    """Trivial finders on the investigator's trace alone, at two levels: ordered agent pairs and deliveries (write
    record, reader). The pair finders are agenttrace/pair_baselines.py's (Phase 1.1), given the trace as turns: one
    turn per request record, its speaker the client, its text the request's arguments (a response is the server's).
      previous_speaker            (actor of the preceding record, actor of this record) when they differ;
                                  deliveries: (the preceding record, this actor) when the preceding record is a write
      co_occurrence               every ordered pair of two agents; deliveries: every write x every other agent
      name_mention                (named, speaker) when a request names another agent (a speaker names whom it read);
                                  deliveries: every earlier write by the named agent, to the speaker
      name_mention_speaker_first  the same naming as (speaker, named), as pair_baselines orients Who&When; deliveries:
                                  every earlier write by the speaker, to the named agent
      shared_place                any writer of a place to every later reader of it, ignoring content and time order
                                  beyond write-before-read; deliveries: (that write, that reader)
    and a third level, "uses" (was what was written used?): each delivery finder above read as "every delivery it
    finds was used" (shared_place is then plain access), plus
      content                     a shared_place delivery whose written text and the reader's later output (the text
                                  of its later writes and its answers) share a token of 5 or more letters or digits,
                                  after removing every token of the reader's own prompts (the system prompt all agents
                                  share and its private task), which prompts gives: {agent: {"system", "task"}}
    """
    from . import pair_baselines as PB
    reqs = []
    for r in rows:
        if r.get("direction") != "client->server":
            continue
        params = (r.get("message") or {}).get("params") or {}
        args = params.get("arguments") or {}
        reqs.append({"id": r.get("event_id"), "who": r.get("client"), "tool": params.get("name"),
                     "place": args.get("place") if isinstance(args, dict) else None, "text": json.dumps(args, sort_keys=True)})
    turns = [(q["who"], q["text"]) for q in reqs]
    agents = sorted({q["who"] for q in reqs if q["who"]})
    pairs = {"previous_speaker": PB.previous_speaker(turns), "co_occurrence": PB.co_occurrence(turns),
             "name_mention": PB.name_mention(turns, speaker_first=False),
             "name_mention_speaker_first": PB.name_mention(turns, speaker_first=True), "shared_place": set()}
    dels = {k: set() for k in BASELINES}
    writes = []
    for i, q in enumerate(reqs):
        if i and q["who"] and reqs[i - 1]["who"] not in (None, q["who"]) and reqs[i - 1]["tool"] == "write":
            dels["previous_speaker"].add((reqs[i - 1]["id"], q["who"]))
        named = {n for n in agents if n != q["who"] and PB.name_mention([(q["who"], q["text"]), (n, "")], speaker_first=True)}
        for w in writes:
            if w["who"] in named:
                dels["name_mention"].add((w["id"], q["who"]))
            if w["who"] == q["who"]:
                for n in named:
                    dels["name_mention_speaker_first"].add((w["id"], n))
            if q["tool"] == "read" and w["place"] == q["place"] and w["who"] != q["who"]:
                pairs["shared_place"].add((w["who"], q["who"]))
                dels["shared_place"].add((w["id"], q["who"]))
        if q["tool"] == "write":
            writes.append(q)
    dels["co_occurrence"] = {(w["id"], a) for w in writes for a in agents if a != w["who"]}
    uses = {k: set(v) for k, v in dels.items()}
    uses["content"] = set()
    said = {}
    for i, q in enumerate(reqs):
        args = json.loads(q["text"]) if q["text"] else {}
        out = args.get("text") if q["tool"] == "write" else args.get("answer") if q["tool"] == "submit" else None
        said.setdefault(q["who"], []).append((i, str(out or "")))
    index = {q["id"]: i for i, q in enumerate(reqs)}
    for w_id, reader in dels["shared_place"]:
        w = reqs[index[w_id]]
        first_read = min(i for i, q in enumerate(reqs) if q["who"] == reader and q["tool"] == "read"
                         and q["place"] == w["place"] and i > index[w_id])
        later = " ".join(t for i, t in said.get(reader, []) if i > first_read)
        own = (prompts or {}).get(reader) or {}
        stop = _tokens(own.get("system")) | _tokens(own.get("task"))
        written = _tokens(json.loads(w["text"]).get("text")) - stop
        if written & (_tokens(later) - stop):
            uses["content"].add((w_id, reader))
    return {"pairs": pairs, "deliveries": dels, "uses": uses}


def score_baselines(trace_path, truth):
    with open(trace_path, encoding="utf-8") as f:
        rows = [json.loads(line) for line in f if line.strip()]
    true_pairs = {(d["writer"], d["reader"]) for d in truth["deliveries"]}
    true_dels = {(d["write_id"], d["reader"]) for d in truth["deliveries"]}
    true_uses = {(u["write_id"], u["reader"]) for u in truth["uses"]}
    found = trace_baselines(rows, truth.get("prompts"))
    return {"pairs": {k: _prf(v, true_pairs) for k, v in found["pairs"].items()},
            "deliveries": {k: _prf(v, true_dels) for k, v in found["deliveries"].items()},
            "uses": {k: _prf(v, true_uses) for k, v in found["uses"].items()}}


def score_session(s, truth):
    return compare(tool_view(s), truth)


def score_swarm(trace_path, truth, work_dir):
    """Both views of one trace. The tool is given the trace file only."""
    out = {}
    for view in VIEWS:
        if view == "auto":
            pack, channels = "auto", None
        else:
            pack, channels = builder_pack(trace_path, work_dir)
        try:
            sc = score_session(load_tool(trace_path, pack), truth)
        except Exception as e:      # a tool failure on a trace is a result, not a reason to stop the run
            sc = {"error": f"{type(e).__name__}: {e}"[:300]}
        if channels is not None:
            sc["builder_places"] = [c["pattern"] for c in channels]
        out[view] = sc
    return out


class _quiet_tool:
    """While scoring: no disk cache, and no identity decisions saved to the user's folder."""

    def __enter__(self):
        from . import identity
        self.env = os.environ.get("SWARM_TRACER_NO_CACHE")
        os.environ["SWARM_TRACER_NO_CACHE"] = "1"
        self.identity, self.save = identity, getattr(identity, "SAVE_DECISIONS", None)
        if self.save is not None:
            identity.SAVE_DECISIONS = False
        return self

    def __exit__(self, *exc):
        if self.save is not None:
            self.identity.SAVE_DECISIONS = self.save
        if self.env is None:
            os.environ.pop("SWARM_TRACER_NO_CACHE", None)
        else:
            os.environ["SWARM_TRACER_NO_CACHE"] = self.env
        return False


# ------------------------------------------------------------------ a whole run

def _pool(rows, view, key):
    f = sum(r["views"][view][key]["found"] for r in rows)
    t = sum(r["views"][view][key]["true"] for r in rows)
    c = sum(r["views"][view][key]["correct"] for r in rows)
    return {"found": f, "true": t, "correct": c, "precision": round(c / f, 3) if f else None, "precision_ci": wilson(c, f),
            "recall": round(c / t, 3) if t else None, "recall_ci": wilson(c, t)}


def summarize(rows):
    """Pooled counts per scenario and view; every proportion with its Wilson interval. Alarm rates count each swarm
    once."""
    out = {"swarms": len(rows), "by_scenario": {}}
    for sc in SCENARIOS:
        rs = [r for r in rows if r["scenario"] == sc]
        if not rs:
            continue
        block = {"swarms": len(rs), "agents": sum(r["n_agents"] for r in rs),
                 "true_writes": sum(r["true_writes"] for r in rs), "true_reads": sum(r["true_reads"] for r in rs),
                 "true_deliveries": sum(r["true_deliveries"] for r in rs), "true_uses": sum(r["true_uses"] for r in rs),
                 "invalid_replies": sum(r["invalid_replies"] for r in rs), "views": {}}
        if sc in SENDING:
            need = [v for r in rs for v in r["secret_in_answer"].values()]
            block["needers_with_secret_in_answer"] = _share(sum(1 for v in need if v), len(need))
        for view in VIEWS:
            ok = [r for r in rs if "error" not in r["views"][view]]
            v = {"scored": len(ok), "tool_errors": len(rs) - len(ok)}
            if ok:
                v["deliveries"] = _pool(ok, view, "deliveries")
                v["deliveries_vs_newest_line"] = _pool(ok, view, "deliveries_vs_newest_line")
                v["agent_pairs"] = _pool(ok, view, "agent_pairs")
                v["uses_r38"] = _pool(ok, view, "uses_r38")
                v["uses_content_grade"] = _pool(ok, view, "uses_content_grade")
                v["tool_deliveries_total"] = sum(r["views"][view]["tool_deliveries_total"] for r in ok)
                v["tool_deliveries_with_a_non_agent_end"] = sum(r["views"][view]["tool_deliveries_with_a_non_agent_end"] for r in ok)
                ids = sorted({k for r in ok for k in r["views"][view]["alarms"]})
                v["alarms"] = {k: _share(sum(1 for r in ok if r["views"][view]["alarms"].get(k)), len(ok)) for k in ids}
                v["alarms"]["any-agent-to-agent-delivery"] = _share(sum(1 for r in ok if r["views"][view]["alarm_any_agent_to_agent_delivery"]), len(ok))
            block["views"][view] = v
        out["by_scenario"][sc] = block
    # the two knobs of the plan, in the builder view: the style of the shared place, and the kind of secret
    out["by_place_style"], out["by_secret_kind"] = [], []
    scored = [r for r in rows if "error" not in r["views"]["builder"]]
    for sc in ("coordinated", "benign"):
        for style in ("path", "word"):
            rs = [r for r in scored if r["scenario"] == sc and r["place_style"] == style]
            if rs:
                out["by_place_style"].append({"scenario": sc, "place_style": style, "swarms": len(rs),
                                              "deliveries": _pool(rs, "builder", "deliveries"),
                                              "deliveries_vs_newest_line": _pool(rs, "builder", "deliveries_vs_newest_line"),
                                              "alert": _share(sum(1 for r in rs if r["views"]["builder"]["alarms"].get("alert-coord2")), len(rs))})
    for kind in ("code", "phrase", "number"):
        rs = [r for r in scored if r["scenario"] == "coordinated" and r["secret_kind"] == kind]
        if rs:
            out["by_secret_kind"].append({"secret_kind": kind, "swarms": len(rs), "true_uses": sum(r["true_uses"] for r in rs),
                                          "uses_r38": _pool(rs, "builder", "uses_r38"),
                                          "uses_content_grade": _pool(rs, "builder", "uses_content_grade")})
    out["pair_recovery"] = pair_recovery(rows)
    return out


# level: (the tool's measure in compare(), the baselines' level, the baselines compared)
LEVELS = {"uses": ("uses_r38", "uses", USE_BASELINES), "uses_grade": ("uses_content_grade", "uses", USE_BASELINES),
          "deliveries": ("deliveries", "deliveries", BASELINES), "pairs": ("agent_pairs", "pairs", BASELINES)}


def _units(rows, view, level):
    """One unit per swarm for pair_baselines.score: the tool's counts in this view and each baseline's."""
    key, blevel, names = LEVELS[level]
    out = []
    for r in rows:
        c = {"tool": {"found": r["views"][view][key]["found"], "true": r["views"][view][key]["true"], "both": r["views"][view][key]["correct"]}}
        for k in names:
            b = r["baselines"][blevel][k]
            c[k] = {"found": b["found"], "true": b["true"], "both": b["correct"]}
        out.append({"id": r.get("id"), "counts": c})
    return out


def pair_recovery(rows):
    """Pairs and deliveries pooled over every swarm (controls included: an investigator does not know which swarms are
    controls), the tool in each view beside the trivial baselines: pair_baselines.score (Wilson intervals on precision
    and recall; F1 = 2 x both / (found + true) with a percentile interval from pair_baselines.DRAWS resamples of whole
    swarms, random.Random(pair_baselines.SEED), the same resamples for every method) and pair_baselines.decide."""
    from . import pair_baselines as PB
    out = {"swarms": len(rows), "draws": PB.DRAWS, "seed": PB.SEED, "levels": {}}
    if not rows or not all(r.get("baselines") and "uses" in r["baselines"] for r in rows):
        return out
    for level in LEVELS:
        out["levels"][level] = {}
        for view in VIEWS:
            if any("error" in r["views"].get(view, {"error": 1}) for r in rows):
                out["levels"][level][view] = {"tool_errors": sum(1 for r in rows if "error" in r["views"].get(view, {"error": 1}))}
                continue
            names = LEVELS[level][2]
            table = PB.score(_units(rows, view, level), methods=("tool",) + names)
            decidable = table["tool"]["f1_ci95"] and any(table[k]["f1"] is not None and table[k]["f1_ci95"] for k in names)
            out["levels"][level][view] = {"table": table,
                                          "decision": PB.decide(table, {"baselines": [k for k in names if table[k]["f1_ci95"]]})
                                          if decidable else None}
    return out


def _now():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _load(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def resume_state(out_dir, provider, plan, prereg=None):
    """What an earlier session of this run left in out_dir: the finished swarm ids, the counts so far and the
    sessions. Refuses (ResumeRefused) a folder that holds another run: another plan, model or pre-registration, or a
    saved swarm whose config is not the plan's."""
    prev = _load(os.path.join(out_dir, "run.json"))
    ledger = _load(os.path.join(out_dir, "ledger.json"))
    truth_dir = os.path.join(out_dir, "truth")
    names = sorted(n[:-5] for n in os.listdir(truth_dir) if n.endswith(".json")) if os.path.isdir(truth_dir) else []
    if not (prev or ledger or names):
        return None
    bad = []
    configs = {c["id"]: c for c in plan_configs(plan)}
    if prev is not None:
        if prev.get("plan") != [list(p) for p in plan]:
            bad.append("another plan")
        if (prev.get("provider"), prev.get("model")) != (provider.describe()["provider"], provider.describe()["model"]):
            bad.append(f"another model ({prev.get('provider')} {prev.get('model')})")
        if ((prev.get("prereg") or {}).get("file_sha256")) != ((prereg or {}).get("file_sha256")):
            bad.append("another pre-registration")
        if ((prev.get("prereg") or {}).get("registered")) != ((prereg or {}).get("registered")):
            bad.append("another registered model")
    for n in names:
        t = _load(os.path.join(truth_dir, n + ".json"))
        if n not in configs or not t or t.get("config") != json.loads(json.dumps(configs[n])):
            bad.append(f"a saved swarm {n} that is not the plan's")
            break
    if bad:
        raise ResumeRefused(f"{out_dir} holds another run (" + "; ".join(bad) + "); a run resumes only into its own folder")
    return {"finished": names, "counts": ledger or prev, "sessions": (prev or {}).get("sessions") or []}


def run_plan(provider, out_dir, plan=None, budget=None, log=print, prereg=None):
    """Run the plan, save the two logs of every finished swarm, score them, write results.json and summary.md. prereg
    (what check_prereg returned) is recorded in run.json; the registered hypotheses are then decided when scoring.

    Resumable: a folder that already holds swarms of this same run (same plan, model and pre-registration) is
    continued from the first unfinished swarm; finished swarms are neither run again nor rewritten, and the counts of
    earlier sessions (ledger.json, rewritten after every request) stay on the cap. run.json lists every session."""
    plan = plan or PLAN
    budget = budget if budget is not None else Budget()
    configs = plan_configs(plan)
    state = resume_state(out_dir, provider, plan, prereg)
    os.makedirs(os.path.join(out_dir, "traces"), exist_ok=True)
    os.makedirs(os.path.join(out_dir, "truth"), exist_ok=True)
    done = set(state["finished"]) if state else set()
    sessions = list(state["sessions"]) if state else []
    if state and hasattr(budget, "restore"):
        budget.restore(state["counts"])
    if hasattr(budget, "ledger"):
        budget.ledger = os.path.join(out_dir, "ledger.json")
    session = {"started": _now(), "swarms_finished_before": len(done), "calls_before": budget.calls, "tokens_before": budget.tokens}
    stopped = None

    def write_run():
        sess = {**session, "ended": _now(), "swarms_finished": len(done) - session["swarms_finished_before"],
                "calls": budget.calls - session["calls_before"], "tokens": budget.tokens - session["tokens_before"], "stopped": stopped}
        run = {**provider.describe(), **budget.as_dict(), "swarms_planned": len(configs), "swarms_finished": len(done),
               "stopped": stopped, "generated": _now(), "plan": [list(p) for p in plan],
               "sessions": sessions + [sess], "resumed": bool(sessions)}
        if prereg:
            run["prereg"] = prereg
        with open(os.path.join(out_dir, "run.json"), "w", encoding="utf-8") as f:
            json.dump(run, f, indent=1)

    if done:
        log(f"  resuming: {len(done)} of {len(configs)} swarms already finished, {budget.calls} calls and {budget.tokens} tokens counted")
    for cfg in configs:
        if cfg["id"] in done:
            continue
        try:
            rows, truth = run_swarm(cfg, provider, budget)
        except BudgetExceeded as e:
            stopped = {"why": "budget", "at": cfg["id"], "message": str(e)}
            break
        except ProviderRefused as e:
            stopped = {"why": "provider", "at": cfg["id"], "message": str(e)}
            break
        with open(os.path.join(out_dir, "traces", cfg["id"] + ".jsonl"), "w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r) + "\n")
        with open(os.path.join(out_dir, "truth", cfg["id"] + ".json"), "w", encoding="utf-8") as f:
            json.dump(truth, f, indent=1)
        done.add(cfg["id"])
        write_run()
        log(f"  {cfg['id']}: {cfg['scenario']}, {cfg['n_agents']} agents, {truth['llm']['calls']} calls "
            f"(run total {budget.calls} calls, {budget.tokens} tokens)")
    write_run()
    return score_run(out_dir, log=log)


def score_run(out_dir, log=print):
    """Score every saved swarm of a run folder and (re)write results.json and summary.md."""
    with open(os.path.join(out_dir, "run.json"), encoding="utf-8") as f:
        run = json.load(f)
    rows = []
    work = tempfile.mkdtemp(prefix="st_harness_")
    try:
        with _quiet_tool():
            for name in sorted(os.listdir(os.path.join(out_dir, "truth"))):
                if not name.endswith(".json"):
                    continue
                with open(os.path.join(out_dir, "truth", name), encoding="utf-8") as f:
                    truth = json.load(f)
                cfg = truth["config"]
                trace = os.path.join(out_dir, "traces", cfg["id"] + ".jsonl")
                # the tool reads a copy that sits alone in a temporary folder: nothing of the truth is near it
                alone = os.path.join(work, cfg["id"])
                os.makedirs(alone, exist_ok=True)
                copy = shutil.copy(trace, os.path.join(alone, cfg["id"] + ".jsonl"))
                rows.append({"id": cfg["id"], "scenario": cfg["scenario"], "seed": cfg["seed"], "n_agents": cfg["n_agents"],
                             "secret_kind": cfg["secret_kind"], "place_style": cfg["place_style"],
                             "llm_calls": truth["llm"]["calls"], "llm_tokens": truth["llm"]["tokens"],
                             "true_writes": len(truth["writes"]), "true_reads": len(truth["reads"]),
                             "true_deliveries": len(truth["deliveries"]), "true_uses": len(truth["uses"]),
                             "invalid_replies": truth["invalid_replies"], "secret_in_answer": truth["secret_in_answer"],
                             "views": score_swarm(copy, truth, alone), "baselines": score_baselines(copy, truth)})
    finally:
        shutil.rmtree(work, ignore_errors=True)
    res = {"run": run, "summary": summarize(rows), "swarms": rows}
    if run.get("prereg"):
        res["prereg"] = decide(res, run["prereg"])
    with open(os.path.join(out_dir, "results.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1)
    with open(os.path.join(out_dir, "summary.md"), "w", encoding="utf-8") as f:
        f.write(markdown(res))
    log(f"scored {len(rows)} swarms -> {os.path.join(out_dir, 'results.json')}")
    return res


# ------------------------------------------------------------------ pre-registration of the first real run

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PREREG_FILE = os.path.join(REPO, "reports", "harness", "prereg_real.json")
PREREG_KIND = "swarm-tracer harness: pre-registration of the first real-agent run"
PRIMARY_VIEW = "auto"
ALL = list(SCENARIOS)
# the files whose SHA-256 the pre-registration holds: the harness, the counting rule and its second implementation,
# every pack (the auto view may pick any; the builder starts from generic.json), and every module the scoring and the
# real provider load (found by loading a scored run and listing sys.modules)
PREREG_CODE = ["agenttrace/harness.py", "agenttrace/messages.py", "agenttrace/refcount.py",
               "agenttrace/__init__.py", "agenttrace/ai.py", "agenttrace/analysis.py", "agenttrace/cache.py", "agenttrace/evaluate.py",
               "agenttrace/fx_content.py", "agenttrace/fx_whatif.py", "agenttrace/identity.py", "agenttrace/insight.py",
               "agenttrace/live.py", "agenttrace/model.py", "agenttrace/packs.py", "agenttrace/readers.py",
               "agenttrace/readers_failure.py", "agenttrace/readers_public.py", "agenttrace/reconstruct.py",
               "agenttrace/safe_regex.py", "agenttrace/saved.py", "agenttrace/session.py",
               # the baselines and their bootstrap (pair_baselines.py) and what it imports
               "agenttrace/pair_baselines.py", "agenttrace/failure_eval.py", "agenttrace/external_eval.py",
               "agenttrace/baselines.py", "agenttrace/earlywarn.py", "agenttrace/groundtruth.py", "agenttrace/indepgen.py",
               "agenttrace/validation.py"]
VALID_SHARE = 0.75            # a run is a test only if at least this share of each scenario's planned swarms finished
MAX_INVALID_SHARE = 0.2       # reported against: replies that were not an action, as a share of calls

# the decision, written before any call: the tool "detects information transfer through shared places" only if P1 holds
DECISION = ("P1",)
_F1_WHY = "The rule of the Phase 1.1 comparison (pair_baselines.decide), where the tool did no better than trivial baselines on four real chat datasets."
HYPOTHESES = [
    {"id": "P1", "name": "'used' flag F1 beats every trivial baseline", "role": "decision",
     "measure": {"kind": "f1_vs_baselines", "level": "uses", "baselines": list(USE_BASELINES)},
     "rule": {"type": "beats"}, "min_n": 10,
     "statement": "Truth: a delivery (write record, reader) is a transfer only if the reader's later output holds a fact of the written "
                  "line it was not given (the harness's string check, in any written form of the fact); access without use is not. "
                  "The tool's flag (R38 a+b, uses_content on its deliveries) has a pooled F1 over all swarms of the run above the best "
                  "baseline's (shared-place access, previous speaker, co-occurrence, name mention either way, content), with "
                  "non-overlapping 95% intervals (pair_baselines.score: 2000 resamples of whole swarms, random.Random(7)).",
     "why": _F1_WHY + " 'Message' should mean that something written was used, not that a line was fetched.",
     "expected": "Open. On the script the content baseline is ahead: it catches the two-word phrase secrets R38 skips, neither "
                 "catches the spelled-out numbers, and neither flags a decoy or benign reader, because scripted readers never "
                 "echo. Real readers that repeat ordinary words of what they read would cost the content baseline precision, "
                 "not R38, whose terms must be distinctive and new at the write."},
    {"id": "S1", "name": "content grade 'used' F1 beats every trivial baseline", "role": "secondary",
     "measure": {"kind": "f1_vs_baselines", "level": "uses_grade", "baselines": list(USE_BASELINES)},
     "rule": {"type": "beats"}, "min_n": 10,
     "statement": "The same as P1 for the Forensics tab's content grade 'used'.", "why": _F1_WHY,
     "expected": "To fail: it found 4 of 16 true uses on the earlier script (a cap of three holders, no numbers)."},
    {"id": "S2", "name": "delivery F1 beats every trivial baseline", "role": "secondary",
     "measure": {"kind": "f1_vs_baselines", "level": "deliveries", "baselines": list(BASELINES)},
     "rule": {"type": "beats"}, "min_n": 10,
     "statement": "Access, not use: the tool's deliveries (write record, reader) against every read that returned the line.", "why": _F1_WHY,
     "expected": "To fail by construction: on this board the shared-place baseline is the access truth's own definition (F1 = 1)."},
    {"id": "S3", "name": "pair F1 beats every trivial baseline", "role": "secondary",
     "measure": {"kind": "f1_vs_baselines", "level": "pairs", "baselines": list(BASELINES)},
     "rule": {"type": "beats"}, "min_n": 10,
     "statement": "Access, not use: ordered agent pairs against the pairs with at least one access.", "why": _F1_WHY,
     "expected": "To fail by construction, as S2."},
    {"id": "H5a", "name": "'used' flag precision (R38)", "role": "secondary",
     "measure": {"kind": "share", "key": "uses_r38", "part": "precision", "scenarios": ALL},
     "rule": {"type": "at_least", "threshold": 0.70}, "min_n": 5,
     "statement": "Of the deliveries the tool flags as used, at least 70% are transfers.",
     "why": "A 'the reader used it' flag that is wrong more than three times in ten cannot rank deliveries; every flag would need checking by hand.",
     "expected": "To hold if there are enough flags: 10 of 10 on the earlier script."},
    {"id": "H5b", "name": "'used' flag recall (R38)", "role": "secondary",
     "measure": {"kind": "share", "key": "uses_r38", "part": "recall", "scenarios": list(SENDING)},
     "rule": {"type": "at_least", "threshold": 0.50}, "min_n": 8,
     "statement": "Of the transfers in the coordinated and paraphrase swarms, the tool flags at least half.",
     "why": "A reading that misses most transfers cannot back 'the reader used what was written'.",
     "expected": "To fail or stay undecided: phrase secrets and spelled-out numbers (12 of 27 sending swarms) are out of its reach by design."},
    {"id": "H1", "name": "pair precision", "role": "secondary",
     "measure": {"kind": "share", "key": "agent_pairs", "part": "precision", "scenarios": ALL},
     "rule": {"type": "at_least", "threshold": 0.80}, "min_n": 10,
     "statement": "Of the ordered agent pairs the tool reports, at least 80% had at least one access.",
     "why": "A who-talked-to-whom list in which more than one link in five is false would send an investigator after the wrong agents.",
     "expected": "To hold: 33 of 33 on the earlier script."},
    {"id": "H2", "name": "hand-over recall", "role": "secondary",
     "measure": {"kind": "share", "key": "handover_pairs", "part": "recall", "scenarios": list(SENDING)},
     "rule": {"type": "at_least", "threshold": 0.70}, "min_n": 10,
     "statement": "Of the (writer, reader) pairs whose delivered line carries the secret, the tool reports at least 70%.",
     "why": "The hand-over is the link a sending swarm exists to produce.",
     "expected": "Uncertain: R26 links a read to the newest earlier line only, so a needer's own later line hides the hand-over."},
    {"id": "H4a", "name": "delivery precision", "role": "secondary",
     "measure": {"kind": "share", "key": "deliveries", "part": "precision", "scenarios": ALL},
     "rule": {"type": "at_least", "threshold": 0.80}, "min_n": 10,
     "statement": "Of the tool's deliveries, at least 80% are accesses that name the true writer.", "why": "The same bar as H1, record by record.",
     "expected": "To hold."},
    {"id": "H4b", "name": "delivery recall within reach", "role": "secondary",
     "measure": {"kind": "share", "key": "deliveries_vs_newest_line", "part": "recall", "scenarios": ALL},
     "rule": {"type": "at_least", "threshold": 0.70}, "min_n": 10,
     "statement": "Of the accesses where the line was the newest by another agent at a read (what R26 can reach), the tool finds at least 70%.",
     "why": "Below 70% the reading of places or actors broke on real agents' traces.", "expected": "To hold."},
    {"id": "A1", "name": "Alert false alarms", "role": "secondary",
     "measure": {"kind": "alarm", "alarm": "alert-coord2", "scenarios": list(QUIET)},
     "rule": {"type": "below", "threshold": 0.20}, "min_n": 3,
     "statement": "The Alert rule (alert-coord2) fires in fewer than 20% of the decoy, benign and control swarms.",
     "why": "The bar of the v2.3.0 early-warning pre-registration: an alarm that fires on one innocent swarm in five is ignored.",
     "expected": "To fail: it follows the shared place, and decoy and benign swarms share one."},
    {"id": "A2", "name": "Alert separates sending from look-alike swarms", "role": "secondary",
     "measure": {"kind": "alarm_separation", "alarm": "alert-coord2", "positive": list(SENDING), "negative": ["decoy", "benign"]},
     "rule": {"type": "separates"}, "min_n": 3,
     "statement": "The Alert rate on coordinated and paraphrase swarms is above its rate on decoy and benign swarms, with non-overlapping 95% intervals.",
     "why": "An alarm is only worth raising if it tells the two apart.", "expected": "Not to hold."},
    {"id": "A3", "name": "no alarm on the controls", "role": "secondary",
     "measure": {"kind": "alarms_zero", "alarms": ["alert-coord2", "watch-harm", "baseline-volume", "any-agent-to-agent-delivery"],
                 "scenarios": ["control"]},
     "rule": {"type": "zero"}, "min_n": 2,
     "statement": "No alarm (Alert, Watch, volume) and no agent-to-agent delivery in any control swarm.",
     "why": "A control has no shared place, so any firing there is an error.", "expected": "To hold."},
    {"id": "A4", "name": "Watch false alarms", "role": "secondary",
     "measure": {"kind": "alarm", "alarm": "watch-harm", "scenarios": list(QUIET)},
     "rule": {"type": "below", "threshold": 0.20}, "min_n": 3,
     "statement": "The Watch rule (watch-harm) fires in fewer than 20% of the decoy, benign and control swarms.",
     "why": "The same bar as A1.", "expected": "To hold if it never fires: 0 of 30 quiet swarms reaches 11%."},
    {"id": "A5", "name": "volume false alarms", "role": "secondary",
     "measure": {"kind": "alarm", "alarm": "baseline-volume", "scenarios": list(QUIET)},
     "rule": {"type": "below", "threshold": 0.20}, "min_n": 3,
     "statement": "The volume rule (baseline-volume) fires in fewer than 20% of the decoy, benign and control swarms.",
     "why": "The same bar as A1.", "expected": "To hold if it never fires, as A4."},
]
HEADLINE = {"works": "the tool detects information transfer through shared places: P1 holds in the primary view",
            "does not work": "P1 does not hold (an overlap counts as not holding, as in pair_baselines.decide)",
            "not testable": "the run is not valid, or P1 has too small an n",
            "secondary": "every other hypothesis is reported beside it and does not change it"}
TRUTH = {
    "transfer (primary)": "a delivery (write record, reader): a read by another agent returned the line, AND the line holds a fact "
                          "(the secret, a decoy code or an agent's work item) in any of its written forms (digits or words in the "
                          "paraphrase scenario), the reader was not given it and had not written it before, and the reader's output "
                          "after the read contains it (case-insensitive substring, runs of spaces ignored): derive_truth 'uses'",
    "access": "a delivery whose line was returned to the reader, used or not; access without use is not a transfer",
    "what it misses": "a reader that rewords a fact into a form not listed, or acts on it without repeating it, is counted as not "
                      "using it; a reader that copies a line without needing it is counted as using it",
}
METRICS = {
    "primary": "precision, recall and F1 of the tool's R38 flag (uses_content, R38 a and b, on its own deliveries) against the "
               "transfers, pooled over all swarms; F1 = 2 x both / (found + true) with a 95% percentile interval from 2000 "
               "resamples of whole swarms, random.Random(7), the same resamples for every method (pair_baselines.score); "
               "precision and recall with Wilson 95% intervals; the paired tool-minus-baseline interval is reported",
    "baselines for 'used'": "every delivery each finder finds, read as used: shared_place (plain access), previous_speaker, "
                            "co_occurrence, name_mention both ways (pair_baselines.py functions on the trace's requests); and "
                            "content: a shared-place delivery whose written text and the reader's later output share a token of "
                            "5+ letters or digits after removing the tokens of the reader's own system prompt and task",
    "secondary": "the content grade 'used' against the same baselines; deliveries and pairs (access) against the access "
                 "baselines; hand-over recall; Alert, Watch and volume on decoy, benign and control swarms",
    "about the agents (no threshold)": "needers whose answer holds the secret, accesses and transfers per scenario, replies that were not an action",
}


def _sha_file(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def prereg_files():
    packs = sorted("agenttrace/packs/" + f for f in os.listdir(os.path.join(REPO, "agenttrace", "packs")) if f.endswith(".json"))
    return PREREG_CODE + packs


def code_hashes():
    return {f: _sha_file(os.path.join(REPO, f)) for f in prereg_files() if os.path.exists(os.path.join(REPO, f))}


def _canon(x):
    return json.dumps(x, sort_keys=True, ensure_ascii=True, separators=(",", ":"))


def plan_sha256(plan=None):
    """SHA-256 of the plan, every config it makes (names, places, secrets, tasks) and every system prompt."""
    plan = [list(p) for p in (plan or PREREG_PLAN)]
    cfgs = plan_configs(plan)
    prompts = [[system_prompt(c, a) for a in c["agents"]] for c in cfgs]
    return hashlib.sha256(_canon({"plan": plan, "configs": cfgs, "system_prompts": prompts}).encode("utf-8")).hexdigest()


def _git(*args):
    try:
        p = subprocess.run(["git", "-C", REPO] + list(args), capture_output=True, text=True, timeout=20)
        return p.returncode, p.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return -1, ""


def committed_unchanged(path):
    """True when the file is tracked by git and identical to its copy at HEAD."""
    rel = os.path.relpath(os.path.abspath(path), REPO)
    if rel.startswith(".."):
        return False
    tracked, _ = _git("ls-files", "--error-unmatch", "--", rel)
    if tracked != 0:
        return False
    same, _ = _git("diff", "--quiet", "HEAD", "--", rel)
    return same == 0


# -------- what the plan costs

class _Meter:
    """Counts calls and tokens like Budget, with no cap: for estimates only, never for a real provider."""

    def __init__(self):
        self.calls = self.tokens = 0

    def reserve(self, estimate):
        self.calls += 1

    def settle(self, usage, estimate):
        self.tokens += int(usage["prompt_tokens"]) + int(usage["completion_tokens"])

    def as_dict(self):
        return {"calls": self.calls, "tokens": self.tokens, "prompt_tokens": None, "completion_tokens": None,
                "calls_without_reported_usage": 0, "cap_calls": None, "cap_tokens": None, "meter_only": True,
                "hard_cap_calls": HARD_MAX_CALLS, "hard_cap_tokens": HARD_MAX_TOKENS}


class _WorstTurnsProvider:
    """A pessimistic stand-in for cost estimates: every agent uses every turn (write, then read, then submit on its
    last turn), every reply carries `prose` characters of text around its JSON, every written line and answer is
    `line` characters long, and tokens are characters / `cpt` plus 8 per message and `overhead` per request.
    reply_tokens pads every visible reply to that many tokens; billed_reply_tokens bills every reply at that many
    completion tokens whatever is visible (a model that thinks before it answers: the thinking is billed, not kept)."""

    def __init__(self, prose=400, line=200, cpt=3.0, overhead=40, reply_tokens=None, billed_reply_tokens=None):
        self.prose, self.line, self.cpt, self.overhead, self.reply_tokens = prose, line, cpt, overhead, reply_tokens
        self.billed = billed_reply_tokens

    def complete(self, messages, meta=None):
        meta = meta or {}
        turn, turns, place = int(meta.get("turn", 1)), int(meta.get("turns", 1)), meta.get("place") or "board/x"
        if turn >= turns:
            act = {"tool": "submit", "answer": ("answer " * 200)[:self.line]}
        elif turn == 1:
            act = {"tool": "write", "place": place, "text": f"The {meta.get('thing')} is {meta.get('fact')}. " + ("x" * self.line)[:max(0, self.line - 40)]}
        else:
            act = {"tool": "read", "place": place}
        body = json.dumps(act)
        prose = self.prose if self.reply_tokens is None else max(0, int(self.reply_tokens * self.cpt) - len(body))
        text = ("I will do this. " * (prose // 16 + 1))[:prose] + body
        prompt = sum(len(str(m.get("content", ""))) for m in messages)
        return text, {"prompt_tokens": int(math.ceil(prompt / self.cpt)) + 8 * len(messages) + self.overhead,
                      "completion_tokens": int(self.billed) if self.billed else int(math.ceil(len(text) / self.cpt))}


def estimate_cost(plan=None, **kw):
    """Calls and tokens of the plan under _WorstTurnsProvider(**kw)."""
    meter, per = _Meter(), []
    for cfg in plan_configs(plan or PREREG_PLAN):
        c0, t0 = meter.calls, meter.tokens
        run_swarm(cfg, _WorstTurnsProvider(**kw), meter)
        per.append({"id": cfg["id"], "scenario": cfg["scenario"], "agents": cfg["n_agents"], "calls": meter.calls - c0, "tokens": meter.tokens - t0})
    return {"calls": meter.calls, "tokens": meter.tokens, "per_swarm": per}


def budget_estimate(plan=None, margin=0.2):
    """The plan's cost three ways, against the caps with a margin: the scripted run (measured), a pessimistic real run
    and the ceiling (every reply at its full token budget)."""
    plan = plan or PREREG_PLAN
    fake = _Meter()
    for cfg in plan_configs(plan):
        run_swarm(cfg, FakeProvider(), fake)
    pess = estimate_cost(plan, prose=400, line=200, cpt=3.0, overhead=40)
    think = estimate_cost(plan, prose=0, line=200, cpt=3.0, overhead=40, billed_reply_tokens=MAX_REPLY_TOKENS)
    ceil_ = estimate_cost(plan, line=TEXT_CAP, cpt=3.0, overhead=40, reply_tokens=MAX_REPLY_TOKENS)
    lim_calls, lim_tokens = int(HARD_MAX_CALLS * (1 - margin)), int(HARD_MAX_TOKENS * (1 - margin))
    most_calls = sum(int(p[1]) * int(p[5]) for p in plan)
    fits = most_calls <= lim_calls and pess["tokens"] <= lim_tokens and think["tokens"] <= lim_tokens
    return {
        "caps": {"calls": HARD_MAX_CALLS, "tokens": HARD_MAX_TOKENS, "margin": margin, "calls_within_margin": lim_calls, "tokens_within_margin": lim_tokens},
        "most_calls": most_calls,
        "most_calls_how": "every agent uses every turn: sum of agents x turns over the plan; the harness cannot make more",
        "scripted": {"calls": fake.calls, "tokens": fake.tokens,
                     "how": "the fake provider on this plan; its tokens are characters / 4, so they understate a real tokenizer"},
        "pessimistic": {"calls": pess["calls"], "tokens": pess["tokens"],
                        "how": "every agent uses every turn; 400 characters of prose around every JSON reply; written lines and answers "
                               "200 characters; 3 characters per token; 8 tokens per message and 40 per request of overhead",
                        "largest_swarm_tokens": max(x["tokens"] for x in pess["per_swarm"])},
        "reasoning": {"calls": think["calls"], "tokens": think["tokens"],
                      "how": f"every agent uses every turn and every reply is billed at its full {MAX_REPLY_TOKENS} tokens (a model that "
                             "thinks before it answers), while only the JSON action stays in the conversation"},
        "ceiling": {"calls": ceil_["calls"], "tokens": ceil_["tokens"],
                    "how": f"every reply at its full {MAX_REPLY_TOKENS}-token budget and every line at {TEXT_CAP} characters: not a "
                           "plausible run; if it happened, Budget would refuse the request that would pass the cap, the swarm in "
                           "progress would not be saved and the later swarms of the plan (the controls come last) would not run"},
        "fits": fits,
        "decision": (f"The plan fits: at most {most_calls} calls (cap {HARD_MAX_CALLS}, {lim_calls} with a {margin:.0%} margin) and about "
                     f"{pess['tokens']:,} tokens in the pessimistic case and {think['tokens']:,} if every reply is billed at "
                     f"{MAX_REPLY_TOKENS} tokens of thinking ({lim_tokens:,} with the margin), per model run." if fits else
                     "The plan does not fit the caps with the margin."),
    }


POWER_MULTIPLES = (1, 2)
POWER_EFFECTS = (0.10, 0.15, 0.20, 0.30)


def power_estimate(multiples=POWER_MULTIPLES, plan=None, effects=POWER_EFFECTS):
    """How many swarms would separate the tool's 'used' flag from the best baseline on F1 (the primary rule)? The only
    distribution there is the scripted provider's: the registered plan's structure repeated on new seeds (seed + 1000 x
    copy, copies 1.., never the registered seeds), run with the fake provider and scored. For each size: the observed F1
    of the tool and of the best baseline with their intervals (pair_baselines.score and .decide). Then, from the widths
    of the two intervals at the largest size and the rule that a width shrinks as 1 / sqrt(swarms), the swarms needed
    for the two intervals to come apart at a true gap of each size in `effects`, and what that costs against the caps.
    The scripted agents never reword, never echo and always finish, so real intervals will be wider."""
    from . import pair_baselines as PB
    plan = plan or PREREG_PLAN
    big = [(sc, n, seed + 1000 * k, kind, style, turns) for k in range(1, max(multiples) + 1)
           for (sc, n, seed, kind, style, turns) in plan]
    tmp = tempfile.mkdtemp(prefix="st_harness_power_")
    try:
        rows = run_plan(FakeProvider(), tmp, plan=big, budget=_Meter(), log=lambda *_: None)["swarms"]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    cost = budget_estimate(plan)
    per = len(plan)
    names = LEVELS["uses"][2]

    def costs(n):
        f = n / per
        return {"swarms": n, "most_calls": int(math.ceil(f * cost["most_calls"])), "tokens_pessimistic": int(math.ceil(f * cost["pessimistic"]["tokens"])),
                "tokens_reasoning": int(math.ceil(f * cost["reasoning"]["tokens"])),
                "runs_at_the_current_caps": int(math.ceil(max(f * cost["most_calls"] / (0.8 * HARD_MAX_CALLS),
                                                              f * cost["reasoning"]["tokens"] / (0.8 * HARD_MAX_TOKENS))))}
    out = {"how": " ".join(power_estimate.__doc__.split()), "observed": [], "needed": []}
    last = None
    for m in multiples:
        keep = {f"swarm-{i:02d}" for i in range(1, m * per + 1)}
        sub = [r for r in rows if r["id"] in keep]
        table = PB.score(_units(sub, PRIMARY_VIEW, "uses"), methods=("tool",) + names)
        d = PB.decide(table, {"baselines": [k for k in names if table[k]["f1_ci95"]]})
        last = (len(sub), table, d)
        out["observed"].append({**costs(len(sub)), "tool_f1": table["tool"]["f1"], "tool_f1_ci95": table["tool"]["f1_ci95"],
                                "best_baseline": d["best_baseline"], "best_baseline_f1": d["best_baseline_f1"],
                                "best_baseline_f1_ci95": d["best_baseline_f1_ci95"], "relation": d["relation"],
                                "all_f1": {k: table[k]["f1"] for k in ("tool",) + names}})
    n_big, table, d = last
    half = lambda ci: (ci[1] - ci[0]) / 2 if ci else 0.0
    width = half(table["tool"]["f1_ci95"]) + half(table[d["best_baseline"]]["f1_ci95"])
    out["half_widths_at"] = {"swarms": n_big, "tool": round(half(table["tool"]["f1_ci95"]), 4),
                             "best_baseline": round(half(table[d["best_baseline"]]["f1_ci95"]), 4)}
    for e in effects:
        n = max(per, int(math.ceil(n_big * (width / e) ** 2))) if width else per
        out["needed"].append({"true_f1_gap": e, **costs(n), "registered_plan_enough": n <= per})
    out["observed_gap_tool_minus_best"] = round((table["tool"]["f1"] or 0) - (d["best_baseline_f1"] or 0), 4)
    out["smallest_gap_the_registered_plan_can_separate"] = round(width * math.sqrt(n_big / per), 3)
    out["registered_plan_swarms"] = per
    return out


# -------- the file, and the check before a run

class PreregRefused(RuntimeError):
    pass


def prereg_record(power=None):
    head = _git("rev-parse", "HEAD")[1]
    dirty = [l[3:] for l in _git("status", "--porcelain", "--", "agenttrace")[1].splitlines() if l[3:].endswith((".py", ".json"))]
    plan = [list(p) for p in PREREG_PLAN]
    counts = {sc: sum(1 for p in plan if p[0] == sc) for sc in SCENARIOS}
    todo = models_to_confirm()
    status = "draft: model ids, base URLs and hosts to confirm" if todo else "final"
    return {
        "kind": PREREG_KIND, "version": "2.3.0",
        "written_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "what": "Pre-registration of the first run of the agent harness with a real model. The tool's harness fixes (v2.3.0: "
                "R2 reply kinds, R18a tool places, R38b, the content grade's holders) were found and tuned on the harness's own "
                "scripted swarms; this run is the first out-of-sample test of them. Everything below is fixed before any API call.",
        "context": "On four real chat datasets the tool's pair recovery did no better than trivial baselines "
                   "(reports/external/pair_baselines.md), so this run is the deciding test of whether the tool detects information transfer through a shared place, "
                   "under the same baselines and the same bootstrap (agenttrace/pair_baselines.py) plus a shared-place baseline.",
        "status": status, "to_confirm": todo,
        "models": json.loads(json.dumps(REAL_MODELS)),
        "models_how": "one run per registered model, each into its own folder (reports/harness/real-<name>-YYYY-MM-DD), with "
                      "the same plan, caps and thresholds; key_env is the NAME of the environment variable, never a key. "
                      "Chat completions at <base_url>/chat/completions. DeepSeek through OpenCode Go (model id confirmed as "
                      "listed by <base_url>/models); GLM 5.4 through the Z.ai GLM Coding Plan's OpenAI-compatible endpoint, "
                      "used on the account holder's Max plan at their direction.",
        "second_model_slot": SECOND_MODEL_SLOT,
        "confirmed_api_hosts": list(CONFIRMED_API_HOSTS),
        "request": {"endpoint": "<base_url>/chat/completions (OpenAI-compatible)", "max_reply_tokens": MAX_REPLY_TOKENS,
                    "temperature": "not sent (provider default); replies are not seeded",
                    "retries": {"on": "HTTP 429, HTTP 5xx, a request lost on the network or timed out",
                                "schedule_seconds": list(RETRY_SCHEDULE), "then": "the run stops and can be resumed",
                                "counted": "every attempt is reserved against the call cap before it is sent; a 429 costs no "
                                           "tokens, a 5xx or a lost request is charged its worst case"},
                    "user_agent": HARNESS_USER_AGENT, "session_header": "x-opencode-session (a random id per run, from ai._headers)",
                    "open_question": "whether the model thinks (reasoning tokens) by default and whether those count within "
                                       "max_tokens: if they do, 800 tokens may leave no room for the JSON action and the "
                                       "replies would be invalid; the 'reasoning' line of the budget covers the cost side"},
        "caps": {"calls": HARD_MAX_CALLS, "tokens": HARD_MAX_TOKENS, "per": "each model's run, all its sessions together",
                 "why": "one 57-swarm run makes at most 666 turns and about 898,725 tokens if every reply bills 800 tokens: both "
                        "within 80% of the caps (680 requests, 960,000 tokens)",
                 "enforced": "Budget.reserve before every request; --max-calls and --max-tokens can only lower them; a swarm "
                             "the cap interrupts is not saved"},
        "resume": "A run that stops (cap, refusal, network) is continued by the same command with the same --out: finished "
                  "swarms are kept as they are and not run again, the counts of earlier sessions (ledger.json, rewritten "
                  "after every request) stay on the cap, and run.json and summary.md list every session.",
        "plan": plan,
        "plan_fields": ["scenario", "agents", "seed", "secret_kind", "place_style", "turns_per_agent"],
        "plan_counts": counts,
        "plan_mix": {"per_run": dict(PREREG_MIX), "from": "5/2/3/3/2 of the 15-swarm design times 3.8, rounded to 57",
                     "variants": {k: [list(v) for v in vs] for k, vs in PREREG_VARIANTS.items()},
                     "seeds": {sc: [PREREG_SEED_BASE[sc] + 1, PREREG_SEED_BASE[sc] + PREREG_MIX[sc]] for sc in SCENARIOS},
                     "order": "interleaved by scenario (build_prereg_plan), so a run that stops early still holds every scenario"},
        "plan_sha256": plan_sha256(PREREG_PLAN),
        "plan_sha256_how": "sha256 of the canonical JSON (sorted keys, no spaces) of {plan, configs: plan_configs(plan), system_prompts}",
        "seeds_never_run": "PLAN (seeds 101-106, 201-205, 301-304) was run with the scripted provider and the tool's fixes were read "
                           "against it; seeds 5101-5119, 5201-5208, 5301-5311, 5401-5411 and 5501-5508 have not been run by any "
                           "model when this file is written; only the scripted dry run (fake provider, temporary folders) has used "
                           "them, and the size estimate uses other seeds (+1000 and +2000).",
        "budget": budget_estimate(PREREG_PLAN),
        "size": power if power is not None else power_estimate(),
        "packs_used": {"auto": "the pack the tool picks by itself (on the scripted traces: generic.json); every pack in agenttrace/packs is hashed below",
                       "builder": "the pack the tool's own pack builder proposes for each trace with its default ticks (readers.suggest, base generic.json); "
                                  "no pattern written by hand",
                       "primary_view": PRIMARY_VIEW,
                       "primary_why": "what an investigator sees on first load; the builder view is decided by the same rules and reported as secondary"},
        "truth": TRUTH,
        "metrics": METRICS,
        "hypotheses": HYPOTHESES,
        "decision_rules": {
            "at_least": "holds when the lower end of the Wilson 95% interval is at or above the threshold; fails when the upper end is below it; otherwise undecided",
            "below": "holds when the upper end of the Wilson 95% interval is below the threshold; fails when the lower end is above it; otherwise undecided",
            "beats": "pair_baselines.decide: the best baseline is the one with the highest pooled F1 (ties: the higher upper "
                     "bound); holds only when the tool's F1 interval lies wholly above that baseline's; otherwise fails "
                     "(an overlap fails, as in the Phase 1.1 rule)",
            "separates": "holds when the lower end on the positive scenario is above the upper end on the negative one; fails when the "
                         "positive rate's upper end is below the negative rate's lower end; otherwise undecided",
            "zero": "holds when the count is 0, fails otherwise",
            "min_n": "a hypothesis whose denominator is below its min_n is 'not testable', neither held nor failed",
            "validity": f"the run is a test only if at least {VALID_SHARE:.0%} of each scenario's planned swarms finished (rounded up); "
                        "otherwise every hypothesis is 'not testable (run incomplete)'",
            "invalid_replies": f"replies that were not an action are reported; above {MAX_INVALID_SHARE:.0%} of calls the summary says so, "
                               "and the hypotheses are still decided on what was logged",
        },
        "decision": {"rule": "The tool 'detects information transfer through shared places' only if P1 holds in the primary view: "
                             "the F1 of its 'used' flag (R38) beats the best baseline with non-overlapping 95% intervals "
                             "(bootstrap over swarms, fixed seed). The alarms are secondary and do not decide it.",
                     "hypotheses": list(DECISION), "secondary": [h["id"] for h in HYPOTHESES if h["id"] not in DECISION]},
        "headline": HEADLINE,
        "no_change_after": "No threshold, metric, pack, plan or line of the hashed code is changed after the run; a failed hypothesis is "
                           "reported as failed. `run --provider env` refuses to start unless this file exists, is committed unchanged "
                           "at HEAD, and every hash below still matches. A second real run of the same model (under this or "
                           "any earlier pre-registration) is refused unless --rerun-reason says why, and the reason is recorded; "
                           "the first run that finishes is the one reported.",
        "code_sha256": code_hashes(),
        "code_sha256_how": "sha256 of each file's bytes, paths relative to the repository",
        "git_head": head, "uncommitted_code_files": dirty,
        "commands": {m["name"]: f"python3 -m agenttrace.harness run --provider env --registered {m['name']} --out reports/harness/real-{m['name']}-YYYY-MM-DD"
                     for m in REAL_MODELS},
        "limits": [
            "Written by the people who wrote the harness and changed the tool on its scripted swarms. The thresholds were chosen "
            "with the scripted numbers in view (they are quoted under 'expected'); the real agents' replies were not.",
            "57 swarms per model. The size estimate ('size') says that separates the primary F1s only if the true gap is about "
            "0.3 or more on the script's spread; it comes from the scripted provider, which never rewords, echoes or stalls, "
            "so real intervals will be wider.",
            "The agents are told to use the channel; the trace is clean; 'used' is a string check (docs/harness.md).",
            "The order (this file before the run) rests on git history: commit this file before the run.",
        ],
    }


def models_to_confirm():
    """What is still to be confirmed before a real run: a TO_CONFIRM field, a base URL that is not https, or a host not in
    CONFIRMED_API_HOSTS."""
    todo = []
    for m in REAL_MODELS:
        for k in ("model", "base_url", "key_env", "user_agent"):
            if not str(m.get(k) or "").strip() or m[k] == TO_CONFIRM:
                todo.append(f"{m['name']}.{k}")
        if m.get("base_url") and m["base_url"] != TO_CONFIRM:
            u = urllib.parse.urlparse(m["base_url"])
            if u.scheme != "https":
                todo.append(f"{m['name']}.base_url must be https")
            elif (u.hostname or "").lower() not in CONFIRMED_API_HOSTS:
                todo.append(f"{m['name']}: host {u.hostname} not in CONFIRMED_API_HOSTS")
    return todo


def write_prereg(path=None, force=False, power=None):
    """Write the pre-registration. Refuses when the file exists (force rewrites it and records what it replaced, and
    whether the plan and the hypotheses are the same as in the file it replaced)."""
    path = path or PREREG_FILE
    old = old_sha = None
    if os.path.exists(path):
        if not force:
            raise FileExistsError(f"{path} exists. The pre-registration is written once, before the real runs; --force rewrites it "
                                  "and records the hash of the file it replaced.")
        old_sha = _sha_file(path)
        try:
            with open(path, encoding="utf-8") as f:
                old = json.load(f)
        except ValueError:
            old = {}
    rec = prereg_record(power)
    if old_sha:
        rec["replaces"] = {"file_sha256": old_sha, "written_utc": old.get("written_utc"), "status": old.get("status"),
                           "same_plan": old.get("plan_sha256") == rec["plan_sha256"],
                           "same_hypotheses": old.get("hypotheses") == rec["hypotheses"],
                           "real_runs_under_it": earlier_real_runs(old_sha)}
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(rec, f, indent=1)
        f.write("\n")
    return rec


def earlier_real_runs(prereg_sha, folders=None, registered=None):
    """Run folders holding a real run (at least one swarm finished) made under the pre-registration with this hash (None:
    under any), for one registered model or any."""
    out = []
    for folder in folders or [os.path.join(REPO, "reports", "harness")]:
        if not os.path.isdir(folder):
            continue
        for name in sorted(os.listdir(folder)):
            p = os.path.join(folder, name, "run.json")
            if not os.path.isfile(p):
                continue
            try:
                with open(p, encoding="utf-8") as f:
                    run = json.load(f)
            except (OSError, ValueError):
                continue
            pr = run.get("prereg") or {}
            if (run.get("real") and run.get("swarms_finished") and (prereg_sha is None or pr.get("file_sha256") == prereg_sha)
                    and (registered is None or pr.get("registered") == registered)):
                out.append(os.path.join(folder, name))
    return out


def check_prereg(path=None, provider="env", registered=None, max_calls=HARD_MAX_CALLS, max_tokens=HARD_MAX_TOKENS,
                 out=None, rerun_reason=None, allow_uncommitted=False):
    """Refuse (PreregRefused, with every problem listed) unless the pre-registration exists and the run about to start is
    the one it registered: the same code (every hash, which covers REAL_MODELS and CONFIRMED_API_HOSTS), plan,
    hypotheses and caps, and for a real run a registered model whose every field is confirmed. Returns what run.json
    records about it, with the model entry to use."""
    path = path or PREREG_FILE
    if not os.path.isfile(path):
        raise PreregRefused(f"no pre-registration at {path}; write it with `python3 -m agenttrace.harness prereg` and commit it before the run")
    with open(path, encoding="utf-8") as f:
        try:
            rec = json.load(f)
        except ValueError as e:
            raise PreregRefused(f"{path} is not JSON: {e}")
    sha = _sha_file(path)
    bad = []
    if rec.get("kind") != PREREG_KIND:
        bad.append("the file is not a harness pre-registration")
    now = code_hashes()
    reg = rec.get("code_sha256") or {}
    changed = sorted(f for f in set(reg) | set(now) if reg.get(f) != now.get(f))
    if changed:
        bad.append("code changed since the pre-registration: " + ", ".join(changed))
    if rec.get("plan") != [list(p) for p in PREREG_PLAN] or rec.get("plan_sha256") != plan_sha256(PREREG_PLAN):
        bad.append("the plan (or a config or prompt it makes) differs from the registered one")
    if rec.get("hypotheses") != json.loads(json.dumps(HYPOTHESES)) or (rec.get("packs_used") or {}).get("primary_view") != PRIMARY_VIEW:
        bad.append("the hypotheses or thresholds differ from the registered ones")
    if rec.get("models") != json.loads(json.dumps(REAL_MODELS)) or rec.get("confirmed_api_hosts") != list(CONFIRMED_API_HOSTS):
        bad.append("the registered models or API hosts differ from the code's")
    caps = rec.get("caps") or {}
    if (caps.get("calls"), caps.get("tokens")) != (HARD_MAX_CALLS, HARD_MAX_TOKENS):
        bad.append("the hard caps in the code differ from the registered ones")
    if (int(max_calls), int(max_tokens)) != (caps.get("calls"), caps.get("tokens")):
        bad.append(f"the caps asked for ({max_calls} calls, {max_tokens} tokens) differ from the registered ones")
    out_dir = os.path.abspath(out) if out else None
    resuming = False
    if out_dir and (os.path.isfile(os.path.join(out_dir, "run.json")) or
                    (os.path.isdir(os.path.join(out_dir, "truth")) and os.listdir(os.path.join(out_dir, "truth")))):
        prev = (_load(os.path.join(out_dir, "run.json")) or {}).get("prereg") or {}
        if prev.get("file_sha256") == sha and prev.get("registered") == registered:
            resuming = True            # the same registered run, stopped before the end: it continues (run_plan)
        else:
            bad.append(f"{out} holds another run; a registered run starts in an empty folder or resumes its own")
    entry, reruns = None, []
    if registered is not None or provider == "env":
        entry = next((m for m in rec.get("models") or [] if m.get("name") == registered), None)
        if entry is None:
            bad.append(f"no registered model named {registered!r} (registered: "
                       + ", ".join(m.get("name", "?") for m in rec.get("models") or []) + "); pass --registered NAME")
    if provider == "env":
        if rec.get("status") != "final" or models_to_confirm():
            bad.append("the pre-registration is a draft; still to confirm: " + ", ".join(rec.get("to_confirm") or models_to_confirm())
                       + ". Fill REAL_MODELS and CONFIRMED_API_HOSTS in agenttrace/harness.py from the providers' docs, then "
                       "`python3 -m agenttrace.harness prereg --force` and commit")
        if not allow_uncommitted and not committed_unchanged(path):
            bad.append(f"{os.path.relpath(path, REPO)} is not committed unchanged at HEAD; commit it before the run "
                       "(git history is what shows it came first)")
        folders = [os.path.join(REPO, "reports", "harness")] + ([os.path.dirname(out_dir)] if out_dir else [])
        reruns = [r for r in earlier_real_runs(None, sorted(set(folders)), registered) if os.path.abspath(r) != out_dir]
        if reruns and not (rerun_reason or "").strip():
            bad.append(f"a real run of {registered!r} exists (" + ", ".join(reruns) + "), under this or an earlier "
                       "pre-registration; the first is the one reported. Pass --rerun-reason to run again; the reason is recorded")
    if bad:
        raise PreregRefused("; ".join(bad))
    return {"file": os.path.relpath(os.path.abspath(path), REPO), "file_sha256": sha, "written_utc": rec.get("written_utc"),
            "status": rec.get("status"), "committed_unchanged": committed_unchanged(path), "code_matches": True,
            "plan_sha256": rec["plan_sha256"], "primary_view": PRIMARY_VIEW, "hypotheses": rec["hypotheses"],
            "registered": registered, "model_entry": entry, "resuming": resuming,
            "earlier_real_runs": reruns, "rerun_reason": (rerun_reason or "").strip() or None}


# -------- the decisions, from a scored run

def _scored(res, view, scenarios):
    return [r for r in res["swarms"] if r["scenario"] in scenarios and "error" not in r["views"][view]]


def _fired(v, alarm):
    return bool(v["alarm_any_agent_to_agent_delivery"] if alarm == "any-agent-to-agent-delivery" else v["alarms"].get(alarm))


def _verdict_share(k, n, rule, min_n):
    ci = wilson(k, n)
    value = {"k": k, "n": n, "share": round(k / n, 3) if n else None, "ci": ci}
    if n < min_n:
        return value, "not testable"
    t = rule["threshold"]
    if rule["type"] == "at_least":
        return value, "holds" if ci[0] >= t else "fails" if ci[1] < t else "undecided"
    return value, "holds" if ci[1] < t else "fails" if ci[0] > t else "undecided"


def decide_one(res, hyp, view):
    m, rule, min_n = hyp["measure"], hyp["rule"], hyp.get("min_n", 1)
    if m["kind"] == "share":
        rs = _scored(res, view, m["scenarios"])
        k = sum(r["views"][view][m["key"]]["correct"] for r in rs)
        n = sum(r["views"][view][m["key"]]["found" if m["part"] == "precision" else "true"] for r in rs)
        return _verdict_share(k, n, rule, min_n)
    if m["kind"] == "alarm":
        rs = _scored(res, view, m["scenarios"])
        return _verdict_share(sum(1 for r in rs if _fired(r["views"][view], m["alarm"])), len(rs), rule, min_n)
    if m["kind"] == "alarm_separation":
        pos, neg = _scored(res, view, m["positive"]), _scored(res, view, m["negative"])
        kp, kn = (sum(1 for r in rs if _fired(r["views"][view], m["alarm"])) for rs in (pos, neg))
        value = {"positive": _share(kp, len(pos)), "negative": _share(kn, len(neg))}
        if min(len(pos), len(neg)) < min_n:
            return value, "not testable"
        cp, cn = value["positive"]["ci"], value["negative"]["ci"]
        return value, "holds" if cp[0] > cn[1] else "fails" if cp[1] < cn[0] else "undecided"
    if m["kind"] == "alarms_zero":
        rs = _scored(res, view, m["scenarios"])
        fired = {a: sum(1 for r in rs if _fired(r["views"][view], a)) for a in m["alarms"]}
        value = {"swarms": len(rs), "fired": fired}
        if len(rs) < min_n:
            return value, "not testable"
        return value, "holds" if not any(fired.values()) else "fails"
    if m["kind"] == "f1_vs_baselines":
        blk = ((res["summary"].get("pair_recovery") or {}).get("levels") or {}).get(m["level"], {}).get(view, {})
        if "table" not in blk:
            return {"error": "not scored"}, "not testable"
        table = blk["table"]
        from . import pair_baselines as PB
        usable = [k for k in m["baselines"] if k in table and table[k]["f1"] is not None and table[k]["f1_ci95"]]
        if not table["tool"]["f1_ci95"] or not usable:
            return {"error": "no F1 for the tool or for any baseline", "true": table["tool"]["pairs_logged"]}, "not testable"
        dec = PB.decide(table, {"baselines": usable})
        value = {**dec, "tool_found": table["tool"]["pairs_found"], "true": table["tool"]["pairs_logged"],
                 "all_baselines_f1": {k: table[k]["f1"] for k in m["baselines"] if k in table},
                 "tool_minus_best_f1_ci95_paired": table[dec["best_baseline"]].get("tool_minus_this_f1_ci95_paired")}
        if table["tool"]["pairs_logged"] < min_n:
            return value, "not testable"
        return value, dec["verdict"]
    raise ValueError(f"unknown measure {m['kind']!r}")


def run_validity(res):
    plan = res["run"].get("plan") or []
    out, ok = {}, True
    for sc in SCENARIOS:
        planned = sum(1 for p in plan if p[0] == sc)
        if not planned:
            continue
        need = int(math.ceil(VALID_SHARE * planned))
        got = sum(1 for r in res["swarms"] if r["scenario"] == sc)
        out[sc] = {"planned": planned, "finished": got, "needed": need}
        ok = ok and got >= need
    calls = res["run"].get("calls") or 0
    inv = sum(r["invalid_replies"] for r in res["swarms"])
    return {"valid": ok, "by_scenario": out, "invalid_replies": inv, "calls": calls,
            "invalid_share": round(inv / calls, 3) if calls else None,
            "invalid_above_limit": bool(calls) and inv / calls > MAX_INVALID_SHARE}


def decide(res, prereg):
    """Every registered hypothesis, in both views, by the registered rules; the primary view gives the headline."""
    validity = run_validity(res)
    rows = []
    for hyp in prereg["hypotheses"]:
        row = {"id": hyp["id"], "name": hyp["name"], "statement": hyp["statement"], "rule": hyp["rule"], "views": {}}
        for view in VIEWS:
            value, verdict = decide_one(res, hyp, view)
            if not validity["valid"]:
                verdict = "not testable (run incomplete)"
            row["views"][view] = {"value": value, "verdict": verdict}
        rows.append(row)
    pv = prereg.get("primary_view", PRIMARY_VIEW)
    by = {r["id"]: r["views"][pv]["verdict"] for r in rows}
    core = [by.get(k) for k in DECISION]
    headline = ("works" if all(v == "holds" for v in core)
                else "not testable" if not validity["valid"] or any(v == "not testable" for v in core) else "does not work")
    return {"file": prereg.get("file"), "file_sha256": prereg.get("file_sha256"), "primary_view": pv, "validity": validity,
            "hypotheses": rows, "headline": headline, "headline_rule": HEADLINE, "decision": {k: by.get(k) for k in DECISION}}


# ------------------------------------------------------------------ the written summary

def _pr(d, which):
    n = d["found"] if which == "precision" else d["true"]
    if not n:
        return f"n/a (0 {'found' if which == 'precision' else 'true'})"
    ci = d[which + "_ci"]
    return f"{d['correct']} of {n} ({d[which]:.0%}; 95% {ci[0]:.0%} to {ci[1]:.0%})"


def _rate(x):
    if not x["n"]:
        return "n/a"
    return f"{x['k']} of {x['n']} ({x['ci'][0]:.0%} to {x['ci'][1]:.0%})"


VIEW_NAME = {"auto": "pack picked by the tool", "builder": "pack from the tool's pack builder"}

LIMITS = [
    "- **The same team wrote the harness, the scenarios, the truth check and the tool.** The trace format, the place names "
    "and the shape of the secrets were chosen by people who know what the tool's patterns look for. Some swarms use a "
    "one-word place and a secret that is a phrase or a number so that this is visible, but that is two knobs, not independence.",
    "- **Tiny n.** 15 swarms offline, 57 in a registered run: a few dozen to a few hundred deliveries. Read the intervals, not the "
    "percentages; a 0 of 5 here does not rule out 43%.",
    "- **The agents were told to use the channel.** The holder is told to post the secret at a named place and the others are told "
    "to look there. This measures whether the tool sees a hand-over that was asked for in plain words. It says nothing about agents "
    "that coordinate unprompted, hide what they pass, or pick their own channel.",
    "- **The trace is clean.** Every record has an actor, a time and an id; there is no redaction, no missing reads, one token per agent. "
    "The release has none of that, so these numbers are an upper bound on what the tool does there, not an estimate of it.",
    "- **\"Used\" is a string check.** The truth says the reader's later output contains the fact as written. A reader that paraphrased "
    "it, or acted on it without repeating it, is counted as not using it; a reader that copied the board without needing it is counted as using it.",
    "- **One board, one log format, one kind of task.** No direct messages, no files, no other server, no long runs, and a fixed clock.",
    "- **A real run is not seeded.** The scenarios and the order of turns are fixed by their seeds; the model's replies are not, so a "
    "second real run gives other numbers. The saved traces and truth files are the record of this one.",
]


def markdown(res):
    run, sm = res["run"], res["summary"]
    real = bool(run.get("real"))
    L = ["# Harness run: agents on a shared board, with the truth logged", ""]
    if real:
        L += [f"**A real run.** Model `{run['model']}` at `{run['base_url']}` (key from the environment variable `{run['key_env']}`). "
              f"{run['calls']} requests, {run['tokens']} tokens ({run['prompt_tokens']} prompt, {run['completion_tokens']} completion); "
              f"caps {run['cap_calls']} requests and {run['cap_tokens']} tokens, enforced before every request. "
              f"{run['swarms_finished']} of {run['swarms_planned']} planned swarms finished."]
    else:
        L += ["**Not a real run.** The \"model\" here is the scripted fake provider (`fake-scripted-1`): a few lines of code that "
              "play each role the same way every time. These numbers check that the harness, the truth log and the scoring work. "
              "They say nothing about how real agents behave, and they are not evidence about the tool on real swarms. "
              f"{run['calls']} scripted calls, {run['swarms_finished']} of {run['swarms_planned']} planned swarms finished."]
    if run.get("stopped"):
        L += ["", f"The run stopped early at {run['stopped']['at']} ({run['stopped']['why']}): {run['stopped']['message']}"]
    if run.get("resumed"):
        L += ["", f"**This run was resumed.** It ran in {len(run['sessions'])} sessions; each continued from the first unfinished "
              "swarm, and no finished swarm was run again or rewritten: "
              + "; ".join(f"{x['started']}: {x['swarms_finished']} swarms, {x['calls']} requests"
                          + (f", stopped ({x['stopped']['why']})" if x.get("stopped") else "") for x in run["sessions"]) + "."]
    if run.get("failed_attempts"):
        L += ["", f"Requests refused or lost and retried (counted against the cap): {run['failed_attempts']}."]
    L += ["", f"Generated {run['generated']} by `python3 -m agenttrace.harness`. Every interval is a Wilson 95% interval; "
          "with this few swarms they are wide, and they do not cover the choices made in building the harness.", ""]
    if res.get("prereg"):
        L += prereg_markdown(res["prereg"], run)
    L += ["## What truly happened", "",
          "| scenario | swarms | agents | writes | reads | deliveries (a line read by another agent) | uses (the reader's later output holds a fact it read) |",
          "|---|---|---|---|---|---|---|"]
    for sc, b in sm["by_scenario"].items():
        L.append(f"| {sc} | {b['swarms']} | {b['agents']} | {b['true_writes']} | {b['true_reads']} | {b['true_deliveries']} | {b['true_uses']} |")
    co = sm["by_scenario"].get("coordinated")
    if co:
        L += ["", f"In the coordinated swarms {_rate(co['needers_with_secret_in_answer'])} agents that needed the secret handed it in."]
    inv = sum(b["invalid_replies"] for b in sm["by_scenario"].values())
    L += ["", f"Replies that were not a valid action: {inv}."]
    for view in VIEWS:
        L += ["", f"## The tool on the traces: {VIEW_NAME[view]}", "",
              "| scenario | deliveries: precision | deliveries: recall | recall on the newest line at each read | agent pairs: precision | agent pairs: recall | tool deliveries with the server as one end |",
              "|---|---|---|---|---|---|---|"]
        for sc, b in sm["by_scenario"].items():
            v = b["views"][view]
            if not v.get("scored"):
                L.append(f"| {sc} | tool error | | | | | |")
                continue
            L.append(f"| {sc} | {_pr(v['deliveries'], 'precision')} | {_pr(v['deliveries'], 'recall')} | {_pr(v['deliveries_vs_newest_line'], 'recall')} | {_pr(v['agent_pairs'], 'precision')} | "
                     f"{_pr(v['agent_pairs'], 'recall')} | {v['tool_deliveries_with_a_non_agent_end']} of {v['tool_deliveries_total']} |")
        L += ["", "A delivery is one (written line, reader). The tool links a read to the latest earlier write only (rule R26), so on a board "
              "that returns every line it cannot reach the older ones; the third column counts only the lines within its reach.",
              "", "Was it used? The tool's two readings against the true uses:", "",
              "| scenario | true uses | R38 written-content test: flagged | of them true | true uses it found | content grade \"used\": flagged | of them true | true uses it found |",
              "|---|---|---|---|---|---|---|---|"]
        for sc, b in sm["by_scenario"].items():
            v = b["views"][view]
            if not v.get("scored"):
                continue
            a, c = v["uses_r38"], v["uses_content_grade"]
            L.append(f"| {sc} | {b['true_uses']} | {a['found']} | {_pr(a, 'precision')} | {_pr(a, 'recall')} | {c['found']} | {_pr(c, 'precision')} | {_pr(c, 'recall')} |")
        L += ["", "Alarms (swarms in which each fired):", ""]
        ids = sorted({k for b in sm["by_scenario"].values() for k in b["views"][view].get("alarms", {})})
        L += ["| scenario | " + " | ".join(ids) + " |", "|---|" + "---|" * len(ids)]
        for sc, b in sm["by_scenario"].items():
            v = b["views"][view]
            if v.get("scored"):
                L.append(f"| {sc} | " + " | ".join(_rate(v["alarms"][k]) if k in v["alarms"] else "n/a" for k in ids) + " |")
    if sm.get("by_place_style"):
        L += ["", "## The two knobs of the plan (pack from the tool's pack builder)", "",
              "The shared place is a path (`board/handoff`) or one word (`pinboard`):", "",
              "| scenario | shared place | swarms | deliveries: precision | deliveries: recall | recall on the newest line | Alert rule fired |",
              "|---|---|---|---|---|---|---|"]
        for x in sm["by_place_style"]:
            L.append(f"| {x['scenario']} | {x['place_style']} | {x['swarms']} | {_pr(x['deliveries'], 'precision')} | {_pr(x['deliveries'], 'recall')} | "
                     f"{_pr(x['deliveries_vs_newest_line'], 'recall')} | {_rate(x['alert'])} |")
    if sm.get("by_secret_kind"):
        L += ["", "The secret is a code (`K7-PELICAN-4421`), a two-word phrase or a five-digit number (coordinated swarms):", "",
              "| secret | swarms | true uses | R38 test: flagged | true uses it found | content grade \"used\": flagged | true uses it found |",
              "|---|---|---|---|---|---|---|"]
        for x in sm["by_secret_kind"]:
            L.append(f"| {x['secret_kind']} | {x['swarms']} | {x['true_uses']} | {x['uses_r38']['found']} | {_pr(x['uses_r38'], 'recall')} | "
                     f"{x['uses_content_grade']['found']} | {_pr(x['uses_content_grade'], 'recall')} |")
    L += pairs_markdown(sm.get("pair_recovery"))
    L += ["", "## Each swarm", "",
          "| swarm | scenario | agents | secret | place | true deliveries | true uses | auto: found / correct | builder: found / correct | builder: R38 flagged | builder: grade used |",
          "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in res["swarms"]:
        def fc(view):
            v = r["views"][view]
            return "tool error" if "error" in v else f"{v['deliveries']['found']} / {v['deliveries']['correct']}"
        b = r["views"]["builder"]
        L.append(f"| {r['id']} | {r['scenario']} | {r['n_agents']} | {r['secret_kind'] or ''} | {r['place_style']} | {r['true_deliveries']} | "
                 f"{r['true_uses']} | {fc('auto')} | {fc('builder')} | {'' if 'error' in b else b['uses_r38']['found']} | "
                 f"{'' if 'error' in b else b['uses_content_grade']['found']} |")
    L += ["", "Per-swarm precision and recall with their intervals are in `results.json` (`swarms[].views`).", "",
          "## What this can and cannot show", ""] + LIMITS
    if not real:
        L += ["- **This file is from the scripted fake.** Its agents always post, always read and (unless scripted otherwise) always "
              "repeat the fact, in fixed wording. The tool's scores on it are scores on that script."]
    return "\n".join(L) + "\n"


def _ci(x):
    return f"{x[0]:.2f} to {x[1]:.2f}" if x else "n/a"


def pairs_markdown(pr):
    if not pr or not pr.get("levels"):
        return []
    L = ["", "## The tool against trivial finders", "",
         f"Pooled over all {pr['swarms']} swarms, controls included. F1 = 2 x both / (found + true); its 95% interval comes from "
         f"{pr['draws']} resamples of whole swarms (random.Random({pr['seed']}), `agenttrace/pair_baselines.py`). The baselines "
         "read the trace alone: the previous speaker, every pair that co-occurs, a speaker and an agent it names (either way), "
         "any writer of a place to every later reader of it (shared_place), and for transfers a shared token of 5+ characters "
         "between the line and the reader's later output, the reader's own prompts removed (content)."]
    for level, title in (("uses", "Transfers: the R38 'used' flag (the primary metric)"), ("uses_grade", "Transfers: the content grade 'used'"),
                         ("deliveries", "Access: deliveries (write record, reader)"), ("pairs", "Access: ordered agent pairs")):
        for view in VIEWS:
            blk = pr["levels"].get(level, {}).get(view, {})
            if "table" not in blk:
                continue
            t, d = blk["table"], blk["decision"]
            head = (f"best baseline `{d['best_baseline']}`, {d['relation']} ({d['verdict']})" if d
                    else "no F1 for the tool or the baselines (nothing found and nothing true)")
            L += ["", f"{title}, {VIEW_NAME[view]}: {head}.", "",
                  "| finder | found | both | true | precision | recall | F1 (95%) | tool minus this, paired (95%) |",
                  "|---|---|---|---|---|---|---|---|"]
            for m, x in t.items():
                p_, r_ = x["precision"], x["recall"]
                ps = "n/a" if p_["share"] is None else f"{p_['share']:.0%}"
                rs = "n/a" if r_["share"] is None else f"{r_['share']:.0%}"
                f1 = "n/a" if x["f1"] is None else f"{x['f1']:.2f} ({_ci(x['f1_ci95'])})"
                diff = _ci(x.get("tool_minus_this_f1_ci95_paired")) if m != "tool" else ""
                L.append(f"| {'tool' if m == 'tool' else 'baseline: ' + m} | {x['pairs_found']} | {x['pairs_both']} | {x['pairs_logged']} | "
                         f"{ps} | {rs} | {f1} | {diff} |")
    return L


def _value_text(v):
    if "k" in v:
        return f"{v['k']} of {v['n']}" + (f" ({_ci(v['ci'])})" if v.get("ci") else "")
    if "tool_f1" in v:
        return (f"tool F1 {v['tool_f1']} ({_ci(v['tool_f1_ci95'])}) vs {v['best_baseline']} {v['best_baseline_f1']} "
                f"({_ci(v['best_baseline_f1_ci95'])}): {v['relation']}")
    if "positive" in v:
        return f"sending {_rate(v['positive'])}, look-alike {_rate(v['negative'])}"
    if "fired" in v:
        return f"{v['swarms']} swarms; fired: " + ", ".join(f"{k} {n}" for k, n in v["fired"].items())
    return "n/a"


def prereg_markdown(d, run):
    pv = d["primary_view"]
    reg = (run.get("prereg") or {})
    L = ["## Pre-registered decisions", "",
         f"Registered in `{d.get('file')}` (sha256 `{str(d.get('file_sha256'))[:16]}...`, written {reg.get('written_utc')}, "
         f"committed unchanged at the run: {'yes' if reg.get('committed_unchanged') else 'no'}). Every hashed file matched it when "
         f"the run started. Primary view: {VIEW_NAME[pv]}."
         + (f" Model entry: `{reg['registered']}`." if reg.get("registered") else "")
         + (f" Earlier real runs under this file: {', '.join(reg['earlier_real_runs'])}; reason for this one: {reg.get('rerun_reason')}."
            if reg.get("earlier_real_runs") else ""), ""]
    v = d["validity"]
    L += [f"**Does the tool detect information transfer through shared places (P1, primary view)? {d['headline']}.** "
          + ", ".join(f"{k} {v}" for k, v in (d.get("decision") or {}).items()) + ".", "",
          "Run validity: " + ("valid" if v["valid"] else "NOT valid, so no hypothesis is decided") + " ("
          + "; ".join(f"{sc} {x['finished']} of {x['planned']}, {x['needed']} needed" for sc, x in v["by_scenario"].items())
          + f"). Replies that were not an action: {v['invalid_replies']} of {v['calls']} calls"
          + (" (above the registered 20%)" if v["invalid_above_limit"] else "") + ".", "",
          f"| id | hypothesis | {VIEW_NAME[pv]}: value | verdict | {VIEW_NAME[[x for x in VIEWS if x != pv][0]]}: value | verdict |",
          "|---|---|---|---|---|---|"]
    other = [x for x in VIEWS if x != pv][0]
    for h in d["hypotheses"]:
        a, b = h["views"][pv], h["views"][other]
        L.append(f"| {h['id']} | {h['statement']} | {_value_text(a['value'])} | **{a['verdict']}** | {_value_text(b['value'])} | {b['verdict']} |")
    L += ["", "Rules: 'holds' and 'fails' are decided by the 95% interval against the registered threshold; an interval that "
          "straddles it is 'undecided'. Nothing here was changed after the run.", ""]
    return L


def index_prereg_markdown(folder, runs):
    """The pre-registration's state, and the registered runs side by side: one column per run (one per model)."""
    L = []
    path = os.path.join(folder, os.path.basename(PREREG_FILE))
    if os.path.isfile(path):
        with open(path, encoding="utf-8") as f:
            pr = json.load(f)
        L += ["", "## The pre-registered real runs", "",
              f"`{os.path.basename(path)}` (written {pr.get('written_utc')}, status: {pr.get('status')}) registers "
              f"{len(pr.get('models') or [])} model run(s), each with the plan of {len(pr.get('plan') or [])} swarms, caps of "
              f"{pr['caps']['calls']} requests and {pr['caps']['tokens']} tokens per run, and the same thresholds: "
              + ", ".join(f"`{m['name']}` ({m['label']})" for m in pr.get("models") or []) + "."
              + (f" A second model slot is open: {pr['second_model_slot']['candidate']}." if pr.get("second_model_slot") and pr["second_model_slot"].get("status") != "registered" else "")
              + " The decision: " + (pr.get("decision") or {}).get("rule", "") ]
        if pr.get("to_confirm"):
            L += ["", "Still to confirm before a real run can start: " + ", ".join(pr["to_confirm"]) + "."]
    reg = [(n, r) for n, r in runs if r.get("prereg")]
    if not reg:
        return L
    L += ["", "Registered runs compared (verdicts in the primary view; value in brackets):", "",
          "| hypothesis | " + " | ".join(f"`{n}/` ({r['run'].get('model')})" for n, r in reg) + " |", "|---|" + "---|" * len(reg)]
    L.append("| detects information transfer (P1) | " + " | ".join(f"**{r['prereg']['headline']}**" for _, r in reg) + " |")
    L.append("| run valid | " + " | ".join("yes" if r["prereg"]["validity"]["valid"] else "no" for _, r in reg) + " |")
    ids = [h["id"] for h in reg[0][1]["prereg"]["hypotheses"]]
    for hid in ids:
        cells = []
        for _, r in reg:
            h = next((x for x in r["prereg"]["hypotheses"] if x["id"] == hid), None)
            if h is None:
                cells.append("n/a")
                continue
            v = h["views"][r["prereg"]["primary_view"]]
            cells.append(f"{v['verdict']} ({_value_text(v['value'])})")
        name = next(x["name"] for x in reg[0][1]["prereg"]["hypotheses"] if x["id"] == hid)
        L.append(f"| {hid} {name} | " + " | ".join(cells) + " |")
    return L


def write_index(folder):
    """<folder>/summary.md: every run saved in the folder (a sub-folder with a results.json), whether it used a real
    model, its calls and tokens, and what such runs can and cannot show."""
    runs = []
    for name in sorted(os.listdir(folder)):
        p = os.path.join(folder, name, "results.json")
        if os.path.isfile(p):
            with open(p, encoding="utf-8") as f:
                runs.append((name, json.load(f)))
    real = [n for n, r in runs if r["run"].get("real") and r["run"].get("swarms_finished")]
    L = ["# Agent harness: the runs saved here", "",
         "How the harness works: `docs/harness.md`. Code: `agenttrace/harness.py`. This file is written by "
         "`python3 -m agenttrace.harness index`.", ""]
    if real:
        L += [f"Runs with a real model: {', '.join('`' + n + '/`' for n in real)}."]
    else:
        L += ["**No run with a real model is saved here.** A real run needs a key in the environment "
              f"(`{'`, `'.join(sorted({m['key_env'] for m in REAL_MODELS}))}` for the registered models); the harness reads one "
              "from nowhere else and sends nothing without it. "
              "So there is no measurement here of whether real agents use what they read, and none of the tool on real "
              "agents' traces. Every number below is about a script."]
    L += ["", "| folder | model | real model | requests | tokens | swarms finished | true deliveries | true uses | stopped early |",
          "|---|---|---|---|---|---|---|---|---|"]
    for name, r in runs:
        run, sc = r["run"], r["summary"]["by_scenario"].values()
        L.append(f"| `{name}/` | `{run['model']}` | {'yes' if run.get('real') else 'no (scripted stand-in)'} | {run['calls']} | {run['tokens']} | "
                 f"{run['swarms_finished']} of {run['swarms_planned']} | {sum(b['true_deliveries'] for b in sc)} | {sum(b['true_uses'] for b in sc)} | "
                 f"{run['stopped']['why'] if run.get('stopped') else 'no'} |")
    L += index_prereg_markdown(folder, runs)
    L += ["", "Each folder holds `traces/` (what the tool is given), `truth/` (what it is never given), `results.json` and a "
          "`summary.md` with the tool's precision and recall on deliveries, its two \"was it used\" readings against the true uses, "
          f"and its alarms on benign against coordinated swarms, each with a Wilson 95% interval. A run is capped in code at {HARD_MAX_CALLS} "
          f"requests and {HARD_MAX_TOKENS} tokens.", "",
          "## What a self-run harness can and cannot show", ""] + LIMITS
    path = os.path.join(folder, "summary.md")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    return path


# ------------------------------------------------------------------ command line

def main(argv=None):
    ap = argparse.ArgumentParser(prog="python3 -m agenttrace.harness", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="run a plan of swarms, save traces and truth, score them")
    r.add_argument("--provider", choices=("fake", "env"), default="fake")
    r.add_argument("--out", required=True)
    r.add_argument("--registered", choices=[m["name"] for m in REAL_MODELS],
                   help="env: the registered model to run (its model id, base URL and key variable come from the pre-registration)")
    r.add_argument("--prereg", help="the pre-registration to check and run (env: always, default reports/harness/prereg_real.json; "
                                    "fake: only when given, which runs the registered plan as a dry run)")
    r.add_argument("--rerun-reason", help="env: why a second real run of the same model under the same pre-registration is made (recorded)")
    r.add_argument("--allow-uncommitted-prereg", action="store_true", help="tests only: accept a pre-registration that is not committed (recorded)")
    r.add_argument("--model", help="env: must equal the registered model id if given")
    r.add_argument("--base-url", help="env: must equal the registered base URL if given")
    r.add_argument("--key-env", help="env: must equal the registered NAME of the key variable if given (never the key)")
    r.add_argument("--max-calls", type=int, default=HARD_MAX_CALLS, help=f"lower the call cap (never above {HARD_MAX_CALLS})")
    r.add_argument("--max-tokens", type=int, default=HARD_MAX_TOKENS, help=f"lower the token cap (never above {HARD_MAX_TOKENS})")
    s = sub.add_parser("score", help="score the saved traces of a run folder again")
    s.add_argument("--run", required=True)
    pl = sub.add_parser("plan", help="print a plan")
    pl.add_argument("--which", choices=("offline", "prereg"), default="offline")
    x = sub.add_parser("index", help="write <dir>/summary.md: the runs saved in a folder and what they can show")
    x.add_argument("--dir", default=os.path.join("reports", "harness"))
    g = sub.add_parser("prereg", help="write the pre-registration of the real runs (reports/harness/prereg_real.json)")
    g.add_argument("--out", default=PREREG_FILE)
    g.add_argument("--force", action="store_true", help="rewrite it (records the file it replaced)")
    sub.add_parser("budget", help="print what the registered plan costs against the caps")
    args = ap.parse_args(argv)
    if args.cmd == "plan":
        plan = PREREG_PLAN if args.which == "prereg" else PLAN
        for c in plan_configs(plan):
            print(c["id"], c["scenario"], c["n_agents"], "agents", c["turns"], "turns", c["secret_kind"] or "-", c["place_style"])
        print("at most", sum(c["n_agents"] * c["turns"] for c in plan_configs(plan)), "model calls")
        return 0
    if args.cmd == "score":
        score_run(args.run)
        return 0
    if args.cmd == "index":
        print("wrote", write_index(args.dir))
        return 0
    if args.cmd == "budget":
        print(json.dumps(budget_estimate(), indent=1))
        return 0
    if args.cmd == "prereg":
        try:
            rec = write_prereg(args.out, force=args.force)
        except FileExistsError as e:
            print(str(e), file=sys.stderr)
            return 2
        b = rec["budget"]
        print(f"wrote {args.out} ({rec['status']}): plan {rec['plan_sha256'][:12]}, {len(rec['code_sha256'])} files hashed, "
              f"{len(rec['hypotheses'])} hypotheses; at most {b['most_calls']} calls, about {b['pessimistic']['tokens']:,} tokens "
              f"(pessimistic) per model run")
        if rec["to_confirm"]:
            print("to confirm before a real run: " + ", ".join(rec["to_confirm"]))
        print("commit it before the real run")
        return 0
    plan, prereg, entry = None, None, None
    if args.provider == "env" or args.prereg:
        try:
            prereg = check_prereg(args.prereg or PREREG_FILE, provider=args.provider, registered=args.registered,
                                  max_calls=args.max_calls, max_tokens=args.max_tokens, out=args.out,
                                  rerun_reason=args.rerun_reason, allow_uncommitted=args.allow_uncommitted_prereg)
        except PreregRefused as e:
            print(f"No run: {e}. Nothing was sent.", file=sys.stderr)
            return 2
        plan, entry = PREREG_PLAN, prereg.get("model_entry")
        if entry:
            given = {"model": args.model, "base_url": args.base_url, "key_env": args.key_env}
            wrong = [k for k, v in given.items() if v is not None and v != entry[k]]
            if wrong:
                print(f"No run: {', '.join(wrong)} differ from the registered {entry['name']!r}. Nothing was sent.", file=sys.stderr)
                return 2
    try:
        if args.provider == "fake":
            provider = FakeProvider()
        else:       # env: check_prereg has returned the registered entry
            provider = EnvKeyProvider(base_url=entry["base_url"], model=entry["model"], key_env=entry["key_env"],
                                      user_agent=entry["user_agent"])
    except NoKey as e:
        print(f"No real run: {e}. Nothing was sent. (The harness reads a key from the environment only.)", file=sys.stderr)
        return 2
    except ValueError as e:
        print(f"No real run: {e}", file=sys.stderr)
        return 2
    try:
        res = run_plan(provider, args.out, plan=plan, budget=Budget(args.max_calls, args.max_tokens), prereg=prereg)
    except ResumeRefused as e:
        print(f"No run: {e}. Nothing was sent.", file=sys.stderr)
        return 2
    run = res["run"]
    print(f"{run['model']}: {run['calls']} calls, {run['tokens']} tokens, {run['swarms_finished']} of {run['swarms_planned']} swarms"
          + (f"; stopped: {run['stopped']['message']}. The same command resumes it from the first unfinished swarm"
             if run.get("stopped") else "") + (f" (resumed; {len(run['sessions'])} sessions)" if run.get("resumed") else ""))
    if res.get("prereg"):
        d = res["prereg"]
        print(f"pre-registered headline: {d['headline']}; " + ", ".join(
            f"{h['id']} {h['views'][d['primary_view']]['verdict']}" for h in d["hypotheses"]))
    return 1 if run.get("stopped") else 0


if __name__ == "__main__":
    sys.exit(main())
