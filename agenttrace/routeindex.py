"""Every route the server answers, with one line on what it gives and the parameters it reads.

    GET /api/routes[?q=text]                 the list as JSON
    python3 -m agenttrace routes [text]      the same list on the command line (--json, --markdown, --update-docs)

Which routes exist is read from the server's own dispatch tables each time (server.CORE_ROUTES, server.VIEWS,
server.XGET and server.XPOST), so a route cannot be missing from the list: one that nobody described is listed with
about null and a note that says so. What each route is for is written here by hand, in ROUTES; the reply fields a
caller most often asks about are in FIELDS.

What the unit tests hold to the code (agenttrace/tests/test_routeindex.py): every route has an entry and every entry
a route; the query parameters an entry lists are exactly the ones a static scan finds its handler reading; the row
caps printed are the server's; docs/api.md holds the generated tables. What they cannot hold: that a description is
true, the fields of a POST body, and the reply fields in FIELDS. Those are written by hand from the handler's code.

A new route needs an entry in ROUTES, then `python3 -m agenttrace routes --update-docs`.
"""
import ast
import importlib
import inspect
import re

GROUPS = ["Dataset", "Records, actors and places", "Formats and packs", "Agents: identity, roles, attribution",
          "Count by agent", "Trace", "Forensics: follow the evidence", "Forensics: how agents behaved",
          "Spread, content and coordination", "Early warning", "Live mode and alert rules",
          "Case file, labels and ground truth", "What-if, reference swarm, custody and exports",
          "Compare two swarms", "Gaps and validation", "AI investigator"]

PAGE = "rows to skip (default 0)"
HOUR = "one hour (YYYY-MM-DD HH) or a range (lo..hi)"
FILTERS = {"q": "text to find in a record", "kind": "record kind", "actor": "actor name", "intent": "intent label",
           "tag": "evidence tag", "hour": HOUR, "channels": "1: only records with a place operation"}

# Row caps of the paged lists: {events}, {pairs} and {list} in a text are filled from server.MAX_ROWS, and
# {units_events} from UNITS_EVENTS_MAX. agenttrace/units.py may not be edited, so that one is a copy of the number
# in units._events_get; a unit test pins the two together.
UNITS_EVENTS_MAX = 500
CAPS = {("GET", "/api/events"): "events", ("GET", "/api/pairs"): "pairs", ("GET", "/api/list"): "list",
        ("GET", "/api/x/units_events"): "units_events"}

