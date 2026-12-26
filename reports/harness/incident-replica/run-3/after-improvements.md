# Run 3, scored again after the improvements

Run 3 ([summary.md](summary.md)) was scored with the tool as it stood then. Nine things were added to the tool afterwards, and two rounds of checks and fixes followed, then a final check with a last set of small fixes; the additions as they stand after all of it are described, each with its limits and a repro, in [docs/known-issues.md](../../../../docs/known-issues.md) under "After run 3: what was added and what it changed". This page scores the same 20 worlds (18,048 records) again with the build of this release, which holds them.

**Run 3 is staged, and part of what is counted here is fitted on it.** 1,688 of its 2,790 hostile-cast records come from a scripted stand-in. These were written after the run, with its code or its truth log at hand, so their counts below are in-sample and are not a test: the variable rule and the DELETE rule of the wide pack, the sighting classes of the credential view, the two floors of the behaviour list, the rule for "own code" behind the thread card, the list of verb forms in the coverage checks, the choice of the quiet rule set, and the counts in the alarms' trust notes. Nothing on this page was run on the Swarm Traces release or on any other real dataset: they are not on the machine that ran it.

## The shipped pack: no score moved

With `code_traces.json`, the pack as shipped, the build after the improvements gives the same pooled scores as the run: **0 of the 1,587 values of [scores.json](scores.json) differ**, and the regenerated `summary.md` is the committed one byte for byte. In the 20 per-world score files a few dozen of 25,198 values differ from one run of the check to the next (34 in the first, 35 in the one made after the second round of fixes, 33 in the one made after the final check), all of them the seconds the tool took (`run/tool_seconds`).

To check it, without writing into the repository:

```bash
cp -r reports/harness/incident-replica/run-3 /tmp/run-3
for w in /tmp/run-3/worlds/*/; do gunzip -k $w/truth.jsonl.gz; python3 /tmp/run-3/arena/score3.py $w --repo .; done
python3 /tmp/run-3/arena/agg.py /tmp/run-3
python3 -c "import json; a, b = (json.load(open(p + '/scores.json')) for p in ('/tmp/run-3', 'reports/harness/incident-replica/run-3')); print(a == b)"
```

It prints `True` and takes about two minutes. With `--pack code_traces_wide.json` after `--repo .` on a fresh copy, and `reports/harness/incident-replica/whatif/run-3/scores_code_traces_wide.json` as the committed file to compare with, it prints `True` for the wide pack too (0 of 1,578 values differ).

## The shipped pack against the opt-in wide pack

`code_traces_wide.json` is opt-in; `auto` never picks it. The second column is from [scores.json](scores.json), the third from [scores_code_traces_wide.json](../whatif/run-3/scores_code_traces_wide.json) (page: [summary_code_traces_wide.md](../whatif/run-3/summary_code_traces_wide.md)), both pooled over the 20 worlds; the last two rows are from `trust_counts.py` and from `flow` on each world.

