# Speaker notes: "Who passed what to whom? Agent traces against trivial baselines"

Slides: `paper/talk.html`, printed to `docs/assets/Swarm_Tracer_talk.pdf` (13 slides, 13.333 x 7.5 in). Talk length: about 10 minutes, about 1,300 spoken words. The live demo (3 minutes, optional, replaces part of slides 3 and 10 if the slot is 13 minutes) is in `docs/assets/talk-demo-script.md`; the backup video is `docs/assets/talk-demo.mp4`.

Every number on a slide is copied from the file in that slide's footer. If a number is questioned, open that file; do not quote from memory. Wording rule for the whole talk: say **delivery** (a write and a later read), never "message", and say **used** only for the flag.

To print: copy `paper/talk.html` to a temporary folder, replace `{{AUTHOR}}` with the author and `{{AFFILIATION}}` with the affiliation, then

```
"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --headless --disable-gpu --no-pdf-header-footer \
  --print-to-pdf=docs/assets/Swarm_Tracer_talk.pdf file:///tmp/<copy>/talk.html
```

The two charts and the flow figure sit between `<!--FIG_...-->` comments; they were drawn once from the same numbers and are plain inline SVG (no script).

## Timing

| Slide | Title | Time | Running |
|---|---|---|---|
| 1 | Who passed what to whom? | 0:30 | 0:30 |
| 2 | The question | 0:50 | 1:20 |
| 3 | What the tool does | 0:50 | 2:10 |
| 4 | How we tested it | 1:00 | 3:10 |
| 5 | Result 1: pair recovery | 0:50 | 4:00 |
| 6 | Result 2: transfer detection | 1:00 | 5:00 |
| 7 | Result 3: alarms | 0:50 | 5:50 |
| 8 | Why | 0:50 | 6:40 |
| 9 | What still holds | 0:45 | 7:25 |
| 10 | What an investigator still misses | 0:40 | 8:05 |
| 11 | The benchmark you can use | 0:45 | 8:50 |
| 12 | Limits | 0:45 | 9:35 |
| 13 | Take-away | 0:25 | 10:00 |

## Notes per slide

### 1. Title (0:30)

This talk is about a forensics tool for swarms of AI agents, and mostly about what happened when we tested it properly. The short version: we built Swarm Tracer to reconstruct who passed what to whom from agent logs. We then wrote our decision rules down before running anything, compared it with the simplest baselines we could think of, and ran it on four public datasets and on 114 swarms of real LLM agents where we logged the truth. It does not beat the baselines. What I want you to take away is the test bed, because it will tell you the same thing about your tool, quickly.

### 2. The question (0:50)

After an incident involving many agents, an investigator has logs, not messages. Agents rarely log "I sent this to agent B". They write to a shared place, a dataset or a board folder, and somebody else reads it later. So there are three questions: who reached whom, did anything actually pass, and could it have been flagged early.

We started from a real incident, the Swarm Traces release, 189,579 records. After three audits of our own count the tool finds 11 write-then-read deliveries there, and in none of the 11 is the reader shown to use what was written. That is the problem in one slide: the incident has no ground truth, so it cannot tell us whether any answer is right. We needed data where the answer is known.

### 3. What the tool does (0:50)

One picture. Agent A writes a line to a shared place. Later, a different agent B reads that place. The tool counts that as a delivery from A to B: access. It links the read to the latest earlier write, and counts each write once per reader. The third step is the one that matters for "did anything pass": the delivery is flagged *used* only if B's record or later output repeats a distinctive term of what A wrote, eight or more characters and rare in the trace.

So "delivery" means the content was there to read. "Used" means we can see it come back out. Keep those two apart for the rest of the talk.

### 4. How we tested it (1:00)

Four things. First, decision rules written before any run: for each primary question the tool's F1 has to beat the best baseline with non-overlapping 95% intervals, from 2,000 resamples of whole runs. For the real-agent runs the file was written at 17:49:41 UTC, committed at 17:52:56, and the first run started three seconds later. Second, baselines a first-year student would write: the previous speaker, every pair that co-occurs, a name mention, any writer of a place to every later reader of it, and plain word overlap between a line and the reader's later output. Third, four public datasets: Who&When, MAST-Data, SALT and Moltbook. Fourth, our own harness: two model families, DeepSeek V4.1 Flash and GLM 5.4, 57 swarms each, in five scenarios, with every write, read and use logged.

One honest number on this slide: 57 swarms can only separate F1s that differ by about 0.3. A difference of 0.1 would need 513 swarms. So a tie here is a tie at that resolution.

### 5. Result 1: pair recovery (0:50)