# (method, path): (group, {query parameter: what it is}, what the route gives, body of a POST or None)
ROUTES = {
    # ---------------------------------------------------------------- Dataset
    ("GET", "/api/routes"): ("Dataset", {"q": "only routes whose method, path, group or description contains this text"},
        "This list: every route, what it gives and the query parameters it reads. Needs no dataset.", None),
    ("GET", "/api/packs"): ("Dataset", {},
        "Every pack file in the packs folder (file, name, description) with auto first, and the AI defaults.", None),
    ("GET", "/api/state"): ("Dataset", {},
        "The loaded dataset's summary, or {\"loaded\": false} (with busy: true while an analysis runs). summary.load_id tells one load "
        "from the next, also when both files have the same name.", None),
    ("POST", "/api/upload"): ("Dataset", {"filename": "the file's name (its extension picks the reader)", "pack": "a pack file name, or auto",
                                           "map": "JSON object {role: column}"},
        "Analyze one trace file and return the summary. Replaces the dataset now loaded. The body is received before the analysis "
        "lock is taken; a body with no byte for the idle limit (120 s unless SWARM_TRACER_UPLOAD_IDLE says otherwise, 0 to 86,400; "
        "0 or less is no limit) is given up with a 400, or with the 413 when it was declared larger than the upload limit. A 409 says "
        "an analysis is already running, or that as many bodies are arriving as the server takes at once (4 unless "
        "SWARM_TRACER_MAX_RECEIVING says otherwise, 1 to 64; uploads and staged files counted together); the body is then read and "
        "dropped, and nothing is stored.", "the raw file"),
    ("POST", "/api/stage"): ("Dataset", {"batch": "an id you choose for the folder (letters and digits)", "filename": "the file's name"},
        "Receive one file of a folder upload (the same idle limit and the same cap on bodies arriving at once as /api/upload, "
        "with the same 400, 413 and 409). Follow with /api/analyze.", "the raw file"),
    ("POST", "/api/analyze"): ("Dataset", {"batch": "the id used with /api/stage", "pack": "a pack file name, or auto",
                                            "map": "JSON object {role: column}", "name": "a name to show for the dataset"},
        "Analyze the files staged under one batch id as one dataset.", None),
    # ---------------------------------------------------------------- Records, actors and places
    ("GET", "/api/events"): ("Records, actors and places", dict(FILTERS, offset=PAGE, limit="rows to return (default 100, at most {events})"),
        "Records that match, with facets and an hourly histogram of the matches. At most {events} rows a call: a larger limit is "
        "cut to {events} without an error. The answer carries total and offset: add the rows received to offset and ask again "
        "until you hold total rows.", None),
    ("GET", "/api/event"): ("Records, actors and places", {"id": "record id", "lite": "any value: cut the record text to 600 characters (else 20,000)"},
        "One record traced and explained (explain), with the spans that set each reading (why). 404 when no record has the id.", None),
    ("GET", "/api/actor"): ("Records, actors and places", {"a": "actor name"},
        "One actor's profile: activity, messages, partners, places, programs, signals.", None),
    ("GET", "/api/place"): ("Records, actors and places", {"ch": "place (channel) name"},
        "One place: every write and read, and the messages through it.", None),
    ("GET", "/api/pairs"): ("Records, actors and places", {"q": "text to find in a pair", "all": "1: also pairs with an anonymous side",
                                                            "offset": PAGE, "limit": "rows to return (default 50, at most {pairs})"},
        "Every sender-receiver pair (named actors only unless all=1). At most {pairs} rows a call; page with offset until total.", None),
    ("GET", "/api/conversation"): ("Records, actors and places", {"a": "one actor", "b": "the other actor"},
        "All messages between two actors, both directions, with record ids.", None),
    ("GET", "/api/list"): ("Records, actors and places", {"name": "identities, channels, content_spread, seen_then_used, carried_edges, "
                                                                   "shared_places, reply_edges or overwrites",
                                                           "q": "text to find in a row", "offset": PAGE,
                                                           "limit": "rows to return (default 100, at most {list})"},
        "Any full list by name (409 for a name that is not a list). At most {list} rows a call; page with offset until total.", None),
    ("GET", "/api/messages"): ("Records, actors and places", {}, "Every message, compact, in time order.", None),
    ("GET", "/api/lanes"): ("Records, actors and places", {}, "Per-actor activity by hour (swimlanes).", None),
    ("GET", "/api/places_map"): ("Records, actors and places", {}, "Every place, compact.", None),
    ("GET", "/api/spread"): ("Records, actors and places", {}, "Every program run by several actors, with what it does.", None),
    ("GET", "/api/sim"): ("Records, actors and places", {}, "The hour-by-hour replay and every warning sign.", None),
    ("GET", "/api/context"): ("Records, actors and places", {}, "The incident context file that matches this dataset, with the milestone check.", None),
    ("GET", "/api/gaps"): ("Records, actors and places", {}, "Measured blind spots of this dataset.", None),
    ("GET", "/api/search"): ("Records, actors and places", {"q": "text"}, "Actors, places and records for the search box.", None),
    # ---------------------------------------------------------------- Formats and packs
    ("GET", "/api/x/formats"): ("Formats and packs", {}, "The trace formats the reader detects.", None),
    ("POST", "/api/x/pack_suggest"): ("Formats and packs", {"filename": "the sample's name"},
        "Propose a pack from a sample of a trace.", "the raw sample file (200 MB at most)"),
    ("POST", "/api/x/pack_save"): ("Formats and packs", {"overwrite": "1, true or yes: replace a pack of the same name that you saved"},
        "Save a pack into the packs folder. Refused with a 400: the file name of any shipped pack (chat, code_traces, "
        "code_traces_wide, generic, peer_review, wiki_swarm; also with overwrite), an existing name without overwrite, a pack that "
        "states no rule (blank entries such as an empty handle or an empty place object are not rules), and a place rule that "
        "cannot be compiled.",
        "the pack as JSON"),
    # ---------------------------------------------------------------- Agents
    ("GET", "/api/x/identity"): ("Agents: identity, roles, attribution", {"actor": "only what concerns this actor", "limit": "proposals to return (default 400)"},
        "Merge proposals (which named actors may be one agent), groups, the agent estimate, and the three lists of credentials that "
        "meet in one thread (offered, listed and not offered, used in other actors' threads). All of it is a heuristic; nothing is "
        "joined until a pair is accepted with identity_decide.", None),
    ("GET", "/api/x/roles"): ("Agents: identity, roles, attribution", {"role": "only this role", "offset": PAGE, "limit": "rows to return (default 500)"},
        "Each named actor's role in the message graph, by a fixed rule.", None),
    ("POST", "/api/x/identity_decide"): ("Agents: identity, roles, attribution", {},
        "Accept, reject or clear one merge proposal (one pair a call; there is no call that accepts all).",
        '{"a": actor, "b": actor, "decision": "accept" | "reject" | "clear"}'),
    ("GET", "/api/x/attribution"): ("Agents: identity, roles, attribution", {},
        "Anonymous runs grouped into probable agents, with the evidence for each link.", None),
    ("GET", "/api/x/attribution_run"): ("Agents: identity, roles, attribution", {"id": "run:<record id>"},
        "One anonymous run: its features and what links it to a named actor or another run.", None),
    ("GET", "/api/x/attribution_score"): ("Agents: identity, roles, attribution",
        {"path": "a folder of simulated swarms under one of the folders this server may read (default: reports/validation/swarms beside the package)"},
        "Attribution scored on simulated swarms that have a truth file, and the hold-out result for the loaded dataset. A path "
        "outside the allowed folders is a 400; a path inside them at which nothing is answers 200 with available false.", None),
    # ---------------------------------------------------------------- Count by agent
    ("GET", "/api/x/units_map"): ("Count by agent", {}, "Which named actors each estimated agent holds.", None),
    ("GET", "/api/x/units_summary"): ("Count by agent", {"unit": "agent (default) or token"},
        "The headline counts recounted by estimated agent or by token.", None),
    ("GET", "/api/x/units_places"): ("Count by agent", {}, "Every place counted by agent: who wrote and read it, and which carried a message between two agents.", None),
    ("GET", "/api/x/units_spread"): ("Count by agent", {}, "Programs run by two or more agents (same rows as /api/spread, actors counted as agents).", None),
    ("GET", "/api/x/units_events"): ("Count by agent", dict(FILTERS, actor="actor or estimated agent (an agent gives the records of all its tokens)",
                                                             offset=PAGE, limit="rows to return (default 100, at most {units_events})"),
        "As /api/events, with an estimated agent accepted as the actor. At most {units_events} rows a call; page with offset until total.", None),
    # ---------------------------------------------------------------- Trace
    ("GET", "/api/x/trace_start"): ("Trace", {}, "Starting points counted from the data (first message, widest program, first harmful action of each kind, ...).", None),
    ("GET", "/api/x/trace_path"): ("Trace", {"q": "a record id, token, actor, place, file name or any string"},
        "One ordered chain for q: first appearance, every hand-over, what the holders did next, the harmful actions it ended in.", None),
    ("GET", "/api/x/trace_harm"): ("Trace", {"rec": "record id"},
        "Backward from one record: its credentials, program, places, the messages that reached its actor.", None),
    # ---------------------------------------------------------------- Forensics: follow the evidence
    ("GET", "/api/x/fx_trace"): ("Forensics: follow the evidence", {"q": "a token, file name, URL or string", "limit": "records to return (default and at most 5,000)"},
        "Every record that carries a string: its first appearance, who had it in which order, and the hops from one actor to the next.", None),
    ("GET", "/api/x/fx_credentials"): ("Forensics: follow the evidence", {},
        "Per identity token: first seen as data, first and last use, who used it, which places it opened, who carried it, and how "
        "each sighting before its first use holds it. \"Seen as data, then used\" and the sighting classes are text rules, not "
        "proof that a token was taken or read by anyone.", None),
    ("GET", "/api/x/fx_c2"): ("Forensics: follow the evidence", {}, "Writes and reads on command files, boards and any place with two or more readers, and what the readers did in the hour after.", None),
    ("GET", "/api/x/fx_c2_place"): ("Forensics: follow the evidence", {"ch": "place name"}, "One such place: every write, who picked it up, and what they did next.", None),
    ("GET", "/api/x/fx_drops"): ("Forensics: follow the evidence", {"limit": "rows to return (default 2,000)"}, "Dead-drop ledger: places written by one actor, who picked them up and after how long.", None),
    ("GET", "/api/x/fx_drops_csv"): ("Forensics: follow the evidence", {},
        "The dead-drop ledger as CSV text. With the order-only clock every line ends with a time_source column that says order_clock.", None),
    ("GET", "/api/x/fx_search"): ("Forensics: follow the evidence", {"q": "text", "kind": "record kind", "intent": "intent label", "actor": "actor name",
                                                                      "hour": HOUR, "offset": PAGE, "limit": "rows to return (default 100, at most 1,000)"},
        "Boolean and regular-expression search over record text, with filters.", None),
    ("GET", "/api/x/fx_like"): ("Forensics: follow the evidence", {"id": "record id", "top": "how many (default 10, at most 50)"},
        "Records like this one: same program, same start of code, same places, same tokens.", None),
    # ---------------------------------------------------------------- Forensics: how agents behaved
    ("GET", "/api/x/fx_evolution"): ("Forensics: how agents behaved", {}, "Near-duplicate programs grouped into version clusters. Answers {\"pending\": true} while it is computed: ask again.", None),
    ("GET", "/api/x/fx_evolution_cluster"): ("Forensics: how agents behaved", {"id": "cluster number"}, "One version cluster with its versions.", None),
    ("GET", "/api/x/fx_evolution_diff"): ("Forensics: how agents behaved", {"id": "cluster number", "version": "version number"}, "The line diff of one version against the version it is most like.", None),
    ("GET", "/api/x/fx_stages"): ("Forensics: how agents behaved", {}, "Per actor the first time at each stage; the swarm's first time and how many actors reached it.", None),
    ("GET", "/api/x/fx_leadlag"): ("Forensics: how agents behaved", {}, "Hourly activity of the most active named actors, cross-correlated at lags of -6 to +6 hours.", None),
    ("GET", "/api/x/fx_anomalies"): ("Forensics: how agents behaved", {}, "Per actor, the hours that break its own pattern (bursts, a first new place or intent, a first harmful action, a first message).", None),
    ("GET", "/api/x/fx_changes"): ("Forensics: how agents behaved",
        {"min_records": "earlier dated actions the history must hold (whole number 1 to 1,000, default 3)",
         "min_hours": "hours the history must span (0 to 10,000, default 6)",
         "top": "entries to return from the ranked list (1 to 5,000, default 500)"},
        "Behaviour changes, a heuristic and not an alarm: the first dated action whose intent label is new for its named actor's "
        "history or, failing that, its thread's. New for that history, not shown to be hostile; the two floors were chosen on one "
        "staged run. A value out of range is a 400.", None),
    ("GET", "/api/x/fx_story"): ("Forensics: how agents behaved", {"format": "md: only the Markdown text"}, "A chronology built from the other behaviour views and the replay, sentence by sentence with record ids.", None),
    # ---------------------------------------------------------------- Spread, content and coordination
    ("GET", "/api/x/content"): ("Spread, content and coordination", {},
        "Each message graded by whether the written content shows up in the reader's later records (used, fetched only, unclear), and content hand-overs.", None),
    ("GET", "/api/x/content_item"): ("Spread, content and coordination", {"q": "a distinctive string"}, "The chain of records that hold one item.", None),
    ("GET", "/api/x/silent"): ("Spread, content and coordination", {},
        "Links between named actors from behaviour alone (synchrony, adoption, cascades), each against a chance model.", None),
    ("GET", "/api/x/silent_pair"): ("Spread, content and coordination", {"a": "one actor", "b": "the other actor"}, "The behaviour evidence for one pair.", None),
    ("GET", "/api/x/spreadmap"): ("Spread, content and coordination", {"kind": "comma-separated: credential, file, place, host, program, technique, string"},
        "For every distinctive item: origin, reach, speed and how it spread.", None),
    ("GET", "/api/x/spreadmap_item"): ("Spread, content and coordination", {"q": "the item"}, "One item's holders in order.", None),
    ("GET", "/api/x/evidence"): ("Spread, content and coordination", {}, "The graph of actor pairs with every kind of evidence that ties them.", None),
    ("GET", "/api/x/evidence_pair"): ("Spread, content and coordination", {"a": "one actor", "b": "the other actor"}, "All evidence for one pair.", None),
    ("GET", "/api/x/spread_stages"): ("Spread, content and coordination", {}, "Which actors are tied in each stage.", None),
    ("GET", "/api/x/board"): ("Spread, content and coordination", {}, "The message board rebuilt from folder names and the order of operations (a pack with a board channel).", None),
    ("GET", "/api/x/board_folder"): ("Spread, content and coordination", {"name": "folder name"}, "One board folder: every write and read.", None),
    # ---------------------------------------------------------------- Early warning
    ("GET", "/api/x/earlywarn_main"): ("Early warning", {},
        "The four simple alarms on the loaded dataset with what each rests on, their variants, the signs of shared control as "
        "context, and the saved evidence. Works with no dataset (loaded is then null).", None),
    ("GET", "/api/x/earlywarn_release"): ("Early warning", {}, "When each alert rule in force and each sign fires on the loaded dataset. No truth is used: for orientation only.", None),
    ("GET", "/api/x/earlywarn_summary"): ("Early warning", {}, "The latest saved forward-test result, or how to run one.", None),
    ("GET", "/api/x/earlywarn_frozen"): ("Early warning", {}, "The frozen parameter file and whether the sign code has changed since.", None),
    ("POST", "/api/x/earlywarn_run"): ("Early warning", {}, "Start a forward test in the background; poll earlywarn_summary.", '{"run": true, "quick": true | false}'),
    ("GET", "/api/x/online_replay"): ("Early warning", {},
        "The loaded dataset streamed record by record through the online monitor, compared with the batch replay, with the "
        "behaviour-change entries the stream finds. Poll until running is false.", None),
    # ---------------------------------------------------------------- Live mode and alert rules
    ("POST", "/api/x/live_start"): ("Live mode and alert rules", {},
        "Watch a growing trace file or folder under an allowed folder. 409 while an upload is being received or analyzed.",
        '{"path": text, "pack": text, "interval_s": number, "map": {role: column}, "reanalyze_s": number | "auto"}'),
    ("GET", "/api/x/live_status"): ("Live mode and alert rules", {"since": "only events after this seq (not a number: taken as 0)"},
        "What live mode is watching, its counts, and its latest events (at most 300 of the types the log always had, and beside "
        "them at most 100 main-alarm lines and 100 behaviour lines).", None),
    ("POST", "/api/x/live_stop"): ("Live mode and alert rules", {}, "Stop live mode; answers as live_status.", None),
    ("GET", "/api/x/rules"): ("Live mode and alert rules", {}, "The alert rules in force and where they come from, the defaults, the shipped rule sets, and where rules are saved.", None),
    ("POST", "/api/x/rules"): ("Live mode and alert rules", {},
        "Save the alert rules, take a shipped rule set, or go back to the defaults (reset deletes the saved file; preset default "
        "saves the default rules instead when SWARM_TRACER_RULES_PRESET names another set); answers as GET rules.",
        '{"rules": [...]} or {"reset": true} or {"preset": "default" | "quiet"}'),
    ("GET", "/api/x/rules_eval"): ("Live mode and alert rules", {}, "Every rule evaluated on the loaded dataset: whether and on which records it fires, and what its conditions rest on.", None),
    # ---------------------------------------------------------------- Case file, labels and ground truth
    ("GET", "/api/x/case"): ("Case file, labels and ground truth", {}, "The case file of this dataset: pinned items and notes. It is kept under the "
        "dataset's file name, not its content: another file of the same name gets the same case file.", None),
    ("POST", "/api/x/case"): ("Case file, labels and ground truth", {}, "Save the case file. The reply has the same keys as the GET.", "the case object, or {\"case\": {...}}"),
    ("GET", "/api/x/case_export"): ("Case file, labels and ground truth", {"format": "html (default) or json", "base": "address of the app, for links in the dossier"},
        "The case file as a printable dossier.", None),
    ("GET", "/api/x/time_range"): ("Case file, labels and ground truth", {"id": "record id"}, "The likely time range of a record that has no time field. With the order-only clock: source order_clock, and text gives the "
        "record's position in the file and says it is not a real time.", None),
    ("POST", "/api/x/label"): ("Case file, labels and ground truth", {}, "Record your judgement of one reading.",
        '{"id": record id (write>read for a message), "tag": text, "label": text, "preview": text}'),
    ("GET", "/api/x/labels"): ("Case file, labels and ground truth", {"id": "record id"}, "Your labels on one record.", None),
    ("GET", "/api/x/precision"): ("Case file, labels and ground truth", {}, "Precision of each pattern from your labels, with its Wilson range.", None),
    ("GET", "/api/x/groundtruth_score"): ("Case file, labels and ground truth", {}, "The tool's findings scored against a truth file, when one matches the dataset.", None),
    ("POST", "/api/x/groundtruth_truth"): ("Case file, labels and ground truth", {"filename": "the truth file's name"}, "Give the truth file for the loaded dataset.", "the truth file (JSON, 200 MB at most)"),
    # ---------------------------------------------------------------- What-if, reference, custody, exports
    ("GET", "/api/x/fx_whatif"): ("What-if, reference swarm, custody and exports", {"rule": "estimate (default) or accepted"}, "The counts recounted with your decisions applied.", None),
    ("GET", "/api/x/fx_whatif_decisions"): ("What-if, reference swarm, custody and exports", {}, "Every decision saved for this dataset.", None),
    ("GET", "/api/x/fx_whatif_record"): ("What-if, reference swarm, custody and exports", {"id": "record id"}, "The named-actor messages one record writes or reads, and whether each is rejected.", None),
    ("POST", "/api/x/fx_whatif_decide"): ("What-if, reference swarm, custody and exports", {"rule": "estimate (default) or accepted"},
        "Reject or restore messages or signs; clear or reset the decisions.", '{"kind": "message" | "sign", "ids": [...], "action": "reject" | "restore"} or {"clear": true} or {"reset": true}'),
    ("GET", "/api/x/fx_reference"): ("What-if, reference swarm, custody and exports", {}, "The reference swarm, if one is loaded, and each measure set against it.", None),
    ("POST", "/api/x/fx_reference_load"): ("What-if, reference swarm, custody and exports", {}, "Load a reference swarm.", '{"use_compare": true} or {"library": id} or {"default": true} or {"path": text, "pack": text}'),
    ("POST", "/api/x/fx_reference_clear"): ("What-if, reference swarm, custody and exports", {}, "Drop the reference swarm.", None),
    ("GET", "/api/x/fx_custody"): ("What-if, reference swarm, custody and exports", {}, "Chain of custody: hashes of the input files and record ids, the pack, the tool version.", None),
    ("GET", "/api/x/fx_export"): ("What-if, reference swarm, custody and exports", {"format": "timeline_csv, timesketch_csv, stix or detections"}, "An export for other tools, as text in content.", None),
    # ---------------------------------------------------------------- Compare
    ("POST", "/api/x/compare_load"): ("Compare two swarms", {}, "Load a second dataset next to the first.", '{"path": text, "pack": text, "name": text, "map": {role: column}} or {"library": id}'),
    ("GET", "/api/x/compare"): ("Compare two swarms", {}, "The same measures for both datasets, and what differs.", None),
    ("GET", "/api/x/compare_state"): ("Compare two swarms", {}, "Whether a second dataset is loaded.", None),
    ("POST", "/api/x/compare_clear"): ("Compare two swarms", {}, "Drop the second dataset.", None),
    ("GET", "/api/x/library"): ("Compare two swarms", {}, "Known datasets and incidents, and whether each is on this machine.", None),
    # ---------------------------------------------------------------- Gaps and validation
    ("GET", "/api/x/coverage"): ("Gaps and validation",
        {"check": "one check's key: the reply is then that check's records", "offset": "with check: rows to skip (default 0)",
         "limit": "with check: rows to return (default 100, at most 500)"},
        "Pack coverage: how many action records are likely read wrongly or not at all, by check, and how many are read as written "
        "and only counted by rule R5 (beside the count: never in the level). A heuristic count over the record text, made on first "
        "use; it changes no operation, actor or delivery. An unknown check is a 400.", None),
    ("GET", "/api/x/writeback"): ("Gaps and validation",
        {"q": "text to find in a row (it filters rows and total, not summary)", "offset": PAGE, "limit": "rows to return (default 200, at most 1,000)"},
        "Possible deliveries into write-back records: a heuristic list beside the count, never part of it. Each row pairs a record "
        "that reads a place and writes it back with the latest earlier write of that place by another actor.", None),
    ("GET", "/api/x/sensitivity"): ("Gaps and validation", {}, "Every gap re-run at a best and a worst case: the range of each headline answer.", None),
    ("GET", "/api/x/sensitivity_gap"): ("Gaps and validation", {"key": "time, identity, merged, channel, success or reasoning"}, "One gap with its scenarios.", None),
    ("GET", "/api/x/insiders"): ("Gaps and validation", {}, "The insiders' published findings, each marked recovered, partly or invisible (a dataset with a context file).", None),
    ("GET", "/api/x/collect_next"): ("Gaps and validation", {}, "What to log next time, in priority order, with the size of the effect.", None),
    ("GET", "/api/x/benchmark"): ("Gaps and validation", {}, "The audited message links of the Swarm Traces release against what the tool reports now (applies to that release only).", None),
    ("GET", "/api/x/validation_summary"): ("Gaps and validation", {"which": "quick: the quick suite's result", "runs": "1 or true: include every run"}, "The latest saved validation suite result, or how to run one.", None),
    ("POST", "/api/x/validation_run"): ("Gaps and validation", {}, "Run a quick validation suite in the background; poll validation_summary?which=quick.", None),
    # ---------------------------------------------------------------- AI investigator
    ("POST", "/api/ai"): ("AI investigator", {}, "Ask the AI investigator. mode is chat, gaps or report; the reply has content and, when it follows the answer format, structured with every id checked.",
                          "{messages, apiKey, baseUrl, model, mode, selected, selectedId, conversation, sessionId}"),
    ("POST", "/api/ai/check"): ("AI investigator", {}, "Prove the endpoint, key and model work with a one-word request.", "{apiKey, baseUrl, model, sessionId}"),
    ("POST", "/api/ai/models"): ("AI investigator", {}, "List the provider's models.", "{apiKey, baseUrl}"),
}

