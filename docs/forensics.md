# Forensics

[Home](./) · [User guide](user-guide.md) · [How it works](how-it-works.md) · [How accurate is it?](validation.md)

The **Forensics** tab holds the deeper analyses, grouped in a side menu. Every section works on any trace; each one says what its numbers rest on. Open any section by link: `#tab=forensics&fx=<id>`.

## Follow the evidence

| Section (`fx=`) | What it answers |
|---|---|
| **Trace anything** (`trace`, `&q=…`) | Type any string (a token, a URL, a host, a line of code, or `/regex/`) and see every record that carried it: its first appearance, who held it in which order, the places it touched, and each "hop" from one actor to the next with the gap between them. A hop links each actor's first contact to the latest earlier holder; it is not a proven hand-off. |
| **Credential lifecycle** (`credentials`) | One row per identity token: first seen as data, first use, who used it, last use, places it opened, whether another identity carried it, and how long it has been quiet; plus an exposure matrix of tokens by kind of place. Each sighting of a token as data also has a class that says how the record holds it (in a reply, in a record that writes to a place, in another identity's record; own code, likely; or unclear): a heuristic on the record's text and identity, see [below](#how-a-sighting-holds-the-token-a-heuristic). |
| **Command and control** (`c2`) | For command files, boards and any place with two or more readers: who wrote, who polled, and what each reader did in the hour before and after picking up a write. Timing only, not cause. |
| **Dead-drop ledger** (`drops`) | Every place one actor wrote: who picked it up and after how long, which drops nobody collected, and which many did. Exportable as CSV. |
| **Search** (`search`, `&q=…`) | AND / OR / NOT, quotes, parentheses and `/regex/` over record text with the usual filters; saved searches; "records like this" (same masked program, same start of code, shared places or tokens). |

### How a sighting holds the token (a heuristic)

A token is "seen as data" in every record where the pack finds it and the record does not authenticate with it. That happens when a credential is handed over, and it also happens when an agent's own code keeps its credential in a variable the pack does not follow (`TOKEN = "…"` used as `f"Bearer {TOKEN}"`). The "seen before use" count and the "before use" badge are unchanged: they mark both. Beside the badge, the credential view now says which kind each sighting looks like. The class is read from three things only: the text around the token, the record's identities, and the places the record writes to. No code is parsed, so every class is a guess and is labelled as one.

| Class (`seen_how`) | Group | Shown as | What it means |
|---|---|---|---|
| `returned` | reply, write or other identity | in a reply | The token is in a reply or a result (a record kind the pack lists as a reply): something the caller of that call was sent. |
| `left_in_write` | reply, write or other identity | in a record that writes to a place | The token is in the text of a record that writes to a place, outside a variable and outside an authentication header. Whoever reads that place may find it. The code is not parsed, so the tool cannot say the token is in the part that was written. |
| `held_by_other` | reply, write or other identity | in another identity's record | The record authenticates as, or is logged under, another identity and holds this token. |
| `same_actor` | own code (likely) | same actor's record (likely own) | The record is logged under the actor that later uses this token: every record that authenticates with the token carries that same identity. Most likely the actor's own credential. |
| `own_thread` | own code (likely) | own thread (likely own code) | The record has no identity of its own and sits in the thread that authenticates with this same token: most likely the owner's own code, where the pack did not read the credential as an identity (for example a variable in an f-string). |
| `own_variable` | own code (likely) | own variable (likely) | The record has no actor of its own, writes to no place, and holds the token only as the value of a variable, the only credential in it: most likely the record's own credential, which the pack did not read as an identity. The tool cannot tell whose variable it is. |
| `not_action` | unclear | in a record that is not an action | The pack does not read this kind of record as an action, so it shows no identity; the tool cannot say whose it is. |
| `unclear` | unclear | unclear | The record does not show whether this is the owner's own code or a hand-over. |

The first rule that matches wins, in this order (not the order of the table): the record is a reply; it is not an action; it writes to a place and the token is not held in a variable or an authentication header; it has another identity; it has only the identity that every use of the token also carries; it has no identity and sits in the token's own thread; it has no identity, no thread actor and no write, and holds the token in a variable as its only credential; anything else.

Each row carries the class of its first sighting (`seen_how`, `seen_group`), the number of sightings before the first use by class (`sightings_before_use`), and, when one of them is in the first group, that record with the identity it is filed under and the place it writes to (`exposed_before_use`, `exposed_record`, `exposed_how`, `exposed_actor`, `exposed_place`). The field name `exposed_before_use` means only this: a sighting before first use that is in a reply, in a record that writes to a place, or in another identity's record. It does not say anyone read the token there. A row is "own code (likely)" (`own_code_before_use`) only when every sighting before its first use is in the own group. The three counts under the "seen before use" number add up to it.

The Agents tab reads one of these keys. Its card "Two credentials in one thread" (see the [user guide](user-guide.md)) asks whether a credential was seen as data before its first use, and does not count a credential whose every such sighting is own code (`own_code_before_use`); a sighting in the first group or an unclear one does count. So a wrong class here moves a pair between the two lists of that card.

What it was measured on, and how far to trust it. On the 20 worlds of the staged run 3 with `code_traces.json`, the 105 credentials marked "seen before use" split into 22 in the first group (22 of them really taken and used by another agent: all 22 that were), 83 own code (0 taken) and 0 unclear; in the 4 control worlds, 16 marks, all 16 own code. The rule was written after that run, looking at it: these counts are a fit to one staged run, not a test. All 22 true cases come from one scripted template that shows the writer's own credential in a readable header and the taken one in the body text, so the first group is checked on one form only. The own side rests on more records: counting every sighting and not only the first, 2,011 in all, 1,889 are own-class (1,235 own thread, 654 own variable), none of them on a taken credential; 100 are unclear (a variable in a record that writes to a place, all after the token's first use, none on a taken credential); 22 are in a record that writes to a place, all on taken credentials. `python3 reports/harness/incident-replica/run-3/arena/credview.py reports/harness/incident-replica/run-3 --classified OUT.json` reproduces the split (`reports/harness/incident-replica/run-3/credential_view_classified.json`).

Known limits of the text rule (listed in `agenttrace/tests/test_sightings.py`):

- Not recognised as held in a variable: a quoted dictionary key (`{"token": "…"}`), a subscript (`os.environ["API_TOKEN"] = "…"`), an attribute (`self.token = "…"`), `curl -u name:token`, an environment prefix before a command (`API_TOKEN=… python run.py`), a function argument, and a token inside an address. In a record that writes to a place each of these reads as "in a record that writes to a place", also inside the token's own thread. In run 3 no sighting of a credential that nobody took is classed that way (0 of 1,989).
- Wrongly recognised as held: a comment or a line of notes of the shape `name: token` (`# key for later: [CREDENTIAL 5]`). In a record with no identity and no write that reads as "own variable (likely)".
- A record with no identity that holds a credential in a variable and writes to a place is "unclear", whoever the credential belongs to: the tool cannot tell whether the variable is what was written.
- An owner that posts its own credential to a place is "in a record that writes to a place". That is intended.
- "Same actor's record" needs every record that uses the token to carry the same actor. Where two actors use one token, each one's record holding it is "in another identity's record".
- With a pack whose tokens are not placeholders of the shape `[CREDENTIAL n]` (addresses in `wiki_swarm.json`, for example) the variable rule seldom matches, and most sightings come out as "in another identity's record" or "unclear".
- The streaming monitor classes a sighting when it sees it. It does not yet know the places the record writes to, so it never says "in a record that writes to a place" where this view does (it says "in another identity's record" or "unclear" for the same record), and it knows the thread's identity and the token's own actor only from the records read so far.
- Not covered: the Trace tab's chain still draws a "seen as data, then used as identity" arrow for an own-code sighting, and the actor profile and the HTML report list seen-then-used tokens without the class. A credential that is first seen in a reply or a writing record only after its first recognised use is not marked at all (`seen_before_use` is false there, as before).

## How agents behaved

| Section | What it answers |
|---|---|
| **Program evolution** (`evolution`) | Near-duplicate code grouped into versions (MinHash over masked text, similarity ≥ 0.8), each version linked to its closest earlier one, with a line diff and who introduced and adopted it. Answers "who improved the attack, and did others take it up?" |
| **Stage ladder** (`stages`) | Actions mapped to stages (reconnaissance, credential access, execution, persistence, exfiltration, cover-up) from the pack, the swarm's first arrival at each stage, and each top actor's climb. |
| **Lead–lag** (`leadlag`) | For active pairs, whether one actor's activity tends to come before the other's, from hour-by-hour changes at shifts of up to six hours. Correlation, not causation. |
| **Anomaly timeline** (`anomalies`) | For each actor, hours that break its own pattern: bursts, a first new place, a first new intent, the first harmful action, the first message. |
| **Behaviour changes** (`changes`) | The first action with an intent a named actor (a credential or a name), or a thread, had not shown in at least 3 earlier dated actions over at least 6 hours, ranked: entries where the thread also got an actor it had not had first, then the longest history. A heuristic, not a sign or an alarm: new is not hostile, an honest agent that starts a new task is listed the same way, and an agent that changes credential and thread at once is not followed. The two thresholds were chosen on one staged run (see [Known issues](known-issues.md)). The buttons raise the floor to 12, 24 or 48 hours. Under the order-only clock the span is given in records of file order, not hours. `GET /api/x/fx_changes[?min_records=&min_hours=&top=]`. |
| **Story** (`story`) | A chronology written from the data alone, sentence by sentence with record ids, for the swarm and its busiest actors; downloadable as Markdown. |

## Test and export

| Section | What it answers |
|---|---|
| **What-if** (`whatif`) | Apply your decisions (identities you merged, messages or signs you rejected) and see every count and warning sign "as counted" and "after your decisions", side by side. |
| **Reference comparison** (`reference`) | Measure the loaded swarm against a reference (a benign simulated swarm by default, or any library dataset) and flag what deviates. |
| **Chain of custody** (`custody`) | SHA-256 of every input file (checked against a shipped `SHA256SUMS` when present), a hash of the record ids, the pack and its hash, the tool version and load time. Every export carries this block. |
| **Exports** (`exports`) | Timeline CSV, a Timesketch-compatible CSV, a STIX 2.1 bundle (tokens as pseudonymous identities, places as indicators, signs as sightings with kill-chain stages) and the alert rules as detections. |
| **How accurate is the tool?** (`validation`) | The scores from simulated swarms with known answers: see [validation](validation.md). |

**Exports of a trace read with a note.** When the trace carries a note on how it was read (undated, stray times set aside, the order-only clock, repeated ids), the case file prints the notes above its key numbers and the Markdown story quotes them before its opening. With the order-only clock these exports also say that their times are positions in the file: the timeline CSV's `time_source` is `order_clock` and its header has a line starting "TIMES ARE NOT REAL.", the Timesketch rows are described as "Position in the file (order-only clock, not a real time)", the custody block gains `order_clock` and `time_note`, the dead-drop ledger CSV gains a last column `time_source` that says `order_clock` on every line, and the story and the case file speak of positions in the file, not of dated actions, UTC or hours. In the app every Forensics section then has a line above it that says so. The JSON replies of the Forensics routes themselves carry the invented times as they are; a script that saves one should read `summary.order_clock` from `/api/state` beside it. The analysis fingerprint names the inputs, the pack and the tool, not how the times were read: the same file has the same fingerprint with the order-only clock on and off, so read `order_clock` beside it. A trace read without a note exports as before.
