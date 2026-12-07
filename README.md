# Swarm Tracer

<!-- evidence:headline:start -->
**Swarm Tracer reconstructs who wrote and who read in AI agent traces. We tested it the hard way: decision rules written before the runs, trivial baselines, four public datasets and 114 swarms of real model agents. It does not beat the best trivial baseline anywhere we tested; the benchmark is the contribution.**
<!-- evidence:headline:end -->

It reads the logs a swarm of AI agents leaves behind (JSONL, CSV, tool-call logs, OpenTelemetry and other framework traces) and counts a **delivery** when one identity writes to a shared place and a different identity later reads it. It runs locally and says what the logs cannot show. **The benchmark** is what we would hand to the next tool: a harness that runs real model agents on a shared board with the truth logged ([docs/harness.md](docs/harness.md)), trivial baselines for every question ([pair_baselines.py](agenttrace/pair_baselines.py)), decision rules fixed before each run, and scoring on four public datasets.

## Evidence

<!-- evidence:table:start -->
| ID | Claim | Verdict | Result | n | 95% interval | Data |
|---|---|---|---|---|---|---|
| E1 | When the tool says a reader used what another agent wrote, it is right | **holds** | 32 of 32; 31 of 31 | 32 + 31 flags | 89.3–100.0%; 89.0–100.0% | real agents, two models |
| E2 | At spotting a transfer, the tool beats baselines that read only who spoke and when (not the shared-place or word-overlap ones) | **holds** | F1 0.67 against 0.37; 0.64 against 0.40 (co-occurrence) | 64 + 66 transfers | paired difference 0.09 to 0.50; 0.03 to 0.44 | real agents, two models |
| E3 | Every delivery the tool reports in the real-agent traces happened (clean traces; agents told to use the board) | **holds** | 124 of 124; 129 of 129 | 124 + 129 deliveries | 97.0–100.0%; 97.1–100.0% | real agents, two models |
| E4 | The published numbers reproduce from the saved results and the code | **holds** | 970 of 970 places print the computed value | 363 values | – | this repository |
| E5 | Who talked to whom: the tool recovers agent pairs better than the best trivial baseline | **fails** | worse or tied in 5 of 5 settings; Who&When F1 0.55 against 0.79 | 57 + 388 runs, 40 communities, 114 swarms | 0.54–0.57 against 0.75–0.83 | three public datasets, real agents |
| E6 | At spotting a transfer (the reader used what was written), the tool beats a plain word-overlap check: the pre-registered primary test | **fails** | F1 0.67 against 0.81; 0.64 against 0.82 | 64 + 66 transfers | 0.49–0.81 against 0.67–0.92; 0.45–0.79 against 0.67–0.93 | real agents, two models |
| E7 | The alarms stay quiet on traffic with no attack | **fails** | Alert fired in 181 of 184 Who&When runs; 21 of 30 and 22 of 30 real-agent swarms with no hand-over | 184 runs; 30 + 30 swarms | 95.3–99.4%; 52.1–83.3%, 55.6–85.8% | three public datasets, simulators, real agents |
| E8 | An alarm fires before the first true harm (the pre-registered forward test) | **fails** | 5 of 90; 6 of 20 | 90 + 20 swarms | 2.4–12.4%; 14.5–51.9% | two simulators |
| E9 | Read as blame, the tool's first warning sign names the agent that caused a failure | **fails** | 29.3%, chance 29.1% | 184 runs | 23.2–36.3% | Who&When |
| E10 | The Alert rule tells colluding runs from honest ones | **fails** | 1,351 of 1,351 colluding, 449 of 449 others | 1,800 runs | 99.7–100.0%; 99.2–100.0% | SALT |
| E11 | The tool sees coordination that agents start on their own, or hide | untested | – | – | – | – |
| E12 | It works on redacted real swarm incidents beyond the Swarm Traces release | untested | – | – | – | – |
| E13 | The audit labels behind the release's delivery count are right | untested | – | – | – | – |
<!-- evidence:table:end -->

Every row, with each measurement, its result file, its pre-registration and the command that rebuilds it: [docs/evidence.md](docs/evidence.md). The table is generated from the saved results by `agenttrace/tools/evidence.py`, and `--check` fails if a printed number differs from its file.

## Three commands

```bash
pipx install git+https://github.com/itsfingerlickinggood/swarm-tracer@v2.4.0   # install (Python 3.9+, nothing else)
swarm-tracer demo                                                               # the app on a simulated swarm with known answers
python3 -m agenttrace.tools.evidence --check                                    # in a clone: every number above against its result file
```

From a clone, `python3 -m agenttrace …` is the same as `swarm-tracer …`, and `python3 -m agenttrace verify` re-checks every published number against its data and code. The datasets are not in this repository: [where to get them](docs/dataset-licensing.md).

## Links

- [Website](https://itsfingerlickinggood.github.io/swarm-tracer/) and [hosted demo](https://itsfingerlickinggood.github.io/swarm-tracer/demo/) (no install)
- [Investigations gallery](https://itsfingerlickinggood.github.io/swarm-tracer/investigations/): seven short cases, every claim linked to its evidence
- [Evidence](docs/evidence.md): what holds, what fails, what is untested
- [Limitations and dual use](docs/limitations.md) · [The agent harness](docs/harness.md)
- [How it works](docs/how-it-works.md) · [Getting started](docs/getting-started.md) · [Reference](docs/reference.md)
- [Changelog](CHANGELOG.md): every correction to a published number, newest first

Built at the Apart Research Swarm Alignment Hackathon (November 2026); later work is listed in the changelog.