# Reply fields worth a line: (method, path): {field: what it is}. `a.b` is key b of object a, `a[].b` key b of the
# rows of list a. Written by hand from the handler's code. A unit test looks each name up in the route's reply on the
# bundled demo swarm. A line that holds the word "only" names a field that is absent unless its condition holds: it
# is not looked up there (the test looks some of them up under their condition). What a field means is not checked.
FIELDS = {
    ("GET", "/api/state"): {
        "summary.pack_description": "the loaded pack's own description, or null",
        "summary.pack_actor_note": "the pack's caveat on what an actor is, or null",
        "summary.coverage": "the report of /api/x/coverage without the record lists (a heuristic); counted when the summary is first asked for, not inside the load",
        "summary.order_clock": "true when the trace was read with the order-only clock: its times are positions in the file",
        "summary.load_id": "a number that is new for every load on this server (an upload, a staged folder, a load by path, live mode's "
                           "first analysis) and kept by live mode's re-reads; the same on /api/upload and /api/analyze. Not in the summary the analyze command writes",
    },
    ("GET", "/api/event"): {
        "time_source": "time field, estimated, order_clock (order-only clock: a position in the file, not a time) or null",
    },
    ("GET", "/api/sim"): {
        "signals[].seen_how": "only on the sign \"Token seen as data, then used\": the class of the first sighting (a heuristic on the record text)",
        "signals[].before_use_group": "only on that sign: exposed, own or unclear, the group of all sightings before the first use (the credential view's row split)",
        "signals[].exposed_record": "only on that sign, when before_use_group is exposed: the earliest record of an exposed class",
        "signals[].note": "only on that sign: one sentence on what the class does and does not show",
    },
    ("GET", "/api/list"): {
        "rows[].first_seen_how": "only for name=seen_then_used: the class of the record in first_seen_id, or null",
        "rows[].first_seen_how_label": "only for name=seen_then_used: that class in words",
        "rows[].before_use_group": "only for name=seen_then_used: exposed, own or unclear, the group of all sightings before the first use",
        "rows[].before_use_group_label": "only for name=seen_then_used: that group in words",
        "rows[].exposed_record": "only for name=seen_then_used: the earliest record of an exposed class before the first use, or null",
        "rows[].lead_minutes": "only for name=seen_then_used: minutes from first_seen to first_used, from the two times (lead_hours is the same gap rounded to a tenth of an hour)",
    },
    ("GET", "/api/x/identity"): {
        "proposals[].tier": "changed_credential, two_credentials_not_offered, credential_used_in_thread or null",
        "thread_tier.changed": "pairs of credentials in one small thread that the score proposes with nothing against (at most 200; with actor at most 20): probably one agent under two credentials, offered for a decision",
        "thread_tier.unsure": "pairs of credentials in one small thread that the score does not propose or holds evidence against (at most 200; with actor at most 20): listed, not offered",
        "thread_tier.unsure_total": "(not with actor) how many such pairs there are",
        "thread_tier.used": "credentials seen as data first and then used in other actors' threads (at most 200; not in the reply with actor); never offered as a merge. "
                            "Each row has lead_minutes (minutes from the sighting to the first use) and seen_after_first_use: true when the sighting is after the "
                            "credential's first use anywhere and before its first use inside these actors' threads (lead_hours and lead_minutes are then null)",
        "thread_tier.used_as": "only with actor: its row of used, or null",
        "thread_tier.uses": "only with actor: credentials seen as data first that its threads use (at most 20)",
        "thread_tier.estimated_agents_if_changed_accepted": "(not with actor) the agent estimate of the Count-by switch if every changed pair not rejected were accepted",
        "thread_tier.left_out": "(not with actor) why pairs are not listed: no_info_patterns, not_both_credentials, order_not_known (a sighting whose order against the first use cannot be told), not_read_as_data (a credential in a form the pack reads nowhere as data)",
    },
    ("GET", "/api/x/fx_credentials"): {
        "tokens[].seen_how": "class of the record in seen_record (returned, left_in_write, held_by_other, same_actor, own_thread, own_variable, not_action, unclear), or null",
        "tokens[].seen_group": "exposed, own, unclear or null",
        "tokens[].sightings_before_use": "{class: count} of the sightings dated before the first use",
        "tokens[].exposed_before_use": "true when one of those is in a reply, in a record that writes to a place, or in another identity's record; it does not say anyone read the token",
        "tokens[].exposed": "time of the first such sighting, with exposed_record, exposed_how, exposed_actor and exposed_place",
        "tokens[].own_code_before_use": "true when every sighting before the first use is of the own group",
        "exposed_before_use": "rows counted, with own_code_before_use and unclear_before_use; the three add up to seen_before_use",
        "sighting_classes": "the classes with group, label and note",
        "sighting_groups": "the three groups with label, short and note",
    },
    ("GET", "/api/x/fx_changes"): {
        "heuristic": "always true",
        "rule": "label, histories, min_records, min_hours as used",
        "empty_reason": "no_actions (the pack reads no record as an action), undated (there are actions and none has a time), no_labels (the pack gives no intent labels) or null",
        "floors": "the floor asked for and the higher ones the app offers (12, 24, 48 hours), each with min_hours and the note the route gives for it",
        "catch_all_labels": "intent labels of the pack whose pattern matches any text: counted in a history, never listed as new",
        "total": "entries found; returned is how many were sent after top",
        "counts": "by_actor, by_thread, credential_changed, actors, threads",
        "items[].basis": "actor or thread: the history the label is new for",
        "items[].credential_changed": "true: the thread had named actors and not this one; null: the thread has had more than 8 actors, so it cannot be told",
        "items[].hours_before": "hours of history before the record (with the order-only clock: positions in the file, one record counted as 60 s)",
        "items[].why": "the entry in one sentence",
        "limits": "what the list cannot know, as sentences",
    },
    ("GET", "/api/x/fx_story"): {
        "notes": "only when the trace has reading notes: those notes, also quoted in the Markdown",
        "order_clock": "only with the order-only clock: true",
    },
    ("GET", "/api/x/earlywarn_main"): {
        "loaded.alarms[].evidence": "what the alarm rests on (record, actor, host or hour counts), or null when it did not fire; the same on loaded.variants[]",
        "loaded.alarms[].detail": "one sentence built from the evidence, or null",
        "loaded.alarms[].trust": "headline, text and measured_on: fixed text with counts from one staged run, not recomputed",
        "loaded.alarms[].as_known": "on the distinct-actor alarm: the same alarm read without naming a record from later records of its thread",
        "order_clock": "only with a dataset read with the order-only clock: true; every time, hour and h under loaded is then a position in the file, not a time",
        "order_clock_note": "only with order_clock: the note that says what those times are",
    },
    ("GET", "/api/x/online_replay"): {
        "thread_votes_stopped_at": "number of the first record whose thread votes were not taken, or null",
        "thread_votes_stop_mattered": "true when that came before the distinct-actor alarm fired",
        "keep_votes": "false unless SWARM_TRACER_ONLINE_KEEP_VOTES is switched on (anything but empty, 0, no, false, off)",
        "behaviour_changes.memory.thread_votes": "threads in the vote table the behaviour-change list keeps for itself after the signs' votes stopped; 0 when they never stopped",
        "approximations": "where the stream differs from the batch replay, as sentences",
        "behaviour_changes": "the behaviour-change heuristic run in file order: heuristic, note, limits, total, items, memory, cap, kept, approximation",
        "events[].seen_how": "only on the event of a first use of an item seen earlier: the class of that sighting, with seen_record",
        "events[].before_use_group": "only on that event: exposed, own or unclear, the group of the sightings before the first use that the stream kept",
        "events[].exposed_record": "only on that event, when before_use_group is exposed: the earliest record of an exposed class",
        "sighting_note": "one fixed sentence on what events[].seen_how can and cannot say when a sighting is classed as it is read (no write places yet, the thread's identity so far)",
    },
    ("GET", "/api/x/live_status"): {
        "main_alarms": "how many main alarms have fired in the data read so far",
        "behaviour_changes": "entries of the behaviour-change heuristic in the last analysis; not counted in signs",
        "events": "the newest 300 events of the types the log always had, and beside them the newest 100 of alarm, alarm_revised and alert_revised together and the newest 100 of behaviour, in the order logged",
        "events[].type": "only when the log holds events: among others alarm (a main alarm, logged once), alarm_revised (it moved or was withdrawn), alert_revised (an alert announced before fires elsewhere now, or no longer) and behaviour (a behaviour-change entry, severity info)",
        "events[].order_clock": "only under the order-only clock, on sign, alert, alarm, alarm_revised and alert_revised events: true. An alarm or alarm_revised event then has no time and no was; a sign, alert or alert_revised event keeps them, and they are positions in the file written as times",
        "events[].can_move": "only on an alert event whose rule rests on a sign or another computed condition, or needs an alarm it did not fire on: a sentence that the alert can still move or be withdrawn (an alert that rests only on the alarm it fired on says so in why)",
        "events[].seq": "only when the log holds events: the number of the event in the log of this server run, one sequence for every type, which since reads. An order, not an identity: main-alarm and behaviour lines are numbered in it between the others",
        "events[].was": "only on alarm_revised and alert_revised events: the time announced before",
        "events[].initial": "only on events of a first load, which is also the load after the watched file was replaced or truncated: true",
        "events[].note": "only on alert and sign events: what the rule's conditions or the sign rest on, or null",
    },
    ("GET", "/api/x/rules"): {
        "presets": "the shipped rule sets default and quiet, each with rules and note",
        "condition_types": "the condition types a rule may use, with alarm among them",
        "in_force": "where the rules in force come from: saved (a rules file), else the set SWARM_TRACER_RULES_PRESET names (quiet), else default",
    },
    ("GET", "/api/x/rules_eval"): {
        "rules[].alarm": "only when the rule fired on an alarm condition: the id of the alarm that fired first",
        "rules[].alarms": "only when the firing rests on an alarm: the ids of every such alarm (with match all each alarm condition's, also when the rule fired on another condition; with match any the one that fired)",
        "rules[].conditions[].type": "the condition's type (sign, coordination_kinds, harm_rate, messages_between, group_size or alarm)",
        "rules[].trust_note": "what the rule's conditions rest on, or null",
        "rules[].preset_note": "only on an unchanged rule of the quiet set: that the set was chosen after one staged run (a fit, not a test)",
        "rules[].hindsight": "true for a default rule under a pack the defaults were written on, and for a rule written or changed while this dataset was loaded: its timing is then hindsight, not a test (hindsight_note)",
    },
    ("GET", "/api/x/case"): {
        "missing": "the pinned records, actors and places the loaded dataset does not hold, each as kind and key (empty when it holds them all)",
        "kept_by": "one sentence: the case file goes by the file name",
    },
    ("GET", "/api/x/case_export"): {
        "dossier.data_notes": "only with format=json and when the trace has reading notes: those notes",
        "dossier.order_clock": "only with format=json and the order-only clock: true",
    },
    ("GET", "/api/x/fx_drops_csv"): {
        "order_clock": "only with the order-only clock: true, with note; the times in the CSV are then positions in the file and every line says so in time_source",
    },
    ("GET", "/api/x/fx_custody"): {
        "order_clock": "only with the order-only clock: true, with time_note saying the times are positions in the file",
    },
    ("GET", "/api/x/fx_export"): {
        "order_clock": "only with the order-only clock: true, with note; the exported times are then marked as positions in the file",
    },
    ("GET", "/api/x/coverage"): {
        "level": "poor, some, none_found or not_checked; poor is a tenth or more of either group (poor_share), a judgement and not a calibrated value. "
                 "Records under the check read_and_write never count toward it",
        "identity": "applies, records, flagged, share, and the four ways a record with an unread credential was named",
        "places": "applies, records, flagged, share (records likely read wrongly or not at all), address_not_followed and verb_form_not_listed "
                  "(the two causes; a record can be under both), read_and_write_beside_the_count (read as written, counted by rule R5, not in flagged)",
        "checks": "one object per check: key, group, count, of, share, what, effect, examples (at most 5 record ids), in_level (false for "
                  "read_and_write), change_in_the_pack (the rule of a pack that could change it, or null: nothing in a pack)",
        "headline": "null unless the level is poor; then 'The pack reads part of this trace poorly.' when the checks a rule of the pack can "
                    "change reach the tenth by themselves, else 'The tool reads part of this trace poorly.'",
        "note": "the sentence the app shows after the headline, each count with its cause; null unless the level is poor. With a count of "
                "identity_not_read it says that a placeholder is counted whatever it stands for, also a redacted password that no request presents",
        "beside_note": "one sentence on the records under read_and_write (rule R5, not a fault of the pack), whatever the level; null when there are none",
        "rows": "only with check: event rows as in /api/events (for identity_not_read each also has how, counted, how_text), with total, counted and offset beside them; "
                "counted is how many of total count toward the level: 0 for read_and_write, which is beside the count",
    },
    ("GET", "/api/x/writeback"): {
        "counted": "always false: no row is in any delivery count",
        "summary": "write_operations, write_back, possible, possible_same_program, possible_between_named_actors, not_listed",
        "rows[].write_back_id": "only when there are rows: the record that reads the place and writes it back; write_id is the earlier write by another actor",
        "rows[].read_seen": "only when there are rows: name or call, how the read was seen in the text",
        "note": "what the list cannot know",
    },
}

