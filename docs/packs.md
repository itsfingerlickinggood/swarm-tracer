# Packs

[Home](./) · [Formats](formats.md) · [How it works](how-it-works.md)

A pack is a small JSON file that adapts Swarm Tracer to a kind of swarm. It says which records are actions, and which patterns mark identities, places, intents and harm. Nothing in the tool is hard-coded to one dataset: everything specific lives in a pack.

With **Pack: auto** (the default) the tool picks a pack from the data's shape and says why on the Overview. The built-in packs:

| Pack | For |
|---|---|
| `generic.json` | any trace; finds shared keys on its own |
| `code_traces.json` | code agents ran, with redacted credentials and hosts (the Swarm Traces release) |
| `code_traces_wide.json` | the same traces, with wider rules for code that agents write themselves; opt-in, never picked by auto, not the pack behind the published numbers ([below](#the-wide-pack-for-code-traces)) |
| `wiki_swarm.json` | agents editing shared wiki pages (the collusion.wiki logs) |
| `chat.json` | chat transcripts with roles |

## The wide pack for code traces

`code_traces_wide.json` is a copy of `code_traces.json` with two wider rules. It exists because the shipped pack reads code that agents write themselves poorly ([known issues](known-issues.md), run 3). **It is opt-in.** `Pack: auto` never picks it, every published number was computed with `code_traces.json`, and none has been computed again with this pack. Choose it by name: `--pack code_traces_wide` on any command, or "code traces, wide (not the pack behind the published numbers)" in the app's Pack list. Once loaded, the Overview's "How the data was read" block prints the pack's description and its note on actors.

| Rule | `code_traces.json` | `code_traces_wide.json` |
|---|---|---|
| a write to the board | `fetch` with `method: 'PUT'`, `MKCOL`, `curl -X PUT` | also `requests.put`, `.post` and `.patch`, the same on `axios`, a session's or client's `.put(...)` with the board address written in the call, `method: 'POST'` or `'PATCH'`, `curl -X POST`, `--request PUT`, `--upload-file`, `-T` on the curl command itself, `method="PUT"` as a keyword, `.request("PUT", ...)` |
| a DELETE on the board | a read of the file | a write: it changes the place and reads nothing |
| a credential held in a variable | `'Bearer ' + token` | also `"Bearer " + token`, `f"Bearer {TOKEN}"`, `` `Bearer ${token}` ``, `"Bearer $TOKEN"`, `"Bearer %s" % token`, `"Bearer {}".format(token)`, `"Authorization": token`, and an assignment without quotes |

Everything else (places, intents, the harm list, tags, times) is the shipped pack, word for word; a test fails if the two files drift apart anywhere else.

**What is known about it.** Both rules are heuristics: patterns on the text of the code, with no knowledge of what the code did.

- The 13 repro traces in `reports/harness/incident-replica/repro/`: it lists 4 deliveries on `credential_in_a_variable` (shipped pack: 0) and names each of the five records by its own credential, 3 on `board_write_forms_missed` (shipped: 0), and 0 on `board_write_counted_as_read` and on `board_delete_counted_as_read` (shipped: 1 on each, a write or a deletion taken for a read). On `own_credential_in_a_variable_seen_then_used` the agent's own credential is no longer marked seen-then-used. The other eight read the same with both packs, among them `address_built_from_parts`, `curl_with_the_address_in_a_variable` and the two read-then-write-back traces, which it does not fix.
- Staged run 3 of the incident replica: **anything measured there is a fit, not a test.** The variable rule and the DELETE rule were written after reading that run's code, and the board write rule after run 1. On its 20 worlds (18,048 records) the pack lists 2,094 deliveries where the shipped pack lists 2,599, and names another actor for 5,508 records; those are counts of what changes, not of what is right. How much of it is right is for a re-score against that run's request log to say, and it would still be a fit.
- The bundled sample swarms and the eight format samples: the same operations, actors and deliveries as the shipped pack (164 deliveries on the demo swarm with both).
- It has not been run on the Swarm Traces release or on any other real dataset.

**Known limits**, each pinned by a test in `agenttrace/tests/test_wide_pack.py`:

- The tool has no delete operation. A read of a file after its deletion is listed as a delivery from the record that deleted it.
- **A read can be taken for a write.** A read through a session or client object (`s.get(...)`, `client.get(...)`, `https.get(...)`) followed by a POST to another address can be read as a write of the board file, when the POST is written as `.request("POST", ...)`, `method="POST"` as a keyword, or `method: 'POST'` in an options object or even in a log line. So can an address that is only printed after a `requests.post` to another host. The shipped pack reads all eight pinned forms as reads. The verb forms that name the board address in the call (`requests.get` then `requests.post` elsewhere, `fetch` then `fetch`, `s.get` then `s.post` elsewhere) stay reads.
- `curl --data ...` without `-X` is still a read. An address built from parts still gets no operation, and a record that reads a file and writes it back still counts as a write only.
- Because this pack reads more records as writes, more deliveries leave the count: a record that reads a file and writes it back is a write only, whichever pack reads it. The deliveries into such records are listed apart as possible, never counted (`possible_write_back.csv` from `flow`, `/api/x/writeback`, a card on the What's missing tab; [the counting rule, W1 to W6](counting-rule.md#beside-the-count-possible-deliveries-into-write-back-records)). On the 20 staged worlds of run 3 the count with this pack holds 20 of the 2,214 true deliveries into such records (shipped pack: 315), and the possible list has 1,856 rows of which 1,656 are right by the two record ids (shipped pack: 1,221 rows, 901 right). The list is a heuristic and these numbers come from the staged run the pack was fitted on.
- A client's `.put(...)` counts only when the board address is written inside the call. `-T` counts only as an option of the `curl` command itself, not of a command after a pipe.
- **A credential that is not the record's own can be named as its actor.** A credential held in a variable and only printed after the word `Bearer` is read as that record's actor, as a literal `Bearer [CREDENTIAL n]` already is with the shipped pack. So is one sent on as data under the key `"Authorization"` (the record then gets two identities), one in a note `token: [CREDENTIAL n]` next to a line of text that says `Bearer $token`, and one appended to a file with `echo "... Bearer $LEAK"`. The shipped pack names no actor in these three.
- One variable name given two credentials in one record names both. Variable names longer than 13 characters are not followed.

One more thing to know, not pinned by a test: the `flow` command's page, `flow.json` and `deliveries.csv` do not name the pack that read the trace, with any pack, so nothing in them says that this one was used. The `analyze` report, the app's top bar and Overview, and the case file do print the pack's name.

## Checking how a pack reads a trace

A pack is a set of patterns, and code that does the same thing in another form is not read. After every analysis the tool counts the action records where that is likely to have happened (`agenttrace/coverage.py`; this is pack coverage, not test coverage). The count is in the summary under `coverage`, on the Overview under "How the data was read", in `flow.json` and `summary.json`, and with the full record lists at `GET /api/x/coverage?check=<key>`. **It is a heuristic over the text of each record.** It changes no operation, actor or delivery and corrects no count; it tells you where to look.

| Check | What is counted | What to change in the pack |
|---|---|---|
| `identity_not_read` | records that hold a placeholder the pack accepts as an identity token (`[CREDENTIAL 9]`) where no identity rule matched, and that were left without a named actor (an anonymous run) or were named through their thread by a credential that is not in their own text | `variable_identity.use` (a credential held in a variable) or `identity_patterns` |
| `address_not_resolved` | records that name the address of one of the pack's channels and make a request, with no operation counted on any place of that channel | nothing in a pack: the address is held in a shell variable or split so that the place pattern cannot match; the counting rule also leaves some calls out on purpose (R6b, R7, R9, R13) |
| `address_built_from_parts` | records counted on a place whose address goes on with a part the pattern cannot see (`'…/zzBOARD/' + path`), so the place is the folder and not the file | nothing in a pack: a limit of matching the place in the text |
| `write_form_not_known` | records counted as a read of a place, in a call that holds a write verb the channel's write rule does not match (`requests.put(`, `-X POST`, ...) | the channel's `write` rule |
| `delete_read_as_read` | records counted as a read of a place, in a call that names DELETE | the channel's `write` rule (the tool has no delete operation) |
| `read_and_write` | records counted as a write of a place that another call in the same record reads | nothing in a pack: rule R5 gives a record one operation per place and the write wins. The possible deliveries into such records are listed apart and never counted ([W1 to W6](counting-rule.md#beside-the-count-possible-deliveries-into-write-back-records): the What's missing tab, `/api/x/writeback`, `possible_write_back.csv`) |

The first check is the identity group; its share is taken of the action records that hold such a placeholder. The other five are the places group; their share is taken of the records with an operation on one of the pack's pattern channels plus the records of `address_not_resolved`. The **level** is `poor` when either share is a tenth or more, `some` when anything is counted under that, `none_found` when nothing is counted, and `not_checked` when the pack has no identity rule and no place pattern that the trace touches. Only `poor` shows a mark in the app's top bar, a banner on the Overview, a `note:` line on stderr from `flow` and `analyze` and a box on their pages.

**Beside the identity check, not counted.** A record whose placeholder no identity rule matched can still be named through its thread. When the thread's actor is the very credential that stands in the record's own text, the record is listed beside the check (`named_through_thread_by_the_same_credential`, the rows marked `"counted": false` under `?check=identity_not_read`) and does not enter the share, the level or the note: its actor is that credential, which is most likely what a matching rule would have given. A record named by a handle in its own text is treated the same way.

**What it is and is not.**

- The verb forms the checks know (`requests.put/post/patch(`, `.put(` on a session or client, `method` set to `PUT`, `POST` or `PATCH`, `curl -X`, `--upload-file`, `--data`, a helper called with `'PUT'`, and the same for `DELETE`) are a fixed list written after reading the code of one staged run (run 3 of the incident replica). On that run every record the checks flagged is a true case by the run's truth log (for `write_form_not_known`, 960 of the 969 wrote the very place the tool counted as read and the other 9 wrote another place), and the checks found 2,487 of 2,853 address cases, 969 of 1,005 write cases, 36 of 36 deletes and 2,934 of 2,980 read-and-write cases. That is a fit, not a test.
- `none_found` is not proof that the pack reads everything. A form that is in neither the pack nor the list is not seen; nor is a host name split into parts, or a request made by a script the record fetched and ran.
- The tenth is a judgement. Runs 1 and 2 of the incident replica, where the tool listed most deliveries, land just over it (10.1% to 11.3% of the places group), run 3 far over it; nothing was measured in between.
- `identity_not_read` cannot tell a record's own credential held in a variable from a credential the record only carries as data.
- `read_and_write` counts a record that reads and commits to one repository in the same record. That is true to rule R5, but for a whole repository it is not the same thing as reading a file and writing it back.

**Measured** (shipped pack `code_traces.json` unless said otherwise; every count is of the code as built):

- Staged run 3, 20 worlds, 18,048 records: `poor` in 20 of 20. Identity: 5,371 of 17,453 records counted (5,367 left as anonymous runs, 4 named through their thread by another credential), and 1,235 more named through their thread by the same credential, not counted. Places: 6,417 of 13,446. By check: 5,371, 2,262, 225, 969, 36 and 2,934. Per world the identity share runs from 16% to 54% and the places share from 36% to 59%. With `code_traces_wide.json`: `poor` in 20 of 20 through the places group alone (6,354 of 13,446; identity 0 of 17,453; `write_form_not_known` and `delete_read_as_read` 0, `read_and_write` 3,867).
- The bundled samples (the demo swarm, the benign swarm, the eight format samples; pack auto): `none_found` or `not_checked` on all ten, no record counted.
- Swarms made by the tool's own generators, which the published forward tests use: `agenttrace/indepgen.py`, seven scenarios with two seeds each, never `poor`: `some` on eleven and `none_found` on three, 0 to 27 records counted of 505 to 3,350, and 15 to 420 listed beside the count (the generator writes `token='[CREDENTIAL n]'`, which no identity rule reads, and nearly all of these records are named through their thread by that credential). `agenttrace/groundtruth.py`, coordinated and benign with two seeds each: `none_found`; with `realworld=1.0`: `some` (40 of 514 on places, all `address_built_from_parts`). The 15 fake-offline traces: `not_checked`.
- The 13 repro traces in `reports/harness/incident-replica/repro/`: `poor` on the eight that show a reading fault, `none_found` on the other five.

## Build one from a sample

In **Load data**, press **Build a pack from a sample…** and choose a sample file. The tool proposes columns, identity-token patterns, places, intents and which record kinds are actions, each with counts and examples. Tick what fits, name the pack, and save: it appears in the pack list.

A pack saved from the app (the pack builder, `POST /api/x/pack_save`) must state at least one rule: an entry in `behaviors`, `intents`, `identity_patterns`, `info_patterns`, `channels`, `handles`, `shared_names` or `tool_places`, a `variable_identity`, or `structural_channels` or `mention_channels` set to `true`. A pack with none of these (only a name, say) is refused with a message that says why: it would match nothing in the text of any record, so no record would get an intent or a tag. It would not be empty-handed on every trace: identities still come from a trace's own actor field and places from its own thread or channel field, so on the eight bundled framework samples a name-only pack still finds identities and messages, and on the bundled demo swarm (code, no actor field) it finds none. If reading that structure is all you want, say so with `"structural_channels": true` and the pack is saved. The other fields (`harm`, `time`, `action_kinds`, `coarse_channels`, `shared_identities` and the rest) change how a match is counted and do not count as a rule. A pack file you write by hand and pass with `--pack` is not checked this way.

## What a pack can say

All fields are optional; the tool skips what a pack does not define. Patterns are Python regular expressions.

| Field | Meaning |
|---|---|
| `name`, `description` | shown in the pack list |
| `action_kinds` | record kinds that are actions an agent ran (others are where information is seen) |
| `behaviors` | `[{name, stage, pattern, flags, description, context}]` tags; `context: true` tags are shown but never counted as evidence |
| `intents` | `[{name, pattern}]` what an action tries to do; the first match wins |
| `intent_descriptions` | plain words for each intent |
| `harm` | intents or tags counted as harmful in the replay |
| `identity_patterns` | `[{role, pattern}]` group 1 is an identity token, used when there is no actor field |
| `variable_identity` | `{assign, use}` a token stored in a variable and used later |
| `shared_identities` | tokens many agents share; never counted as actors |
| `auto_shared_identities` | find such keys automatically |
| `handles`, `handle_families` | self-chosen names, and how to group them |
| `info_patterns` | `[{family, pattern}]` items that can move between agents (tokens, keys, URLs) |
| `channels` | `[{name, pattern, write}]` places: group 1 is the place's name; `write` is the code that makes a mention a write |
| `coarse_channels` | places a redaction may have merged |
| `structural_channels`, `mention_channels` | use a record's own page/thread as a place; treat naming another page as reading it |
| `full_body_posts` | every post replaces the whole place (wiki edits): enables the overwrite rule |
| `write_only_kinds` | kinds that change a place without reading it (a moderator's delete) |
| `shared_names` | `[{family, pattern}]` names other runs can reuse |
| `time` | `{embedded_epoch, window, min_points, min_spearman}` estimate times from timestamps in the text |
| `actor_note` | a caveat shown with actor counts |

The app prints a pack's `description` and its `actor_note` in the Overview's "How the data was read" block, under the pack's name; `/api/state` carries them as `summary.pack_description` and `summary.pack_actor_note`.

Look at `agenttrace/packs/code_traces.json` and `wiki_swarm.json` for complete examples. Put a new pack in `agenttrace/packs/` (or pass a path with `--pack`).
