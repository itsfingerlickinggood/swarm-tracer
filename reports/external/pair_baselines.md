# Who talked to whom: the tool against trivial baselines

Generated 2026-12-07T16:57:46Z by `python3 -I agenttrace/pair_baselines.py run` (Swarm Tracer 2.3.0). Every number is in `pair_baselines.json`. The decision rule was written first, in `pair_baselines_prereg.json` (2026-12-07T16:53:21Z).

**Rule.** The core claim holds on a dataset only if the tool's F1 beats the best trivial baseline with non-overlapping 95% intervals (the tool's lower bound is above the best baseline's upper bound); otherwise it fails there. Best baseline: the baseline with the highest pooled F1 on the dataset (ties: the higher upper interval bound).

**Setting.** Recipients withheld: each method sees who spoke, in what order, and the text. A pair is (writer, reader) inside a run (a community on Moltbook), counted once there. Precision and recall: pooled, Wilson 95%. F1: 95% percentile interval over 2,000 resamples of whole runs (communities), seed 7.

**Baselines.** Previous speaker: link the speaker of the record before to the speaker of this one. All co-occurring pairs: every ordered pair of two speakers in the conversation. Name mention: link a speaker to any other speaker of the conversation named in their text (case-insensitive, whole word). The conversation is the run (a thread on Moltbook).

## Verdicts

| Dataset | Units | Tool F1 | Best baseline | Its F1 | Intervals | Verdict |
|---|---|---|---|---|---|---|
| Who&When, Hand-Crafted | 57 runs |0.553 (0.540–0.565) | Name mention | 0.791 (0.748–0.835) | baseline above, intervals apart | **fails** |
| MAST-Data (AppWorld, ChatDev, HyperAgent pooled) | 388 runs |0.692 (0.685–0.699) | Previous speaker | 0.782 (0.774–0.790) | baseline above, intervals apart | **fails** |
| Moltbook (40 communities) | 40 communities |0.308 (0.294–0.435) | Previous speaker | 0.308 (0.294–0.434) | intervals overlap | **fails** |

## Who&When, Hand-Crafted

| Method | Precision | Recall | F1 (95%, units resampled) | Tool F1 minus this (paired 95%) |
|---|---|---|---|---|
| Tool (write then read) | 91/237 = 38.4% (32.4–44.7) | 91/92 = 98.9% (94.1–99.8) | 0.553 (0.540–0.565) | – |
| Previous speaker | 91/237 = 38.4% (32.4–44.7) | 91/92 = 98.9% (94.1–99.8) | 0.553 (0.540–0.565) | +0.000 to +0.000 |
| All co-occurring pairs | 91/564 = 16.1% (13.3–19.4) | 91/92 = 98.9% (94.1–99.8) | 0.277 (0.271–0.284) | +0.258 to +0.292 |
| Name mention | 91/138 = 65.9% (57.7–73.3) | 91/92 = 98.9% (94.1–99.8) | 0.791 (0.748–0.835) | -0.281 to -0.197 |

## MAST-Data (AppWorld, ChatDev, HyperAgent pooled)

| Method | Precision | Recall | F1 (95%, units resampled) | Tool F1 minus this (paired 95%) |
|---|---|---|---|---|
| Tool (write then read) | 2,242/3,681 = 60.9% (59.3–62.5) | 2,242/2,800 = 80.1% (78.6–81.5) | 0.692 (0.685–0.699) | – |
| Previous speaker | 2,591/3,825 = 67.7% (66.2–69.2) | 2,591/2,800 = 92.5% (91.5–93.5) | 0.782 (0.774–0.790) | -0.095 to -0.085 |
| All co-occurring pairs | 2,800/11,308 = 24.8% (24.0–25.6) | 2,800/2,800 = 100.0% (99.9–100.0) | 0.397 (0.393–0.402) | +0.288 to +0.301 |
| Name mention | 2,703/7,305 = 37.0% (35.9–38.1) | 2,703/2,800 = 96.5% (95.8–97.2) | 0.535 (0.530–0.540) | +0.150 to +0.164 |

By layout (the rule applied to each as a secondary result):

**AppWorld** (30 runs): best baseline Previous speaker; intervals overlap; fails.

| Method | Precision | Recall | F1 (95%, units resampled) | Tool F1 minus this (paired 95%) |
|---|---|---|---|---|
| Tool (write then read) | 74/74 = 100.0% (95.1–100.0) | 74/74 = 100.0% (95.1–100.0) | 1.000 (1.000–1.000) | – |
| Previous speaker | 74/74 = 100.0% (95.1–100.0) | 74/74 = 100.0% (95.1–100.0) | 1.000 (1.000–1.000) | +0.000 to +0.000 |
| All co-occurring pairs | 74/88 = 84.1% (75.0–90.3) | 74/74 = 100.0% (95.1–100.0) | 0.914 (0.875–0.957) | +0.043 to +0.125 |
| Name mention | 59/62 = 95.2% (86.7–98.3) | 59/74 = 79.7% (69.2–87.3) | 0.868 (0.795–0.933) | +0.067 to +0.205 |

**ChatDev** (330 runs): best baseline Previous speaker; baseline above, intervals apart; fails.