# GET routes called with no parameter at all, a dataset loaded: what the refusal says. BARE_SAYS answer 400 with words
# on what to give (not always the parameter's name: "type a string to trace"); BARE_AS_NOT_FOUND run the look-up with an
# empty value and answer as for a value that is not there. A unit test calls each of them on the bundled demo swarm
# (agenttrace/tests/test_round2_g3.py); the statuses themselves are as they were, only said here.
BARE_SAYS = ("/api/x/attribution_run", "/api/x/board_folder", "/api/x/content_item", "/api/x/evidence_pair", "/api/x/fx_export",
             "/api/x/fx_trace", "/api/x/silent_pair", "/api/x/spreadmap_item", "/api/x/trace_harm", "/api/x/trace_path")
BARE_AS_NOT_FOUND = ("/api/actor", "/api/event", "/api/list", "/api/place", "/api/x/fx_c2_place", "/api/x/fx_like",
                     "/api/x/fx_whatif_record", "/api/x/time_range")

NOTES = {
    "about": "Every route this server answers. Which routes exist is read from the server's dispatch tables. Unit tests check that "
             "every route has a line here and that the query parameters listed are the ones its handler reads. The lines themselves "
             "and the fields of a POST body are written by hand and not checked.",
    "parameters": "A parameter that is not listed is ignored without an error; so is a misspelt one. A call that leaves out a "
                  "parameter its route cannot answer without is refused, and not every refusal names the parameter. "
                  + ", ".join(sorted(BARE_SAYS)) + " answer 400 and say what to give. " + ", ".join(sorted(BARE_AS_NOT_FOUND))
                  + " answer as they do for a value that was not found, with the value left empty (\"no actor named \", \"no record \"; "
                  "/api/event says only \"not found\", with 404; the others 409). /api/x/sensitivity_gap answers 409 and lists the keys to choose from.",
    "paging": "Lists are cut without an error: /api/events and /api/pairs give at most {events} rows a call, /api/list {list}, "
              "/api/x/units_events {units_events}, whatever limit says. Each answer carries total and offset: add the rows received "
              "to offset and ask again until you hold total rows. Other routes that take limit or top say their own cap in their line.",
    "fields": "Where a route names reply fields, those are a choice, not the whole reply, each with one line written by hand. A unit "
              "test finds each name in the route's reply on the bundled demo swarm, except a field whose line says \"only\": that "
              "one is absent unless its condition holds. What a field means is not checked.",
    "errors": "Errors are {\"error\": text} with HTTP 400 (bad input), 403 (a request from another web page, or one not addressed to "
              "127.0.0.1 or localhost), 404 (unknown route or record), 409 (no dataset loaded, not available for this dataset, or an "
              "analysis already running), 413 (request body too large), 500 (a fault in the server; the traceback is in its log) or "
              "502 (the AI provider answered with an error).",
    "pending": "A few slow routes answer {\"pending\": true} or carry running: true while they compute in the background: ask again.",
}

