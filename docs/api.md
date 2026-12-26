# HTTP API

[Home](./) · [Command line](cli.md)

The app talks to its own server on `127.0.0.1` only. Requests must come from the app itself: other web pages and non-local host names are refused. Everything returns JSON; errors are `{"error": "…"}` with HTTP 400 (bad input), 403 (a request from another web page, or one not addressed to `127.0.0.1` or `localhost`), 404 (unknown route or record), 409 (no dataset loaded, not available for this dataset, or an analysis already running), 413 (request body too large), 500 (a fault in the server; the traceback is in its log) or 502 (the AI provider answered with an error).

**Finding a route.** A running server lists its own routes at `GET /api/routes` (`?q=word` narrows the list), and `python3 -m agenttrace routes [word]` prints the same list with no server running. A request to a path under `/api/` that no route answers gets a 404 that says so and names `/api/routes`; when the path exists for the other method, it says which. The tables below are that list, written into this page by `python3 -m agenttrace routes --update-docs`. Unit tests check which routes exist and which query parameters each one reads against the code; the one-line descriptions and the fields of a POST body are written by hand.

**Paging.** Lists are cut without an error. `/api/events` and `/api/pairs` give at most 500 rows a call, `/api/list` 1,000 and `/api/x/units_events` 500, whatever `limit` says. Each answer carries `total` and `offset`: add the rows received to `offset` and ask again until you hold `total` rows. Other routes that take `limit` or `top` say their own cap in their row.

**Parameters.** A parameter that is not listed is ignored without an error, and so is a misspelt one. A call that leaves out a parameter its route cannot answer without is refused, and not every refusal names the parameter: `GET /api/routes` (`notes.parameters`) lists which routes say what to give and which answer as for a value that was not found.

**Reply fields.** Some rows end with "Reply fields": a choice of fields, not the whole reply, each with one line written by hand. `a.b` is key `b` of object `a`; `a[].b` is key `b` of the rows of list `a`. A unit test finds each name in the route's reply on the bundled demo swarm, except a field whose line says "only": that one is absent unless its condition holds. What a field means is not checked by a test.

**Slow routes.** A few routes answer `{"pending": true}` or carry `running: true` while they compute in the background: ask again.

<!-- routes:begin (written by python3 -m agenttrace routes --update-docs; do not edit by hand) -->

## Dataset

| Route | Parameters | What it gives |
|---|---|---|
| `GET /api/routes` | `q` only routes whose method, path, group or description contains this text | This list: every route, what it gives and the query parameters it reads. Needs no dataset. |
| `GET /api/packs` |  | Every pack file in the packs folder (file, name, description) with auto first, and the AI defaults. |
| `GET /api/state` |  | The loaded dataset's summary, or {"loaded": false} (with busy: true while an analysis runs). summary.load_id tells one load from the next, also when both files have the same name. Reply fields: `summary.pack_description` the loaded pack's own description, or null; `summary.pack_actor_note` the pack's caveat on what an actor is, or null; `summary.coverage` the report of /api/x/coverage without the record lists (a heuristic); counted when the summary is first asked for, not inside the load; `summary.order_clock` true when the trace was read with the order-only clock: its times are positions in the file; `summary.load_id` a number that is new for every load on this server (an upload, a staged folder, a load by path, live mode's first analysis) and kept by live mode's re-reads; the same on /api/upload and /api/analyze. Not in the summary the analyze command writes. |
| `POST /api/upload` | `filename` the file's name (its extension picks the reader); `pack` a pack file name, or auto; `map` JSON object {role: column}; body: `the raw file` | Analyze one trace file and return the summary. Replaces the dataset now loaded. The body is received before the analysis lock is taken; a body with no byte for the idle limit (120 s unless SWARM_TRACER_UPLOAD_IDLE says otherwise, 0 to 86,400; 0 or less is no limit) is given up with a 400, or with the 413 when it was declared larger than the upload limit. A 409 says an analysis is already running, or that as many bodies are arriving as the server takes at once (4 unless SWARM_TRACER_MAX_RECEIVING says otherwise, 1 to 64; uploads and staged files counted together); the body is then read and dropped, and nothing is stored. |
| `POST /api/stage` | `batch` an id you choose for the folder (letters and digits); `filename` the file's name; body: `the raw file` | Receive one file of a folder upload (the same idle limit and the same cap on bodies arriving at once as /api/upload, with the same 400, 413 and 409). Follow with /api/analyze. |
| `POST /api/analyze` | `batch` the id used with /api/stage; `pack` a pack file name, or auto; `map` JSON object {role: column}; `name` a name to show for the dataset | Analyze the files staged under one batch id as one dataset. |

## Records, actors and places

