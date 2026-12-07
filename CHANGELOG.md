# Changelog

Newest first. Each entry says what changed and, where a published number moved, what it was before and what it is now. Read the corrections before quoting any number from an earlier version. Current numbers: [docs/evidence.md](docs/evidence.md). Open weak points: [docs/known-issues.md](docs/known-issues.md) and [docs/limitations.md](docs/limitations.md).

## v2.4.0 — 8 December 2026

A benchmark and an honest negative result. The tool was set against trivial baselines under rules written before each run, on three public datasets and in 114 swarms of real model agents (two registered runs, 57 swarms each). It does not beat the best trivial baseline anywhere; the README and the front page now lead with that.

- **Pair recovery against trivial baselines** (`agenttrace/pair_baselines.py`, `reports/external/pair_baselines.md`). Previous speaker, every co-occurring pair, and name mention, on Who&When, MAST-Data and Moltbook, with the decision rule written first. The tool loses on Who&When (F1 0.55 against name mention 0.79) and MAST-Data (0.69 against previous speaker 0.78) and ties on Moltbook (0.31 and 0.31). SALT is not scored: every run has two agents, so pair recovery is trivial there.
- **Real-agent runs, pre-registered** (`reports/harness/prereg_real.json`, committed before the first API call). DeepSeek V4.1 Flash and GLM 5.4, 57 swarms each. Primary question: does the tool's "reader used what was written" flag beat every trivial baseline? No: F1 0.67 and 0.64 against a word-overlap baseline's 0.81 and 0.82 (intervals overlap; the paired difference is below zero). Its flags are right 32 of 32 and 31 of 31 times but find about half the transfers (32 of 64, 31 of 66). It beats the previous-speaker and co-occurrence baselines. Every delivery it reports happened (124 of 124, 129 of 129), but the shared-place baseline finds them all. The Alert rule fired in 21 and 22 of 30 swarms with no hand-over, and on none of the controls.
- **Evidence table, generated.** `agenttrace/tools/evidence.py` writes `docs/evidence.md` (Holds / Fails / Untested; every measurement with n, 95% interval, data, pre-registration and commit, result file and rebuild command) and the tables in the README, the front page and `docs/harness.md`. `python3 -m agenttrace.tools.evidence --check` fails if a printed number differs from its result file or from the provenance manifest; CI runs it.
- **Provenance.** A new dataset `evidence` registers the table's values from the saved results; the README and front page were rewritten, so their old places were dropped and the table's places added (every change in `reports/integrity/anchor_changes.md`, under v2.4.0).
- README cut to one screen (headline, the evidence table, three commands, links); the front page leads with the claim and the table and drops the stat tiles that did not map to a measurement. `docs/limitations.md` and `docs/harness.md` describe the real runs.
- Documentation cut to five entry points: getting started, how it works, evidence, limitations, reference. The other pages moved to `docs/archive/` or carry an "archived" note. The corrections history moved here from the README.
- App: on the Who talked to whom tab, counting by estimated agent, the evidence card now says how many deliveries pass inside one agent and are not counted there. The Overview has a small "Start here" strip (who talked to whom, the first delivery in the Inspector, what's missing) that can be hidden.

### Corrections in v2.4.0

- **"Who talks to whom holds by pair" no longer counts as a result that holds.** v2.3.0 listed pair recall (91 of 92 logged pairs on Who&When, 80.1% on MAST-Data) under "What holds". Against trivial baselines it does not: linking each speaker to the agents it names, or to the previous speaker, does as well or better on every dataset. The recall numbers are unchanged; what they show is not.
- **"No run with a real model was made" is no longer true.** Two registered runs are saved (above). Their agents were told to post at a named place and to look there, so coordination that agents start or hide on their own is still untested.

## v2.3.0 — 22 November 2026

Measured on four public datasets the tool was not built on; early warning rebuilt; CI; agent harness.

- **Four outside datasets.** Who&When, MAST-Data, SALT agent-collusion and Moltbook load and are measured against their own labels. Results in `reports/external/`; four new investigations; the gallery is grouped by dataset with per-dataset citations.
- **Early warning.** The simple alarms are the main feature and the shared-control signs are context. This choice is post-hoc on one incident; the pre-registered forward test failed, and the texts say so.
- **Message rule.** Cut-off fragments are merged before the rule runs (release 9 → 11 write-then-read deliveries, 4 between named tokens); tool servers are not parties; places named by a tool argument count; a reader's later output is tested for what was written (R38b). The second implementation was updated separately; the crosscheck agrees.
- **Harness.** A truth-logged swarm harness with an offline scripted provider; no real-agent run yet (no API key).
- **Checks.** CI workflow (unit suite, sitecheck, quick check, texts-only provenance, wheel install); coverage 81.3%; keyboard test; mutation run 1,570 of 1,656 killed.
- Texts, manifest (236 values; anchor changes logged), PDFs, screenshots, static demo and video rebuilt.

### Corrections in v2.3.0

- **Delivery count: 9 became 11.** A commit that the release cut into two records (R0022674 and R0022675) was dropped at v2.2.0 as a call cut inside its verb. Read as one record (rule R13a) it is a write, read later by two anonymous runs. The release now has **11 write-then-read deliveries, 4 between named tokens (2 between agents, 2 inside one agent), 0 where the reader is shown using what was written.** The two added deliveries keep the audit label "unclear": nobody has judged the joined text. A second form of the written-content test (R38b) also finds none. The second implementation finds the same 11.
- **"No real benign traffic was available" is no longer true.** The old Alert rule (2 kinds of coordination) fired in 181 of 184 Who&When runs, 1,567 of 1,640 MAST-Data runs, 40 of 40 Moltbook communities and all 1,800 labelled SALT runs. The first three hold no recorded attack. The rule detects information flow, not malice.
- **The simple alarms are the main alarms now, and their forward test failed.** They fired earliest on the one real incident, so they replaced the shared-control signs; that choice is post-hoc. In the pre-registered forward test no alarm is shown to lead the first true harm on either simulator (the first of the four came before it in 5 of 90 and 6 of 20 swarms). Any of the four fired in 18 of 30 and 23 of 50 simulated benign swarms, and in 38 of 38 real Moltbook community traces. The pre-registration file was written minutes before the run and was not committed to git first.
- **Failure attribution is at chance.** On Who&When the tool's first warning sign names the labelled agent in 54 of 184 runs (29.3%; chance 29.1%). Naming the busiest agent gets 72, the last speaker 80. The tool has no failure-attribution feature.
- **Collusion (SALT).** As published the episodes have no times and the tool fires nothing. With an order-only clock the Alert rule fires on 1,351 of 1,351 colluding runs and 449 of 449 others. A phrase pack written from one run fires on 42.0% of colluding runs and 5.8% of the others in the 35 conditions it was not written from (87.4% where an agent is the model its phrases came from, 20.9% where none is).
- **Who talks to whom holds by pair, not by message.** With recipients withheld the tool finds 91 of 92 logged pairs on Who&When and 2,242 of 2,800 (80.1%) on MAST-Data, but 9.0% and 9.5% of the single logged messages; 38.4% of its Who&When pairs are logged (75.9% in either direction). On Moltbook 26.5% of its inferred reply links are logged replies.

## v2.2.0 — 16 November 2026 (with the v2.1.1 corrections)

Fixes for the problems found in the audit of v2.1.0 ([docs/audit-v2.1.md](docs/audit-v2.1.md)).

- **Message rule.** LFS upload-after-download probe, reader holding the writer's own token, board places keyed by full path, paths-info POSTs as reads, written-content test. The release now has 9 write-then-read deliveries (was 23), 4 between named tokens, none where the reader is shown using what was written.
- **Second implementation** rewritten from the spec; crosscheck re-run and judged (agreement is not independent; said so).
- **Evaluation.** Independent generator and look-alike benign classes, comment-only place mentions ignored, frozen signs written before the forward data, baselines scored, attribution holdout by thread, insider findings graded at a tolerance fixed in advance. The +5.8 h lead is withdrawn.
- **Code.** Repeated ids renamed with a warning, odd inputs refused clearly, cache key hashes pack and claims content, deterministic under any hash seed, locks, regex pre-check, packaging, keyboard access, measured tables read from saved results, 80.7% line coverage measured.
- Every published text corrected; PDFs, screenshots, static demo and narrated video rebuilt; provenance anchors re-pointed (every change in `reports/integrity/anchor_changes.md`).

### Corrections in v2.1.1 and v2.2.0

- **The count was too high, twice.** The report and slides submitted to the hackathon say 19 messages between named tokens; an audit after the deadline showed most were false. The v2.1.0 rule then reported 23 (6 between named tokens), and four independent reviewers found that still too high: 10 of the 23 rested on one upload probe of one file, and no reader is shown using what was written. A reviewer defended about 5 of the 23 (range 3 to 7). The v2.2.0 rule reported 9.
- **The audit labels are one reader's.** They were made by the authors' AI assistant reading the records with a helper script; no person read the 258 links by hand and nobody labelled them a second time. Earlier texts said otherwise; that was wrong.
- **"+5.8 h ahead" is withdrawn.** The shared-place sign fires a median 1.4 h after the first harm on the original simulator and in 0 of 20 swarms on an independent one. On the real release it is one of the last signs (about 50% of harm still to come).
- **Simulated accuracy is optimistic.** 90% precision and 84% recall on the original simulator (79% and 73% before the fix) fall to 70% and 58% on an independently written generator, to 19% and 10% when only 30% of records carry a time, and to nothing when the file is grouped by agent.
- **False alarms (simulated).** On 50 independent benign look-alike swarms the Alert rule fired in 40 and the Watch rule in 40; on the 30 original benign swarms the Alert rule fired in 5 and the Watch rule in 20. The slide claim "0 in 15 runs" meant no delivery between different agents, not no alarm.
- **"Every claim comes with a measured range" and "every number can be re-derived"** are removed.
- **The PDFs were rebuilt after the deadline.** The report and slides in `docs/assets` and `reports/submission` are not the files submitted to Apart (which say 19); they were rebuilt as these corrections landed.

## v2.1.0 — 15 November 2026

Integrity checks, hosted demo, investigations, dataset registry; message count corrected to 23.

- Counting rule written as a spec ([docs/counting-rule.md](docs/counting-rule.md)), property tests, a second implementation with a crosscheck tool, mutation testing (1,124 of 1,173 mutants killed).
- Rule fix removes the one link the audit judged false: 24 → 23 deliveries on the release.
- Provenance manifest of 179 published numbers with a verify command; 43 stale numbers corrected across the report, slides, README, site and docs.
- Clean-copy build check, blind labelling kit for a second reader, scripted click test.
- Static hosted demo on the simulated swarm, three investigations with evidence links (no record text republished), link and redaction checks.
- Dataset registry with reuse terms for 11 sources. Report, slides and narrated video rebuilt.

## v2.0.0 — 13 November 2026

Report, slides, site and docs rewritten around the audited message count. The release showed 24 messages, 6 between 8 named tokens in 5 pairs; 3 of the 6 inside one estimated agent. Report: 258-link audit, board visibility (2 of 493 folders show writer and reader), a new simulator setting, Table 8 on 45 coordinated and 15 benign swarms. (Superseded: see v2.1.0 to v2.3.0.)

## v1.5.0 — 13 November 2026

Every view fits its viewport; two-row top bar; layout checker.

## v1.4.0 — 13 November 2026

Trace front door, agents as the unit, attribution, content and behaviour links, audited benchmark; message rule corrected.

- **Correction.** A full audit of every link between named tokens (166 at v1.1.0, 19 at v1.3.0) found one true message among 178. The v1.3.0 rule turned commits whose URL sits in a variable into reads, so two tokens committing to one dataset looked like a message. The rule now judges a variable-held place by the calls it is passed to. Release: 74 messages, 5 between named tokens. The submitted report's 19 is superseded.
- New: the Trace tab; counts by estimated agent by default, with a switch to tokens; Forensics sections for anonymous-run attribution, content tracing, coordination without messages and audited links; `python3 -m agenttrace.benchmark run <data>`.

## v1.3.0 — 9 November 2026

A Python `urlopen(url)` with one argument is a read, `urlopen(Request(url, data))` a write (19 messages / 12 pairs / 9 tokens on the release); Kubernetes token reads split from API calls; [deep dive](docs/deep-dive.md); app fixes. (The 19 is superseded: see v1.4.0.)

## v1.2.0 — 9 November 2026

Hand audit of the release's message links; verb window clipped at request calls; cloud-metadata and identity fixes; app trust fixes.

## v1.1.0 — 9 November 2026

Fixed the two false-positive sources found on simulated swarms: places named only in code comments no longer count (message precision 66% → 79%), and program reuse is a sign only when the program writes, reads another actor's place or does harm (benign swarms 10 of 10 → 0 of 10). App: Start here guide, accept or reject on messages and signs, accessibility pass, incremental live mode.

## v1.0.0 — 9 November 2026

Hackathon submission (Apart Research Swarm Alignment Hackathon, 7–8 November 2026). QA tools (smoke test of every tab, consistency oracle, one local check command), Forensics and Known issues pages, walkthrough video.