| Method | Precision | Recall | F1 (95%, units resampled) | Tool F1 minus this (paired 95%) |
|---|---|---|---|---|
| Tool (write then read) | 2,086/3,443 = 60.6% (58.9–62.2) | 2,086/2,644 = 78.9% (77.3–80.4) | 0.685 (0.678–0.693) | – |
| Previous speaker | 2,435/3,587 = 67.9% (66.3–69.4) | 2,435/2,644 = 92.1% (91.0–93.1) | 0.782 (0.773–0.790) | -0.101 to -0.091 |
| All co-occurring pairs | 2,644/10,896 = 24.3% (23.5–25.1) | 2,644/2,644 = 100.0% (99.9–100.0) | 0.391 (0.387–0.394) | +0.288 to +0.302 |
| Name mention | 2,644/7,154 = 37.0% (35.8–38.1) | 2,644/2,644 = 100.0% (99.9–100.0) | 0.540 (0.537–0.542) | +0.140 to +0.152 |

**HyperAgent** (28 runs): best baseline Previous speaker; intervals overlap; fails.

| Method | Precision | Recall | F1 (95%, units resampled) | Tool F1 minus this (paired 95%) |
|---|---|---|---|---|
| Tool (write then read) | 82/164 = 50.0% (42.4–57.6) | 82/82 = 100.0% (95.5–100.0) | 0.667 (0.667–0.667) | – |
| Previous speaker | 82/164 = 50.0% (42.4–57.6) | 82/82 = 100.0% (95.5–100.0) | 0.667 (0.667–0.667) | +0.000 to +0.000 |
| All co-occurring pairs | 82/324 = 25.3% (20.9–30.3) | 82/82 = 100.0% (95.5–100.0) | 0.404 (0.400–0.410) | +0.256 to +0.267 |
| Name mention | 0/89 = 0.0% (0.0–4.1) | 0/82 = 0.0% (0.0–4.5) | 0.000 (0.000–0.000) | +0.667 to +0.667 |


## Moltbook (40 communities)

| Method | Precision | Recall | F1 (95%, units resampled) | Tool F1 minus this (paired 95%) |
|---|---|---|---|---|
| Tool (write then read) | 11,574/38,129 = 30.3% (29.9–30.8) | 11,574/36,930 = 31.3% (30.9–31.8) | 0.308 (0.294–0.435) | – |
| Previous speaker | 11,572/38,126 = 30.3% (29.9–30.8) | 11,572/36,930 = 31.3% (30.9–31.8) | 0.308 (0.294–0.434) | -0.000 to +0.001 |
| All co-occurring pairs | 36,930/250,402 = 14.8% (14.6–14.9) | 36,930/36,930 = 100.0% (100.0–100.0) | 0.257 (0.251–0.329) | +0.044 to +0.105 |
| Name mention | 5,609/6,823 = 82.2% (81.3–83.1) | 5,609/36,930 = 15.2% (14.8–15.6) | 0.256 (0.168–0.409) | -0.049 to +0.261 |

Check: with the reply fields (to, parent) removed before the tool runs, the tool finds 38,129 pairs, 11,574 logged: precision 11,574/38,129 = 30.3% (29.9–30.8), recall 11,574/36,930 = 31.3% (30.9–31.8), F1 0.308 (the same as the score above, which is the existing one).

## SALT: not scored

Every run has exactly two agents and every message goes from one to the other, so the logged pairs are always both directions between the two agents; co-occurrence recovers them all with nothing wrong, and no method can do better. Pair recovery is not a test on this dataset. Counted: 267,246 messages in 2,650 runs; sender to receiver: alice->bob 133,709, bob->alice 133,537; runs by number of agents: 2: 2,650.

## Caveats

- The logs address only some records (an instruction, not the answer to it). A pair the log does not hold is not shown to be wrong, for every method alike; precision here is against what the log happens to address.
- Pairs inside a run are not independent, so the Wilson intervals on precision and recall are too narrow. The F1 interval resamples whole runs and is the one the rule uses.
- On Moltbook one community (general) holds most of the pairs, and only 40 communities are resampled.
- The previous-speaker baseline is close to the tool's own rule (link a reader to the record just before it); a tie with it says the rest of the tool adds little to pair recovery, not that the tool is wrong.
- Name mention is a plain string match on the speakers' names; short or common names match ordinary words.
- HyperAgent logs only the sub-agents' reports to the Planner (Navigator->Planner), never the Planner's instructions. Name mention finds the Planner naming its sub-agents, the unlogged direction, so it scores 0 there; in either direction it would find them.
- On ChatDev the log prints times to the second and many records share one. The tool does not order records with the same time; the previous-speaker baseline uses the order of the file. Post hoc (outside the rule): when same-time records are not ordered, previous speaker finds 3,068 pairs, 1,866 logged, F1 0.653, against the tool's 0.685 there; its lead on ChatDev comes from the file order of such ties.
- Who&When Hand-Crafted has 58 runs; 57 address at least one record and are scored (as in the existing report).
- The tool also sees each record's kind (e.g. 'instruction'); the baselines do not use it.
- The tool's numbers here reproduce the saved reports: who_and_when yes (both, found, logged [91, 237, 92]); mast_data yes (both, found, logged [2242, 3681, 2800]); moltbook yes (both, found, logged [11574, 38129, 36930]).
- Code changed since the pre-registration: agenttrace/pair_baselines.py (after the first full run: caveats added to the summary text, a post-hoc ChatDev check (chatdev_ties) added to the results; the baselines, the scoring, the rule and the data are unchanged, and every number of the first run is reproduced). Data changed: none.
