# User guide

[Home](./) · [Getting started](getting-started.md) · [How it works](how-it-works.md) · [AI investigator](ai-investigator.md)

The app has three panes. The left pane has one tab per question. The right top is the **Inspector**: whatever you click is explained there. The right bottom is the **AI investigator**.

Two things work everywhere:

- **Chips.** Every actor (amber), place (purple) and record id (blue) is a chip. Hover it for a card with a small chart; click it to open it in the Inspector. The Inspector keeps a history (← back).
- **Terms.** Every dotted-underlined word has a plain definition on hover. **Glossary** in the top bar lists them all.

## Top bar

The dataset's name, span, dated share, named actors, places and messages. The search box finds actors, places and record ids, and can search all record text. **Live** follows a growing trace, **Case file** holds your pins and notes, **Glossary** explains terms, and **Load data** analyzes a new trace (it replaces the one loaded).

Links to any view can be shared: `#tab=early&hour=2026-07-11T06`, `#tab=network&rec=R0006587`, `#actor=…`, `#place=…`.

When the trace was read with a note (no record could be dated, times were set aside as stray, the order-only clock is on, ids repeat), the top bar starts with **N notes on how the trace was read**. Click it for the Overview, where the notes stand open at the top; the Timeline and the Forensics story show them too. With the order-only clock the Overview chart, the Timeline captions, the Inspector's time line and the exports say "position in the file", not a time, and every other tab and Forensics section, and the Inspector, has a line above it: "Order-only clock: no record in this trace carries a time. Every time, hour, wait and rate on this tab is a position in the file (one minute per record), not a real time." No tab says UTC beside a time of such a trace; what still says UTC there is a real time of this machine (when the file was loaded, when an item was pinned, when live mode saw an event). The clock times themselves are still drawn (2000-01-01 00:05 and so on): read them as places in the file. A trace that has times shows none of this.

When a note or the coverage mark is shown, the top bar puts them on a second line of its own, so the page is no wider than the window and the Count-by menu and **Load data** stay inside it (the bar is then about 10 px taller on a wide window and several lines tall on a phone). Measured at eight widths from 320 to 1280 px on two datasets, the demo swarm read with `chat.json` (a note) and run-3 world w-8d94 (the coverage mark): the two counts are shown whole from 360 px up, and at 320 px the second one is cut at the bar's edge (97% and 93% of it show).

**What another dataset resets.** The app tells "another dataset" by the load, not by the file's name: a second file called `trace.jsonl` is another dataset, and so is the same file read with another pack. When one is loaded, what you chose, opened or typed for the one before is gone: the Events filter, the filters of Trace, Spread, Agents and of the Forensics sections for credentials, dead drops, search and tracing, the command place opened in Forensics, the Timeline's zoom and hidden rows, the Network tab's time window, focus, hops and who is drawn, the Early flag replay position, the version picked in Forensics > Evolution, the pattern-break filter, the What-if counting rule, the item and pair picked in the Spread map and the coordination graph, the open conversation, the record open in the Inspector, the text in the search box, the scroll positions and every part of the address but the tab, the Forensics section and the width of the assistant pane. What is kept are the options that say how a view is drawn or ordered and show their state in their own control: such as sort orders and row choices, the Network colouring and its box that leaves out merged places, which kinds the Spread map lists and which kinds of evidence its graph draws, the replay speed, the counting unit, and the second dataset loaded in Compare.

A live trace that grows is the same dataset: every one of those choices is kept while it is refreshed. The Inspector keeps what it showed and adds **trace grew: read again** beside the item's name, since what it shows was read before the trace grew. A watched file that is replaced by another is another dataset.

Three things are kept under the file's name and not under the load, so a second, different file of the same name is shown them: the case file, the what-if decisions (rejected messages and signs) and your labels. The case drawer says so when a pinned record, actor or place is not in the dataset now loaded, and marks each such pin "not in the loaded dataset"; the what-if decisions and labels carry no such mark.