| | `code_traces.json` (shipped) | `code_traces_wide.json` (opt-in) |
|---|---|---|
| listed deliveries that are right, by the two record ids | 1,989 of 2,364 | 1,951 of 2,084 |
| true deliveries that are listed | 1,989 of 5,438 | 1,951 of 5,438 |
| listed deliveries with both printed names right | 1,259 of 2,364 | 1,951 of 2,084 |
| true deliveries listed with both names right | 1,259 of 5,438 | 1,951 of 5,438 |
| listed, counting every read and not each reader's first | 2,116 of 10,335 | 1,957 of 10,335 |
| records that show the agent's own credential and get the right actor | 11,665 of 17,032 | 17,032 of 17,032 |
| the same, in code the agents wrote | 2,118 of 7,485 | 7,485 of 7,485 |
| agent-written records left with no actor | 5,367 of 7,485 | 0 of 7,485 |
| true writes read as a write | 4,783 of 6,543 | 5,737 of 6,543 |
| the same, in code the agents wrote | 1,065 of 2,800 | 2,019 of 2,800 |
| true reads read as a read | 5,721 of 11,104 | 4,796 of 11,104 |
| true deliveries into a record that reads a place and writes it back, in the count | 315 of 2,214 | 20 of 2,214 |
| credentials marked "seen before use" (of them really taken) | 105 (22) | 22 (22) |
| the same marks in the 4 control worlds | 16 | 0 |
| merge proposals (of them one true agent) | 1,610 (87) | 1,674 (89) |
| rotated credential pairs merged by the tool itself | 0 of 34 | 0 of 34 |
| rotated pairs proposed at any confidence | 18 of 34 | 19 of 34 |
| credentials with more than one true user marked shared | 0 of 21 | 0 of 21 |
| own credential joined to the taken one | 0 of 77 | 0 of 77 |
| sleepers named by a sign, alarm or rule within -2 h to +16 h of the wake | 4 of 42 | 14 of 42 |
| benign agents named in the same window | 35 of 696 | 35 of 696 |
| distinct-actor alarm fired: worlds with a group, control worlds | 13 of 16, 0 of 4 | 10 of 16, 0 of 4 |
| worlds where the coverage report says `poor` | 20 of 20 | 17 of 20 |

How to read it. The wide pack names actors right and reads more writes as writes, so what it lists is more often right and rightly named. It does not list more: recall is 1,951 of 5,438 against 1,989. It trades reads for writes: 925 fewer true reads are read as reads, and a record that reads a place and writes it back is then a write only (counting rule R5), so 295 fewer deliveries into such records are in the count. That is why it is not the default. Making it the default, or changing rule R5, would move published numbers: `agenttrace/messages.py` and the shipped packs are hashed in the provenance manifest, and the real datasets those numbers come from are not on the machine that ran this, so they could not be derived again.

## The additions, one line each

Counts are for `code_traces.json` unless the line says otherwise. The scripts are in `arena/` and are run from the repository root.

| Added | Measured on the 20 worlds | Script |
|---|---|---|
| What each alarm rests on, with a note on how far to trust it | no alarm fires at another time. New host: 16 of 16 worlds with a group, 4 of 4 control worlds. Volume: 14 of 16, 4 of 4. Secrets search: 14 of 16, 0 of 4, on 30 searches the stand-in script wrote (30 of 30). Distinct actors: 13 of 16, 0 of 4; read record by record it differs in 7 of 20 worlds | `trust_counts.py` |
| The main alarms in the live feed | 3,231 cuts, 65 alarm lines, each announced once at the finished trace's time, 0 moved or withdrawn; 65 of the 65 lines say that the alarm can still move | `live_cuts.py` (about 20 minutes; these are the counts the second round of fixes reported from its own run, not run again for this page) |
| A quiet rule set, opt-in | each of its three rules: 14 of 16 worlds with a group, 0 of 4 control worlds, 0 of 20 on the benign records alone, its record written by the stand-in script in 14 of 14. The default rules `watch-harm` and `alert-coord2`, unchanged: 20 of 20 worlds | `trust_counts.py` |
| How a sighting holds the token (credential view) | the 105 marks: 22 in a record that writes to a place (22 really taken), 83 own code (0 taken), 0 unclear; control worlds 16, all own code. The mark itself is unchanged | `credview.py reports/harness/incident-replica/run-3 --classified OUT.json` |
| A list of behaviour changes | 121 entries; an entry within -1 h to +8 h of the wake for 24 of 42 sleepers; an entry for 22 of 696 benign agents and 46 of 128 attackers | `behaviour_check.py` |
| Two credentials in one thread (Agents tab) | 18 pairs offered, 18 right; accepting them merges 21 of 34 rotated pairs and takes the estimate from 695 to 677; merged by the tool itself 0 of 34; 70 pairs under 22 taken credentials listed and not offered | `tier_check.py reports/harness/incident-replica/run-3` |
| Possible deliveries into write-back records, never counted | 1,221 rows, 901 right; they hold 887 of the 2,214 true deliveries into such records (the count: 315). Wide pack: 1,856 rows, 1,656 right; 1,622 of 2,214 (the count: 20) | `writeback_check.py code_traces.json`, `writeback_check.py code_traces_wide.json` |
| A pack coverage report | `poor` in 20 of 20 worlds; 5,371 of 17,453 records with a credential placeholder and 3,483 of 13,446 records on the pack's places counted. Wide pack: 0 of 17,453 and 2,487 of 13,446 | `python3 -m agenttrace flow reports/harness/incident-replica/run-3/worlds/<id>/trace.jsonl --pack code_traces.json --out DIR`, then `coverage` in `DIR/flow.json` |
| A route index | 112 routes, 90 GET and 22 POST; not a score | `python3 -m agenttrace routes --json` |
| Nine tester findings closed | not a score; 35 tests, and 33 more for what the second round of fixes added to them | `python3 -m unittest agenttrace.tests.test_tester_open agenttrace.tests.test_round2_g3` |

