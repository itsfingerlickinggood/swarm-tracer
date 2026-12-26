# Command line

[Home](./) · [Getting started](getting-started.md)

`swarm-tracer` (after `pipx install`) and `python3 -m agenttrace` (from a clone) are the same command.

| Command | What it does |
|---|---|
| `serve [--input PATH] [--pack PACK] [--port 8010] [--map role=field] [--allow-path DIR]` | run the app on 127.0.0.1; preload a file or folder; `--allow-path` lets live mode and Compare read another folder (only the `--input` folder, `SWARM_TRACER_DATA`, `--allow-path` folders and the bundled samples are readable, not the current folder; only `.csv .tsv .json .jsonl .txt .log` files) |
| `demo [--port] [--no-browser]` | serve the bundled simulated swarm |
| `routes [TEXT] [--json] [--markdown] [--update-docs [FILE]]` | list every HTTP route of the app with its parameters and row limits, with no server running; TEXT narrows the list; a running server gives the same at `/api/routes` ([HTTP API](api.md)). `--update-docs` rewrites the generated tables of `docs/api.md` |
| `evaluate PATH --pack PACK --out DIR` | baselines, robustness under time error, counting rules, the external timing check, report figures |
| `analyze PATH --pack PACK --out DIR` | a static HTML report, `summary.json` and `records.csv` |
| `flow PATH --pack PACK --out DIR` | message flow: `flow.json` and every message in `deliveries.csv` (its `time_source` column says `order_clock` when the times are positions in the file, not times); and `possible_write_back.csv`: possible deliveries into records that read a place and write it back, a heuristic list that is not counted and never part of `deliveries.csv` (its first column says so; [the counting rule, W1 to W6](counting-rule.md#beside-the-count-possible-deliveries-into-write-back-records)) |
| `claims PATH --pack PACK --claims FILE --out DIR` | check a published report's claims against the traces |
| `compare A B [--json]` | the same measures for two swarms side by side, and what differs |
| `library` | known incidents and datasets, and whether each is on this machine |
| `sample PATH --pack PACK --out FILE` | records to label for precision |
| `precision LABELS.csv` | precision and recall from labels |

Checks (run before every push; there is no CI service):

```bash
python3 -m agenttrace.tools.check            # unit tests, smoke test in the browser, consistency oracle
python3 -m agenttrace.tools.check --quick    # faster: API-only smoke test
python3 -m agenttrace.tools.check --full     # adds the large datasets and the concurrency checks
python3 -m agenttrace.tools.smoke --datasets demo samples odd
python3 -m agenttrace.tools.oracle --url http://127.0.0.1:8010
```

Other tools:

```bash
# a simulated swarm with known message links, then score the tool against it
python3 -m agenttrace.groundtruth make out/ --agents 40 --seed 1 [--mode benign] [--mention-share 0.3] [--own-writes 0.5]
python3 -m agenttrace.groundtruth score out/

# the validation suite: many simulated swarms (and benign ones), scored with ranges
python3 -m agenttrace.validation run --out reports/validation --seeds 1 2 3 4 5 [--quick]

# replay a recorded trace into a growing file, to try live mode
python3 -m agenttrace.tools.replay_feed redacted.jsonl /tmp/feed.jsonl --rate 2000

# the hackathon report PDF (recapture the app figures from a running app with --capture URL)
python3 paper/build.py --author "Name" --affiliation "Affiliation"
```

Environment: `SWARM_TRACER_HOME` (default `~/.swarm-tracer`: case files, labels, rules, identity decisions), `SWARM_TRACER_NO_CACHE=1` (no disk cache), `SWARM_TRACER_CACHE_DIR`, `SWARM_TRACER_DATA` (where the library looks for datasets, and a folder live mode and Compare may read), `SWARM_TRACER_AI_HOSTS` (comma list: the AI base URL host must be one of these, the default provider or this machine; https is required except for localhost), `SWARM_TRACER_REGEX_LIMIT` (seconds a pack's patterns get in the load-time backtracking test, default 3; 0 turns it off).

`SWARM_TRACER_UPLOAD_IDLE` (whole seconds, default 120, from 0 to 86,400; a larger value is read as 86,400, 0 or a negative value waits for ever, and a value that is not a number is read as 120): how long the server waits for the next byte of a request body before it gives the request up. It covers an upload and a staged file (400 "the upload stalled: no data arrived for N s, so it was given up"), the JSON body of any other POST (400 "the request body stalled") and a body declared larger than the upload limit, which the server reads and drops before it answers 413: when such a sender goes silent the 413 is sent after the idle limit and its upload folder is removed. It is an idle limit, not a limit on the whole upload: a large file that keeps arriving is not cut off, and neither is a sender that sends one byte now and then. An upload is received before the load lock is taken, so a slow or stalled sender holds only its own connection; other loads go on meanwhile, and live mode cannot be started until the body has arrived or been given up.

`SWARM_TRACER_MAX_RECEIVING` (default 4, from 1 to 64): how many request bodies of `/api/upload` and `/api/stage` together the server receives at once. One more is refused with 409 and nothing of it is stored: "4 uploads are still arriving, and this server receives at most 4 at once (SWARM_TRACER_MAX_RECEIVING). Nothing of this one was stored. Send it again when one of them has ended; ...". The server reads the refused body and drops it before it answers, so that the sender gets the sentence and not a broken connection; a refused sender that goes silent is answered after the idle limit. So the bodies being received never take more disk than this number times the upload limit (`SWARM_TRACER_MAX_UPLOAD`, in bytes, default 2 GB). The cap is on bodies in flight: staged batches that were received and not yet analyzed are not counted by it. A slow sender holds its place for as long as it keeps sending: the idle limit is on silence, so four senders of one byte every few seconds keep every other upload and staged file refused (409) until they end or fall silent for the idle limit. Measured once, with four senders of one byte every 2 s and the idle limit set to 3 s: 5 of 5 small files sent over 12 s were refused, and the next one was accepted once the four had stopped. Only programs on this machine can do that (a page of another site is refused with 403).

An upload sent while an analysis runs is refused with 409 "An analysis is already running." The server reads and drops its body before it answers, as it does for the cap, so the sender of a large file gets the sentence and not a broken connection; nothing of it is stored.

**Stopping the server.** Ctrl-C and a plain `kill` (SIGTERM) both end the server in order: the folder it keeps uploads and staged batches in (`swarmtracer-*` in the temp directory) is removed, and after `kill` the exit status is 143, also when the signal arrives while the server is still analysing its `--input` file. A program that started the server and reads the raw status sees 143 (Python's `subprocess` gave -15 before the server caught the signal). `kill -9` cannot be caught: that folder stays until a later start finds it a day old.

**The wide pack.** `--pack code_traces_wide` (or `code_traces_wide.json`) reads a code trace with the opt-in copy of `code_traces.json` described in [packs.md](packs.md#the-wide-pack-for-code-traces): more forms of a board write, a DELETE counted as a write, and a credential followed through a variable. `--pack auto` never picks it, and no published number was computed with it.

**An empty input.** With `--pack auto` (the default), `analyze`, `flow`, `sample` and `claims` read an input with no records with `generic.json` and say so on stderr ("pack: generic.json (the input has no records, so there is nothing to pick a pack from: the general pack is used)"). They exit 0 and write the same outputs as with `--pack generic.json`: every count is 0. `evaluate` still refuses an input with no records ("the file has no records"), and so does the app: `serve --input` and an upload answer "the file has no records", because the app has nothing to show for one. The command line and the app differ here on purpose.

**The order-only clock in exports.** With `--order-clock` (or `SWARM_TRACER_ORDER_CLOCK=1`) on a trace with no times, every time the tool writes is a position in the file. `records.csv` and `deliveries.csv` say `order_clock` in their `time_source` column. So do the app's exports: the timeline CSV (`time_source` is `order_clock`, and its `#` header has a line starting "TIMES ARE NOT REAL."), the Timesketch CSV (`timestamp_desc` reads "Position in the file (order-only clock, not a real time)"), the STIX note (the same line in its text), the detections file (its `custody` object carries `order_clock: true` and the sentence as `time_note`), the case file (a block "How this trace was read" above the key numbers, "position in the file" in place of "time (UTC)", key numbers named "records placed by file order (none carries a time)" and "span (positions in the file, not times)", and no "UTC" beside a pinned record's or actor's time), the Markdown story (its sentences speak of positions in the file and of stretches of 60 records, not of dated actions, UTC, hours or waits), the dead-drop ledger `dead_drops.csv` (a last column `time_source` that says `order_clock` on every line; the reply of `/api/x/fx_drops_csv` carries `order_clock` and `note`) and the Events tab's CSV (its time column is headed `position_in_file_not_a_time` in place of `time_utc`, with the same `time_source` column). `/api/event` answers `time_source: "order_clock"` for every record, and `/api/x/time_range` answers `source: "order_clock"`. The HTML page `analyze` writes has the banner "Times in this report are not real." and gives its span as "(positions in the file, not times)". The Network tab's picture says "from position ... in the file (order-only clock, not real times)" in its caption when a time window is set. Not marked in the reply itself: the JSON of the other `/api` routes, which carries the invented times as they are when a script saves it; `/api/state` says `summary.order_clock: true` for all of them. A trace that has times gets none of this: its exports are byte for byte what they were.

**Pack coverage.** `analyze` and `flow` also count the action records that are likely read wrongly or not at all (`agenttrace/coverage.py`; pack coverage, not test coverage) and write the report as a `coverage` object into `summary.json` and `flow.json`: a level (`poor`, `some`, `none_found`, `not_checked`), two groups (records that hold a credential placeholder, records on the pack's places), six checks with their counts and up to five example ids each, a `headline` and a `note` when the level is `poor`, and a `beside_note` on the records that read a place and write it back (the sixth check: read as written, counted as a write only by rule R5, never part of the level). It is a heuristic count over the text of each record, made after the analysis: it changes no operation, actor or delivery, and no count is corrected for it. When the level is `poor` (a tenth or more of either group; the tenth is a judgement, not a calibrated value) the command prints one `note:` line on stderr, after everything else it prints, and the HTML page shows a box. Both start with the report's headline: "The pack reads part of this trace poorly." when the checks a rule of the pack can change reach the tenth by themselves, otherwise "The tool reads part of this trace poorly." At any other level stderr and the page are as they were. The line `flow` prints for the write-back list is also printed after its JSON and its `page:` line. stdout, `deliveries.csv`, `records.csv` and `possible_write_back.csv` are never changed by it. The checks and what each one counts are in [Packs](packs.md#checking-how-a-pack-reads-a-trace); the app shows the same report on the Overview and serves the full record lists at `/api/x/coverage`.

## Alarms: what they rest on, rule sets, the streaming monitor

```bash
# the four main alarms of one trace, then what each fired alarm rests on and how far to trust it
python3 -m agenttrace.earlywarn alarms TRACE [--pack PACK] [--json out.json]

# the same alarms read record by record, with bounded memory
python3 -m agenttrace.online run TRACE [--pack PACK] [--compare] [--json out.json]
```

`earlywarn alarms` prints every line it printed before, in the same place, and after its last line a block "What each alarm rests on, and how far to trust it": for each alarm that fired, a `rests on:` line (the host, record and actor; the matched text; or the hour's count against its line) and a `trust:` line (the headline of a fixed note; the counts in the notes are from one staged run, see `docs/early-warning.md` 0f). For the distinct-actor alarm a `without hindsight:` line follows when naming each actor only from the record that first shows its credential gives another result. The JSON rows gain `evidence`, `detail`, `trust` and, on the distinct-actor row, `as_known`. `earlywarn run` prints the same block after all its other output. A script should read the `--json` file, not the printed lines; a script that does read printed lines by position finds every earlier line where it was.

With the order-only clock (`SWARM_TRACER_ORDER_CLOCK=1` on a trace with no times) `earlywarn alarms` and `earlywarn run` print the same lines as before on standard output, and those lines give positions in the file as times ("2000-01-01 02:05 UTC, hour 2.08", "% of timed harm still to come"): nothing on standard output marks them. The mark is one `note:` line on standard error ("No record in this trace carries a time, so the order-only clock is on ...") and two keys in the JSON (`--json` of `alarms`, `earlywarn.json` of `run`): `order_clock: true` and `order_clock_note`. `/api/x/earlywarn_main` carries the same two keys. A trace with times gets neither the line nor the keys.

`online run` prints one more line, after all its other lines (also after the `--compare` table), when the monitor stopped taking a thread's token votes for its signs: at which record, and whether the distinct-actor alarm was still open then. The stop does not reach the behaviour-change entries, which go on naming a record by its thread's votes.

`online run --changes` also prints the behaviour-change entries, one line each, marked `heuristic`: the first action with an intent label its actor's history, or its thread's, had not shown (at least 3 earlier actions over at least 6 hours). They are not signs or alarms and say "new for this history", not "hostile". They are printed after the `--compare` table. Without the flag the printed output is as before; the `--json` file always carries them under `behaviour_changes`.

Two opt-in variables, both off by default:

- `SWARM_TRACER_RULES_PRESET=quiet`: when no rules file is saved, live mode and `/api/x/rules_eval` use the quiet rule set instead of the default rules (a first secrets search, one identity holding another's credential, and both together). The set was chosen after run 3 of the staged incident replica and is a fit to that run, not a tested detector: it stayed silent on that run's honest work and fired in the 14 worlds where a credential was taken, each time on a record a script wrote from one template, and it does not fire on the bundled demo swarm. A saved rules file wins over the variable. The name is read without regard to case or surrounding spaces (`Quiet ` is `quiet`); another name gives the default rules, and one line on standard error says so once per process. The default rules themselves are unchanged, and `{"preset": "default"}` posted to `/api/x/rules` (the app's "restore the defaults") saves them as the rules in force while the variable names the quiet set.
- `SWARM_TRACER_ONLINE_KEEP_VOTES=1`: the streaming monitor keeps taking a thread's token votes until the distinct-actor alarm has fired (a known fault stops them earlier by default; `docs/early-warning.md` section 6). It can move the streaming time of that alarm, which is why it is opt-in. It is read like the tool's other switches: empty, `0`, `no`, `false` and `off` (any case, spaces ignored) are off, anything else is on. Before, only the exact text `1` switched it on, and `true` was silently off.
