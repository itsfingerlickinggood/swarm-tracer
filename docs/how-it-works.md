# How it works

[Home](./) · [Getting started](getting-started.md) · [Evidence](evidence.md) · [Limits](limitations.md) · [Reference](reference.md) · [The counting rule, in full](counting-rule.md)

Swarm Tracer reads the logs a swarm of AI agents left behind and works out who could have read what someone else wrote. It runs one pipeline on any trace. Each stage records what it found and how sure it is, so every number in the app can be traced back to records.

## In one picture

```
  log files (JSONL, CSV, framework traces)
        |
        v
  1 Load      find id, text, actor, time ... in each record
  2 Date      use the record's time, or estimate it from timestamps in the code
  3 Identify  who did it: a token, a self-chosen name, or "anonymous run"
  4 Places    where something can be left for someone else (a dataset, a folder, a page)
        |
        v
  5 Deliveries   actor A WRITES to a place ... later actor B READS the same place
        |            = one delivery A -> B   (shown in "Who talked to whom")
        v
  6 Spread       the same code or token turning up under another actor
  7 Alarms       replay hour by hour: when could it have been flagged?
  8 Checks       score all of the above on data where the answer is known
```

## The counting rule in plain words

Agents in a swarm rarely log "I sent this to agent B". What the logs do show is code that writes to a place (uploads a file, commits to a dataset, posts to a page) and code that reads a place (downloads it, fetches the page). The tool counts a **delivery** when a place is written by one identity and later read by a different identity. It links the read to the latest earlier write by someone else.

A worked example. Three records touch one shared dataset, `notes`:

| Time | Record | Identity | What its code does | What the tool counts |
|---|---|---|---|---|
| 10:00 | R1 | token A | uploads a file to `notes` | a write by A |
| 10:20 | R2 | token B | downloads `notes` | **a delivery from A to B** (write R1, read R2) |
| 10:40 | R3 | token B | downloads `notes` again | nothing new: each write counts once per reader |
| 10:50 | R4 | token A | downloads `notes` | nothing: A is reading its own writing |

What the delivery R1 → R2 shows: what A wrote was there for B to read. What it does not show: that B read that file, or used it. The tool reports separately when the reader's own record or later output contains something distinctive from the write (the *written-content test*).

Two more things change the count:

- **A token is not an agent.** If tokens A and B are probably held by one agent (see the Agents tab), counting by estimated agent puts R1 → R2 *inside one agent*: one agent reading what it wrote under another token, not a message between two agents.
- **Retries and overwrites.** A reader running exactly the writer's program is one sender retrying, and on wiki-style pages an edit that keeps none of the previous editor's lines is an overwrite, not a delivery.

The rule as numbered statements, with the tests behind each one, is in [counting-rule.md](counting-rule.md). What the count gets right and wrong on real data is in [evidence.md](evidence.md).

## The pipeline, stage by stage

### 1. Load

Files are read field by field: ids, text, kind, parent, actor, time, tool and channel are found by name across common layouts, or given by hand. Framework traces (OpenTelemetry GenAI, LangSmith, Langfuse, AutoGen, CrewAI, OpenAI Agents SDK, MCP) are recognised by shape and mapped to the same fields. The Overview's read report says what was found in each file.

### 2. Date

A record's own time field is used when present. Otherwise, where the pack allows it, the unix timestamps agents wrote into their own code are fitted to file order with a monotone (isotonic) fit, one block of same-kind records at a time. A block is dated only if it has enough timestamps, they rise with file order (Spearman ρ), and the 90th-percentile fit error stays under 6 hours. Children inherit a parent's time. Estimated times carry a likely range from their block's fit error.

### 3. Identify

An actor field is used when present. Otherwise the identity is the token a record authenticates with (including a token stored in a variable and used later), else a self-chosen name the pack lists, else the token of its thread, else the record's own run ("anonymous run"). A token every agent shares, such as an evaluation key, is never an actor; the generic pack finds such keys automatically. **A token is not an agent**: the Agents tab proposes which identities are probably one agent, from counted evidence, with a confidence.

### 4. Places

A place is anywhere one actor can leave something for another: a dataset, a board folder, a webhook, a command file, a wiki page, a thread. Each mention of a place in code is judged a write if write code (an upload, a commit, a POST, a folder creation) is within 160 characters before or 260 after it, otherwise a read.

### 5. Messages

A delivery (the app and older pages call it a message) is a read of a place after an earlier write to it by a different actor, linked to the latest such write: a write then a later read. It shows the content was there to read, not that the reader used it; the tool reports separately how many deliveries pass a written-content test (the reader's record shares identifiers with the writer's, or the reader's later output holds a distinctive term the writer wrote), which is 0 of 11 on the Swarm Traces release. A record that the log cut in two inside a request is read as one record when the next record completes it. Three rules keep the count honest:

1. a reader running the same program as the writer (the same first 60 normalized words) is one sender retrying, not a message;
2. each write counts once per reader;
3. where every post replaces a whole page, an edit that keeps none of the lines the earlier editor added is an **overwrite**, not a message.

Messages agents logged to each other (handoffs, `to`/`recipient` fields) count directly, as the strongest evidence; only these are messages in the strict sense. Every delivery says what it rests on: logged directly, read in code, named the place, posted after it, or kept N of M lines. Places the redaction reduced to an owner's name may join several repositories; messages on them are flagged.

### 6. Spread

A program is identical code once ids, numbers and hashes are masked. A program run by two or more named actors spreads; the first run is its source. Reuse is a warning sign only when the program writes to a place, reads a place another actor wrote, or does something the pack calls harmful; the rest (a token check every agent runs, two agents fetching the same public file) is listed as routine. A token first seen as data inside a record and only later used to authenticate also spreads, as does a record that authenticates as one identity while holding another's token.

### 7. Alarms, context signs and the replay

Since v2.3.0 the main early-warning output is four simple alarms: the first new host after 12 hours, the first action the pack labels a search for secrets, the first hour with unusually many distinct actors, and the first hour with unusually many actions (mean plus three standard deviations of every earlier hour). None of them looks at who shares what. The replay also finds the first time each other sign fires: the first harmful action of each kind (single actor), and the signs of actors together (the first delivery between named actors, the first program reused, a group of 3, 5, 10, 20 actors linked by deliveries, the first two-way exchange, a carried token, a shared name). The last group is shown as context: it says who shares control, and it is not an early warning. For each alarm and sign the replay reports the share of dated harmful actions still to come. Harm is whatever the pack lists as harmful.

The four alarms were chosen after seeing that they fired earliest on one real incident. Their pre-registered forward test on simulated swarms failed, and on real traces with no attack they fire almost always; [early-warning.md](early-warning.md) has the tables.

### 8. Checks

`agenttrace evaluate` recomputes every sign under random time errors as large as the dating fit's own, compares the counting rules, and checks the estimated times against times the investigators published. The ground-truth mode scores message links on a simulated swarm whose true links are known. `agenttrace/failure_eval.py` and `python3 -m agenttrace.external_eval` score the tool against what four public datasets record (recipients, replies, failure labels, collusion labels); the results are in `reports/external/` and summarised in [validation.md](validation.md#measured-on-four-outside-datasets-v230).

The full method and results for the Hugging Face incident are in the [report](assets/Swarm_Tracer_report.pdf).