When part of the trace is likely read wrongly or not at all, the top bar also shows **poor: pack coverage (heuristic)** on every tab. It appears when a tenth or more of the records that hold a credential placeholder were left without a named actor (or were named through their thread by a credential that is not in their own text), or when a tenth or more of the records on the pack's places name or build an address the place pattern does not follow, or hold a write or a DELETE in a form the pack's write rule does not list. When it takes the address records to reach the tenth, which no rule of a pack changes, the mark reads **poor: reading of this trace (heuristic)** instead. Records that read a place and write it back are read as written and counted by the counting rule as a write only; they never raise the mark. Hover it for the counts; click it for the checks on the Overview. It is a heuristic count and the tenth is a judgement: every number in the app stays what the pack read, none is corrected. No mark does not mean the pack read everything: a form that neither the pack nor the checks know is not seen.

A unit in a link (`&unit=token` or `&unit=agent`) is applied once and then taken out of the address, so Back does not set it again over the unit you chose since. The app remembers the unit you chose in this browser.

## Overview

The incident brief from the public reports (only when a context file matches the dataset), the whole incident on one chart (activity by intent, the reports' phases, every warning sign, and the reports' times against the tool's estimates), short answers to the challenge's questions, the swarm by the numbers, what the swarm is made of, the most active actors, what the investigators reported, and, collapsed at the bottom, exactly how the data was read and dated.

With the mark in the top bar comes a banner above the chart, "The pack reads part of this trace poorly." or, when the pack's own rules are not what brings the count to a tenth, "The tool reads part of this trace poorly.", with the same counts, each with its cause, and a **Show the checks** button. The checks are in "How the data was read" under **Pack coverage**, for every dataset and at every level: one row per check with its count, what was counted, what it does to the numbers, the verb forms found and up to five example records (click one to inspect it). Records that hold a credential placeholder no identity rule matched, and that were named through their thread by the very credential in their own text, have a row of their own marked "not counted": their actor is that credential, so they do not raise the level. The row for records counted as a write of a place that a request before their first write reads is marked "beside the count" and has a sentence of its own above the table: the tool sees both requests, the counting rule keeps the write (R5), and these records do not raise the level at any share. Its button opens the What's missing tab at the card where the possible messages into such records are listed (not counted). What each check means for a pack is in [Packs](packs.md#checking-how-a-pack-reads-a-trace).

## Who talked to whom

Findings first (biggest hub, top broker, largest group, two-way pairs, fastest relay, evidence), then the graph of every message. *Named actors* shows identities; *Everyone* adds anonymous runs as hollow dots. A slider grows the network message by message. **Leave out places the redaction may have merged** removes messages on places that may join several repositories. Below: the matrix of every sender and receiver, a table of every actor, and the searchable list of every pair. Click an arrow, a cell or a pair to read the whole conversation, both directions, in time order, with the record each message was written and read in.

## Timeline

Activity per hour with turning points, warning signs and the reports' phases; drag across it to zoom. Swimlanes put one actor per row and draw every message from the writer's row to the reader's. The chronology lists every key moment in order, and every hour has a row.

## Channels

A place (channel) is anywhere one actor can leave something for another. Tiles summarize each kind of place, a map shows every place, a heat map shows the busiest places hour by hour, and charts show how long messages waited and how places were shared.

## Spread

Programs (identical code once ids and numbers are masked) that more than one named actor ran: what each does, who ran it first, who reused it and when. Adoption over time, an actor × program grid, and tokens that moved between identities (seen as data before being used, or carried by another identity). A token seen as data before its first use has not always moved: an agent's own code that keeps its credential in a variable the pack does not follow gives the same picture. The table's "sighting" column and the Forensics credential view say which kind each sighting looks like (a heuristic on the record's text and identity; [forensics.md](forensics.md#how-a-sighting-holds-the-token-a-heuristic)).

## Early flag

A replay of the incident, hour by hour. The line is the share of harmful actions still to come. Numbered dots are the four main alarms (new host, secrets search, distinct actors, volume) and the other signs (single actor, and actors together, which are context and not an early warning), filled once they have fired. The counters, the network as it stood, and a feed of what the tracer would have said update as you play. The alert rule (watch at the first harmful sign, alert once N kinds of coordination have shown) is computed in the page. Edit and save more rules under **Live → Rules**.

## Agents

A token is not an agent. This tab proposes identities that are probably one agent, each with its evidence (used in one thread, one carrying the other's token, a shared name, taking turns in time, the same programs) and the evidence against, a score and a confidence. Accept or reject each proposal; the estimate of how many agents there were updates. Roles (coordinator, relay, recruiter, worker, lone) come with the numbers behind them.

**Two credentials in one thread** (a card above the proposals, drawn only when it has something to list) is a heuristic. It lists pairs of credentials that are used inside one small thread and never inside one record. Both must be tokens the pack read from an identity pattern, so two agents of an ordinary multi-agent log that work in one trace are never listed, and with a pack that reads no token as data (no `info_patterns`) the card stays empty. The pairs are split by one more thing the trace holds:

- *Probably one agent under two credentials*: neither credential was seen as data in a record before its first use, other than in what the credential view reads as the credential's own code (itself a heuristic, see [Forensics](forensics.md)), and the score proposes the pair with no evidence against it. The agent changed its credential or holds both; the tool cannot say which. Each pair has its own Accept and Reject; there is no button that accepts all of them, and nothing is joined until you accept. The card says how many estimated agents there would be if every undecided pair were accepted; that count and the count beside it use the joins of the Count-by switch (high-confidence and accepted pairs, and the key-sweep rule), so they match the top bar.
- *Two credentials in one thread, not offered*: as above, but the score does not propose the pair or holds evidence against it. A pair marked "against: parallel" was active under both credentials at the same time; one agent that holds two credentials shows that, and so do two agents taking turns in one thread, and the tool cannot tell which. These pairs are listed without Accept and are not in the "if accepted" count. A pair that the score proposes with evidence against it still has its Accept in the proposals below, for when you know more than the trace shows; a pair the score does not propose has no button anywhere, though `POST /api/x/identity_decide` still takes it.
  When two parties taking turns are caught, and when not: only the overlap in time catches them. The records under each credential are read as sessions (records at most 30 minutes apart), and the pair is marked "against: parallel" when the two overlap for at least 10 minutes and for 30% of the shorter one's active time. So a chain of eight records A, B, A, B and so on, two minutes or ten minutes apart, is listed here without Accept. The same chain is offered above as probably one agent when the whole exchange is over in less than 10 minutes (the eight records 30 or 80 seconds apart), when each party's own records are more than 30 minutes apart (the eight records 20 minutes or 10 hours apart: every record is then a session of its own), and when the records carry no times or all carry one time. The order of the turns is not used. A gate on it (A, B, A in one thread) was tried and not built, because one agent that holds two credentials alternates them the same way: it would have taken the offer away from 3 of 3 right pairs of the bundled demo swarm, 3 of 3 of the benign sample and 82 of 84 of the 15 simulated swarms of the design, and from 0 of the 18 of staged run 3 (where the helper never switches back).
- *A credential used inside other actors' threads*: one credential was seen as data first (left on a board, in a reply, in another identity's record, or in a record the view cannot class) and was then used inside this actor's thread. It is listed per credential with the actors whose threads use it, and is not offered for joining: several agents may hold such a credential, and joining through it would fold them into one. "First" is judged for the whole trace and pair by pair: a credential that its owner used, that was then left on a board and later used inside a second actor's thread is listed here with the second actor (the card says the sighting came after its first use), while the pair with the owner, whose thread used it before the sighting, can still be offered above. The tool goes by the times of the records: a sighting stamped later than the use it led to is not read as earlier, and both pairs are then offered.

A pair is listed in none of the three when the tool cannot tell whether a sighting came before the first use, anywhere or inside the threads the pair shares (the trace has no times, or the sighting and that use carry the same time), or when one of the two credentials has a form the pack could not have read as data (the pack's `info_patterns` do not match it): the card then gives the number of such pairs in a line "Not listed". The Inspector's line for an actor says which of its pairs you accepted, which you rejected (those count as two agents) and which are undecided.

Scores, confidence labels, the order of the proposals and the estimate are unchanged; a proposal that is in the card carries a small "same thread" mark. What this rests on: the tool reads a thread (records chained by their parent field) as the work of one agent and cannot check that. It was checked only on staged and simulated traces, where a thread is one agent by construction; real threads can mix agents. A credential that reached an agent outside the trace, with nothing in the trace against the pair, looks like one agent under two credentials here. The measured counts are in [known issues](known-issues.md).

## Forensics

Deeper analyses in a side menu: trace any string, credential lifecycles, command and control, dead drops, search, program evolution, the stage ladder, lead–lag, anomalies, a story written from the data, what-if decisions, a reference comparison, chain of custody, SOC exports and the tool's measured accuracy. See [Forensics](forensics.md).

**Behaviour changes** (under "How agents behaved") lists actors that start doing something new: the first action with an intent a named actor, or a thread, had not shown in its earlier history (at least 3 earlier actions over at least 6 hours; buttons raise the floor). It is a heuristic for where to look, not a sign: new is not hostile, and the thresholds were chosen on one staged run.

## Compare

Load a second swarm, from a path or from the library of past incidents, and compare them measure by measure: size, dated share, groups, message speed, spread, which signs fired first and with how much harm still to come.

## Events

Every record, filtered by text, kind, intent, tag, actor or hour, with the filtered set drawn over time and broken down. Click a row to inspect it.

## What's missing

Each blind spot measured: its share of the data, which question it limits, what it could hide, and what would close it. The AI gap audit ranks them against the incident reports.

When the trace has records that read a place and write it back, a card at the bottom lists **possible messages into write-back records (not counted)**: the counting rule reads such a record as a write only, so the message into it is not counted. The list is a heuristic (the read is taken from the record's code; the tool does not see whether the request was sent or what it returned) and is in no message count, pair or chart. Do not add it to the message count. See [the counting rule](counting-rule.md#beside-the-count-possible-deliveries-into-write-back-records).

## The Inspector

- **Record:** what it is in plain words; its role in the swarm (sent or received a message, fired a warning sign, started or reused a program, carried a token, overwrite, harmful); the share of harm still to come at that moment and the stretch of the incident; its actor's activity; what it connects to; messages in and out as sentences; the same program elsewhere; and its text with the code that set each reading highlighted. Estimated times show their likely range.
- **Actor:** activity, what its actions do, signs it fired, who it sent to and heard from, places, programs, carried tokens, and whether it is probably the same agent as another.
- **Place:** activity, writers, readers, every message and every operation.

Each view can be pinned to the case file, and records can be labelled right or wrong to measure the patterns' precision.

## Case file

Pin records, actors, places and conversations, add notes, reorder them, copy links, and export a self-contained HTML (or JSON) dossier with the tool's facts for each pinned item.

## Live mode

**Live** watches a file or folder on this machine and re-analyzes it as it grows; new signs and alerts appear in a feed as they fire. To demonstrate on a recorded swarm, replay it into a growing file:

```bash
python3 -m agenttrace.tools.replay_feed redacted.jsonl /tmp/feed.jsonl --rate 2000
```

then start live mode on `/tmp/feed.jsonl`.

**Behaviour changes in the feed.** A record that becomes an entry of the behaviour-change list (Forensics, Behaviour changes) appears in the feed once, marked "heuristic", at severity info: new for its history, not shown to be hostile. It is not counted among the signs, raises no toast and no rule reads it. Entries already present at the first load get one summary line; a load with more than ten new entries lists ten and counts the rest.


**Main alarms in the feed.** Each of the four main alarms (new host, secrets search, distinct actors, volume) appears in the feed once, the first time it fires, marked "main alarm": with the record or the hour's actors it rests on, one line of evidence (the host and the record; the matched text; the hour's count against its line), and a line "How far to trust it". Two of the four (new host, volume) fired on honest work in every control world of the one staged run they were checked on, and the feed says so beside them. The count above the feed reads "(N signs, K main alarms, M alerts)".

A main alarm does not raise a toast; only alert rules do. To get a toast for an alarm, add a rule with the condition "a simple alarm has fired" and tick the alarms you want.

The alarms are computed again over all records at each analysis. An announced alarm can move to another hour or record, or be withdrawn; the feed then shows "Main alarm moved" or "Main alarm withdrawn", and the alarm's own entry says beforehand that this can happen and why. There are three causes: times that are estimated (the bundled demo swarm); for the distinct-actor alarm, also on a trace where every record carries its own time, a thread that shows its credential late and so names its earlier records too; and, on any trace with times, a record that arrives later with an earlier time (a log shipped late), which changes the hours before it. An entry names the first or the second where it applies, and otherwise the third: "it can still move or be withdrawn if a record arrives later with an earlier time". On the 20 worlds of one staged run, each record with its own time, no announced alarm moved (`docs/early-warning.md` 0f); that is a count, not a promise. An hourly alarm can be announced before its hour has ended in the data; its entry says the count can still grow. An alert that an alarm set off moves and goes with it: the feed shows "Alert moved" or "Alert withdrawn", a quiet line without a toast. An alert built on warning signs can move or be withdrawn the same way, since the signs are computed again at each analysis; its entry says so in a line of its own ("What this alert rests on is computed again over all records at each analysis ..."). When the watched file is replaced by another or cut short, the feed says so and starts again: everything in the new file is shown as a first load, nothing of the old file is reported as moved or withdrawn, and a pack that live mode had chosen itself is chosen again from the new file (a pack you picked stays). A file that only grows is never taken for another one, also when each update is written to a temporary file and moved into place (`rsync` without `--inplace`, an editor's save): the new file starts with everything read so far, so its new lines are announced as new and can raise a toast. A CSV or another file that is read whole on each change is taken for another trace when no record of the previous load is left, or when most of a sample of its records read differently under the same ids and are not found elsewhere in the file. A file without record ids whose rows change position (a rolling window of the last rows, an export with the newest row first) is therefore the same trace; its "moved" and "withdrawn" lines then compare positions in the file, not records. A watched `.json` file may be one document over several lines, with or without a newline at its end. Under the order-only clock a main-alarm line shows no time and says that the hours are counts of records; a sign or alert line shows its time as "at file position ... (not a time)", and so does the rule list ("fires at file position ...").

**What a rule rests on.** Under each alert rule the drawer says what its conditions rest on, for example that the default "first single-actor harmful sign" rule fires on the first action the pack labels harmful, whatever it is, and how many of the loaded actions carry such a label. Alerts in the feed carry the same line.

**The quiet set.** "use the quiet set" replaces the saved rules with three rules: a first secrets search, one identity holding another's credential, and both together. It is opt-in and it is not a better detector: it was chosen after one staged run, where it stayed silent on honest board work and fired on records a script wrote from one template, and it does not fire on the bundled demo swarm (a simulated attack). The default rules are kept as they are so that their published figures stay comparable; "restore the defaults" brings them back, also when `SWARM_TRACER_RULES_PRESET` names the quiet set (the default rules are then saved as your rules; the line above the rules says which set is in force and why).