Who talked to whom. Blue is the tool, orange the best trivial baseline. On Who&When the name-mention baseline wins clearly. On MAST-Data the previous speaker wins clearly. On Moltbook they are the same number. The pre-registered verdict is "fails" on all three.

The interesting part is why they match so well: in a conversation, "a read after someone else's write" is simply "spoke after someone". On Who&When the tool and the previous-speaker baseline score exactly the same counts. SALT is not scored, because with two agents per run every method that pairs speakers is trivially perfect.

### 6. Result 2: transfer detection (1:00)

This was the deciding test, P1, registered before any API request. Did the "used" flag find real transfers better than the baselines?

The good news first: every flag was right. 32 of 32 for DeepSeek, 31 of 31 for GLM; the lower end of the interval is 89%. But it finds only about half of the transfers, 32 of 64 and 31 of 66. And plain word overlap, a shared token of five or more characters, gets an F1 of 0.81 and 0.82 against the tool's 0.67 and 0.64. Under our rule the intervals overlap, so P1 fails for both models. The paired difference is negative in both, so this is not just a near miss in the other direction.

### 7. Result 3: alarms (0:50)

Early warning. On the real-agent swarms where nothing was passed on purpose (decoys, benign tasks and controls), the alert rule fired in 21 of 30 and 22 of 30 swarms; we had registered "under 20%". On public data with no recorded attack, the default rules fire on about 95 to 99% of runs, and on every Moltbook community within about two hours. The rule detects information flow, not malice.

The earlier forward test of our four main alarms, pre-registered, failed for every alarm: the first of them fired before the first true harm in 5 of 90 and 6 of 20 simulated swarms. One caveat against ourselves: that pre-registration was written minutes before its run and was not committed first.

### 8. Why (0:50)

Two reasons. First, a trace shows access, not use. In the decoy swarms the agents read a secret they had no use for. The tool found every one of those deliveries, none of them was a transfer, and the alert still fired in almost every decoy swarm. When the fact is reworded, as in the paraphrase swarms, a string test sees nothing: 1 of 21 and 0 of 20.

Second, in a conversation the structure already gives you the pairs. On Moltbook the rule is right about the first comment in a thread, 96.9%, and wrong after it, 1.0%, because most comments answer the post and the rule links each to the comment just before it.

### 9. What still holds (0:45)

This is not nothing. The flags are precise: when the tool says a delivery was used, it was, in all 63 cases across both models. Every agent pair it reports had a real access. On transfer it clearly beats the structure-only guesses, previous speaker and co-occurrence. In the control swarms, where nobody reads anything, it fires nothing at all. And the integrity tooling works: the real run refuses to start unless the pre-registration is committed and every hashed file still matches, and the spending caps are enforced before each request.

So: a precise, low-recall flag that a plain word-overlap check beats.

### 10. What an investigator still misses (0:40)

The blind spots, measured. Whether a delivery was used: zero of 11 on the real incident. A transfer in other words: almost never. Older lines on a board: the tool links a read only to the newest write, so on boards that return every line it finds 37 of 90 deliveries. Identity: a token is not an agent, and merges proposed from coordination evidence alone were right about 1% of the time on simulated swarms. Blame: reading the first warning sign as blame names the failing agent 29.3% of the time; chance is 29.1%. And channels no pack describes are invisible by construction.

### 11. The benchmark you can use (0:45)

What you can take home. One command runs the harness offline, with a scripted stand-in for the model, no key needed. The same command with `--provider env` runs a real model, and it refuses to start unless your pre-registration is committed. You get five scenarios with logged truth, the baselines and the bootstrap in one file, four public datasets at pinned revisions with their licences, and our two pre-registration files as templates. Our two real runs cost 514 and 496 requests. If you want to resolve a 0.1 difference in F1, budget for about 500 swarms, not 57.

### 12. Limits (0:45)

Please read these before quoting any number. The same team wrote the harness, the scenarios, the truth check and the tool. The agents were prompted to use the channel, so this measures a hand-over that was asked for in plain words, not covert coordination. One incident chose the alarms. The audit labels on the real incident were made by one reader, our AI assistant, and MAST-Data's labels come from an LLM judge. The real-agent pre-registration was committed before the first request; the pair-baseline one was only time-stamped, four minutes before its run, and committed afterwards. And each model ran once, unseeded.

### 13. Take-away (0:25)

If you build forensics for agent swarms, your tool has to beat the previous speaker and word overlap before it means anything. Ours does not yet. The benchmark is there so that you can find that out about yours in an afternoon, with the rules written down first. Thank you.

## Questions and honest answers

