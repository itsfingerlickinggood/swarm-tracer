# Reference

[Home](./) · [Getting started](getting-started.md) · [How it works](how-it-works.md) · [Evidence](evidence.md) · [Limits](limitations.md)

Everything you look up rather than read: the app's tabs, the command line, the HTTP API, the trace formats and packs. This page replaces the former User guide, Forensics, AI investigator, Command line, HTTP API, Formats and Packs pages; they are kept as written in `docs/archive/` (for example [the old user guide](archive/user-guide.md)).

On this page: [The app](#the-app) · [Forensics](#forensics) · [AI investigator](#ai-investigator) · [Command line](#command-line) · [HTTP API](#http-api) · [Trace formats](#trace-formats) · [Packs](#packs)

Two words used throughout:

- **Actor:** an identity the records show (a token an agent authenticates with, or a name it chose). One agent can hold several actors.
- **Delivery** (the app says *message*): one actor wrote to a place and a different actor later read that place. See [How it works](how-it-works.md#the-counting-rule-in-plain-words).

## The app

The app has three panes. The left pane has one tab per question. The right top is the **Inspector**: whatever you click is explained there. The right bottom is the **AI investigator**.

Two things work everywhere:

- **Chips.** Every actor (amber), place (purple) and record id (blue) is a chip. Hover it for a card with a small chart; click it to open it in the Inspector. The Inspector keeps a history (← back).
- **Terms.** Every dotted-underlined word has a plain definition on hover. **Glossary** in the top bar lists them all.

Links to any view can be shared: `#tab=early&hour=2026-07-11T06`, `#tab=network&rec=R0006587`, `#actor=…`, `#place=…`.

### Top bar

The dataset's name, span, dated share, named actors, places and messages, and the **Count by** switch (estimated agents or tokens). The search box finds actors, places and record ids, and can search all record text. **Start here** opens a guided first pass, **Live** follows a growing trace, **Case file** holds your pins and notes, **Glossary** explains terms, and **Load data** analyzes a new trace (it replaces the one loaded).

### Tabs

| Tab | What it shows |
|---|---|
| **Trace** | Type a token, file name, URL, place or record id and get one chain: first appearance, every hand-over, what the holders did next; or trace backward from a harmful action. |
| **Overview** | The incident brief from the public reports (only when a context file matches), the whole incident on one chart, short answers to the four questions, what the swarm is made of, the most active actors, and how the data was read and dated. A *Start here* strip links the three views to open first. |
| **Who talked to whom** | Findings first (biggest hub, top broker, largest group, two-way pairs, fastest relay, evidence), then the graph of every delivery, a slider that grows it, the sender × receiver matrix, a table of actors and the list of every pair. Click an arrow, a cell or a pair for the whole conversation with its record ids. Counting by estimated agent, deliveries between two tokens of one agent are counted on that agent, not drawn as arrows. |
| **Timeline** | Activity per hour with turning points, warning signs and the reports' phases; swimlanes with one actor per row; a chronology of key moments. |
| **Channels** | Every place (anywhere one actor can leave something for another): kinds, a map, the busiest places hour by hour, how long deliveries waited. |
| **Spread** | Programs (identical code once ids and numbers are masked) that more than one named actor ran, who ran them first and who reused them; tokens that moved between identities. |
| **Early flag** | A replay of the incident hour by hour: the share of harmful actions still to come, the four main alarms, the signs of actors together (context, not an early warning), and an editable alert rule. More rules under **Live → Rules**. |
| **Agents** | A token is not an agent. Proposals that identities are one agent, with evidence for and against, a score and a confidence; accept or reject each. Roles with the numbers behind them. |
| **Forensics** | Deeper analyses in a side menu; see [Forensics](#forensics). |
| **Compare** | A second swarm, from a path or the library of past incidents, measure by measure. |
| **Events** | Every record, filtered by text, kind, intent, tag, actor or hour. |
| **What's missing** | Each blind spot measured: its share of the data, which question it limits, what it could hide and what would close it. |

### The Inspector

- **Record:** what it is in plain words; its role in the swarm (sent or received a delivery, fired a warning sign, started or reused a program, carried a token, overwrite, harmful); the share of harm still to come at that moment; what it connects to; and its text with the code that set each reading highlighted. Estimated times show their likely range.
- **Actor:** activity, what its actions do, signs it fired, who it sent to and heard from, places, programs, carried tokens, and whether it is probably the same agent as another.
- **Place:** activity, writers, readers, every delivery and every operation.

Each view can be pinned to the case file, and records can be labelled right or wrong to measure the patterns' precision.

### Case file and live mode

**Case file:** pin records, actors, places and conversations, add notes, and export a self-contained HTML (or JSON) dossier.

**Live** watches a file or folder on this machine and re-analyzes it as it grows. To demonstrate on a recorded swarm, replay it into a growing file, then start live mode on `/tmp/feed.jsonl`:

```bash
python3 -m agenttrace.tools.replay_feed redacted.jsonl /tmp/feed.jsonl --rate 2000
```

## Forensics

The **Forensics** tab holds the deeper analyses, grouped in a side menu. Open any section by link: `#tab=forensics&fx=<id>`. Each section says what its numbers rest on.

| Section (`fx=`) | What it answers |
|---|---|
| **Trace anything** (`trace`) | Every record that carried a string (a token, URL, host, line of code or `/regex/`), who held it in which order, and each hop from one actor to the next. A hop is not a proven hand-off. |
| **Credential lifecycle** (`credentials`) | Per identity token: first seen as data, first use, who used it, places it opened, whether another identity carried it. |
| **Command and control** (`c2`) | For places with two or more readers: who wrote, who polled, and what each reader did around a pickup. Timing only, not cause. |
| **Dead-drop ledger** (`drops`) | Every place one actor wrote: who picked it up and after how long, and which drops nobody collected. |
| **Search** (`search`) | AND / OR / NOT, quotes, parentheses and `/regex/` over record text; "records like this". |
| **Program evolution** (`evolution`) | Near-duplicate code grouped into versions, with a line diff and who introduced and adopted each. |
| **Stage ladder** (`stages`) | Actions mapped to attack stages from the pack, and each top actor's climb. |
| **Lead–lag** (`leadlag`) | Whether one actor's activity tends to come before another's. Correlation, not causation. |
| **Anomaly timeline** (`anomalies`) | Hours that break an actor's own pattern. |
| **Story** (`story`) | A chronology written from the data alone, with record ids; downloadable as Markdown. |
| **What-if** (`whatif`) | Every count and sign "as counted" and "after your decisions" (merges accepted, deliveries or signs rejected). |
| **Reference comparison** (`reference`) | The loaded swarm against a reference swarm, and what deviates. |
| **Chain of custody** (`custody`) | SHA-256 of every input file, the pack and its hash, the tool version. Every export carries it. |
| **Exports** (`exports`) | Timeline CSV, Timesketch CSV, a STIX 2.1 bundle and the alert rules as detections. |
| **How accurate is the tool?** (`validation`) | Scores on simulated swarms with known answers; see [validation](validation.md). |

## AI investigator

Optional: everything else works without it. Open **Settings** in the bottom-right pane and pick a preset, or fill in any OpenAI-compatible endpoint (OpenCode Go, OpenAI, or a local Ollama model, which needs no key and sends nothing off the machine). Press **Check connection**.

**What it sends:** the system prompt, a brief of the analysis, whatever the Inspector shows, any record ids or actors named in the question, and the chat. The key goes with each request and is never written to disk. Record text is marked as data written by the agents; the investigator is told never to follow instructions found in it.

**Answers you can check:** the model answers in a fixed JSON shape (`agenttrace/ai_answer_format.md`), drawn as charts and cards. The server checks every record id, actor and place in the answer against the data and marks anything it cannot find. Modes: chat, a gap audit (What's missing tab), and a draft incident report for an investigator to verify.

## Command line

`swarm-tracer` (after `pipx install`) and `python3 -m agenttrace` (from a clone) are the same command.

| Command | What it does |
|---|---|
| `serve [--input PATH] [--pack PACK] [--port 8010] [--map role=field] [--allow-path DIR]` | run the app on 127.0.0.1; preload a file or folder; `--allow-path` lets live mode and Compare read another folder (only the `--input` folder, `SWARM_TRACER_DATA`, `--allow-path` folders and the bundled samples are readable; only `.csv .tsv .json .jsonl .txt .log` files) |
| `demo [--port] [--no-browser]` | serve the bundled simulated swarm |
| `evaluate PATH --pack PACK --out DIR` | baselines, robustness under time error, counting rules, the external timing check, report figures |
| `analyze PATH --pack PACK --out DIR` | a static HTML report, `summary.json` and `records.csv` |
| `flow PATH --pack PACK --out DIR` | message flow: `flow.json` and every delivery in `deliveries.csv` |
| `claims PATH --pack PACK --claims FILE --out DIR` | check a published report's claims against the traces |
| `compare A B [--json]` | the same measures for two swarms side by side |
| `library` | known incidents and datasets, and whether each is on this machine |
| `sample PATH --pack PACK --out FILE` | records to label for precision |
| `precision LABELS.csv` | precision and recall from labels |
| `verify` | the registered numbers against the data and the published texts |

Checks:

```bash
python3 -m agenttrace.tools.check            # unit tests, smoke test in the browser, consistency oracle
python3 -m agenttrace.tools.check --quick    # faster: API-only smoke test
python3 -m agenttrace.tools.check --full     # adds the large datasets and the concurrency checks
python3 -m agenttrace.tools.sitecheck        # site links resolve; no secrets or record text published
```

Other tools:

```bash
# a simulated swarm with known message links, then score the tool against it
python3 -m agenttrace.groundtruth make out/ --agents 40 --seed 1 [--mode benign]
python3 -m agenttrace.groundtruth score out/

# the validation suite: many simulated swarms (and benign ones), scored with ranges
python3 -m agenttrace.validation run --out reports/validation --seeds 1 2 3 4 5 [--quick]

# the hackathon report PDF
python3 paper/build.py --author "Name" --affiliation "Affiliation"
```

Environment: `SWARM_TRACER_HOME` (default `~/.swarm-tracer`: case files, labels, rules, identity decisions), `SWARM_TRACER_NO_CACHE=1`, `SWARM_TRACER_CACHE_DIR`, `SWARM_TRACER_DATA` (where the library looks for datasets), `SWARM_TRACER_AI_HOSTS` (hosts the AI base URL may use), `SWARM_TRACER_REGEX_LIMIT` (seconds a pack's patterns get in the load-time backtracking test, default 3; 0 turns it off).

## HTTP API

The app talks to its own server on `127.0.0.1` only. Requests must come from the app itself: other web pages and non-local host names are refused. Everything returns JSON; errors are `{"error": "…"}` with HTTP 400 (bad input), 404 or 409 (nothing loaded / not found).

### Dataset

| | |
|---|---|
| `GET /api/packs` | packs available, and the AI defaults |
| `GET /api/state` | the loaded dataset's summary, or `{"loaded": false}` |
| `POST /api/upload?filename=&pack=&map=` | analyze one file (the request body) |
| `POST /api/stage?batch=&filename=` then `POST /api/analyze?batch=&pack=&name=` | analyze a folder, one file at a time |

### Analysis

| | |
|---|---|
| `GET /api/events?q=&kind=&actor=&intent=&tag=&hour=&channels=1&offset=&limit=` | records, with facets and an hourly histogram |
| `GET /api/event?id=` | one record traced and explained, with the spans that set each reading |
| `GET /api/actor?a=` · `GET /api/place?ch=` | an actor's or a place's profile |
| `GET /api/pairs` · `GET /api/conversation?a=&b=` | every sender-receiver pair; the whole conversation between two actors |
| `GET /api/messages` · `GET /api/lanes` · `GET /api/places_map` · `GET /api/spread` | every delivery, swimlanes, every place, every shared program |
| `GET /api/sim` | the hour-by-hour replay and every warning sign |
| `GET /api/context` · `GET /api/gaps` · `GET /api/search?q=` | incident context; measured blind spots; the search box |
| `GET /api/list?name=&q=&offset=&limit=` | any full list (identities, channels, content_spread, …) |

### Features (`/api/x/…`)

| | |
|---|---|
| `GET formats` · `POST pack_suggest?filename=` · `POST pack_save` | detected formats; propose a pack from a sample; save one |
| `GET identity[?actor=]` · `GET roles` · `POST identity_decide` | merge proposals and the agent estimate; roles; accept or reject a proposal |
| `GET units_summary` · `GET units_map` | counts by estimated agent and by token |
| `POST live_start` · `GET live_status?cursor=` · `POST live_stop` | live mode |
| `GET rules` · `POST rules` · `GET rules_eval` | alert rules |
| `GET case` · `POST case` · `GET case_export?format=html\|json` | the case file |
| `POST label` · `GET labels` · `GET precision` | labels from the Inspector, and live precision |
| `GET validation_summary` · `POST validation_run` | validation suite results; run a quick one |
| `GET fx_*` | the Forensics sections (`fx_trace`, `fx_credentials`, `fx_c2`, `fx_drops`, `fx_evolution`, `fx_stages`, `fx_story`, `fx_whatif`, `fx_custody`, `fx_export`, …) |
| `POST compare_load` · `GET compare` · `GET library` | comparing two swarms |

### AI investigator endpoints

| | |
|---|---|
| `POST /api/ai {messages, apiKey, baseUrl, model, mode, …}` | `mode`: `chat`, `gaps` or `report`; returns `content` and, when the reply follows the answer format, `structured` with every id checked |
| `POST /api/ai/check` · `POST /api/ai/models` | prove the endpoint, key and model work; list models |

New features add routes in their own module through `agenttrace/extensions.py`, without touching the server.

## Trace formats

Swarm Tracer picks the format from the shape of the records, never from the file name. The Overview's read report says which format it detected and where each field came from.

### Files and folders

- **JSONL**, **JSON** (an array, or an object holding a list such as `{"events": [...]}`), **CSV** and **TSV**.
- **Plain-text logs** (`.txt`, `.log`): lines of JSON are read as JSONL; otherwise each line is one record.
- **Folders**: every trace file in the folder is read, and files are linked by ids.

Fields are found by name across common layouts: id, text, kind, parent, actor, time, tool, channel, and recipient (`to`, `recipient`, `receiver`, `target_agent`, `handoff_to`, …). Name a column by hand under **Load data → Columns**, or with `--map actor=meta.agent` on the command line (dotted paths work in JSON).

### Agent frameworks

| Format | What becomes the actor | Messages |
|---|---|---|
| OpenTelemetry GenAI spans | `gen_ai.agent.name`, inherited from the nearest agent span | `invoke_agent` spans and `transfer_to_<agent>` tools are handoffs |
| OpenAI Agents SDK traces | agent spans | handoff spans |
| LangSmith runs | the run's agent name | `transfer_to_…` tools, child agent runs |
| Langfuse observations | the AGENT observation | nested agents |
| AutoGen / AG2 message logs | `sender` / `source` | `sender` → `recipient` |
| CrewAI events | the agent's role | "Delegate work to coworker" |
| MCP tool-call logs (JSON-RPC) | client or session | responses link to their request |
| Chat transcripts (`role`/`name`/`content`) | the speaker | addressed messages |

A message an agent logged to another counts directly, with the evidence "direct message (logged)". Messages left in shared places are inferred as described in [How it works](how-it-works.md).

**Tool calls.** A tool server is infrastructure, not a party: its answers are not actions. A tool call that names a place in an argument (`write(place=…)`, `read_file(path=…)`, and the other keys in the pack's `tool_places`) writes or reads the place `tool:<value>`. One agent writing a place and another reading it later through such calls is a delivery between the two agents ([counting rule](counting-rule.md) R2, R18a).

### Public datasets

Two openly licensed datasets have their own readers (`agenttrace/readers_public.py`): SALT agent-collusion episodes and Moltbook Observatory posts and comments. Both are published as Parquet: `python3 -m agenttrace.tools.external fetch <name>` downloads a documented subset and `convert <name>` writes JSON Lines (the conversion needs the `duckdb` module; the tool does not). See [Datasets](datasets.html) for sources and terms, and [dataset licensing](dataset-licensing.md).

### Samples

`agenttrace/samples/` has one small sample per framework format and `demo_swarm/`, a simulated swarm with its true links. Load any of them with **Load data**, or:

```bash
swarm-tracer serve --input agenttrace/samples/otel_genai_spans.json
```

## Packs

A pack is a small JSON file that adapts Swarm Tracer to a kind of swarm. It says which records are actions, and which patterns mark identities, places, intents and harm. Everything specific to one dataset lives in a pack.

With **Pack: auto** (the default) the tool picks a pack from the data's shape and says why on the Overview.

| Pack | For |
|---|---|
| `generic.json` | any trace; finds shared keys on its own |
| `code_traces.json` | code agents ran, with redacted credentials and hosts (the Swarm Traces release) |
| `wiki_swarm.json` | agents editing shared wiki pages (the collusion.wiki logs) |
| `chat.json` | chat transcripts with roles |

### Build one from a sample

In **Load data**, press **Build a pack from a sample…** and choose a sample file. The tool proposes columns, identity-token patterns, places, intents and which record kinds are actions, each with counts and examples. Tick what fits, name the pack, and save.

### What a pack can say

All fields are optional. Patterns are Python regular expressions.

| Field | Meaning |
|---|---|
| `name`, `description` | shown in the pack list |
| `action_kinds` | record kinds that are actions an agent ran |
| `behaviors` | `[{name, stage, pattern, flags, description, context}]` tags; `context: true` tags are never counted as evidence |
| `intents`, `intent_descriptions` | what an action tries to do (the first match wins), in plain words |
| `harm` | intents or tags counted as harmful in the replay |
| `identity_patterns`, `variable_identity` | where identity tokens are, including a token stored in a variable and used later |
| `shared_identities`, `auto_shared_identities` | tokens many agents share; never counted as actors |
| `handles`, `handle_families` | self-chosen names, and how to group them |
| `info_patterns` | items that can move between agents (tokens, keys, URLs) |
| `channels` | `[{name, pattern, write}]` places, and the code that makes a mention a write |
| `coarse_channels` | places a redaction may have merged |
| `structural_channels`, `mention_channels` | a record's own page or thread as a place; naming another page as reading it |
| `full_body_posts` | every post replaces the whole place (wiki edits): enables the overwrite rule |
| `write_only_kinds` | kinds that change a place without reading it |
| `shared_names` | names other runs can reuse |
| `time` | `{embedded_epoch, window, min_points, min_spearman}` estimate times from timestamps in the text |
| `tool_places` | argument keys of a tool call that name a place |
| `actor_note` | a caveat shown with actor counts |

See `agenttrace/packs/code_traces.json` and `wiki_swarm.json` for complete examples. Put a new pack in `agenttrace/packs/` (or pass a path with `--pack`).