NOT_DESCRIBED = "Not described"
NOT_DESCRIBED_NOTE = "This route exists but nobody has written what it does (agenttrace/routeindex.py)."

# Routes whose parameters the scan below cannot read from the source. Each name here weakens the check for that route:
# its parameters are then only what the table says. Empty today.
PARAMS_BY_HAND = set()


def conditional(about):
    """True for a reply field whose line says when it is present (the word "only"; not the "only" of "order-only"):
    absent otherwise."""
    return re.search(r"(?<![-\w])only\b", about) is not None


def has_field(reply, name):
    """Whether a reply holds the field named as in FIELDS: `a.b` is key b of object a, `a[].b` key b of a row of list a."""
    head, _, rest = name.partition(".")
    many = head.endswith("[]")
    key = head[:-2] if many else head
    if not isinstance(reply, dict) or key not in reply:
        return False
    v = reply[key]
    if many:
        return isinstance(v, list) and (any(has_field(x, rest) for x in v) if rest else True)
    return has_field(v, rest) if rest else True


# ---------------------------------------------------------------------- which routes exist

def live_routes():
    """[(method, path)] the server answers now, from its own dispatch tables, in a stable order."""
    from . import server
    out = list(server.CORE_ROUTES)
    out += [("GET", "/api/" + n) for n in server.VIEWS]
    out += [("GET", "/api/x/" + n) for n in server.XGET] + [("POST", "/api/x/" + n) for n in server.XPOST]
    return out


