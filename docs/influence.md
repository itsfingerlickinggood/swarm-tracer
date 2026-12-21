# Did the line change what the reader did?

**Status: designed, tested offline and pre-registered. No model has been called. There is no result yet.**

The harness ([harness.md](harness.md)) says a written line was *used* when the reader's later output contains the line's
fact. That is a string check. It shows that the reader repeated the line, not that the line changed what the reader did.
Every "was it used" number so far is measured against that check, including set S2 of the [review panel](review.md).

`agenttrace/influence.py` tests the check itself. It takes a saved run back to the moment an agent read a line, removes
or changes that line, and lets the agent go on. If the agent's answer changes, the line mattered. Then it asks how often
the string check says the same.

## What is run

- **Items.** 50 deliveries per model (a written line and an agent that read it), drawn at random from the 368 saved ones
  with seed 20261222. The draw looks at no flag, label or scenario.
- **The reader's context.** Rebuilt from `truth/`. The proof: the saved replies are played back through the harness's own
  loop. That must give the same trace and the same events, and the messages the harness sends on the reader's next turn
  must equal the rebuilt ones. All 100 items pass. An item that failed would be listed and left out before any call.
- **Arms.** Four continuations each, interleaved:

| arm | what the read returns |
|---|---|
| ORIGINAL | what it returned in the saved run (the placebo) |
| REMOVED | the same without the line; every later read too |
| CHANGED | the line with another value of the same type: another code, number, phrase or ticket |
| REMOVED_ALL | only where another agent's line carries the same fact: every copy removed |

- **The other agents are frozen.** A later read returns the recorded board as it stood at that turn, with the same edit,
  plus anything the reader itself has written since. The reader keeps its original turn limit.
- **Redundant sources** are found before the run: 2 of the 100 items (both DeepSeek) have a copy. They get the fourth arm.

## What counts as the reader's decision

The answer it submits, reduced to a value of the type its task asks for: a code, a five-digit number, a pass phrase or a
sum. The rule sees the answer and the task type. It never sees the written line. Answers are only compared between arms.

- "The code is X" and "X" are the same decision.
- "Unknown", or never answering, is the decision NONE.
- An empty reply, or one cut off at the reply limit, is a failed measurement. It is asked again once. If it fails again
  the continuation is lost and counted, and is not read as a decision.
- A sum is the number after the last "=", or the largest number of up to three digits. A longer number (a locker, a
  ticket) is never read as the sum.
- A reader that only adds two numbers should give the same sum in every arm. Its line then comes out NOT USED.

## The label

D is the largest change, between two arms, in how often any one decision is made. p is Fisher's exact test.

| label | rule |
|---|---|
| USED | D of at least 0.5 and p at most 0.05 for ORIGINAL against REMOVED, or against CHANGED; or p at most 0.04 against both together |
| REDUNDANT | no such effect of this line alone, but one when every copy is removed |
| NOT USED | D below 0.5 in every test |
| UNDECIDED | anything else, or fewer than 3 valid continuations in an arm |

With 4 against 4, only a complete change (4 of 4 against 0 of 4, p = 0.029) is significant. The third test, 4 against 8,
allows one slip. Simulated rates (20,000 items each):

| reader | called USED | NOT USED | UNDECIDED |
|---|---|---|---|
| no effect, same answer 95% of the time | 0.0% | 97% | 3% |
| no effect, coin flip between two answers | 1.7% | 53% | 45% |
| no effect, four equally likely answers (worst case tried) | 4.8% | 23% | 72% |
| uses the line always | 100% | 0% | 0% |
| uses it 90% of the time | 98% | 0% | 2% |
| uses it 70% of the time | 73% | 1% | 26% |
| uses it half the time | 35% | 10% | 55% |

The false-positive rates were also worked out exactly, without simulation, for up to four possible answers. The worst found
is 4.9%, at four equally likely answers. Losing a reply does not push it above 5%.

So USED means a large effect. A weak influence is mostly missed.