**"Isn't this just a failed tool?"**
On the questions we pre-registered, yes, and we say so on the slides: pair recovery fails on all three datasets and transfer detection (P1) fails on both models. Two things survive. The "used" flag is precise (32 of 32 and 31 of 31, interval 89 to 100%), and it beats the structure-only baselines on transfer (tool minus previous speaker +0.15 to +0.51 and +0.13 to +0.49). What we think is reusable is the test: truth-logged swarms, trivial baselines and a committed pre-registration. Most tools in this space have not been run against a previous-speaker baseline; ours had not either until this round.

**"Why would 100% precision not be a win?"**
Because it comes with 50% recall (32 of 64, 31 of 66), and a cheaper method does better on both together: word overlap is at 98% and 100% precision with 69% and 70% recall (F1 0.81 and 0.82). A flag that is never wrong but misses half the transfers, including almost every reworded one (1 of 21, 0 of 20), tells an investigator little they would not get from grep. Also, 32 of 32 is a small sample: the interval goes down to 89%.

**"Why trust an AI labeller?"**
You should not, without a check, and we have none yet. The labels on the real incident's 258 audited links were made by one reader, our AI assistant, with a helper script; nobody read them by hand and there is no second labeller (`CHANGELOG.md`, v2.2.0 corrections). Earlier texts said otherwise and were wrong. Two mitigations: the headline results of this talk do not rest on those labels (the harness truth is logged by the harness, and the public datasets bring their own labels: people for Who&When, an LLM judge for MAST-Data, the game's outcome for SALT, logged replies for Moltbook), and a blind labelling kit exists (`python3 -m agenttrace.tools.labelkit export`) that nobody has used yet. A second human labeller is the first thing we would ask for.

**"Was it really pre-registered?"**
For the real-agent runs, yes, and you can check it in git. `reports/harness/prereg_real.json` was written at 2026-12-07T17:49:41Z and committed in `d92b2ad` at 17:52:56Z (23:22:56 +05:30); the DeepSeek run started at 17:52:59Z and the GLM run at 18:12:43Z (each run's `run.json`, `sessions`); the results were committed in `d85bb91` at 18:31:35Z. `git log -- reports/harness/prereg_real.json` shows the file has one commit, unchanged since. The harness refuses a real run unless the file is committed unchanged and every hashed code file matches, and the summaries record "committed unchanged at the run: yes". Two weaker cases, said plainly: the pair-baseline pre-registration (`reports/external/pair_baselines_prereg.json`) was written at 16:53:21Z, four minutes before its run at 16:57:46Z, and was committed only afterwards, in the same commit `d92b2ad`; and the early-warning forward test's file was written minutes before its run and never committed first (`docs/early-warning.md`, 0b). The registered thresholds were also chosen with the scripted provider's numbers in view (the file says so).

**"The same team wrote the harness?"**
Yes: the harness, the scenarios, the truth check and the tool. The trace format, the place names and the shape of the secrets were chosen by people who know what the tool's patterns look for. That biases the test in the tool's favour, and the tool still lost to the baselines, so the negative result is the more robust direction. Two knobs (a one-word place instead of a path, a phrase or number secret instead of a code) show the effect: transfers of a two-word phrase secret were flagged used 0 of 9 and 0 of 12 times. Independence would need someone else's harness; the scenarios and scoring are one file each so that someone else can rewrite them.

**"What would make it work?"**
Our reading, not a result. (1) Use the content, not the timing: the content baseline beats the tool, so the next version should start from word overlap and add what it misses, reworded facts (semantic matching), not from write-then-read. (2) Link a read to every line it returned, not only the newest write (benign recall 37 of 90 comes from that rule). (3) Logs that record what a read returned and what the agent did next; with those, "used" is observable instead of inferred. (4) More swarms: about 500 to resolve a 0.1 F1 gap. (5) An independent harness and unprompted agents that choose their own channel. Each of those is a test someone can pre-register against the same baselines.

**Other likely questions, short answers.**

- *"Is 38% pair precision on Who&When bad?"* It is the previous-speaker baseline's number too (91 of 237); the log addresses only some records, so an unlogged pair is not shown wrong. The point is the tie, not the level.
- *"Did you change anything after seeing the real runs?"* No. The summaries say "Nothing here was changed after the run", and the hashes were checked at the start.
- *"Why not a stronger baseline, like an LLM reading the log?"* We kept to trivial ones on purpose: a tool that cannot beat these has no claim. For failure attribution the Who&When paper reports 53.5% (agent) for an LLM reading the whole log; we did not re-measure it.
- *"Dual use?"* The tool reads logs and acts on nothing. Its blind spots are also what a careful swarm would exploit; we describe them only at the level of the public reports and test no evasion (`docs/limitations.md`).