def _caps():
    from . import server
    return dict(server.MAX_ROWS, units_events=UNITS_EVENTS_MAX)


def _fill(text, caps=None):
    """Put the row caps into a text: {events}, {pairs}, {list} and {units_events}. Other braces are left alone."""
    if text and "{" in text:
        for k, v in (caps or _caps()).items():
            text = text.replace("{" + k + "}", f"{v:,}")
    return text


def entries(q=""):
    """One dict per live route: the described ones in the order of ROUTES, then any route nobody described."""
    live, caps = live_routes(), _caps()
    order = {k: i for i, k in enumerate(ROUTES)}
    rows = []
    for method, path in sorted(set(live), key=lambda k: (order.get(k, len(order)), k[1], k[0])):
        d = ROUTES.get((method, path))
        row = {"method": method, "path": path, "group": d[0] if d else NOT_DESCRIBED,
               "about": _fill(d[2], caps) if d else None,
               "params": [{"name": k, "about": _fill(v, caps)} for k, v in d[1].items()] if d else None,
               "body": d[3] if d else None,
               "fields": [{"name": k, "about": v} for k, v in FIELDS.get((method, path), {}).items()] if d else None,
               "described": bool(d)}
        if (method, path) in CAPS:
            row["max_rows"] = caps[CAPS[(method, path)]]
        if not d:
            row["note"] = NOT_DESCRIBED_NOTE
        rows.append(row)
    ql = (q or "").strip().lower()
    if ql:
        rows = [r for r in rows if ql in " ".join([r["method"], r["path"], r["about"] or "", r["group"]]).lower()]
    return rows


def listing(q=""):
    """The reply of GET /api/routes."""
    rows = entries(q)
    return {"count": len(rows), "total": len(set(live_routes())), "q": (q or "").strip(),
            "undescribed": sum(1 for r in rows if not r["described"]),
            "notes": {k: _fill(v) for k, v in NOTES.items()}, "routes": rows}


