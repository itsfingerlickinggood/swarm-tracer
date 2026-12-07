# AI review panel: a second labeller whose reliability is measured first

No second person has labelled the links behind the tool's message counts on the Swarm Traces release. One reader did:
the authors' AI assistant (`agenttrace/claims/audited_links.json`). `agenttrace/review.py` puts an AI panel in that
missing second labeller's place. It first measures how reliable the panel is on two sets whose truth is known, and only
then uses its answers on the release, where there is no truth.

- **Two reviewers.** DeepSeek V4.1 Flash (through OpenCode Go) and GLM 5.4 (through the Z.ai GLM Coding Plan). These
  are the harness's registered models (`harness.REAL_MODELS`). Each key is read from its own environment variable
  (`OPENCODE_API_KEY`, `ZAI_API_KEY`), by name, at run time only.
- **Two rounds.** In round 1 each model answers alone: a JSON object with a label, a confidence from 0 to 1, the record
  ids or steps it cites, and a short reason. In round 2 each model sees the other's round-1 answer and may change its
  own, saying why.
- **One judge.** Claude, in the session that runs the review, not called through an API. It reads a blind packet and,
  for each item, picks the better of the two final answers.

## The three item sets

Each item holds only the evidence a human labeller would see, plus one question.

| set | items | question | compared with |
|---|---|---|---|
| S1 release | the rule's 11 current deliveries on the release (pack `code_traces.json`), plus 40 audited links the rule rejects, drawn at random with seed 20261208 | Is this a real hand-off of information from writer to reader (yes / no / unclear)? Which rule-relevant facts (from a fixed list) support the answer? | the one reader's labels: true_message is yes, unclear is unclear, every other label is no. These labels are not truth |
| S2 used | from both real harness runs: all 28 deliveries where the tool's R38 flag and the word-overlap ("content") baseline disagree, plus 28 drawn at random (seed 20261209) from the 340 where they agree | Did the reader use what was written (yes / no / unclear)? | `truth/<swarm>.json` "uses" (the harness's string check), never shown to anyone |
| S3 Who&When | 30 hand-crafted and 30 algorithm-generated runs, drawn at random with seed 20261210 | Which agent made the decisive mistake, and at which step? | the dataset's human labels, never shown to anyone |

What each item shows, and how long text is cut (the same rules are in the pre-registration):

- **S1.** The place, the two record ids, and each record's text as the rule reads it (cut-off fragments joined, R13a).
  Each record is shown as a window of 1,200 characters either side of the place (`labelkit.excerpt`), with every cut
  marked. Not shown: the tool's actors, its reconstructed times, its grade, or whether it reports the link.
- **S2.** Taken from the trace alone:
  - the written line, with its writer and place;
  - what the reader's first read of that place returned, cut at 1,500 characters;
  - the reader's own outputs before and after that read: at most 12 on each side, each at most 600 characters.
- **S3.** The task, its correct answer (the "with ground truth" setting of the Who&When paper, which is what the human
  annotators had), the agents, and every step with its speaker. Each step is cut to
  max(150, min(2000, 18000 / steps)) characters: the first two thirds and the last third, with the size of the cut
  marked.

## How to run it

```
python3 -m agenttrace.review build      # the items -> reports/review/items/ (needs the datasets; about a minute)
python3 -m agenttrace.review prereg     # reports/review/prereg.json; commit it before the run
python3 -m agenttrace.review run --provider fake --out /tmp/review-dry --allow-uncommitted-prereg   # dry run, no API call
python3 -m agenttrace.review run --provider env                                                      # the real run
#   the judge writes reports/review/<set>/judge.jsonl for s1-release, s2-used and s3-whowhen
python3 -m agenttrace.review score      # reports/review/results.json and summary.md
```

`run --provider env` refuses to start, and sends nothing, unless all of these hold:

- the pre-registration is committed unchanged at HEAD, and its status is final;
- every hash still matches: the code, every item, the truth sources, the prompts, the caps and the registered models;
- the output folder is `reports/review`.

The run can be resumed. After every request it rewrites the item's answer file and the model's ledger. The same command
continues where a run stopped (cap, refusal or network), and the earlier counts stay on the caps. When it finishes it
writes the judge packets.

## The judge

Claude judges a set in three steps:

1. Read `reports/review/<set>/judge_packet.jsonl` and nothing else. Each line holds:
   - the item, its question and the set's definition;
   - the evidence, the same strings the models' prompt was filled with;
   - the two final answers, as `A` and `B`, each with its label (or agent and step), confidence, cited ids, reason,
     and whether and why it changed in round 2.

   There is no truth, no prior label, no tool output and no model name. Which model is A is drawn per item from seed
   20261211.
2. Write `reports/review/<set>/judge.jsonl`, one line per item:
   `{"item": "S2-001", "choice": "A", "why": "at most 60 words, quoting no record text"}`.