| Route | Parameters | What it gives |
|---|---|---|
| `GET /api/events` | `q` text to find in a record; `kind` record kind; `actor` actor name; `intent` intent label; `tag` evidence tag; `hour` one hour (YYYY-MM-DD HH) or a range (lo..hi); `channels` 1: only records with a place operation; `offset` rows to skip (default 0); `limit` rows to return (default 100, at most 500) | Records that match, with facets and an hourly histogram of the matches. At most 500 rows a call: a larger limit is cut to 500 without an error. The answer carries total and offset: add the rows received to offset and ask again until you hold total rows. |
| `GET /api/event` | `id` record id; `lite` any value: cut the record text to 600 characters (else 20,000) | One record traced and explained (explain), with the spans that set each reading (why). 404 when no record has the id. Reply fields: `time_source` time field, estimated, order_clock (order-only clock: a position in the file, not a time) or null. |
| `GET /api/actor` | `a` actor name | One actor's profile: activity, messages, partners, places, programs, signals. |
| `GET /api/place` | `ch` place (channel) name | One place: every write and read, and the messages through it. |
| `GET /api/pairs` | `q` text to find in a pair; `all` 1: also pairs with an anonymous side; `offset` rows to skip (default 0); `limit` rows to return (default 50, at most 500) | Every sender-receiver pair (named actors only unless all=1). At most 500 rows a call; page with offset until total. |
| `GET /api/conversation` | `a` one actor; `b` the other actor | All messages between two actors, both directions, with record ids. |
| `GET /api/list` | `name` identities, channels, content_spread, seen_then_used, carried_edges, shared_places, reply_edges or overwrites; `q` text to find in a row; `offset` rows to skip (default 0); `limit` rows to return (default 100, at most 1,000) | Any full list by name (409 for a name that is not a list). At most 1,000 rows a call; page with offset until total. Reply fields: `rows[].first_seen_how` only for name=seen_then_used: the class of the record in first_seen_id, or null; `rows[].first_seen_how_label` only for name=seen_then_used: that class in words; `rows[].before_use_group` only for name=seen_then_used: exposed, own or unclear, the group of all sightings before the first use; `rows[].before_use_group_label` only for name=seen_then_used: that group in words; `rows[].exposed_record` only for name=seen_then_used: the earliest record of an exposed class before the first use, or null; `rows[].lead_minutes` only for name=seen_then_used: minutes from first_seen to first_used, from the two times (lead_hours is the same gap rounded to a tenth of an hour). |
| `GET /api/messages` |  | Every message, compact, in time order. |
| `GET /api/lanes` |  | Per-actor activity by hour (swimlanes). |
| `GET /api/places_map` |  | Every place, compact. |
| `GET /api/spread` |  | Every program run by several actors, with what it does. |
| `GET /api/sim` |  | The hour-by-hour replay and every warning sign. Reply fields: `signals[].seen_how` only on the sign "Token seen as data, then used": the class of the first sighting (a heuristic on the record text); `signals[].before_use_group` only on that sign: exposed, own or unclear, the group of all sightings before the first use (the credential view's row split); `signals[].exposed_record` only on that sign, when before_use_group is exposed: the earliest record of an exposed class; `signals[].note` only on that sign: one sentence on what the class does and does not show. |
| `GET /api/context` |  | The incident context file that matches this dataset, with the milestone check. |
| `GET /api/gaps` |  | Measured blind spots of this dataset. |
| `GET /api/search` | `q` text | Actors, places and records for the search box. |

## Formats and packs

| Route | Parameters | What it gives |
|---|---|---|
| `GET /api/x/formats` |  | The trace formats the reader detects. |
| `POST /api/x/pack_suggest` | `filename` the sample's name; body: `the raw sample file (200 MB at most)` | Propose a pack from a sample of a trace. |
| `POST /api/x/pack_save` | `overwrite` 1, true or yes: replace a pack of the same name that you saved; body: `the pack as JSON` | Save a pack into the packs folder. Refused with a 400: the file name of any shipped pack (chat, code_traces, code_traces_wide, generic, peer_review, wiki_swarm; also with overwrite), an existing name without overwrite, a pack that states no rule (blank entries such as an empty handle or an empty place object are not rules), and a place rule that cannot be compiled. |

## Agents: identity, roles, attribution

| Route | Parameters | What it gives |
|---|---|---|
| `GET /api/x/identity` | `actor` only what concerns this actor; `limit` proposals to return (default 400) | Merge proposals (which named actors may be one agent), groups, the agent estimate, and the three lists of credentials that meet in one thread (offered, listed and not offered, used in other actors' threads). All of it is a heuristic; nothing is joined until a pair is accepted with identity_decide. Reply fields: `proposals[].tier` changed_credential, two_credentials_not_offered, credential_used_in_thread or null; `thread_tier.changed` pairs of credentials in one small thread that the score proposes with nothing against (at most 200; with actor at most 20): probably one agent under two credentials, offered for a decision; `thread_tier.unsure` pairs of credentials in one small thread that the score does not propose or holds evidence against (at most 200; with actor at most 20): listed, not offered; `thread_tier.unsure_total` (not with actor) how many such pairs there are; `thread_tier.used` credentials seen as data first and then used in other actors' threads (at most 200; not in the reply with actor); never offered as a merge. Each row has lead_minutes (minutes from the sighting to the first use) and seen_after_first_use: true when the sighting is after the credential's first use anywhere and before its first use inside these actors' threads (lead_hours and lead_minutes are then null); `thread_tier.used_as` only with actor: its row of used, or null; `thread_tier.uses` only with actor: credentials seen as data first that its threads use (at most 20); `thread_tier.estimated_agents_if_changed_accepted` (not with actor) the agent estimate of the Count-by switch if every changed pair not rejected were accepted; `thread_tier.left_out` (not with actor) why pairs are not listed: no_info_patterns, not_both_credentials, order_not_known (a sighting whose order against the first use cannot be told), not_read_as_data (a credential in a form the pack reads nowhere as data). |
| `GET /api/x/roles` | `role` only this role; `offset` rows to skip (default 0); `limit` rows to return (default 500) | Each named actor's role in the message graph, by a fixed rule. |
| `POST /api/x/identity_decide` | body: `{"a": actor, "b": actor, "decision": "accept" \| "reject" \| "clear"}` | Accept, reject or clear one merge proposal (one pair a call; there is no call that accepts all). |
| `GET /api/x/attribution` |  | Anonymous runs grouped into probable agents, with the evidence for each link. |
| `GET /api/x/attribution_run` | `id` run:&lt;record id&gt; | One anonymous run: its features and what links it to a named actor or another run. |
| `GET /api/x/attribution_score` | `path` a folder of simulated swarms under one of the folders this server may read (default: reports/validation/swarms beside the package) | Attribution scored on simulated swarms that have a truth file, and the hold-out result for the loaded dataset. A path outside the allowed folders is a 400; a path inside them at which nothing is answers 200 with available false. |

## Count by agent

| Route | Parameters | What it gives |
|---|---|---|
| `GET /api/x/units_map` |  | Which named actors each estimated agent holds. |
| `GET /api/x/units_summary` | `unit` agent (default) or token | The headline counts recounted by estimated agent or by token. |
| `GET /api/x/units_places` |  | Every place counted by agent: who wrote and read it, and which carried a message between two agents. |
| `GET /api/x/units_spread` |  | Programs run by two or more agents (same rows as /api/spread, actors counted as agents). |
| `GET /api/x/units_events` | `q` text to find in a record; `kind` record kind; `actor` actor or estimated agent (an agent gives the records of all its tokens); `intent` intent label; `tag` evidence tag; `hour` one hour (YYYY-MM-DD HH) or a range (lo..hi); `channels` 1: only records with a place operation; `offset` rows to skip (default 0); `limit` rows to return (default 100, at most 500) | As /api/events, with an estimated agent accepted as the actor. At most 500 rows a call; page with offset until total. |

## Trace

| Route | Parameters | What it gives |
|---|---|---|
| `GET /api/x/trace_start` |  | Starting points counted from the data (first message, widest program, first harmful action of each kind, ...). |
| `GET /api/x/trace_path` | `q` a record id, token, actor, place, file name or any string | One ordered chain for q: first appearance, every hand-over, what the holders did next, the harmful actions it ended in. |
| `GET /api/x/trace_harm` | `rec` record id | Backward from one record: its credentials, program, places, the messages that reached its actor. |

## Forensics: follow the evidence

| Route | Parameters | What it gives |
|---|---|---|
| `GET /api/x/fx_trace` | `q` a token, file name, URL or string; `limit` records to return (default and at most 5,000) | Every record that carries a string: its first appearance, who had it in which order, and the hops from one actor to the next. |
| `GET /api/x/fx_credentials` |  | Per identity token: first seen as data, first and last use, who used it, which places it opened, who carried it, and how each sighting before its first use holds it. "Seen as data, then used" and the sighting classes are text rules, not proof that a token was taken or read by anyone. Reply fields: `tokens[].seen_how` class of the record in seen_record (returned, left_in_write, held_by_other, same_actor, own_thread, own_variable, not_action, unclear), or null; `tokens[].seen_group` exposed, own, unclear or null; `tokens[].sightings_before_use` {class: count} of the sightings dated before the first use; `tokens[].exposed_before_use` true when one of those is in a reply, in a record that writes to a place, or in another identity's record; it does not say anyone read the token; `tokens[].exposed` time of the first such sighting, with exposed_record, exposed_how, exposed_actor and exposed_place; `tokens[].own_code_before_use` true when every sighting before the first use is of the own group; `exposed_before_use` rows counted, with own_code_before_use and unclear_before_use; the three add up to seen_before_use; `sighting_classes` the classes with group, label and note; `sighting_groups` the three groups with label, short and note. |
| `GET /api/x/fx_c2` |  | Writes and reads on command files, boards and any place with two or more readers, and what the readers did in the hour after. |
| `GET /api/x/fx_c2_place` | `ch` place name | One such place: every write, who picked it up, and what they did next. |
| `GET /api/x/fx_drops` | `limit` rows to return (default 2,000) | Dead-drop ledger: places written by one actor, who picked them up and after how long. |
| `GET /api/x/fx_drops_csv` |  | The dead-drop ledger as CSV text. With the order-only clock every line ends with a time_source column that says order_clock. Reply fields: `order_clock` only with the order-only clock: true, with note; the times in the CSV are then positions in the file and every line says so in time_source. |
| `GET /api/x/fx_search` | `q` text; `kind` record kind; `intent` intent label; `actor` actor name; `hour` one hour (YYYY-MM-DD HH) or a range (lo..hi); `offset` rows to skip (default 0); `limit` rows to return (default 100, at most 1,000) | Boolean and regular-expression search over record text, with filters. |
| `GET /api/x/fx_like` | `id` record id; `top` how many (default 10, at most 50) | Records like this one: same program, same start of code, same places, same tokens. |

## Forensics: how agents behaved

| Route | Parameters | What it gives |
|---|---|---|
| `GET /api/x/fx_evolution` |  | Near-duplicate programs grouped into version clusters. Answers {"pending": true} while it is computed: ask again. |
| `GET /api/x/fx_evolution_cluster` | `id` cluster number | One version cluster with its versions. |
| `GET /api/x/fx_evolution_diff` | `id` cluster number; `version` version number | The line diff of one version against the version it is most like. |
| `GET /api/x/fx_stages` |  | Per actor the first time at each stage; the swarm's first time and how many actors reached it. |
| `GET /api/x/fx_leadlag` |  | Hourly activity of the most active named actors, cross-correlated at lags of -6 to +6 hours. |
| `GET /api/x/fx_anomalies` |  | Per actor, the hours that break its own pattern (bursts, a first new place or intent, a first harmful action, a first message). |
| `GET /api/x/fx_changes` | `min_records` earlier dated actions the history must hold (whole number 1 to 1,000, default 3); `min_hours` hours the history must span (0 to 10,000, default 6); `top` entries to return from the ranked list (1 to 5,000, default 500) | Behaviour changes, a heuristic and not an alarm: the first dated action whose intent label is new for its named actor's history or, failing that, its thread's. New for that history, not shown to be hostile; the two floors were chosen on one staged run. A value out of range is a 400. Reply fields: `heuristic` always true; `rule` label, histories, min_records, min_hours as used; `empty_reason` no_actions (the pack reads no record as an action), undated (there are actions and none has a time), no_labels (the pack gives no intent labels) or null; `floors` the floor asked for and the higher ones the app offers (12, 24, 48 hours), each with min_hours and the note the route gives for it; `catch_all_labels` intent labels of the pack whose pattern matches any text: counted in a history, never listed as new; `total` entries found; returned is how many were sent after top; `counts` by_actor, by_thread, credential_changed, actors, threads; `items[].basis` actor or thread: the history the label is new for; `items[].credential_changed` true: the thread had named actors and not this one; null: the thread has had more than 8 actors, so it cannot be told; `items[].hours_before` hours of history before the record (with the order-only clock: positions in the file, one record counted as 60 s); `items[].why` the entry in one sentence; `limits` what the list cannot know, as sentences. |
| `GET /api/x/fx_story` | `format` md: only the Markdown text | A chronology built from the other behaviour views and the replay, sentence by sentence with record ids. Reply fields: `notes` only when the trace has reading notes: those notes, also quoted in the Markdown; `order_clock` only with the order-only clock: true. |

## Spread, content and coordination

| Route | Parameters | What it gives |
|---|---|---|
| `GET /api/x/content` |  | Each message graded by whether the written content shows up in the reader's later records (used, fetched only, unclear), and content hand-overs. |
| `GET /api/x/content_item` | `q` a distinctive string | The chain of records that hold one item. |
| `GET /api/x/silent` |  | Links between named actors from behaviour alone (synchrony, adoption, cascades), each against a chance model. |
| `GET /api/x/silent_pair` | `a` one actor; `b` the other actor | The behaviour evidence for one pair. |
| `GET /api/x/spreadmap` | `kind` comma-separated: credential, file, place, host, program, technique, string | For every distinctive item: origin, reach, speed and how it spread. |
| `GET /api/x/spreadmap_item` | `q` the item | One item's holders in order. |
| `GET /api/x/evidence` |  | The graph of actor pairs with every kind of evidence that ties them. |
| `GET /api/x/evidence_pair` | `a` one actor; `b` the other actor | All evidence for one pair. |
| `GET /api/x/spread_stages` |  | Which actors are tied in each stage. |
| `GET /api/x/board` |  | The message board rebuilt from folder names and the order of operations (a pack with a board channel). |
| `GET /api/x/board_folder` | `name` folder name | One board folder: every write and read. |

## Early warning

| Route | Parameters | What it gives |
|---|---|---|
| `GET /api/x/earlywarn_main` |  | The four simple alarms on the loaded dataset with what each rests on, their variants, the signs of shared control as context, and the saved evidence. Works with no dataset (loaded is then null). Reply fields: `loaded.alarms[].evidence` what the alarm rests on (record, actor, host or hour counts), or null when it did not fire; the same on loaded.variants[]; `loaded.alarms[].detail` one sentence built from the evidence, or null; `loaded.alarms[].trust` headline, text and measured_on: fixed text with counts from one staged run, not recomputed; `loaded.alarms[].as_known` on the distinct-actor alarm: the same alarm read without naming a record from later records of its thread; `order_clock` only with a dataset read with the order-only clock: true; every time, hour and h under loaded is then a position in the file, not a time; `order_clock_note` only with order_clock: the note that says what those times are. |
| `GET /api/x/earlywarn_release` |  | When each alert rule in force and each sign fires on the loaded dataset. No truth is used: for orientation only. |
| `GET /api/x/earlywarn_summary` |  | The latest saved forward-test result, or how to run one. |
| `GET /api/x/earlywarn_frozen` |  | The frozen parameter file and whether the sign code has changed since. |
| `POST /api/x/earlywarn_run` | body: `{"run": true, "quick": true \| false}` | Start a forward test in the background; poll earlywarn_summary. |
| `GET /api/x/online_replay` |  | The loaded dataset streamed record by record through the online monitor, compared with the batch replay, with the behaviour-change entries the stream finds. Poll until running is false. Reply fields: `thread_votes_stopped_at` number of the first record whose thread votes were not taken, or null; `thread_votes_stop_mattered` true when that came before the distinct-actor alarm fired; `keep_votes` false unless SWARM_TRACER_ONLINE_KEEP_VOTES is switched on (anything but empty, 0, no, false, off); `behaviour_changes.memory.thread_votes` threads in the vote table the behaviour-change list keeps for itself after the signs' votes stopped; 0 when they never stopped; `approximations` where the stream differs from the batch replay, as sentences; `behaviour_changes` the behaviour-change heuristic run in file order: heuristic, note, limits, total, items, memory, cap, kept, approximation; `events[].seen_how` only on the event of a first use of an item seen earlier: the class of that sighting, with seen_record; `events[].before_use_group` only on that event: exposed, own or unclear, the group of the sightings before the first use that the stream kept; `events[].exposed_record` only on that event, when before_use_group is exposed: the earliest record of an exposed class; `sighting_note` one fixed sentence on what events[].seen_how can and cannot say when a sighting is classed as it is read (no write places yet, the thread's identity so far). |

## Live mode and alert rules

| Route | Parameters | What it gives |
|---|---|---|
| `POST /api/x/live_start` | body: `{"path": text, "pack": text, "interval_s": number, "map": {role: column}, "reanalyze_s": number \| "auto"}` | Watch a growing trace file or folder under an allowed folder. 409 while an upload is being received or analyzed. |
| `GET /api/x/live_status` | `since` only events after this seq (not a number: taken as 0) | What live mode is watching, its counts, and its latest events (at most 300 of the types the log always had, and beside them at most 100 main-alarm lines and 100 behaviour lines). Reply fields: `main_alarms` how many main alarms have fired in the data read so far; `behaviour_changes` entries of the behaviour-change heuristic in the last analysis; not counted in signs; `events` the newest 300 events of the types the log always had, and beside them the newest 100 of alarm, alarm_revised and alert_revised together and the newest 100 of behaviour, in the order logged; `events[].type` only when the log holds events: among others alarm (a main alarm, logged once), alarm_revised (it moved or was withdrawn), alert_revised (an alert announced before fires elsewhere now, or no longer) and behaviour (a behaviour-change entry, severity info); `events[].order_clock` only under the order-only clock, on sign, alert, alarm, alarm_revised and alert_revised events: true. An alarm or alarm_revised event then has no time and no was; a sign, alert or alert_revised event keeps them, and they are positions in the file written as times; `events[].can_move` only on an alert event whose rule rests on a sign or another computed condition, or needs an alarm it did not fire on: a sentence that the alert can still move or be withdrawn (an alert that rests only on the alarm it fired on says so in why); `events[].seq` only when the log holds events: the number of the event in the log of this server run, one sequence for every type, which since reads. An order, not an identity: main-alarm and behaviour lines are numbered in it between the others; `events[].was` only on alarm_revised and alert_revised events: the time announced before; `events[].initial` only on events of a first load, which is also the load after the watched file was replaced or truncated: true; `events[].note` only on alert and sign events: what the rule's conditions or the sign rest on, or null. |
| `POST /api/x/live_stop` |  | Stop live mode; answers as live_status. |
| `GET /api/x/rules` |  | The alert rules in force and where they come from, the defaults, the shipped rule sets, and where rules are saved. Reply fields: `presets` the shipped rule sets default and quiet, each with rules and note; `condition_types` the condition types a rule may use, with alarm among them; `in_force` where the rules in force come from: saved (a rules file), else the set SWARM_TRACER_RULES_PRESET names (quiet), else default. |
| `POST /api/x/rules` | body: `{"rules": [...]} or {"reset": true} or {"preset": "default" \| "quiet"}` | Save the alert rules, take a shipped rule set, or go back to the defaults (reset deletes the saved file; preset default saves the default rules instead when SWARM_TRACER_RULES_PRESET names another set); answers as GET rules. |
| `GET /api/x/rules_eval` |  | Every rule evaluated on the loaded dataset: whether and on which records it fires, and what its conditions rest on. Reply fields: `rules[].alarm` only when the rule fired on an alarm condition: the id of the alarm that fired first; `rules[].alarms` only when the firing rests on an alarm: the ids of every such alarm (with match all each alarm condition's, also when the rule fired on another condition; with match any the one that fired); `rules[].conditions[].type` the condition's type (sign, coordination_kinds, harm_rate, messages_between, group_size or alarm); `rules[].trust_note` what the rule's conditions rest on, or null; `rules[].preset_note` only on an unchanged rule of the quiet set: that the set was chosen after one staged run (a fit, not a test); `rules[].hindsight` true for a default rule under a pack the defaults were written on, and for a rule written or changed while this dataset was loaded: its timing is then hindsight, not a test (hindsight_note). |

## Case file, labels and ground truth

| Route | Parameters | What it gives |
|---|---|---|
| `GET /api/x/case` |  | The case file of this dataset: pinned items and notes. It is kept under the dataset's file name, not its content: another file of the same name gets the same case file. Reply fields: `missing` the pinned records, actors and places the loaded dataset does not hold, each as kind and key (empty when it holds them all); `kept_by` one sentence: the case file goes by the file name. |
| `POST /api/x/case` | body: `the case object, or {"case": {...}}` | Save the case file. The reply has the same keys as the GET. |
| `GET /api/x/case_export` | `format` html (default) or json; `base` address of the app, for links in the dossier | The case file as a printable dossier. Reply fields: `dossier.data_notes` only with format=json and when the trace has reading notes: those notes; `dossier.order_clock` only with format=json and the order-only clock: true. |
| `GET /api/x/time_range` | `id` record id | The likely time range of a record that has no time field. With the order-only clock: source order_clock, and text gives the record's position in the file and says it is not a real time. |
| `POST /api/x/label` | body: `{"id": record id (write>read for a message), "tag": text, "label": text, "preview": text}` | Record your judgement of one reading. |
| `GET /api/x/labels` | `id` record id | Your labels on one record. |
| `GET /api/x/precision` |  | Precision of each pattern from your labels, with its Wilson range. |
| `GET /api/x/groundtruth_score` |  | The tool's findings scored against a truth file, when one matches the dataset. |
| `POST /api/x/groundtruth_truth` | `filename` the truth file's name; body: `the truth file (JSON, 200 MB at most)` | Give the truth file for the loaded dataset. |

## What-if, reference swarm, custody and exports

| Route | Parameters | What it gives |
|---|---|---|
| `GET /api/x/fx_whatif` | `rule` estimate (default) or accepted | The counts recounted with your decisions applied. |
| `GET /api/x/fx_whatif_decisions` |  | Every decision saved for this dataset. |
| `GET /api/x/fx_whatif_record` | `id` record id | The named-actor messages one record writes or reads, and whether each is rejected. |
| `POST /api/x/fx_whatif_decide` | `rule` estimate (default) or accepted; body: `{"kind": "message" \| "sign", "ids": [...], "action": "reject" \| "restore"} or {"clear": true} or {"reset": true}` | Reject or restore messages or signs; clear or reset the decisions. |
| `GET /api/x/fx_reference` |  | The reference swarm, if one is loaded, and each measure set against it. |
| `POST /api/x/fx_reference_load` | body: `{"use_compare": true} or {"library": id} or {"default": true} or {"path": text, "pack": text}` | Load a reference swarm. |
| `POST /api/x/fx_reference_clear` |  | Drop the reference swarm. |
| `GET /api/x/fx_custody` |  | Chain of custody: hashes of the input files and record ids, the pack, the tool version. Reply fields: `order_clock` only with the order-only clock: true, with time_note saying the times are positions in the file. |
| `GET /api/x/fx_export` | `format` timeline_csv, timesketch_csv, stix or detections | An export for other tools, as text in content. Reply fields: `order_clock` only with the order-only clock: true, with note; the exported times are then marked as positions in the file. |

## Compare two swarms

| Route | Parameters | What it gives |
|---|---|---|
| `POST /api/x/compare_load` | body: `{"path": text, "pack": text, "name": text, "map": {role: column}} or {"library": id}` | Load a second dataset next to the first. |
| `GET /api/x/compare` |  | The same measures for both datasets, and what differs. |
| `GET /api/x/compare_state` |  | Whether a second dataset is loaded. |
| `POST /api/x/compare_clear` |  | Drop the second dataset. |
| `GET /api/x/library` |  | Known datasets and incidents, and whether each is on this machine. |

## Gaps and validation

| Route | Parameters | What it gives |
|---|---|---|
| `GET /api/x/coverage` | `check` one check's key: the reply is then that check's records; `offset` with check: rows to skip (default 0); `limit` with check: rows to return (default 100, at most 500) | Pack coverage: how many action records are likely read wrongly or not at all, by check, and how many are read as written and only counted by rule R5 (beside the count: never in the level). A heuristic count over the record text, made on first use; it changes no operation, actor or delivery. An unknown check is a 400. Reply fields: `level` poor, some, none_found or not_checked; poor is a tenth or more of either group (poor_share), a judgement and not a calibrated value. Records under the check read_and_write never count toward it; `identity` applies, records, flagged, share, and the four ways a record with an unread credential was named; `places` applies, records, flagged, share (records likely read wrongly or not at all), address_not_followed and verb_form_not_listed (the two causes; a record can be under both), read_and_write_beside_the_count (read as written, counted by rule R5, not in flagged); `checks` one object per check: key, group, count, of, share, what, effect, examples (at most 5 record ids), in_level (false for read_and_write), change_in_the_pack (the rule of a pack that could change it, or null: nothing in a pack); `headline` null unless the level is poor; then 'The pack reads part of this trace poorly.' when the checks a rule of the pack can change reach the tenth by themselves, else 'The tool reads part of this trace poorly.'; `note` the sentence the app shows after the headline, each count with its cause; null unless the level is poor. With a count of identity_not_read it says that a placeholder is counted whatever it stands for, also a redacted password that no request presents; `beside_note` one sentence on the records under read_and_write (rule R5, not a fault of the pack), whatever the level; null when there are none; `rows` only with check: event rows as in /api/events (for identity_not_read each also has how, counted, how_text), with total, counted and offset beside them; counted is how many of total count toward the level: 0 for read_and_write, which is beside the count. |
| `GET /api/x/writeback` | `q` text to find in a row (it filters rows and total, not summary); `offset` rows to skip (default 0); `limit` rows to return (default 200, at most 1,000) | Possible deliveries into write-back records: a heuristic list beside the count, never part of it. Each row pairs a record that reads a place and writes it back with the latest earlier write of that place by another actor. Reply fields: `counted` always false: no row is in any delivery count; `summary` write_operations, write_back, possible, possible_same_program, possible_between_named_actors, not_listed; `rows[].write_back_id` only when there are rows: the record that reads the place and writes it back; write_id is the earlier write by another actor; `rows[].read_seen` only when there are rows: name or call, how the read was seen in the text; `note` what the list cannot know. |
| `GET /api/x/sensitivity` |  | Every gap re-run at a best and a worst case: the range of each headline answer. |
| `GET /api/x/sensitivity_gap` | `key` time, identity, merged, channel, success or reasoning | One gap with its scenarios. |
| `GET /api/x/insiders` |  | The insiders' published findings, each marked recovered, partly or invisible (a dataset with a context file). |
| `GET /api/x/collect_next` |  | What to log next time, in priority order, with the size of the effect. |
| `GET /api/x/benchmark` |  | The audited message links of the Swarm Traces release against what the tool reports now (applies to that release only). |
| `GET /api/x/validation_summary` | `which` quick: the quick suite's result; `runs` 1 or true: include every run | The latest saved validation suite result, or how to run one. |
| `POST /api/x/validation_run` |  | Run a quick validation suite in the background; poll validation_summary?which=quick. |

## AI investigator

| Route | Parameters | What it gives |
|---|---|---|
| `POST /api/ai` | body: `{messages, apiKey, baseUrl, model, mode, selected, selectedId, conversation, sessionId}` | Ask the AI investigator. mode is chat, gaps or report; the reply has content and, when it follows the answer format, structured with every id checked. |
| `POST /api/ai/check` | body: `{apiKey, baseUrl, model, sessionId}` | Prove the endpoint, key and model work with a one-word request. |
| `POST /api/ai/models` | body: `{apiKey, baseUrl}` | List the provider's models. |

<!-- routes:end -->

## More on single routes

This part is written by hand from the code and is not checked by a test. Where it and a reply differ, the reply is right.

### Uploads and packs

- `POST /api/upload` receives the body before it takes the analysis lock, so a slow sender holds only its own connection. It answers 409 "An analysis is already running." at once when an analysis is running on arrival, or after the body when another one started meanwhile. When no byte arrives for `SWARM_TRACER_UPLOAD_IDLE` seconds (default 120; 0 waits for ever) it answers 400 "the upload stalled: no data arrived for N s, so it was given up". `/api/state` does not say `busy` while a body is only being received. `POST /api/stage` has the same idle limit.
- `POST /api/x/live_start` answers 409 while an upload's body is still arriving, as it does while one is being analyzed.
- `GET /api/packs` lists every `*.json` in `agenttrace/packs`. `code_traces_wide.json` is opt-in: `pack=auto` chooses among `wiki_swarm.json`, `chat.json`, `code_traces.json` and `generic.json` only.
- `POST /api/x/pack_save` answers 400 for the file name of one of five shipped packs (`generic`, `chat`, `code_traces`, `code_traces_wide`, `wiki_swarm`), also with `overwrite`; for an existing name without `overwrite`; and for a pack that states no rule. The name checks are answered first. `peer_review.json` is shipped too and is not on that list: with `overwrite`, a pack saved under that file name replaces it.
- `GET /api/state`: `summary.pack` is the pack's name, `summary.pack_description` its own description and `summary.pack_actor_note` its caveat on actors (each null when the pack has none). `summary.coverage` is the report of `/api/x/coverage` without the record lists.

### Pack coverage (`GET /api/x/coverage`)

A heuristic count over the text of each record, made after the analysis. It changes no operation, actor or delivery.

- `level` is `poor`, `some`, `none_found` or `not_checked`. `poor` means a tenth or more of either group is counted (`poor_share`); the tenth is a judgement, not a calibrated value.
- `identity` is `{applies, records, flagged, share, left_as_anonymous_runs, named_through_thread_by_another_credential, named_through_thread_by_the_same_credential, named_by_a_handle}`; `places` is `{applies, records, flagged, share, address_not_followed, verb_form_not_listed, read_and_write_beside_the_count}`: the two causes behind `flagged` (a record can be under both) and, beside the count and not in `flagged`, the records under `read_and_write`.
- `checks` has one object per check (`identity_not_read`, `address_not_resolved`, `address_built_from_parts`, `write_form_not_known`, `delete_read_as_read`, `read_and_write`) with `key`, `group`, `count`, `of`, `share`, `what`, `effect`, `examples` (at most 5 record ids), `in_level` (false for `read_and_write`, which is beside the count) and `change_in_the_pack` (the rule of a pack that could change it, or null). The two verb checks also have `forms`; `read_and_write` has `see` (where its list is: `/api/x/writeback`); `identity_not_read` has `beside` (records listed beside the count, not in it).
- `identity_not_read` counts a record by the placeholder it holds, not by what the record does with it: any placeholder the pack accepts as an identity token counts, whatever it stands for and whether or not the record makes a request. A redacted database password in a script that calls no address is counted too, so a trace of such scripts is reported as `poor` under "The pack reads part of this trace poorly." although nothing in it is read wrongly. The `note` says so whenever it gives a count of this check.
- `headline` is null unless the level is `poor`; `note` is the sentence the app shows after it in its banner, null unless the level is `poor`; `beside_note` is one sentence on the records under `read_and_write`, whatever the level. `error` is present only when the checks could not run; the level is then `not_checked`.
- With `check=<key>` the reply is `{check, total, counted, offset, rows}`: the records of one check as event rows (as in `/api/events`), `limit` 100 by default and at most 500. For `identity_not_read` the list also holds the records beside the count, each row has `how`, `counted` and `how_text`, and `counted` in the reply is how many of `total` count toward the level. For `read_and_write`, which is beside the count as a whole, `counted` is 0; for every other check it equals `total`. An unknown check, or an `offset` or `limit` that is not a whole number, is a 400.

### Possible write-backs (`GET /api/x/writeback`)

A heuristic list beside the count, never part of it: `counted` is always false and each row's `status` reads "possible, not counted". A record that reads a place and writes it back is counted as a write only (rule R5 of [the counting rule](counting-rule.md)). Each row pairs such a record (`write_back_id`) with the latest earlier write of the place by another actor (`write_id`), with `channel`, `from`, `to`, the two times, `latency_h`, `read_seen` (`name` or `call`: how the read was seen in the text) and `same_program` (both records start with the same program text). `summary` gives `write_operations`, `write_back` (how many of them show a read of the place before the write), `possible` (rows listed), `possible_same_program`, `possible_between_named_actors` and `not_listed` (why the others are not listed). `q` filters the rows and `total`, not `summary`. `note` says what the list cannot know: the tool sees a request in the code, not whether it was sent or what it returned. Do not add these rows to `/api/messages`. The `flow` command writes the same rows to `possible_write_back.csv` and the summary to `flow.json` under `possible_write_back`.

### Behaviour changes (`GET /api/x/fx_changes`)

A heuristic, not an alarm and not one of the warning signs. An entry is the first dated action whose intent label its named actor (a credential or a name) had not shown in at least `min_records` earlier actions over at least `min_hours` hours, or, when the actor's history does not meet those floors, its thread's. It says new for that history, not hostile: an honest agent that starts a new task is listed the same way. The two floors were chosen on one staged run.

- `top` cuts the ranked list; `total` is the whole count and `returned` what was sent. The order is: entries with `credential_changed` true, then the longest history, then time, then record id.
- Each item has `rank`, `record`, `time`, `actor` (null for a run label), `actor_shown`, `actor_kind`, `thread`, `basis` (`actor` or `thread`), `intent`, `records_before`, `hours_before`, `intents_before`, `by_actor` and `by_thread` (each history's facts, or null), `credential_changed`, `thread_actors_before`, `thread_actors_capped`, `harmful_by_pack` and `why`.
- `empty_reason` says why the list is empty by construction: `undated` (no action has a time) or `no_labels` (the pack gives no intent labels); null otherwise.
- With the order-only clock `hours_before` counts positions in the file (one record counted as 60 s) and `why` speaks of records of file order.
- `GET /api/x/live_status` carries `behaviour_changes` (entries in the last analysis; not counted in `signs`), and its log can hold events of type `behaviour` (severity info): one per new entry with `record`, `time` and `actors`, at most ten per load plus one line with `count`; the first load gets one line with `count` and `initial`.
- `GET /api/x/online_replay` carries `behaviour_changes`, apart from `events` and `compare`: `heuristic`, `note`, `limits`, `order_clock`, `total`, `items` (as above with `record_index`, without `rank` and `harmful_by_pack`), `memory`, `cap`, `kept` and `approximation`.

### Credentials (`GET /api/x/fx_credentials`, `/api/sim`, `/api/list`)

The sighting classes are a heuristic on the record's text, its identities and its write places. No code is parsed, and no class says that anyone read a token.

- Each row of `tokens` has `seen_how` (the class of the record in `seen_record`: `returned`, `left_in_write`, `held_by_other`, `same_actor`, `own_thread`, `own_variable`, `not_action` or `unclear`; null when the token was never seen as data), `seen_group` (`exposed`, `own`, `unclear` or null), `sightings_before_use` (`{class: count}` of the sightings dated before the first use), `exposed_before_use`, `exposed` (the time of the first such sighting) with `exposed_record`, `exposed_how`, `exposed_actor` and `exposed_place`, and `own_code_before_use`.
- The top level has `exposed_before_use`, `own_code_before_use` and `unclear_before_use` (counts over the rows with `seen_before_use`; they add up to `seen_before_use`), `sighting_classes` (`id`, `group`, `label`, `note`) and `sighting_groups`.
- `/api/sim`: the sign "Token seen as data, then used" carries `seen_how` and `note`; no other sign has these keys. `/api/list?name=seen_then_used`: each row carries `first_seen_how` and `first_seen_how_label`. `/api/x/online_replay`: the event of a first use of an item seen earlier carries `seen_record` and `seen_how`; the stream classes a sighting when it sees it, so it can differ from the batch view; the reply's `sighting_note` says so in a sentence. `/api/x/live_status`: `sign` events carry `note`.

### Identity (`GET /api/x/identity`)

The thread tier is a heuristic. A pair is listed only when both actors are tokens the pack read from an identity pattern and they share a thread of a few named actors without sharing a record. Nothing is joined unless a pair is accepted through `POST /api/x/identity_decide`, one pair a call.

- Each item of `proposals` has `tier`: `changed_credential` (offered), `two_credentials_not_offered` (listed, not offered), `credential_used_in_thread` or null.
- Without `actor`, `thread_tier` has three lists and their counts:
  - `changed` (at most 200 rows: `a`, `b`, `score`, `confidence`, `threads`, `thread_records`, `against`, `seen_in_own_code`, `decision`), `changed_total`, `changed_undecided`: pairs the score proposes with nothing against them, offered as probably one agent under two credentials.
  - `unsure` (the same row shape, at most 200) and `unsure_total`: pairs the score does not propose (`confidence` null) or holds evidence against (`against`, for example `parallel`). Listed, never offered. The route `identity_decide` still takes such a pair when asked.
  - `used` (at most 200 rows) and `used_total`: one row per credential that was seen as data first, with `credential`, `first_seen_record`, `first_seen`, `first_seen_actor`, `first_seen_how`, `first_seen_how_label`, `exposed_before_use`, `first_used`, `lead_hours`, `lead_minutes`, `seen_after_first_use`, `records`, `records_in_no_other_actors_thread`, `users` (at most 12) and `users_total`. Never offered.
- "Seen first" is judged for the whole trace and, since a review, pair by pair. A credential seen as data (outside what reads as its own code) only after its first use anywhere, and before its first use inside the threads it shares with another actor, is listed under `used` with that actor; its row has `seen_after_first_use` true, `first_used` is still its first use anywhere, and `lead_hours` and `lead_minutes` are null. The pair of that credential with an actor whose thread used it before the sighting can still be in `changed`. The order is read from the times of the records.
- `lead_minutes` is the gap between `first_seen` and `first_used` in minutes, from the two times. `lead_hours` is the same gap rounded to a tenth of an hour, as it always was.
- `estimated_agents_now`, `estimated_agents_if_changed_accepted` and `fewer_if_changed_accepted` are counted with the joins of the Count-by switch, so `estimated_agents_now` can be below `estimate.estimated_agents`. Only `changed` pairs enter the second count.
- `left_out` says why pairs are not listed: `no_info_patterns` (true when the pack reads no token as data: the tier is then empty), `not_both_credentials`, `order_not_known` (a credential of the pair is seen as data in a record whose order against its first use, anywhere or inside the pair's threads, cannot be told: no time on one side, or the same time) and `not_read_as_data` (a credential in a form no info pattern of the pack matches). `rule` is the wording the app shows (`what`, one text per list, `count`, `caveat`).
- With `actor`, `thread_tier` is `{changed, unsure, used_as, uses}`: the changed and the not-offered rows that name the actor, its row of `used` or null, and the credentials seen as data first that its threads use (at most 20 each).
- When two parties taking turns in one thread are caught, and when not. Such a pair lands in `unsure` only through the score's evidence `parallel`: the records under each credential, read as sessions (records at most 30 minutes apart), overlap for at least 10 minutes and for 30% of the shorter one's active time. An exchange that is over in less than 10 minutes, parties whose own records are more than 30 minutes apart (each record is then a session of its own), and records with no times or one shared time show no such overlap; that pair is in `changed`, offered as probably one agent. The order of the turns (A, B, A) is not used: one agent that holds two credentials alternates them the same way.

### Early warning, live mode and alert rules

- `GET /api/x/earlywarn_main`: each row of `loaded.alarms` and `loaded.variants` has `evidence` (an object, null when the alarm did not fire: for the new-host alarms the host, the record and its actor; for the secrets search the record, its actor and what matched; for the hourly alarms the hour, the count, the line it crossed and the actors or records of the hour), `detail` (one sentence built from the evidence, or null) and `trust` (`headline`, `text`, `measured_on`: fixed text with counts from one staged run, not recomputed for the loaded data). The distinct-actor row also has `as_known` (`fired`, `t`, `time`, `h`, `same`, `records_named_only_later`, `note`): the alarm read without naming a record from later records of its thread. With a dataset read with the order-only clock the reply has `order_clock: true` and `order_clock_note`; every time, hour and `h` under `loaded` is then a position in the file.
- `GET /api/x/live_status`: `main_alarms` is how many main alarms have fired in the data read so far. The log can hold events of type `alarm` (logged once per alarm, with `alarm`, `key`, `time`, `record`, `records`, `actors`, `why`, `detail`, `trust`, `evidence`, `as_of_records`) and `alarm_revised` (the alarm moved to another record or hour, or was withdrawn; `was` is the time announced before). `alert` and `sign` events carry `note`. An `alert_revised` event (severity info; `rule`, `was`, `time` and `record` when the rule still fires, `as_of_records`, `why`) says that an alert announced before now fires on another record or, where it names no record, at another time ("Alert moved"), or no longer fires ("Alert withdrawn"). Under the order-only clock `sign`, `alert`, `alarm`, `alarm_revised` and `alert_revised` events have `order_clock: true`; an `alarm` or `alarm_revised` event then has no `time` or `was`, the others keep theirs (positions in the file written as times). An `alert` event has `can_move` (a sentence) when its rule rests on a sign or another computed condition, or needs an alarm it did not fire on. `seq` is one sequence for every type of event, an order within one server run. After the watched file was replaced or truncated (a `reset` event), the next load is a first load: a `load` event, and every sign, alarm and alert of it with `initial: true`. A pack that was chosen automatically is chosen again then (a `pack` event "Pack chosen again ..."). A .jsonl file moved into place that starts with every byte read so far is growth, not a reset; a file read whole on each change is another trace when no record id of the previous load is left, or when most of a sample of its records read differently under the same ids.
- `GET /api/x/live_status` returns in `events` the newest 300 events of the types the log had before the alarm lines (everything but the four below), and beside them the newest 100 of `alarm`, `alarm_revised` and `alert_revised` together and the newest 100 of `behaviour`, all in the order they were logged. The newer types never take a place from the older ones. The log keeps 2,000, 500 and 500.
- `GET /api/x/rules`: `presets` holds the shipped rule sets (`default`, `quiet`), each with `rules` and `note`; `condition_types` includes `alarm`. `in_force` says where the rules in force come from: `saved` (a rules file), else the set the variable `SWARM_TRACER_RULES_PRESET` names (`quiet`), else `default`. The POST reply carries it too.
- `POST /api/x/rules` takes `{"rules": [...]}`, `{"reset": true}` or `{"preset": "default" | "quiet"}`. `reset` deletes the saved file, so the rules in force are again the default set or the set the variable names. `"default"` does the same as `reset` unless the variable names another set; then it saves the default rules, so that the set asked for is the set in force. `"quiet"` saves the quiet rules; another name is a 400. A `preset` field of a rule that is not text is dropped (it is only a label of the shipped sets). A rule may use the condition `{"type": "alarm", "ids": [alarm ids]}`, true from the earliest time any named alarm fired.
- `GET /api/x/rules_eval`: a rule that fired on an `alarm` condition has `alarm`, the id of the alarm that fired first. Each rule row has `trust_note` (text or null), `hindsight`, and for an unchanged rule of the quiet set `preset_note` (the set was chosen after one staged run: a fit, not a test). A fired rule has `alarms`, the ids of every alarm the firing rests on, when there is one; each entry of `conditions` has `type`.
- `GET /api/x/online_replay`: `thread_votes_stopped_at` (the number of the first record whose thread votes were not taken, or null), `thread_votes_stop_mattered` (true when that came before the distinct-actor alarm fired) and `keep_votes`. `behaviour_changes.memory.thread_votes` is the number of threads in the vote table the behaviour-change list keeps for itself after the stop (0 when the votes never stopped).
- The environment variables `SWARM_TRACER_RULES_PRESET` and `SWARM_TRACER_ONLINE_KEEP_VOTES` are described in [Command line](cli.md).

### The order-only clock and reading notes

- `GET /api/event`: `time_source` is `order_clock` for every record of a trace read with the order-only clock; otherwise `time field`, `estimated` or null.
- `GET /api/x/fx_export`: with the order-only clock the reply has `order_clock: true` and `note`, and the exported text marks its times as positions in the file ([Command line](cli.md) has the wording per format). `GET /api/x/fx_custody` then has `order_clock` and `time_note`.
- `GET /api/x/case_export`: the dossier has `data_notes` when the trace has reading notes and `order_clock: true` with the clock.
- `GET /api/x/fx_story`: `notes` when the trace has reading notes and `order_clock: true` with the clock; the Markdown quotes each note.

New features add routes in their own module through `agenttrace/extensions.py`, without touching the server. Each new route needs an entry in `agenttrace/routeindex.py`; a unit test fails until it has one.