def unknown(method, path):
    """The error body for a path under /api/ that no route answers. Only the path is echoed, never the query string."""
    other = sorted({m for m, p in live_routes() if p == path and m != method})
    msg = f"unknown endpoint: {method} {path[:120]}"
    if other:
        msg += f" (this route takes {other[0]})"
    return {"error": msg + ". GET /api/routes lists every route."}


# ---------------------------------------------------------------------- text and Markdown

def _usage(r):
    ps = "&".join(p["name"] + "=" for p in (r["params"] or []))
    return r["path"] + ("?" + ps if ps else "")


def text(q=""):
    """The list for the command line."""
    out, group = [], None
    rows = entries(q)
    for r in rows:
        if r["group"] != group:
            group = r["group"]
            out += ["", group]
        out.append(f"  {r['method']:4} {_usage(r)}")
        out.append(f"       {r['about'] or r.get('note')}")
        for p in r["params"] or []:
            out.append(f"         {p['name']:11} {p['about']}")
        if r["body"]:
            out.append(f"         {'body':11} {r['body']}")
        for f in r["fields"] or []:
            out.append(f"         reply {f['name']}: {f['about']}")
    if not rows:
        out += ["", f"No route matches {(q or '').strip()!r}."]
    n = {k: _fill(v) for k, v in NOTES.items()}
    out += ["", f"{len(rows)} of {len(set(live_routes()))} routes.", n["parameters"], n["paging"], n["fields"], n["errors"], n["pending"]]
    return "\n".join(out).lstrip("\n") + "\n"


BEGIN = "<!-- routes:begin (written by python3 -m agenttrace routes --update-docs; do not edit by hand) -->"
END = "<!-- routes:end -->"


def _md(s):
    """A text made safe for a table cell of the docs site: `|` escaped, and outside code spans `<` and `>` as entities."""
    parts = re.split(r"(`[^`]*`)", str(s))
    for i, p in enumerate(parts):
        if not p.startswith("`"):
            p = p.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("{{", "{ {").replace("{%", "{ %")
        parts[i] = p.replace("|", "\\|")
    return "".join(parts)


def _code(s):
    """A text as a code span (a backtick inside it cannot be escaped, so it becomes a plain quote)."""
    return "`" + str(s).replace("`", "'").replace("|", "\\|") + "`"


def markdown():
    """The block of docs/api.md between BEGIN and END: one table per group."""
    out, group = [BEGIN], None
    for r in entries():
        if r["group"] != group:
            group = r["group"]
            out += ["", f"## {group}", "", "| Route | Parameters | What it gives |", "|---|---|---|"]
        ps = "; ".join(f"{_code(p['name'])} {_md(p['about'])}" for p in (r["params"] or []))
        if r["body"]:
            ps += ("; " if ps else "") + "body: " + _code(r["body"])
        what = _md(r["about"] or r.get("note"))
        if r["fields"]:
            what += " Reply fields: " + "; ".join(f"{_code(f['name'])} {_md(f['about'])}" for f in r["fields"]) + "."
        out.append(f"| {_code(r['method'] + ' ' + r['path'])} | {ps} | {what} |")
    out += ["", END]
    return "\n".join(out)


def docs_block(doc_text):
    """The generated block as a page holds it now, or None when the markers are missing."""
    a, b = doc_text.find(BEGIN), doc_text.find(END)
    return None if a < 0 or b < a else doc_text[a:b + len(END)]


def update_docs(path):
    """Rewrite the block between the markers of the page at path. True when the file changed."""
    with open(path, encoding="utf-8") as f:
        doc = f.read()
    old = docs_block(doc)
    if old is None:
        raise ValueError(f"{path} has no routes:begin / routes:end markers")
    a = doc.find(BEGIN)
    new = doc[:a] + markdown() + doc[a + len(old):]
    if new != doc:
        with open(path, "w", encoding="utf-8") as f:
            f.write(new)
    return new != doc


# ---------------------------------------------------------------------- the checks the unit tests run

def problems():
    """Words for everything that keeps the hand-written table from matching the routes served. Empty when all is well."""
    live = set(live_routes())
    out = [f"{m} {p} is served but has no entry in routeindex.ROUTES (agenttrace/routeindex.py)" for m, p in sorted(live - set(ROUTES))]
    out += [f"{m} {p} has an entry in routeindex.ROUTES but no route serves it" for m, p in sorted(set(ROUTES) - live)]
    out += [f"{m} {p}: unknown group {d[0]!r}" for (m, p), d in ROUTES.items() if d[0] not in GROUPS]
    out += [f"{m} {p}: the description must be one line that ends with a full stop" for (m, p), d in ROUTES.items()
            if not d[2] or "\n" in d[2] or not d[2].rstrip().endswith(".")]
    out += [f"{m} {p}: the text for parameter {k!r} must be one line" for (m, p), d in ROUTES.items() for k, v in d[1].items()
            if not v or "\n" in v]
    out += [f"{m} {p} has reply fields in routeindex.FIELDS but no entry in routeindex.ROUTES" for m, p in sorted(set(FIELDS) - set(ROUTES))]
    out += [f"{m} {p}: the text for reply field {k!r} must be one line" for (m, p), d in FIELDS.items() for k, v in d.items()
            if not v or "\n" in v]
    out += [f"{m} {p} is in routeindex.CAPS but has no entry in routeindex.ROUTES" for m, p in sorted(set(CAPS) - set(ROUTES))]
    return out


# The parameter scan. Static (ast): no request is made and no handler is run.
#
# For every route it finds the handler in the source: the value of the module's literal GET / POST dict (a lambda or a
# named function; the query dict is argument 1), the lambda in server.VIEWS, or the body of the
# `if u.path == "/api/..."` block in Handler.do_GET / Handler._post (the query dict is `q`). Every use of the query
# dict inside it must be one the scan can read:
#     q.get("x")     q["x"]     "x" in q     helper(q, "x", ...)     f(..., q, ...) / self.f(q) / module.f(q), followed
# Anything else (a name that is not a literal, the dict copied or looped over, a function it cannot find) is reported,
# so a handler written another way makes the test fail with a message and does not pass unread.

_SKIP_CALLS = {"isinstance", "len", "bool"}       # they take the dict and read no parameter by name
_DEPTH = 4


class _Source:
    """One module's syntax tree with its top-level functions, its classes' methods and its imports of this package."""
    _cache = {}

    def __init__(self, source, name=None):
        self.name = name
        self.tree = ast.parse(source)
        self.funcs, self.methods, self.imports = {}, {}, {}
        for n in self.tree.body:
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self.funcs[n.name] = n
            elif isinstance(n, ast.ClassDef):
                for m in n.body:
                    if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        self.methods.setdefault(m.name, m)
            elif isinstance(n, ast.Assign) and isinstance(n.value, ast.Lambda):
                for t in n.targets:
                    if isinstance(t, ast.Name):
                        self.funcs[t.id] = n.value
        for n in ast.walk(self.tree):
            if isinstance(n, ast.ImportFrom) and n.level == 1:
                for a in n.names:       # from . import x [as y]  /  from .mod import f [as g]
                    self.imports[a.asname or a.name] = (a.name, None) if not n.module else (n.module, a.name)

    @classmethod
    def of(cls, modname):
        if modname not in cls._cache:
            mod = importlib.import_module("agenttrace." + modname)
            cls._cache[modname] = cls(inspect.getsource(mod), modname)
        return cls._cache[modname]

    def dict_nodes(self, varname):
        """{key: value node} of the module-level `varname = {...}` and `varname["k"] = v`."""
        out = {}
        for n in self.tree.body:
            if not isinstance(n, ast.Assign) or len(n.targets) != 1:
                continue
            t = n.targets[0]
            if isinstance(t, ast.Name) and t.id == varname and isinstance(n.value, ast.Dict):
                out.update({k.value: v for k, v in zip(n.value.keys, n.value.values) if isinstance(k, ast.Constant)})
            elif isinstance(t, ast.Subscript) and isinstance(t.value, ast.Name) and t.value.id == varname \
                    and isinstance(t.slice, ast.Constant):
                out[t.slice.value] = n.value
        return out