3. While judging, do not open `judge_key.json`, `items/`, `answers/`, the item list in `prereg.json`, the harness's
   `truth/` folders, the Who&When files or `audited_links.json`.

The scorer reads the key, maps each choice back to a model, and scores the chosen model's final answer.

## What is measured, and the decisions

These are computed for each model alone in round 1, round 2 and final; for the two models' agreement; and for the
judge:

- accuracy, with a Wilson 95% interval;
- F1 on "used" (S2 only), with a 95% bootstrap interval;
- Cohen's kappa with the truth, with a 95% bootstrap interval (2,000 resamples of the items, seed 7).

Also reported:

- kappa between the two reviewers, and between the judge and each reviewer;
- for S3, exact-step accuracy;
- for S1, agreement and kappa with the one reader's labels.

| decision | rule | why this threshold |
|---|---|---|
| **D1**: the panel is trusted as a second labeller | On S2 **and** S3, the judge-chosen answers reach kappa ≥ 0.60 with the truth or the human labels, with the 95% interval's lower end ≥ 0.40, on at least 40 judged items per set | 0.60 is where "substantial" agreement starts (Landis and Koch), the usual bar for accepting a second annotator. With 55 to 60 items the interval is about ±0.15 to 0.2 wide, so the lower end must also clear 0.40 ("moderate"). Asking the lower end itself to reach 0.60 would require near-perfect agreement at this size. Both sets must pass, because S2 is a mechanical check, easier than S1's judgement |
| S1 use | Only if D1 holds, the S1 answers count as a second label. A kappa ≥ 0.60 with the one reader is then reported as "confirmed", lower as "disputed", and every disagreement is listed for a human. If D1 does not hold, the S1 answers are reported as unvalidated AI opinions | A panel stands in for a labeller only after it has shown its reliability where the truth is known |
| R1: the debate | Round 2 minus round 1 accuracy, with a paired bootstrap interval: "helps", "hurts" or "no measurable change" | Seeing the other answer can fix errors, or make both models copy one error |
| R2: agreement as a filter | Accuracy where both final answers agree: "usable" if the Wilson lower end is ≥ 0.80 | An automatic label that is wrong more than one time in five would be worse than the single reading it is meant to check |
| R3: the judge's own effect | Judge accuracy on the items where the two models disagree: "better than a coin" if the Wilson lower end is above 0.5 | The judge can only change the outcome where the models disagree |

What we expect, written down before the run: S2 to hold. S3 will probably fail: the best method in the Who&When paper
names the right agent in 53.5% of runs, which is a kappa of about 0.4. So D1 will probably come out as not trusted.

## Cost and caps

The estimate is built from the actual prompts. Tokens are counted as characters / 3, plus 8 per message and 40 per
request. "Worst case" bills every reply at 800 tokens and puts an 800-token reply and an 800-token answer from the other
model into round 2; "typical" uses 250 tokens for all three. Both models review every item, so the figures below are
the same for each model.

| set | items | calls per model | tokens per model, typical | tokens per model, worst case |
|---|---|---|---|---|
| S1 | 51 | 102 | about 199,000 | about 311,000 |
| S2 | 56 | 112 | about 128,000 | about 251,000 |
| S3 | 60 | 120 | about 578,000 | about 710,000 |
| all | 167 | 334 | about 905,000 | about 1,272,000 |

Each model's cap is the worst case divided by 0.8 (a 20% margin): **418 calls and about 1.59 million tokens**. The exact
caps are in `prereg.json`. The harness's `Budget` enforces them before every request, and every retry counts as a call.
`--max-calls` and `--max-tokens` can lower the caps, never raise them.

## What is kept in git

These are tracked:

- `reports/review/prereg.json`;
- `run.json`, `ledger-*.json`, `results.json` and `summary.md`;
- `<set>/judge.jsonl` and `<set>/judge_key.json`.

The items, the models' answers and the judge packets contain dataset text, so they stay out of git (`.gitignore`). The
release has no stated licence, and Who&When contains GAIA tasks (see [dataset licensing](dataset-licensing.md)).

## Limits

- The judge is Claude: the same model family as the one reader who labelled S1, and it has worked in this repository.
  Its S1 choices are therefore not independent of that first reading. S2 and S3 measure the judge where this does not
  matter.
- S2's truth is a string check. Its items are deliberately enriched with cases where two finders disagree, so its
  numbers do not describe all deliveries; the two strata are reported separately. Its swarms were written by the same two
  models that review them.
- S1 and S3 send dataset text to OpenCode and Z.ai. The release states no licence, and Who&When includes GAIA tasks
  and their answers. Whether to send them is the account holder's decision, to be made before the run.
- Replies are not seeded, so a second run would differ.
