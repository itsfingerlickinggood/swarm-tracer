# Provenance report

Manifest of 363 registered numbers (363 computed at build), printed in 970 places (970 print the computed value). Commit d85bb91fde4f with uncommitted changes; package 2.4.0. Build took 0 s.

## Datasets

- **release** (Swarm Traces release): available; 189,579 records; 1 input file(s); rule version a2ea3071b4693bf0
- **wiki** (collusion.wiki logs): available; 19,990 records; 6 input file(s); rule version 4ae8b19f98520ffb
- **audit** (hand-audited links (claims file)): available; 1 input file(s)
- **validation** (saved validation run on simulated swarms): available; 1 input file(s)
- **variance** (saved count-variance run): available; 1 input file(s)
- **samples** (bundled sample swarms): available; 2 input file(s)
- **repo** (this repository): available; 0 input file(s)
- **external** (saved measurements on four outside datasets (v2.3.0)): available; 4 input file(s)
- **earlywarn** (saved pre-registered forward test of the main alarms and benign false alarms (v2.3.0)): available; 2 input file(s)
- **crosscheck** (saved crosscheck of the two implementations of the counting rule (file not tracked in git)): available; 1 input file(s)
- **evidence** (saved results behind the evidence table: pair baselines, the two registered real-agent runs, intervals of the outside datasets and the forward test (v2.4.0)): available; 11 input file(s)

## Printed numbers that disagree with the computed ones (0)

None.

## Places that could not be checked (0)


## Saved output files that differ from a fresh computation (0)


## Registered numbers with no place in the scanned texts (26)

- release.deliveries_board = 0: Messages that passed through board folders
- release.counting_naive = 4: Named messages under naive counting
- release.counting_naive_pairs = 4: Named pairs under naive counting
- release.agent_messages = 2: Messages between different estimated agents
- release.audit_reported_false = 0: Reported links the audit read as false
- release.audit_inferred_true = 0: Inferred-grade links read as true
- release.board_folders_read_only = 336: Board folders with a reader but no writer seen
- release.board_folders_written_only = 166: Board folders with a writer but no reader seen
- release.anonymous_runs = 77626: Anonymous runs (actions with no token)
- release.attributed_runs = 5967: Anonymous runs linked to a named actor at any band
- release.attributed_share = 0.0769: Share of anonymous runs linked to a named actor
- release.attributed_high = 435: Anonymous runs linked at the high band
- release.attributed_medium = 717: Anonymous runs linked at the medium band
- release.attributed_low = 4815: Anonymous runs linked at the low band
- release.attribution_holdout_high_precision = 0.9938: Hold-out precision of the high band
- release.attribution_holdout_medium_precision = 0.9642: Hold-out precision of the medium band
- release.insider_findings = 41: Insider findings scored against the release
- release.insider_recovered = 11: Insider findings the tool recovers
- release.insider_partly = 15: Insider findings partly visible
- release.insider_invisible = 15: Insider findings the records cannot show
- samples.demo_records = 1462: Records in the bundled demo swarm
- repo.unit_tests = 1107: Unit tests in the test suite
- earlywarn.h1_holds_original = 0: Forward test, original simulator: alarms for which the lead hypothesis (H1) holds
- earlywarn.h1_holds_independent = 0: Forward test, independent generator: the same
- crosscheck.release_both = 11: Deliveries both implementations find on the release
- crosscheck.demo_both = 164: Deliveries both implementations find on the demo swarm

## Unregistered numbers (873)

Numbers in the published texts that sit next to a key word (messages, agents, tokens, records, …) or are percentages, and that no registered place covers. Not errors: numbers nobody re-derives.

- README.md: 2
- docs/assets/demo-script.md: 2
- docs/collect-next-time.md: 8
- docs/deep-dive.md: 37
- docs/early-warning.md: 225
- docs/evidence.md: 6
- docs/harness.md: 24
- docs/how-it-works.md: 3
- docs/index.html: 3
- docs/known-issues.md: 66
- docs/limitations.md: 8
- docs/validation.md: 232
- paper/report.html: 221
- paper/slides.html: 27
- reports/submission/SUBMISSION.md: 9
