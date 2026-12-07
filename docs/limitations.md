# Limits and dual use

[Home](./) · [Getting started](getting-started.md) · [How it works](how-it-works.md) · [Evidence](evidence.md) · [Reference](reference.md)

What the tool cannot see, what has not been tested, and who it could help. The measured numbers are on [evidence.md](evidence.md); the full list of corrections and weak points, with numbers, is [known-issues.md](known-issues.md); the history of corrections is in the repository's `CHANGELOG.md`.

## What an investigator would still miss

The **What's missing** tab measures these for each dataset. In general:

- **Time.** Records with no time field and no usable embedded timestamps cannot be placed. Estimated times are a fit, so flat stretches in hourly charts can come from the fit rather than from steady activity.
- **Who is an agent.** Actors are tokens and self-chosen names. One agent can hold several; a shared key stands for many. The Agents tab proposes merges with evidence, but the true mapping needs the operator's logs.
- **Whether a message was read, or used.** A read in code is an attempt; the data rarely shows whether it worked. A delivery is a write then a later read of the same place; it does not show the reader used what was written (0 of 11 on the Swarm Traces release do), and one that rests only on naming a place shows the place was known, not that its content was read.
- **One labeller.** The audit labels behind the delivery count are one reader's, the authors' AI assistant; no second labeller has read them, and none was read by a person by hand.
- **Simulated accuracy is optimistic.** An independently written generator gives message precision 70% and recall 58%, against 90% and 84% on the original simulator; see [validation](validation.md).
- **Trivial baselines do as well or better.** Set against baselines fixed before they were computed, the tool does not beat the best one at recovering who talked to whom on any public dataset or in the real-agent runs, and a plain word-overlap check spots a transfer better than its "used" flag, which is always right when it fires but finds about half (evidence rows E5, E6 and E1).
- **On real data, pairs yes, single messages no.** Measured against the recipients that two public datasets log, with the recipients withheld, the tool finds most pairs of agents that talked (91 of 92 on Who&When, 80.1% on MAST-Data) but under 10% of the single messages, and it reports many pairs the logs do not address; a baseline that links each speaker to the previous one, or to the agents it names, does as well or better. On a social network of agents 26.5% of its inferred reply links are logged replies. Those datasets are turn-taking teams and comment threads, not a swarm that hides its contact.
- **Who failed, or who colluded.** The tool has no failure-attribution feature, and reading its flags as blame is at chance (29.3% against 29.1% on Who&When). On the SALT collusion episodes its Alert rule fires on colluding and non-colluding runs alike.
- **Merged places.** Redaction that keeps only an owner's name can join several repositories.
- **Unlisted channels.** Messages through places no pack describes, or with no shared place at all, are invisible. Much coordination is never written down.
- **Identity merges.** On simulated swarms with known agents, merge proposals resting only on coordination evidence (shared places, handoffs, shared programs) were almost always wrong (about 1% right), so the tool now keeps those at low confidence; high and medium need direct evidence and were right in every simulated case. See [validation](validation.md).
- **Patterns.** Intents and tags are pattern matches. Label records in the Inspector to measure their precision on your data.
- **The alarms are not a detector.** The warning signs, the harm list and the choice of the four main alarms were all made knowing how one incident unfolded. The pre-registered forward test of the four alarms failed: none is shown to fire before the first true harm on simulated swarms. On real traces with no recorded attack the Alert rule fires on 95% to 100% of runs, and on the only real traffic with times that we could read (38 Moltbook community traces) the three time-based main alarms each fired in 37. See [early warning](early-warning.md).
- **Hindsight.** On simulated benign swarms (no coordination) some signs still fire, mainly the pack counting every dataset commit as harm and one agent's two tokens looking like two actors (program reuse from shared boilerplate did, until it was fixed): see [How accurate is the tool?](validation.md). Simulated swarms are ours, so these are estimates, not field false-positive rates.
- **Real agents, but told what to do.** The [agent harness](harness.md) has run real model agents (two registered runs, two models), but they were told to post at a named place and to look there, on clean traces written by the same team that wrote the tool. The Alert rule fired on most of their swarms with no hand-over (evidence row E7).

## Not tested yet

- **Coordination that agents start or hide on their own.** The harness's agents were told how to coordinate (evidence row E11).
- **A second redacted real incident.** The four main alarms, and the tool as a whole, rest on one released incident; no other is available (evidence row E12).
- **The CI workflow on GitHub**, and its Python 3.12 half anywhere.
- **The AI investigator against a real model.** Every path is tested against stand-in providers.
- **Framework readers** (OpenTelemetry, LangSmith, Langfuse, AutoGen, CrewAI, OpenAI Agents SDK, MCP) are tested on samples written to match each format, not on real exports.
- **A second human labeller** for the audit labels (evidence row E13). The labelling kit (`python3 -m agenttrace.tools.labelkit export`) is ready; nobody has used it.

## Open problems in the product

- **Large swarms draw slowly.** On thousands of actors the network graph is dense and some charts cap what they draw (they say so).
- **A pack can hold a slow regular expression.** A load-time test limits backtracking, but a badly written pattern can still slow the server.
- **The click test has no clean full run on the Swarm Traces release**; it passes on the demo swarm. Three failures from an interrupted run were not re-run.
- **The second implementation of the counting rule agrees with the first, but not independently**: both were written by the same team from the same rule ([integrity](integrity.md)).
- **The top bar overflows on very narrow windows.** The app is built for desktop widths; the investigations and dataset pages fit phones.
- **Path refusals on macOS** mention "a link" for temporary folders under `/var`, which is confusing.

## Dual use

The tool is for defenders and investigators reconstructing an incident, and for builders of monitors deciding which agents' activity to read together. Its limits are also a list of what this kind of forensics cannot see: a swarm that avoided shared places, rotated identities often, or used channels no pack describes would leave fewer signals. We describe these gaps only at the level of the public incident reports, and the project contains no exploit code, credentials or trace data. It reads logs; it does not act on any system. We do not test evasion.

## Data handling

Uploaded files stay on the machine running the app. Nothing is sent anywhere unless the AI investigator is configured, and then only to the provider chosen. The tool never tries to de-anonymize redacted placeholders.