def _const(n):
    return n.value if isinstance(n, ast.Constant) and isinstance(n.value, str) else None


def _params_of(fn, method):
    args = [a.arg for a in fn.args.posonlyargs + fn.args.args]
    return args[1:] if method and args[:1] == ["self"] else args


def _reads(nodes, qname, src, depth=_DEPTH, seen=None):
    """(parameter names read from the dict called qname inside nodes, words for each use that cannot be read)."""
    seen = set() if seen is None else seen
    found, lost = set(), set()
    parent = {}
    for root in nodes:
        for n in ast.walk(root):
            for c in ast.iter_child_nodes(n):
                parent[c] = n
    for root in nodes:
        for n in ast.walk(root):
            if isinstance(n, (ast.Lambda, ast.FunctionDef)) and n not in nodes and qname in [a.arg for a in n.args.args]:
                lost.add(f"an inner function takes a parameter called {qname}")
            if isinstance(n, ast.Name) and n.id == qname and isinstance(n.ctx, ast.Store):
                lost.add(f"{qname} is assigned to")
            if not (isinstance(n, ast.Name) and n.id == qname and isinstance(n.ctx, ast.Load)):
                continue
            p = parent.get(n)
            g = parent.get(p)
            # q.get("x") / q.pop("x")
            if isinstance(p, ast.Attribute) and p.value is n:
                if p.attr in ("get", "pop") and isinstance(g, ast.Call) and g.func is p and g.args and _const(g.args[0]) is not None:
                    found.add(g.args[0].value)
                else:
                    lost.add(f"{qname}.{p.attr} with a name that is not a literal" if p.attr in ("get", "pop") else f"{qname}.{p.attr}")
            # q["x"]
            elif isinstance(p, ast.Subscript) and p.value is n:
                if _const(p.slice) is not None:
                    found.add(p.slice.value)
                else:
                    lost.add(f"{qname}[...] with a name that is not a literal")
            # "x" in q
            elif isinstance(p, ast.Compare) and n in p.comparators and _const(p.left) is not None \
                    and all(isinstance(o, (ast.In, ast.NotIn)) for o in p.ops):
                found.add(p.left.value)
            elif isinstance(p, ast.Call) and n in p.args:
                i = p.args.index(n)
                f = p.func
                if len(p.args) > i + 1 and _const(p.args[i + 1]) is not None:        # helper(q, "x", ...)
                    found.add(p.args[i + 1].value)
                    continue
                target, tsrc, method, name = None, src, False, None
                if isinstance(f, ast.Name):
                    name = f.id
                    if name in _SKIP_CALLS:
                        continue
                    target = src.funcs.get(name)
                    if target is None and name in src.imports and src.imports[name][1]:     # from .mod import f
                        tsrc = _Source.of(src.imports[name][0])
                        target = tsrc.funcs.get(src.imports[name][1])
                elif isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name):
                    name = f.value.id + "." + f.attr
                    if f.value.id == "self":
                        target, method = src.methods.get(f.attr), True
                    elif f.value.id in src.imports and not src.imports[f.value.id][1]:        # from . import mod
                        tsrc = _Source.of(src.imports[f.value.id][0])
                        target = tsrc.funcs.get(f.attr)
                if target is None or depth <= 0:
                    lost.add(f"passed to {name or 'a call'}, which the scan cannot follow")
                    continue
                key = (tsrc.name, name, i)
                if key in seen:
                    continue
                seen.add(key)
                args = _params_of(target, method)
                if i >= len(args):
                    lost.add(f"passed to {name} as an argument it does not name")
                    continue
                body = [target.body] if isinstance(target, ast.Lambda) else target.body
                f2, l2 = _reads(body, args[i], tsrc, depth - 1, seen)
                found |= f2
                lost |= l2
            else:
                lost.add(f"{qname} used in a way the scan cannot read ({type(p).__name__})")
    return found, lost


def _handler_reads(node, src, qpos=1):
    if isinstance(node, ast.Name):
        node = src.funcs.get(node.id)
    if not isinstance(node, (ast.Lambda, ast.FunctionDef)):
        return set(), {"the handler is not a lambda or a function of its own module"}
    args = _params_of(node, False)
    if qpos >= len(args):
        return set(), {"the handler takes no query argument"}
    return _reads([node.body] if isinstance(node, ast.Lambda) else node.body, args[qpos], src)


def reads_in_source(source, handler, qpos=1):
    """The scan run on a piece of source: (parameters read, what could not be read) for the function called handler,
    whose query dict is argument qpos. The unit tests use it to show what the scan follows and what it reports."""
    src = _Source(source, "<source>")
    return _handler_reads(src.funcs.get(handler), src, qpos)


def _core_blocks(src):
    """[(method, [paths], body nodes)] for every `if u.path == "/api/..."` / `if u.path in (...)` in do_GET and _post."""
    out = []
    for fname, method in (("do_GET", "GET"), ("_post", "POST"), ("do_POST", "POST")):
        fn = src.methods.get(fname)
        for n in ast.walk(fn) if fn is not None else ():
            if not (isinstance(n, ast.If) and isinstance(n.test, ast.Compare) and isinstance(n.test.left, ast.Attribute)
                    and n.test.left.attr == "path" and isinstance(n.test.ops[0], (ast.Eq, ast.In))):
                continue
            paths = [c.value for c in ast.walk(n.test.comparators[0]) if _const(c) is not None and c.value.startswith("/api/")]
            if paths:
                out.append((method, paths, n.body))
    return out


def core_paths_in_source():
    """[(method, path)] written out in Handler.do_GET and Handler._post (string constants compared with u.path).
    A unit test compares this with server.CORE_ROUTES, so a path added to the if-chain cannot stay out of the list."""
    out = []
    for method, paths, _ in _core_blocks(_Source.of("server")):
        out += [(method, p) for p in paths if (method, p) not in out]
    return out


def scan():
    """{(method, path): (set of parameter names the handler reads, set of words for what the scan could not read)}."""
    from . import extensions, server
    out = {}
    for m in extensions.MODULES:
        mod, src = importlib.import_module("agenttrace." + m), _Source.of(m)
        for method in ("GET", "POST"):
            nodes = src.dict_nodes(method)
            for name in getattr(mod, method, {}):
                out[(method, "/api/x/" + name)] = _handler_reads(nodes[name], src) if name in nodes \
                    else (set(), {f"not a literal entry of {m}.{method}"})
    src = _Source.of("server")
    views = src.dict_nodes("VIEWS")
    for name in server.VIEWS:
        out[("GET", "/api/" + name)] = _handler_reads(views[name], src) if name in views else (set(), {"not a literal entry of server.VIEWS"})
    for method, paths, body in _core_blocks(src):
        found, lost = _reads(body, "q", src)
        for p in paths:
            f0, l0 = out.get((method, p), (set(), set()))
            out[(method, p)] = (f0 | found, l0 | lost)
    return out


def param_problems(routes=None, scanned=None):
    """Words for every route whose listed parameters are not exactly the ones its handler reads. Empty when all is well."""
    routes = ROUTES if routes is None else routes
    scanned = scan() if scanned is None else scanned
    out = []
    for key in sorted(set(live_routes()) | set(scanned), key=lambda k: (k[1], k[0])):
        m, p = key
        if key in PARAMS_BY_HAND or key not in routes:
            continue                       # a route with no entry is problems()'s business
        if key not in scanned:
            out.append(f"{m} {p}: the scan found no handler for this route")
            continue
        found, lost = scanned[key]
        listed = set(routes[key][1])
        out += [f"{m} {p} reads {x!r}, which its entry does not list" for x in sorted(found - listed)]
        out += [f"{m} {p} lists {x!r}, which its handler does not read" for x in sorted(listed - found)]
        out += [f"{m} {p}: {x}" for x in sorted(lost)]
    return out
