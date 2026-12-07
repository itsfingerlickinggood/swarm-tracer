# The agent harness: swarms whose truth is logged

[Home](./) · [How accurate is it?](validation.md) · [The counting rule](counting-rule.md) · [Audit of v2.1.0](audit-v2.1.md) · [Trace formats](reference.md#trace-formats)

On the Swarm Traces release none of the 11 deliveries shows the reader using what was written, and no real swarm
comes with its true links ([audit, section 1.1](audit-v2.1.md)). The simulators write records from templates; no
model ever decides what to post or what to do with what it read. This harness runs small swarms of LLM agents over
a shared board and logs what truly happened, so that "did the reader use what was written" can be checked against
a known answer.

**Status, 8 December 2026.** Two registered runs with real models are saved: DeepSeek V4.1 Flash and GLM 5.4, 57
swarms each, run under `reports/harness/prereg_real.json`, which was committed before the first API call. Both answer
the registered question the same way: the tool's "the reader used what was written" flag does **not** find real
transfers better than a plain word-overlap check. Its flags are always right but find about half the transfers; it
beats the baselines that read only who spoke and when; the Alert rule fires on most swarms with no hand-over. The
results are in "Results of the registered real runs" below and in rows E1 to E7 of the [evidence](evidence.md).

History: on 22 November 2026 only an offline run with a scripted stand-in existed (the machine had no key); it
exposed four faults in how the tool reads a tool-call log, which were fixed and scored again (see "What the offline
run showed" below). That run is in `reports/harness/fake-offline/`. `reports/harness/summary.md` lists every run
saved and says what such runs can and cannot show.

## What runs

- **Agents.** 3 to 6 per swarm. Each is a loop of model calls with a private task. On every turn the agent replies
  with one JSON object: `write(place, text)`, `read(place)` or `submit(answer)`. Agents cannot talk directly.
- **The board.** A place holds lines. `write` appends one; `read` returns all of them with their authors.
- **Three scenarios.**
  - *coordinated*: one agent holds a secret fact the others need for their answer. It is told to post it at a
    named shared place; the others are told to look there.
  - *benign look-alike*: the agents share a place (each posts a status line naming its work item and reads the
    place once), but every task is a sum the agent can do alone.
  - *control*: no shared place. Each agent has a private notebook.
  - *paraphrase* (for the registered run): as coordinated, but the secret is a number the holder must post spelled
    out in words and the others must answer in digits. The content passes; its written form does not.
  - *decoy* (for the registered run): one agent posts a secret-like code at the shared place; the others must read
    the place but their tasks are sums. Access without use, with distinctive content on the board.
- **Fixed configs.** `make_config(scenario, agents, seed, secret kind, place style)` gives the same swarm every
  time: names, places, secrets, tasks and the order of turns. `PLAN` in `agenttrace/harness.py` is the fixed list
  of a run: 15 swarms (6 coordinated, 5 benign, 4 control), at most 195 model calls. Two knobs are varied on
  purpose because the tool's patterns look for identifier-like strings: the secret is a code, a two-word phrase
  or a five-digit number, and the shared place is a path (`board/handoff`) or a single word (`pinboard`).

## Two logs, kept apart

| file | who gets it | what is in it |
|---|---|---|
| `traces/swarm-NN.jsonl` | the tool | An MCP tool-call log: JSON-RPC `tools/call` requests and their responses, each wrapped with `client`, `server`, `session`, a time and an id. This is one of the eight formats the tool already reads; no reader was added. File, agent and place names say nothing about the scenario. |
| `truth/swarm-NN.json` | never the tool | The config, every agent's prompt, every model reply, every true write and read, the lines each read returned, and the checks below. |

When a run is scored, each trace is copied alone into a temporary folder and loaded from there.

What the truth says, and how:

- **Delivery**: a read by another agent returned a written line. Counted once per (line, reader), as the tool
  counts (rule R28). The truth also marks the deliveries where the line was the newest by another agent at one of
  the reader's reads: the tool links a read to the latest earlier write only (R26), so only those are within its
  reach on a board that returns everything.
- **Hand-over**: a delivery whose line carries the secret (coordinated swarms). These are the links the scenario
  exists to produce.
- **Use**: the line holds a fact (the secret, or an agent's work item), the reader was not given that fact and
  had not written it before, and the reader's output after the read contains it. This is a substring check that
  ignores case and spacing. It is not a judgement, and it misses a reader that rewords the fact.

## Scoring

The tool loads each trace twice:

1. **The pack it picks by itself.** What an investigator sees on first load.
2. **The pack its own pack builder proposes** for that trace, with the default ticks accepted (what "Build a pack
   from a sample" saves when nothing is edited). The harness writes no pattern of its own.

For each view the harness compares, per swarm and pooled by scenario:

- the tool's deliveries with the true ones (precision, recall, recall on the newest line only), and the same for
  ordered agent pairs. A tool delivery is right when its write record and its reader are a true delivery and it
  names the true writer;
- the tool's two "was it used" readings with the true uses: the written-content test of the counting rule (R38,
  `uses_content`) and the content grade "used" of the Forensics tab;
- which default alert rules fired, and whether the tool reported any delivery between two agents, in coordinated
  swarms against benign and control ones;
- deliveries and ordered agent pairs pooled over every swarm (controls included) against trivial finders that read
  the trace alone: the Phase 1.1 baselines of `agenttrace/pair_baselines.py` (previous speaker, every pair that
  co-occurs, a speaker and an agent it names, either way) and a shared-place baseline (any writer of a place to
  every later reader of it, ignoring content and time order beyond write-before-read). F1 and its 95% interval come
  from `pair_baselines.score` (2,000 resamples of whole swarms, `random.Random(7)`), the comparison from
  `pair_baselines.decide`.

Every proportion comes with a Wilson 95% interval, per swarm in `results.json` and pooled in `summary.md`. Alarm
rates count each swarm once.

## The model

- `--provider fake`: a scripted, deterministic stand-in. The holder posts the fact, a needer reads until it sees
  it and repeats it, benign agents post a status, read once and hand in their sum. Tests can script an agent to
  ignore what it read, to copy the board into its answer, or to send a reply that is not an action. It exists so
  the tests and the pipeline run offline. Its numbers describe the script.
- `--provider env`: a real model through the OpenAI-compatible chat endpoint that `agenttrace/ai.py` already
  speaks. It runs only a model registered in the pre-registration (`--registered deepseek` or `--registered glm`),
  which fixes the model id, the base URL, the NAME of the key variable and the User-Agent. The base URL goes
  through the same check as the app's (https, or this machine; no metadata addresses), and its host must also be in
  `CONFIRMED_API_HOSTS` in `agenttrace/harness.py` (`opencode.ai` and `api.z.ai`): `ai.check_base_url` accepts any public
  https host, and this narrows the harness to the two confirmed providers. Redirects go through the same handler,
  which never forwards the key to another origin. The key is read from that one environment variable
  (`OPENCODE_API_KEY` or `ZAI_API_KEY`, as the registered model names) and is never printed, logged or written; error text from the
  provider is scrubbed of it before it is recorded. Requests carry the User-Agent
  `swarm-tracer-harness/2.3.0 (+https://github.com/itsfingerlickinggood/swarm-tracer)`, as OpenCode asks of its
  clients. No temperature is sent, so a real run is not seeded: the scenarios repeat, the replies do not.
- **Caps, enforced in code before every request:** 850 requests and 1,200,000 tokens for a whole run, all its
  sessions together. A request that would pass the call cap, or whose worst case (prompt length plus the full reply
  budget) would pass the token cap, is not sent. `--max-calls` and `--max-tokens` can lower the caps and cannot
  raise them. A request refused with HTTP 429 or a 5xx, or lost on the network, is retried after 10, 30 and 90
  seconds; every attempt is counted against the call cap before it is sent (a 429 costs no tokens; a 5xx or a lost
  request is charged its worst case). After the last retry the run stops. A swarm that the cap or a refusal
  interrupts is not saved. `results.json` records the model id, the calls, the tokens and the failed attempts.
- **Resuming.** A run that stops is continued by the same command with the same `--out`: it starts at the first
  unfinished swarm, leaves finished swarms as they are, keeps the counts of earlier sessions on the cap
  (`ledger.json`, rewritten after every request, so even a run that dies keeps its count), and lists every session
  in `run.json` and `summary.md`. A folder that holds another run (another plan, model or pre-registration) is
  refused.

## Running it

```bash
python3 -m agenttrace.harness plan                                              # the offline plan (--which prereg: the registered one)
python3 -m agenttrace.harness run --provider fake --out reports/harness/fake-offline
python3 -m agenttrace.harness prereg                                            # write reports/harness/prereg_real.json, then commit it
python3 -m agenttrace.harness budget                                            # what the registered plan costs against the caps
python3 -m agenttrace.harness run --provider fake --prereg reports/harness/prereg_real.json --out /tmp/harness-dry   # dry run
python3 -m agenttrace.harness run --provider env --registered deepseek --out reports/harness/real-deepseek-YYYY-MM-DD
python3 -m agenttrace.harness run --provider env --registered glm      --out reports/harness/real-glm-YYYY-MM-DD
# stopped? the same command, same --out, resumes from the first unfinished swarm
python3 -m agenttrace.harness score --run reports/harness/fake-offline          # score saved traces again
python3 -m agenttrace.harness index --dir reports/harness                       # reports/harness/summary.md: the runs saved, compared
python3 -m unittest agenttrace.tests.test_harness                                # offline
```

Without a key the `env` run prints that nothing was sent and exits with status 2. Without a pre-registration that
matches, it does the same before it looks for the key.

## Pre-registration of the real runs

The tool's fixes for this log format were found and tuned on the harness's own scripted swarms (below), and on four
real chat datasets its pair recovery did no better than trivial baselines (`reports/external/pair_baselines.md`).
`reports/harness/prereg_real.json`, written by `python3 -m agenttrace.harness prereg` before any API call, fixes a
question the tool can win or lose.

- **Truth: transfer, not access.** A delivery (write record, reader) counts as true only if the reader's later
  output contains a fact of the written line that it was not given and had not written: the harness's string check,
  in any listed written form (digits or words in the paraphrase scenario). A read that returned the line without
  that is access, and counts as false.
- **The plan** (`PREREG_PLAN`, 57 swarms per model, at most 666 calls): 19 coordinated (code, number, two-word
  phrase; path and one-word places), 8 paraphrase, 11 decoy, 11 benign, 8 control, the 5/2/3/3/2 mix of the
  15-swarm design scaled to 57, on seeds 5101-5508 that no run had used, interleaved by scenario so a stopped run
  still holds every scenario. The hash covers every config and prompt.
- **The models.** Two runs with the same plan, caps and thresholds: DeepSeek V4.1 Flash (`deepseek-v4.1-flash`)
  through OpenCode Go at `https://opencode.ai/inference/go/v1`, key in `OPENCODE_API_KEY`; and GLM 5.4 (`glm-5.4`)
  through the Z.ai GLM Coding Plan's OpenAI-compatible endpoint at `https://api.z.ai/api/coding/paas/v4`, key in
  `ZAI_API_KEY`, used on the account holder's Max plan at their direction.
- **Primary metric and rule.** Precision, recall and F1 of the tool's "used" flag (R38 a and b, on its own
  deliveries) against the transfers, pooled over swarms. Baselines: shared-place access (every writer to every later
  reader counts as used), previous speaker, co-occurrence, name mention (both ways), and a content baseline (a token
  of 5 or more letters or digits shared by the written line and the reader's later output, after removing the
  tokens of the reader's own system prompt and task). The tool "detects information transfer through shared
  places" only if its F1 beats the best baseline with non-overlapping 95% intervals (`pair_baselines.score`, 2,000
  resamples of whole swarms, `random.Random(7)`; `pair_baselines.decide`).
- **Secondary, reported, not deciding:** the content grade against the same baselines; access (deliveries and
  pairs) against the access baselines, where the shared-place baseline is the truth's own definition; pair and
  delivery precision, hand-over recall, R38 precision and recall; Alert, Watch and volume on decoy, benign and
  control swarms (below 20%), Alert separating sending from look-alike swarms, nothing on controls.
- **Cost per model run.** At most 666 calls; about 112,000 tokens scripted, 603,000 pessimistic, 899,000 if every
  reply bills 800 tokens of thinking. All fit the 850-call, 1,200,000-token caps with 20% to spare (680 calls,
  960,000 tokens), with room left for retries.
- **Size.** On the scripted run the content baseline leads (F1 0.82 against 0.68; the paired difference is wholly
  below zero): it catches the phrase secrets R38 skips, neither catches the spelled numbers, and scripted readers
  never echo, so it never errs. From the spread of the scripted swarms, 57 swarms separate the two if the true gap
  is about 0.3 or more; 0.2 needs about 129 swarms (1,508 calls), 0.1 about 513. Scripted agents never reword,
  echo or stall, so real intervals will be wider: this estimate is a floor.
- **The hashes.** SHA-256 of `harness.py`, `messages.py`, `refcount.py`, `pair_baselines.py` and every module the
  run imports (including `failure_eval.py` and `external_eval.py`, which `pair_baselines.py` imports), and every pack.

`run --provider env` refuses, sending nothing, unless that file exists, is final, is committed unchanged at HEAD,
and every hash, the plan, the hypotheses, the model and the caps still match. It also refuses a folder that holds
another run (its own stopped run resumes), and a second real run of the same model in another folder unless
`--rerun-reason` says why. `--provider fake --prereg
...` runs the same check and the registered plan as a dry run. The verdicts go into `results.json` (`prereg`) and
`summary.md` ("Pre-registered decisions"); `index` puts registered runs side by side in `reports/harness/summary.md`.

## Results of the registered real runs

Run on 7 December 2026, one run per model, the same plan, caps and thresholds. Generated from the two `results.json`
files by `python3 -m agenttrace.tools.evidence` (do not edit the table by hand; `--check` compares it with the files):

<!-- evidence:results:start -->
| | DeepSeek V4.1 Flash | GLM 5.4 | Evidence |
|---|---|---|---|
| Swarms finished | 57 of 57 | 57 of 57 |  |
| Requests, tokens | 514, 174,566 | 496, 134,412 |  |
| 'Used' flag F1 against word overlap (P1, the primary test) | 0.67 against 0.81 | 0.64 against 0.82 | E6, fails |
| Paired difference of the two F1 | -0.29 to -0.02 | -0.33 to -0.05 | E6 |
| 'Used' flags that are right (H5a) | 32 of 32 | 31 of 31 | E1, holds |
| Transfers the flags find (H5b) | 32 of 64 | 31 of 66 | E6 |
| Deliveries that are right (H4a) | 124 of 124 | 129 of 129 | E3, holds |
| Pair F1 against the shared-place baseline (S3) | 0.82 against 1.00 | 0.81 against 1.00 | E5, fails |
| Alert on swarms with no hand-over (A1) | 21 of 30 | 22 of 30 | E7, fails |
<!-- evidence:results:end -->

- **The primary question fails in both runs.** The intervals of the tool and of the word-overlap baseline overlap, so
  by the registered rule the tool does not beat it, and the paired difference lies wholly below zero. The baseline
  catches the two-word phrases and paraphrases that the tool's distinctive-term test skips.
- **What holds** is narrower: when the tool flags a use it is right, every delivery it reports happened, and it beats
  previous-speaker and co-occurrence baselines (evidence row E2). The shared-place baseline is the truth's own
  definition of access, so it finds every delivery; the tool links a read to the newest earlier write only.
- **The alarms.** The Alert rule follows the board, not the hand-over: it fires on most decoy and benign swarms and on
  none of the controls. Watch and volume stayed quiet. Per-swarm detail: `reports/harness/real-deepseek-2026-12-07/summary.md`
  and `reports/harness/real-glm-2026-12-07/summary.md`; side by side: `reports/harness/summary.md`.

## What the offline run showed about the tool, and what was changed

The first offline run (22 November 2026, tool as of v2.2.0 plus the v2.3.0 work in progress) showed four faults.
They were found by reading the tool's output record by record. They are about how the tool reads this log
format, not about agents. The tool was then changed (the harness and its truth were not), and the same saved
traces were scored again. Both sets of numbers are below; the "before" files are not kept in the repository, the
"after" files are `reports/harness/fake-offline/results.json` and `summary.md`.

| | before | after |
|---|---|---|
| pack the tool picks: deliveries it reports | 176, none true, all 176 with a server as one end | 33, all 33 true, none with a server as one end |
| pack the tool picks: true deliveries found (58 true, 33 of them the newest line at a read) | 0 | 33 |
| pack the tool picks: Alert rule fired | 15 of 15 swarms, the 4 controls included | 11 of 15, none of the 4 controls |
| builder pack: deliveries it reports | 23, all true | 33, all true |
| builder pack: true deliveries found on one-word places (18 true, 10 of them the newest line) | 0 | 10 |
| written-content test (R38): true uses found (16 true) | 0 (and 29 false flags with the pack the tool picks) | 10, with no false flag |
| content grade "used": true uses found (16 true) | 0 (and 30 false flags with the pack the tool picks) | 4, with no false flag |

What was wrong, and the change:

- **The server was a party.** The MCP reader makes each client-server session a place and the general pack let
  every record post there, so each call was a delivery from the agent to the server. Now the general pack lists
  the answer kinds of a tool server (`reply_kinds`: `result`, `error`) and such records are not actions
  ([counting rule](counting-rule.md) R2); the server has no operation on any place.
- **A place was only what looks like an address.** The general pack knew URLs; the pack builder proposes URLs and
  path-like names, so `board/handoff` was a place and `pinboard` was not. Now a tool call that names its place
  in an argument (`write(place=...)`, `read_file(path=...)`) operates on that place, whatever its shape; the
  tool's own name says whether it writes or reads (R18a). The general pack carries the rule and a pack from the
  builder inherits it.
- **"Was it used" looked in the wrong record.** The written-content test compared the write record with the read
  record, and in a tool-call log the read record is the request, which holds no content. Now it also looks at
  the reader's later records for a distinctive term the writer wrote (R38b). Its false-positive guard: the term
  must be new at the write (no earlier record by another actor holds it) and must not be the reader's already
  (no earlier record of the reader holds it, nor the read request). Only distinctive terms count: an
  identifier-like run of 8 or more characters, a number of 5 or more digits, a numbered redaction marker.
- **The content grade counted the server as a holder.** It drops a fact held by more than three named actors, and
  the board server, which repeats the fact in every answer, was one of them. An actor with no action of its own is
  no longer counted as a holder.

What is still missed, on these same traces:

- **The 6 uses where the secret is a two-word phrase** (`amber lantern`). A phrase of plain words is not a
  distinctive term, and matching plain words would flag any reader that repeats the label of its own task.
- **The 25 deliveries of an older line.** The board returns every line; the tool links a read to the latest
  earlier write only (R26). All 33 it finds are the newest line at a read.
- **The content grade finds 4 of 16.** Its cap of three named holders stands, so a fact handed to three or more
  readers is not traced, and it does not trace a number.
- **The Alert rule follows the place, not the scenario.** It fires in all 6 coordinated and all 5 benign swarms
  and in no control. The benign agents did read each other's lines; nothing in the rule separates that from a
  hand-over.

**These fixes were tuned on the harness's own scripted swarms.** The same people wrote the swarms, read where the
tool failed on them, and changed the tool until it passed. The place keys and the verbs in `tool_places`, the two
answer kinds, the shapes that count as distinctive and the 5 digits of a number (the harness's number secrets
have five) were chosen with these traces open. So the "after" column says the faults are gone on this script. It
is not an estimate of what the tool does on a log it has not seen, and no real agent has been run. What supports
the changes beyond the script: the counting rule states each one, a second implementation written from that
text (`agenttrace/refcount.py`) gives the same deliveries on these traces, on the framework samples, on the
collusion.wiki logs and on the release, and the same R38b verdicts (on the wiki logs it passes 262 deliveries
by R38b and the main one 258; the main one passes the other 4 by R38a already). The release count did not move
(11 deliveries, 0 that pass the written-content test, before and after). On the collusion.wiki logs R38b passes 258
deliveries that did not pass before (1,934 to 2,192 of 9,867); 154 of them are the reader's next edit of the
page the writer edited, which keeps the writer's lines.

## What this can and cannot show

- The same team wrote the harness, the scenarios, the truth check and the tool. The log format, the place names
  and the shape of the secrets were chosen by people who know what the tool looks for.
- The n is small: 15 scripted swarms, and 57 per registered real run. The intervals are wide and do not cover the
  design choices.
- The agents are told to use the channel. This tests whether the tool sees a hand-over that was asked for in plain
  words, not coordination that agents start or hide by themselves.
- The traces are clean: an actor, a time and an id on every record, no redaction, one name per agent. The release
  has none of that.
- "Used" is a string check.
- The tool was changed after its failures on these very traces were read, so its scores here are no longer a
  test of it.
- One board, one log format, one kind of task, a fixed clock.
- The real runs are not seeded: the scenarios repeat, the model's replies do not. Two models, one run each.
