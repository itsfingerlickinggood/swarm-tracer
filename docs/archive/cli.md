# Command line

> **Archived:** may describe an earlier version; see [docs/evidence.md](../evidence.md) for current numbers.

[Home](../) · [Getting started](../getting-started.md)

`swarm-tracer` (after `pipx install`) and `python3 -m agenttrace` (from a clone) are the same command.

| Command | What it does |
|---|---|
| `serve [--input PATH] [--pack PACK] [--port 8010] [--map role=field] [--allow-path DIR]` | run the app on 127.0.0.1; preload a file or folder; `--allow-path` lets live mode and Compare read another folder (only the `--input` folder, `SWARM_TRACER_DATA`, `--allow-path` folders and the bundled samples are readable, not the current folder; only `.csv .tsv .json .jsonl .txt .log` files) |
| `demo [--port] [--no-browser]` | serve the bundled simulated swarm |
| `evaluate PATH --pack PACK --out DIR` | baselines, robustness under time error, counting rules, the external timing check, report figures |
| `analyze PATH --pack PACK --out DIR` | a static HTML report, `summary.json` and `records.csv` |
| `flow PATH --pack PACK --out DIR` | message flow: `flow.json` and every message in `deliveries.csv` |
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