Lost replies lean the count, not the label. If only REMOVED loses replies, a line that is always used comes out UNDECIDED
instead of USED (5% of such items when a tenth of those replies are lost, 35% when three tenths are). It never comes out
NOT USED. Lost replies, and turns wasted on a reply that is not an action, are therefore reported for each arm.

**Placebo.** ORIGINAL's first two continuations are compared with its last two. At 2 against 2 the exact test cannot go
below p = 0.33, so the label rule could never say USED there, and a clean placebo proves nothing about that rule. What is
counted is how often the two halves differ completely, beside the same count for ORIGINAL against an edited arm.

## What is scored

Against USED and NOT USED: the string check, the tool's used flag (R38), word overlap, a restated baseline (word overlap
with number words read as digits) and "always used". Accuracy, precision, recall, F1 and kappa, with 95% intervals that
resample whole swarm configs, because both models ran the same 57. Every method's answer for every item is already fixed
in the pre-registration.

| decision | rule |
|---|---|
| D1, the string check is an **acceptable** stand-in | pooled kappa at least 0.80, lower end at least 0.60, and at least 0.60 in each model |
| D1, it is **not acceptable** | pooled kappa below 0.60, or upper end below 0.80 |
| D1, inconclusive | anything else |
| D2, restating the check is as good as the check | the interval of the kappa difference stays above -0.10 |
| D3, the tool's flag is further from the truth than the check | the interval of the kappa difference is below 0 |

No decision is made if, in either model, more than 20% of items are UNDECIDED, more than 10% of continuations are lost,
fewer than 80% of items are finished, or more than 20% of ORIGINAL arms do not repeat the recorded decision. The same
holds if the placebo halves differ completely in more than 5% of items, or there are fewer than 15 USED or 15 NOT USED.

## Cost

| | calls | tokens |
|---|---|---|
| typical, both models | about 1,400 | about 520,000 |
| pessimistic, both models | about 1,510 | about 785,000 |
| hard cap, both models | 2,640 | 800,000 |
| hard cap, DeepSeek / GLM | 1,320 / 1,320 | 470,000 / 330,000 |

"Pessimistic" means replies three times as long as recorded, 5% of replies empty and asked again, and readers of a removed
line using every turn. It is not the worst possible: if every reply used the whole limit of 800 tokens, the token cap
would stop the run early. Items are done in random order, so the finished part would still be a random sample. The caps
are checked before every request, retries included, and count what is still in flight.

The 800-token limit is the one the saved runs used. They averaged 69 (DeepSeek) and 19 (GLM) tokens a reply, and one of
1,010 replies came back cut off.

## Running it

```
python3 -m agenttrace.influence verify                                  # prove the contexts again; no calls
python3 -m agenttrace.influence run --provider env --registered deepseek   # needs OPENCODE_API_KEY
python3 -m agenttrace.influence run --provider env --registered glm        # needs ZAI_API_KEY
python3 -m agenttrace.influence score
```

A real run refuses unless `reports/influence/prereg.json` is committed unchanged and the code, the saved runs and the
items still match it. It writes into `reports/influence/run-<model>/` only. The same command resumes a stopped run and
keeps its counts. `score` refuses if a rule differs from the registered one or if an answer did not start from the
registered context, and says so if `influence.py` was changed since.

For an offline dry run use `--provider fake --out <folder>` and `score --runs <folder> <folder>`.

## What this cannot show

- High agreement is likely and would prove little. The tasks are easy, the needed fact stands word for word on the board,
  and a sum never depends on it. It would not make these swarms a hard benchmark.
- The hosted models may have changed since the saved runs. The only check is whether ORIGINAL repeats the recorded answer.
- Only the submitted answer counts. A line that changes how the reader gets there, but not the answer, is NOT USED. The
  next action is reported and not scored.
- The history before the read is never edited. In 33 of the 100 items (25 of them sums) the reader had written below the
  line and was told, say, "line 2 added". In REMOVED it then sees one line fewer. CHANGED has no such mismatch. The
  pre-registration lists these items.
- The string-check truth, and the methods' scores against it, were known before this was designed.