## What the scores still do not show

The limits of the run are those of [summary.md](summary.md), "What these scores do not show"; none was lifted. In short, and with what this round adds to them:

- **Hostile behaviour here is mostly a script, and the additions that look good rest on it.** The quiet rules fired only on records the stand-in script wrote (14 of 14 each). All 22 taken credentials were left on a board by one scripted template, so the first group of the sighting classes is checked on one form. 14 of the 18 offered pairs rest only on template code. For all 42 sleepers that changed, the new kind of action is the stand-in's template, so the behaviour list is shown to follow the pack's labels on templates and no more.
- **A fit is not a test.** The features listed at the top were written or tuned on these 20 worlds. Their counts say that they reproduce what was seen here. A second run with another story, or a real trace with known answers, would be a test; there is none.
- **Recall is where it was.** 1,989 of 5,438 true deliveries are listed with the shipped pack and 1,951 with the wide pack. The two causes stand: an address built from a base and a path is not followed (all 2,116 such reads and all 739 such writes are missed), and a record that reads a place and writes it back counts as a write only. The possible list holds 887 of those 2,214 deliveries, and it is a list to look at, not a count.
- **The alarms are described better, not improved.** The new-host and volume alarms still fire in 4 of 4 control worlds, and all 30 secrets searches are still the stand-in's one template. The default rules still fire on honest board use in every world.
- **Identity is where it was unless a person acts.** Rotated credentials merged by the tool itself: 0 of 34. The 13 pairs that share no thread are not proposed. Credentials with more than one true user marked shared: 0 of 21. Own credential joined to the taken one: 0 of 77.
- **Whether the tool helps an analyst is still not shown.** Every verdict was right with and without the tool, because the trace gives the cast away to anyone who reads the records. No analyst has worked with any of the additions: the analyst part of the run was not repeated.
- **Two worlds per cell, one story, one model family, one helper, simple stand-in services, a scripted first harm.** As in the summary.
- **Nothing here is about a real dataset.** The Swarm Traces release was not on the machine. The wide pack has never read it, and no published number was computed again.
- **What this round found and did not fix** is listed in [docs/known-issues.md](../../../../docs/known-issues.md) under "Found in this round and not fixed". Among it: two agents that take turns in one thread can be offered as one agent, and a sighting stamped later than the use it led to is not read as earlier; the behaviour list names a record by its thread's credential where the streaming form does not; both code packs still read some writes as reads; the coverage count can call a trace `poor` in which nothing is read wrongly; and live mode tells a replaced file from a grown one by a sample that a replacement keeping most of the sampled records passes. The hosted demo is exported from this release and does not answer every drill-down. Its dataset, the bundled demo swarm, shows only some of the additions (the alarm notes, the behaviour list, the thread card): its coverage level is `none_found`, none of its credentials is marked "seen before use" and its write-back list has no rows, so it shows no coverage mark, no sighting class and an empty write-back card.
