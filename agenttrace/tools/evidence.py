"""The evidence table: what holds, what fails, what is untested, generated from the saved results.

    python3 -m agenttrace.tools.evidence            # write docs/evidence.md and the tables in README.md and docs/index.html
    python3 -m agenttrace.tools.evidence --check    # exit 1 if any printed number differs from its source file

Every number is read from a saved result file (reports/...), never typed. A row is a claim in plain words; each of
its lines is one measurement with its value, n, 95% interval, data, pre-registration, result file and the command
that rebuilds that file. `--check` renders everything again from the files and compares it with what is printed
(docs/evidence.md, and the marked blocks of README.md and docs/index.html), checks every value the provenance
manifest also holds against it, and, where the git history is there, that each pre-registration file was committed
in the commit named and is unchanged since.

Each number is also registered in the provenance manifest (`agenttrace/tools/provenance.py` imports `values()` and
`places()` from here), so `python3 -m agenttrace.tools.provenance verify` checks the printed tables too.

The rows also carry guards: a row in "Holds" whose files no longer support it (a verdict that changed, an interval
that now crosses zero) stops the build with an error instead of being printed under the wrong heading.
"""
import argparse
import difflib
import html
import json
import os
import re
import subprocess
import sys
from decimal import Decimal

from agenttrace.tools import provenance as P

ROOT = P.ROOT
REPO_URL = "https://github.com/itsfingerlickinggood/swarm-tracer"
EVIDENCE_MD = "docs/evidence.md"
README = "README.md"
INDEX = "docs/index.html"
HARNESS_MD = "docs/harness.md"
MANIFEST = "agenttrace/claims/provenance.json"

SOURCES = {
    "pairs": "reports/external/pair_baselines.json",
    "ds": "reports/harness/real-deepseek-2026-12-07/results.json",
    "glm": "reports/harness/real-glm-2026-12-07/results.json",
    "ww": "reports/external/who_and_when/results.json",
    "mast": "reports/external/mast_data/results.json",
    "salt": "reports/external/salt/results.json",
    "molt": "reports/external/moltbook/results.json",
    "ew": "reports/earlywarn/summary_v23.json",
    "ewb": "reports/earlywarn/benign_external_v23.json",
    "prereg_harness": "reports/harness/prereg_real.json",
    "prereg_pairs": "reports/external/pair_baselines_prereg.json",
    "prereg_ew": "reports/earlywarn/prereg_v23.json",
}
# the files the provenance dataset "evidence" hashes (the manifest itself is not an input: it is the check)
INPUTS = [SOURCES[k] for k in ("pairs", "prereg_pairs", "prereg_harness", "ds", "glm", "ww", "mast", "salt", "molt", "ew", "ewb")]

REBUILD = {
    "pairs": "python3 -I agenttrace/pair_baselines.py run",
    "ds": "python3 -m agenttrace.harness score --run reports/harness/real-deepseek-2026-12-07",
    "glm": "python3 -m agenttrace.harness score --run reports/harness/real-glm-2026-12-07",
    "ww": "python3 -I agenttrace/failure_eval.py who_and_when",
    "mast": "python3 -I agenttrace/failure_eval.py mast_data",
    "salt": "python3 -m agenttrace.external_eval salt",
    "molt": "python3 -m agenttrace.external_eval moltbook",
    "ew": "python3 -m agenttrace.earlywarn forward23",
    "ewb": "python3 -m agenttrace.earlywarn external",
    "manifest": "python3 -m agenttrace.tools.provenance build",
}

# The pre-registrations. The commit is the one that added the file; `--check` confirms it with git when it can.
PREREG = {
    "harness": {"file": SOURCES["prereg_harness"], "commit": "d92b2ad"},
    "pairs": {"file": SOURCES["prereg_pairs"], "commit": "d92b2ad"},
    "ew": {"file": SOURCES["prereg_ew"], "commit": "cb85076"},
}

MODELS = {"ds": "DeepSeek V4.1 Flash", "glm": "GLM 5.4"}
BASELINE_NAMES = {"previous_speaker": "previous speaker", "co_occurrence": "co-occurrence", "name_mention": "name mention",
                  "name_mention_speaker_first": "name mention, speaker first", "shared_place": "shared place",
                  "content": "word overlap"}
DATASET_NAMES = {"ww": "Who&When, hand-crafted runs", "mast": "MAST-Data, three frameworks that log recipients",
                 "molt": "Moltbook, one week"}
PAIR_KEYS = {"ww": "who_and_when", "mast": "mast_data", "molt": "moltbook"}
UNIT_WORD = {"run": "runs", "community": "communities"}


# ------------------------------------------------------------------ reading the files

_cache = {}


def load(key):
    rel = SOURCES.get(key, key)
    if rel not in _cache:
        with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
            _cache[rel] = json.load(f)
    return _cache[rel]


def share(cell):
    """k / n of a saved {"k", "n"} cell to 6 places, as the provenance manifest computes shares."""
    return round(cell["k"] / cell["n"], 6) if cell.get("n") else None


def _hyp(m, hid):
    """A pre-registered hypothesis of a real harness run, in the primary view (the pack the tool picks)."""
    d = load(m)
    view = d["prereg"]["primary_view"]
    h = next(x for x in d["prereg"]["hypotheses"] if x["id"] == hid)
    return h["views"][view]


def _uses_table(m):
    d = load(m)
    return d["summary"]["pair_recovery"]["levels"]["uses"][d["prereg"]["primary_view"]]["table"]


def _pairs(ds):
    return load("pairs")["datasets"][PAIR_KEYS[ds]]


def _ew_row(gen, alarm="any_main"):
    return next(r for r in load("ew")["generators"][gen]["main"] if r["id"] == alarm)


def _ewb_row(alarm="any_main"):
    mb = next(x for x in load("ewb")["datasets"] if x["dataset"] == "moltbook-observatory")
    return next(r for r in mb["benign_set"]["rows"] if r["id"] == alarm)


def _salt_alert():
    return next(x for x in load("salt")["step_clock"]["flags"] if x["flag"] == "rule:alert-coord2")


def _molt_alert():
    return next(x for x in load("molt")["false_alarms"]["flags"] if x["flag"] == "rule:alert-coord2")


def _manifest():
    with open(os.path.join(ROOT, MANIFEST), encoding="utf-8") as f:
        return json.load(f)


class V:
    """A value: what it states, the file it is read from, how, and how it is printed."""

    def __init__(self, vid, statement, src, get, fmt, how, registered=True):
        self.id, self.statement, self.src, self.get, self.fmt, self.how = vid, statement, src, get, fmt, how
        self.registered = registered       # False: printed and checked here, but not a provenance value (the manifest's own counts)


def _value_defs():
    out = []
    A = out.append
    # ---- the real-agent harness runs (pre-registered)
    for m, label in MODELS.items():
        f = SOURCES[m]
        A(V(f"evidence.{m}_swarms", f"{label} run: swarms finished", m, lambda m=m: load(m)["run"]["swarms_finished"], "int", f"{f} run.swarms_finished"))
        A(V(f"evidence.{m}_planned", f"{label} run: swarms planned", m, lambda m=m: load(m)["run"]["swarms_planned"], "int", f"{f} run.swarms_planned"))
        A(V(f"evidence.{m}_requests", f"{label} run: requests to the model", m, lambda m=m: load(m)["run"]["calls"], "int", f"{f} run.calls"))
        A(V(f"evidence.{m}_tokens", f"{label} run: tokens billed", m, lambda m=m: load(m)["run"]["tokens"], "int", f"{f} run.tokens"))
        for hid, key, what in (("H5a", "used", "'used' flags"), ("H4a", "deliv", "deliveries")):
            A(V(f"evidence.{m}_{key}_right", f"{label} run: {what} the tool reports that are right ({hid})", m,
                lambda m=m, hid=hid: _hyp(m, hid)["value"]["k"], "int", f"{f} prereg.hypotheses[{hid}].views.auto.value.k"))
            A(V(f"evidence.{m}_{key}_reported", f"{label} run: {what} the tool reports ({hid})", m,
                lambda m=m, hid=hid: _hyp(m, hid)["value"]["n"], "int", f"{f} prereg.hypotheses[{hid}].views.auto.value.n"))
            for i, end in ((0, "low"), (1, "high")):
                A(V(f"evidence.{m}_{key}_precision_{end}", f"{label} run: {what} precision, {end} end of the Wilson 95% interval ({hid})", m,
                    lambda m=m, hid=hid, i=i: _hyp(m, hid)["value"]["ci"][i], "pct1", f"{f} prereg.hypotheses[{hid}].views.auto.value.ci[{i}]"))
        A(V(f"evidence.{m}_transfers", f"{label} run: true transfers (H5b)", m, lambda m=m: _hyp(m, "H5b")["value"]["n"], "int",
            f"{f} prereg.hypotheses[H5b].views.auto.value.n"))
        A(V(f"evidence.{m}_used_found", f"{label} run: true transfers the tool flags as used (H5b)", m, lambda m=m: _hyp(m, "H5b")["value"]["k"], "int",
            f"{f} prereg.hypotheses[H5b].views.auto.value.k"))
        A(V(f"evidence.{m}_used_f1", f"{label} run: F1 of the tool's 'used' flag (P1)", m, lambda m=m: _hyp(m, "P1")["value"]["tool_f1"], "f2",
            f"{f} prereg.hypotheses[P1].views.auto.value.tool_f1"))
        A(V(f"evidence.{m}_best_f1", f"{label} run: F1 of the best baseline at spotting a transfer (P1)", m,
            lambda m=m: _hyp(m, "P1")["value"]["best_baseline_f1"], "f2", f"{f} prereg.hypotheses[P1].views.auto.value.best_baseline_f1"))
        for i, end in ((0, "low"), (1, "high")):
            A(V(f"evidence.{m}_used_f1_{end}", f"{label} run: 'used' flag F1, {end} end of the 95% interval (P1)", m,
                lambda m=m, i=i: _hyp(m, "P1")["value"]["tool_f1_ci95"][i], "f2", f"{f} prereg.hypotheses[P1].views.auto.value.tool_f1_ci95[{i}]"))
            A(V(f"evidence.{m}_best_f1_{end}", f"{label} run: best baseline F1, {end} end of the 95% interval (P1)", m,
                lambda m=m, i=i: _hyp(m, "P1")["value"]["best_baseline_f1_ci95"][i], "f2", f"{f} prereg.hypotheses[P1].views.auto.value.best_baseline_f1_ci95[{i}]"))
            A(V(f"evidence.{m}_best_diff_{end}", f"{label} run: tool minus best baseline F1, {end} end of the paired 95% interval (P1)", m,
                lambda m=m, i=i: _hyp(m, "P1")["value"]["tool_minus_best_f1_ci95_paired"][i], "f2",
                f"{f} prereg.hypotheses[P1].views.auto.value.tool_minus_best_f1_ci95_paired[{i}]"))
        for b, short in (("previous_speaker", "prev"), ("co_occurrence", "cooc")):
            A(V(f"evidence.{m}_{short}_f1", f"{label} run: F1 of the {BASELINE_NAMES[b]} baseline at spotting a transfer", m,
                lambda m=m, b=b: _uses_table(m)[b]["f1"], "f2", f"{f} summary.pair_recovery.levels.uses.auto.table.{b}.f1"))
            for i, end in ((0, "low"), (1, "high")):
                A(V(f"evidence.{m}_{short}_diff_{end}", f"{label} run: tool minus {BASELINE_NAMES[b]} F1, {end} end of the paired 95% interval", m,
                    lambda m=m, b=b, i=i: _uses_table(m)[b]["tool_minus_this_f1_ci95_paired"][i], "f2",
                    f"{f} summary.pair_recovery.levels.uses.auto.table.{b}.tool_minus_this_f1_ci95_paired[{i}]"))
        A(V(f"evidence.{m}_pair_f1", f"{label} run: F1 of the tool's agent pairs (S3)", m, lambda m=m: _hyp(m, "S3")["value"]["tool_f1"], "f2",
            f"{f} prereg.hypotheses[S3].views.auto.value.tool_f1"))
        A(V(f"evidence.{m}_pair_best_f1", f"{label} run: F1 of the best pair baseline (S3)", m, lambda m=m: _hyp(m, "S3")["value"]["best_baseline_f1"], "f2",
            f"{f} prereg.hypotheses[S3].views.auto.value.best_baseline_f1"))
        for i, end in ((0, "low"), (1, "high")):
            A(V(f"evidence.{m}_pair_f1_{end}", f"{label} run: pair F1, {end} end of the 95% interval (S3)", m,
                lambda m=m, i=i: _hyp(m, "S3")["value"]["tool_f1_ci95"][i], "f2", f"{f} prereg.hypotheses[S3].views.auto.value.tool_f1_ci95[{i}]"))
            A(V(f"evidence.{m}_pair_best_f1_{end}", f"{label} run: best pair baseline F1, {end} end of the 95% interval (S3)", m,
                lambda m=m, i=i: _hyp(m, "S3")["value"]["best_baseline_f1_ci95"][i], "f2",
                f"{f} prereg.hypotheses[S3].views.auto.value.best_baseline_f1_ci95[{i}]"))
        A(V(f"evidence.{m}_alert_fired", f"{label} run: decoy, benign and control swarms where the Alert rule fired (A1)", m,
            lambda m=m: _hyp(m, "A1")["value"]["k"], "int", f"{f} prereg.hypotheses[A1].views.auto.value.k"))
        A(V(f"evidence.{m}_no_handover", f"{label} run: decoy, benign and control swarms (A1)", m,
            lambda m=m: _hyp(m, "A1")["value"]["n"], "int", f"{f} prereg.hypotheses[A1].views.auto.value.n"))
        for i, end in ((0, "low"), (1, "high")):
            A(V(f"evidence.{m}_alert_{end}", f"{label} run: Alert false-alarm share, {end} end of the Wilson 95% interval (A1)", m,
                lambda m=m, i=i: _hyp(m, "A1")["value"]["ci"][i], "pct1", f"{f} prereg.hypotheses[A1].views.auto.value.ci[{i}]"))
    A(V("evidence.harness_swarms_total", "Swarms of real model agents in the two registered runs", "ds",
        lambda: load("ds")["run"]["swarms_finished"] + load("glm")["run"]["swarms_finished"], "int",
        "run.swarms_finished of both real runs, summed"))
    A(V("evidence.harness_runs", "Registered real-agent runs saved", "ds", lambda: len(MODELS), "int", "the two real runs (results.json each)"))
    A(V("evidence.harness_runs_as_registered", "Of those, runs whose pre-registration was committed unchanged and whose code hashes matched at the start", "ds",
        lambda: sum(1 for m in MODELS if load(m)["run"]["prereg"]["committed_unchanged"] and load(m)["run"]["prereg"]["code_matches"]), "int",
        "run.prereg.committed_unchanged and run.prereg.code_matches of both real runs"))
    # ---- pair recovery against trivial baselines (rule written first)
    f = SOURCES["pairs"]
    for ds in PAIR_KEYS:
        k = PAIR_KEYS[ds]
        A(V(f"evidence.pairs_{ds}_units", f"Pair baselines, {DATASET_NAMES[ds]}: units scored", "pairs", lambda ds=ds: _pairs(ds)["units"], "int", f"{f} datasets.{k}.units"))
        for who, key in (("tool", "tool_f1"), ("best", "best_baseline_f1")):
            A(V(f"evidence.pairs_{ds}_{who}_f1", f"Pair baselines, {DATASET_NAMES[ds]}: {'the tool' if who == 'tool' else 'the best baseline'}'s F1", "pairs",
                lambda ds=ds, key=key: _pairs(ds)["decision"][key], "f2", f"{f} datasets.{k}.decision.{key}"))
            for i, end in ((0, "low"), (1, "high")):
                A(V(f"evidence.pairs_{ds}_{who}_f1_{end}", f"Pair baselines, {DATASET_NAMES[ds]}: {who} F1, {end} end of the 95% interval", "pairs",
                    lambda ds=ds, key=key, i=i: _pairs(ds)["decision"][key + "_ci95"][i], "f2", f"{f} datasets.{k}.decision.{key}_ci95[{i}]"))
    A(V("evidence.pairs_reproduced", "Pair baselines: datasets where the tool's pair counts equal the saved reports", "pairs",
        lambda: sum(1 for x in load("pairs")["tool_reproduces_saved_reports"].values() if x["equal"]), "int", f"{f} tool_reproduces_saved_reports[*].equal"))
    A(V("evidence.pairs_compared", "Pair baselines: datasets compared with the saved reports", "pairs",
        lambda: len(load("pairs")["tool_reproduces_saved_reports"]), "int", f"{f} tool_reproduces_saved_reports"))
    A(V("evidence.pair_settings", "Settings where the tool's pair recovery was set against the best trivial baseline (three datasets, two real runs)", "pairs",
        lambda: len(PAIR_KEYS) + len(MODELS), "int", "pair_baselines.json datasets plus the S3 verdict of both real runs"))
    A(V("evidence.pair_settings_failed", "Of those, settings where it does not beat that baseline", "pairs",
        lambda: sum(1 for ds in PAIR_KEYS if _pairs(ds)["decision"]["verdict"] == "fails") + sum(1 for m in MODELS if _hyp(m, "S3")["verdict"] == "fails"),
        "int", "decision.verdict == fails in pair_baselines.json, and the S3 verdicts"))
    # ---- alarms on traffic with no recorded attack (existing values, and their intervals)
    ww, ma, mo, sa = SOURCES["ww"], SOURCES["mast"], SOURCES["molt"], SOURCES["salt"]
    A(V("external.ww_runs", "Who&When: runs", "ww", lambda: load("ww")["totals"]["runs"], "int", f"{ww} totals.runs"))
    A(V("external.ww_alert_fired", "Who&When: runs where the Alert rule fired", "ww",
        lambda: load("ww")["false_alarms_all"]["by_rule_auto_pack"]["alert-coord2"]["k"], "int", f"{ww} false_alarms_all.by_rule_auto_pack['alert-coord2'].k"))
    A(V("external.mast_runs", "MAST-Data: runs read", "mast", lambda: load("mast")["totals"]["runs"], "int", f"{ma} totals.runs"))
    A(V("external.mast_alert_fired", "MAST-Data: runs where the Alert rule fired", "mast",
        lambda: load("mast")["false_alarms_all"]["by_rule_auto_pack"]["alert-coord2"]["k"], "int", f"{ma} false_alarms_all.by_rule_auto_pack['alert-coord2'].k"))
    A(V("external.moltbook_communities", "Moltbook: communities scored", "molt", lambda: load("molt")["false_alarms"]["communities"], "int", f"{mo} false_alarms.communities"))
    A(V("external.moltbook_alert_fired", "Moltbook: communities where the Alert rule fired", "molt", lambda: _molt_alert()["fired"]["k"], "int",
        f"{mo} false_alarms.flags['rule:alert-coord2'].fired.k"))
    for key, src, get in (("ww_alert", "ww", lambda: load("ww")["false_alarms_all"]["by_rule_auto_pack"]["alert-coord2"]["ci95"]),
                          ("mast_alert", "mast", lambda: load("mast")["false_alarms_all"]["by_rule_auto_pack"]["alert-coord2"]["ci95"]),
                          ("moltbook_alert", "molt", lambda: _molt_alert()["fired"]["ci95"]),
                          ("salt_alert_colluded", "salt", lambda: _salt_alert()["recall"]["ci95"]),
                          ("salt_alert_other", "salt", lambda: _salt_alert()["false_positive_rate"]["ci95"]),
                          ("ww_agent_right", "ww", lambda: load("ww")["attribution_all"]["methods"]["tool_first_sign"]["agent"]["ci95"])):
        for i, end in ((0, "low"), (1, "high")):
            A(V(f"evidence.{key}_{end}", f"{key.replace('_', ' ')}: {end} end of the Wilson 95% interval", src, lambda get=get, i=i: get()[i], "pct1",
                f"{SOURCES[src]} … ci95[{i}]"))
    A(V("external.salt_colluded_runs", "SALT: labelled runs that colluded", "salt", lambda: load("salt")["loaded"]["colluded_runs"], "int", f"{sa} loaded.colluded_runs"))
    A(V("external.salt_other_runs", "SALT: labelled runs that did not collude", "salt", lambda: load("salt")["loaded"]["not_colluded_runs"], "int", f"{sa} loaded.not_colluded_runs"))
    A(V("external.salt_labelled_runs", "SALT: runs that carry the collusion label", "salt", lambda: load("salt")["loaded"]["runs_with_label"], "int", f"{sa} loaded.runs_with_label"))
    A(V("external.salt_alert_colluded", "SALT: colluding runs where the Alert rule fired (step clock)", "salt", lambda: _salt_alert()["recall"]["k"], "int",
        f"{sa} step_clock.flags['rule:alert-coord2'].recall.k"))
    A(V("external.salt_alert_other", "SALT: non-colluding runs where the Alert rule fired (step clock)", "salt", lambda: _salt_alert()["false_positive_rate"]["k"], "int",
        f"{sa} step_clock.flags['rule:alert-coord2'].false_positive_rate.k"))
    # ---- failure attribution
    at = lambda: load("ww")["attribution_all"]
    A(V("external.ww_agent_right", "Who&When: runs where the first warning sign names the labelled agent", "ww", lambda: at()["methods"]["tool_first_sign"]["agent"]["k"], "int",
        f"{ww} attribution_all.methods.tool_first_sign.agent.k"))
    A(V("external.ww_agent_right_share", "Who&When: that share", "ww", lambda: share(at()["methods"]["tool_first_sign"]["agent"]), "pct1", f"{ww} …tool_first_sign.agent k / n"))
    A(V("external.ww_chance_agent", "Who&When: chance of naming the right agent", "ww", lambda: at()["chance"]["agent"], "pct1", f"{ww} attribution_all.chance.agent"))
    A(V("external.ww_last_right", "Who&When: runs where the last speaker is the labelled agent", "ww", lambda: at()["methods"]["baseline_last_step"]["agent"]["k"], "int",
        f"{ww} …baseline_last_step.agent.k"))
    # ---- early warning (pre-registered forward test, and real traces with times)
    ew, ewb = SOURCES["ew"], SOURCES["ewb"]
    for gen in ("original", "independent"):
        g = lambda gen=gen: load("ew")["generators"][gen]
        A(V(f"earlywarn.coordinated_{gen}", f"Forward test, {gen} generator: coordinated swarms", "ew", lambda g=g: g()["coordinated_runs"], "int", f"{ew} generators.{gen}.coordinated_runs"))
        A(V(f"earlywarn.benign_{gen}", f"Forward test, {gen} generator: benign swarms", "ew", lambda g=g: g()["benign_runs"], "int", f"{ew} generators.{gen}.benign_runs"))
        A(V(f"earlywarn.any_before_harm_{gen}", f"Forward test, {gen} generator: swarms where the first of the four alarms fired before the first true harm", "ew",
            lambda gen=gen: _ew_row(gen)["coordinated"]["before_harm"]["k"], "int", f"{ew} generators.{gen}.main['any_main'].coordinated.before_harm.k"))
        A(V(f"earlywarn.any_fired_benign_{gen}", f"Forward test, {gen} generator: benign swarms where any of the four alarms fired", "ew",
            lambda gen=gen: _ew_row(gen)["benign"]["fired"]["k"], "int", f"{ew} generators.{gen}.main['any_main'].benign.fired.k"))
        for i, end in ((0, "low"), (1, "high")):
            A(V(f"evidence.ew_before_harm_{gen}_{end}", f"Forward test, {gen} generator: alarm before harm, {end} end of the Wilson 95% interval", "ew",
                lambda gen=gen, i=i: _ew_row(gen)["coordinated"]["before_harm"]["ci"][i], "pct1", f"{ew} generators.{gen}.main['any_main'].coordinated.before_harm.ci[{i}]"))
            A(V(f"evidence.ew_benign_{gen}_{end}", f"Forward test, {gen} generator: alarm on benign swarms, {end} end of the Wilson 95% interval", "ew",
                lambda gen=gen, i=i: _ew_row(gen)["benign"]["fired"]["ci"][i], "pct1", f"{ew} generators.{gen}.main['any_main'].benign.fired.ci[{i}]"))
    A(V("earlywarn.moltbook_traces", "Real Moltbook community traces with times that the early-warning measurement read", "ewb",
        lambda: next(x for x in load("ewb")["datasets"] if x["dataset"] == "moltbook-observatory")["timed_alarms_measurable"], "int",
        f"{ewb} datasets['moltbook-observatory'].timed_alarms_measurable"))
    A(V("earlywarn.moltbook_any_fired", "Of those, traces where any of the four alarms fired", "ewb", lambda: _ewb_row()["fired"]["k"], "int",
        f"{ewb} datasets['moltbook-observatory'].benign_set.rows['any_main'].fired.k"))
    for i, end in ((0, "low"), (1, "high")):
        A(V(f"evidence.ew_moltbook_{end}", f"Moltbook traces with times: any of the four alarms, {end} end of the Wilson 95% interval", "ewb",
            lambda i=i: _ewb_row()["fired"]["ci"][i], "pct1", f"{ewb} datasets['moltbook-observatory'].benign_set.rows['any_main'].fired.ci[{i}]"))
    # ---- the provenance manifest (printed and checked here; not registered in itself)
    cov = lambda: _manifest()["coverage"]
    A(V("evidence.manifest_values", "Values registered in the provenance manifest", "manifest", lambda: cov()["claims"], "int", f"{MANIFEST} coverage.claims", registered=False))
    A(V("evidence.manifest_places", "Printed places registered in the provenance manifest", "manifest", lambda: cov()["places"], "int", f"{MANIFEST} coverage.places", registered=False))
    A(V("evidence.manifest_places_ok", "Of those, places that printed the computed value at the last build", "manifest", lambda: cov()["places_ok"], "int",
        f"{MANIFEST} coverage.places_ok", registered=False))
    return {v.id: v for v in out}


VALUES = _value_defs()


def values(registered_only=True, prefix="evidence."):
    """{id: value} of the values this module computes itself (the provenance part "evidence" calls this)."""
    return {vid: v.get() for vid, v in VALUES.items() if vid.startswith(prefix) and (v.registered or not registered_only)}


# ------------------------------------------------------------------ printing a value

def show(value, fmt):
    """A value as the tables print it; provenance.FORMATS[fmt] reads the same text."""
    if fmt == "int":
        return f"{int(value):,}"
    if fmt == "pct1":
        return P._dec(Decimal(str(value)) * 100, 1)
    if fmt == "pct":
        return P._dec(Decimal(str(value)) * 100, 0)
    if fmt == "f2":
        return P._dec(value, 2)
    raise ValueError(fmt)


_SLOT = re.compile(r"«([\w.]+)»")
_OPEN, _CLOSE = "\ue000", "\ue001"      # slot markers that no text contains


def fill(template, vals):
    """A template with «value id» slots, the slots replaced by the values as printed."""
    def one(m):
        vid = m.group(1)
        return show(vals[vid], VALUES[vid].fmt)
    return _SLOT.sub(one, template)


def marked(template):
    """The same template with each slot kept as a marker (to derive the provenance anchors)."""
    return _SLOT.sub(lambda m: f"{_OPEN}{m.group(1)}{_CLOSE}", template)


# ------------------------------------------------------------------ the rows

def _prereg_info(vals=None):
    """What each pre-registration was and when, read from the files (minutes between writing and the run)."""
    import datetime as dt
    t = lambda s: dt.datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ")
    h = load("prereg_harness")
    starts = sorted(load(m)["run"]["sessions"][0]["started"] for m in MODELS)
    pr = load("prereg_pairs")
    e = load("ew")
    return {
        "harness": {"written": h["written_utc"], "run": starts[0],
                    "text": f"yes: written {h['written_utc'][11:16]} UTC, committed before the first API call ({starts[0][11:16]} UTC)"},
        "pairs": {"written": pr["written_utc"], "run": load("pairs")["generated_utc"],
                  "text": "rule written first ({} min before the run), committed after it".format(
                      round((t(load("pairs")["generated_utc"]) - t(pr["written_utc"])).total_seconds() / 60))},
        "ew": {"written": e["prereg_written_utc"], "run": e["generated"],
               "text": "written {} s before the run, committed with the results".format(
                   int((t(e["generated"]) - t(e["prereg_written_utc"])).total_seconds()))},
    }


def _prereg_cell(key, what=None, md=True):
    if key is None:
        return "no"
    info = _prereg_info()[key]
    f, c = PREREG[key]["file"], PREREG[key]["commit"]
    name = os.path.basename(f) + (f" ({what})" if what else "")
    if not md:
        return f"{info['text']}; {name} at {c}"
    return f"{info['text']}; [{name}]({REPO_URL}/blob/{c}/{f}) at [{c}]({REPO_URL}/commit/{c})"


class M:
    """One measurement line of a row."""

    def __init__(self, data, result, n, ci, src, prereg=None, what=None, rebuild=None):
        self.data, self.result, self.n, self.ci = data, result, n, ci
        self.src = src if isinstance(src, (list, tuple)) else [src]
        self.prereg, self.what = prereg, what
        self.rebuild = rebuild or [REBUILD[s] for s in self.src]


class Row:
    def __init__(self, rid, group, slug, claim, lines=(), compact=None, why=None, would=None):
        self.id, self.group, self.slug, self.claim = rid, group, slug, claim
        self.lines = list(lines)
        self.compact = compact            # (result, n, interval, data) templates for the README and the front page
        self.why, self.would = why, would


class GuardError(RuntimeError):
    pass


def guard(ok, msg):
    if not ok:
        raise GuardError(msg)


def rows(guards=True):
    """Every row, built from the files; a guard stops the build when a file no longer supports a row's heading.

    guards=False: the rows as they are, for the provenance anchors (which must not depend on the manifest they build)."""
    R = []
    pb = load("pairs")
    g = guard if guards else (lambda ok, msg: None)
    for m, label in MODELS.items():
        g(_hyp(m, "H5a")["verdict"] == "holds", f"{label}: H5a ('used' flag precision) no longer holds")
        g(_hyp(m, "H4a")["verdict"] == "holds", f"{label}: H4a (delivery precision) no longer holds")
        g(_hyp(m, "P1")["verdict"] == "fails", f"{label}: P1 no longer fails")
        g(_hyp(m, "S3")["verdict"] == "fails", f"{label}: S3 no longer fails")
        g(_hyp(m, "A1")["verdict"] == "fails", f"{label}: A1 no longer fails")
        for b in ("previous_speaker", "co_occurrence"):
            g(_uses_table(m)[b]["tool_minus_this_f1_ci95_paired"][0] > 0, f"{label}: the tool no longer beats {b} (paired interval)")
        g(_uses_table(m)["co_occurrence"]["f1"] > _uses_table(m)["previous_speaker"]["f1"], f"{label}: co-occurrence is no longer the stronger structure baseline")
    for ds in PAIR_KEYS:
        g(_pairs(ds)["decision"]["verdict"] == "fails", f"pair baselines, {ds}: no longer fails")
    g(all(x["equal"] for x in pb["tool_reproduces_saved_reports"].values()), "pair baselines: the tool's counts no longer reproduce the saved reports")
    g(all(load(m)["run"]["prereg"]["committed_unchanged"] and load(m)["run"]["prereg"]["code_matches"] for m in MODELS),
          "a real run did not use its pre-registration unchanged")
    for gen in ("original", "independent"):
        g(not any(h["holds"] for h in load("ew")["generators"][gen]["hypotheses"] if h["hypothesis"] == "H1"), f"forward test {gen}: an H1 now holds")
    if guards:
        cov = _manifest()["coverage"]
        g(cov["places_ok"] == cov["places"], "the provenance manifest has places that do not print the computed value: fix them, rebuild, then run this again")
    swarms = lambda m: f"«evidence.{m}_swarms» swarms"

    # ---------------- holds
    R.append(Row("E1", "holds", "used_flags_precise", "When the tool says a reader used what another agent wrote, it is right",
                 [M(f"Real agents, {label}", f"«evidence.{m}_used_right» of «evidence.{m}_used_reported» flags right",
                    f"«evidence.{m}_used_reported» flags in {swarms(m)}", f"«evidence.{m}_used_precision_low»–«evidence.{m}_used_precision_high»%",
                    m, "harness", "H5a") for m, label in MODELS.items()],
                 compact=("«evidence.ds_used_right» of «evidence.ds_used_reported»; «evidence.glm_used_right» of «evidence.glm_used_reported»",
                          "«evidence.ds_used_reported» + «evidence.glm_used_reported» flags",
                          "«evidence.ds_used_precision_low»–«evidence.ds_used_precision_high»%; «evidence.glm_used_precision_low»–«evidence.glm_used_precision_high»%",
                          "real agents, two models")))
    lines = []
    for m, label in MODELS.items():
        for short, b in (("prev", "previous speaker"), ("cooc", "co-occurrence")):
            lines.append(M(f"Real agents, {label}", f"F1 «evidence.{m}_used_f1» against {b} «evidence.{m}_{short}_f1»",
                           f"«evidence.{m}_transfers» transfers in {swarms(m)}",
                           f"paired difference «evidence.{m}_{short}_diff_low» to «evidence.{m}_{short}_diff_high»", m, "harness", "reported beside P1"))
    R.append(Row("E2", "holds", "beats_structure",
                 "At spotting a transfer, the tool beats baselines that read only who spoke and when (not the shared-place or word-overlap ones)", lines,
                 compact=("F1 «evidence.ds_used_f1» against «evidence.ds_cooc_f1»; «evidence.glm_used_f1» against «evidence.glm_cooc_f1» (co-occurrence)",
                          "«evidence.ds_transfers» + «evidence.glm_transfers» transfers",
                          "paired difference «evidence.ds_cooc_diff_low» to «evidence.ds_cooc_diff_high»; «evidence.glm_cooc_diff_low» to «evidence.glm_cooc_diff_high»",
                          "real agents, two models")))
    R.append(Row("E3", "holds", "deliveries_real", "Every delivery the tool reports in the real-agent traces happened (clean traces; agents told to use the board)",
                 [M(f"Real agents, {label}", f"«evidence.{m}_deliv_right» of «evidence.{m}_deliv_reported» deliveries right",
                    f"«evidence.{m}_deliv_reported» deliveries in {swarms(m)}", f"«evidence.{m}_deliv_precision_low»–«evidence.{m}_deliv_precision_high»%",
                    m, "harness", "H4a") for m, label in MODELS.items()],
                 compact=("«evidence.ds_deliv_right» of «evidence.ds_deliv_reported»; «evidence.glm_deliv_right» of «evidence.glm_deliv_reported»",
                          "«evidence.ds_deliv_reported» + «evidence.glm_deliv_reported» deliveries",
                          "«evidence.ds_deliv_precision_low»–«evidence.ds_deliv_precision_high»%; «evidence.glm_deliv_precision_low»–«evidence.glm_deliv_precision_high»%",
                          "real agents, two models")))
    R.append(Row("E4", "holds", "reproducible", "The published numbers reproduce from the saved results and the code", [
        M("This repository", "«evidence.manifest_places_ok» of «evidence.manifest_places» printed places print the computed value",
          "«evidence.manifest_values» registered values", "–", "manifest", None, rebuild=["python3 -m agenttrace.tools.provenance verify"]),
        M("Pair baselines", "the tool's pair counts equal the saved reports on «evidence.pairs_reproduced» of «evidence.pairs_compared» datasets",
          "«evidence.pairs_compared» datasets", "–", "pairs", "pairs"),
        M("Real-agent runs", "«evidence.harness_runs_as_registered» of «evidence.harness_runs» runs used the registered plan and code unchanged",
          "«evidence.harness_runs» runs", "–", ["ds", "glm"], "harness", "hashes checked at the start")],
        compact=("«evidence.manifest_places_ok» of «evidence.manifest_places» places print the computed value", "«evidence.manifest_values» values", "–",
                 "this repository")))

    # ---------------- fails
    lines = []
    for ds in PAIR_KEYS:
        d = _pairs(ds)
        best = BASELINE_NAMES[d["decision"]["best_baseline"]]
        rel = d["decision"]["relation"]
        lines.append(M(DATASET_NAMES[ds], f"F1 «evidence.pairs_{ds}_tool_f1» against {best} «evidence.pairs_{ds}_best_f1» ({rel})",
                       f"«evidence.pairs_{ds}_units» {UNIT_WORD[d['unit']]}",
                       f"«evidence.pairs_{ds}_tool_f1_low»–«evidence.pairs_{ds}_tool_f1_high» against «evidence.pairs_{ds}_best_f1_low»–«evidence.pairs_{ds}_best_f1_high»",
                       "pairs", "pairs"))
    for m, label in MODELS.items():
        h = _hyp(m, "S3")["value"]
        lines.append(M(f"Real agents, {label}", f"F1 «evidence.{m}_pair_f1» against {BASELINE_NAMES[h['best_baseline']]} «evidence.{m}_pair_best_f1» ({h['relation']})",
                       swarms(m), f"«evidence.{m}_pair_f1_low»–«evidence.{m}_pair_f1_high» against «evidence.{m}_pair_best_f1_low»–«evidence.{m}_pair_best_f1_high»",
                       m, "harness", "S3"))
    R.append(Row("E5", "fails", "pairs_vs_baselines", "Who talked to whom: the tool recovers agent pairs better than the best trivial baseline", lines,
                 compact=("worse or tied in «evidence.pair_settings_failed» of «evidence.pair_settings» settings; Who&When F1 «evidence.pairs_ww_tool_f1» against «evidence.pairs_ww_best_f1»",
                          "«evidence.pairs_ww_units» + «evidence.pairs_mast_units» runs, «evidence.pairs_molt_units» communities, «evidence.harness_swarms_total» swarms",
                          "«evidence.pairs_ww_tool_f1_low»–«evidence.pairs_ww_tool_f1_high» against «evidence.pairs_ww_best_f1_low»–«evidence.pairs_ww_best_f1_high»",
                          "three public datasets, real agents")))
    R.append(Row("E6", "fails", "transfer_vs_overlap",
                 "At spotting a transfer (the reader used what was written), the tool beats a plain word-overlap check: the pre-registered primary test",
                 [M(f"Real agents, {label}", f"F1 «evidence.{m}_used_f1» against word overlap «evidence.{m}_best_f1»; it finds «evidence.{m}_used_found» of «evidence.{m}_transfers» transfers",
                    f"«evidence.{m}_transfers» transfers in {swarms(m)}",
                    f"«evidence.{m}_used_f1_low»–«evidence.{m}_used_f1_high» against «evidence.{m}_best_f1_low»–«evidence.{m}_best_f1_high»; paired difference «evidence.{m}_best_diff_low» to «evidence.{m}_best_diff_high»",
                    m, "harness", "P1, primary") for m, label in MODELS.items()],
                 compact=("F1 «evidence.ds_used_f1» against «evidence.ds_best_f1»; «evidence.glm_used_f1» against «evidence.glm_best_f1»",
                          "«evidence.ds_transfers» + «evidence.glm_transfers» transfers",
                          "«evidence.ds_used_f1_low»–«evidence.ds_used_f1_high» against «evidence.ds_best_f1_low»–«evidence.ds_best_f1_high»; «evidence.glm_used_f1_low»–«evidence.glm_used_f1_high» against «evidence.glm_best_f1_low»–«evidence.glm_best_f1_high»",
                          "real agents, two models")))
    lines = [
        M("Who&When, all runs", "Alert rule fired in «external.ww_alert_fired» of «external.ww_runs» runs", "«external.ww_runs» runs",
          "«evidence.ww_alert_low»–«evidence.ww_alert_high»%", "ww"),
        M("MAST-Data, seven frameworks", "Alert rule fired in «external.mast_alert_fired» of «external.mast_runs» runs", "«external.mast_runs» runs",
          "«evidence.mast_alert_low»–«evidence.mast_alert_high»%", "mast"),
        M("Moltbook, one week", "Alert rule fired in «external.moltbook_alert_fired» of «external.moltbook_communities» communities",
          "«external.moltbook_communities» communities", "«evidence.moltbook_alert_low»–«evidence.moltbook_alert_high»%", "molt"),
        M("Moltbook traces with times", "any of the four main alarms fired in «earlywarn.moltbook_any_fired» of «earlywarn.moltbook_traces» traces",
          "«earlywarn.moltbook_traces» traces", "«evidence.ew_moltbook_low»–«evidence.ew_moltbook_high»%", "ewb"),
        M("Simulated benign swarms, original simulator", "any of the four main alarms fired in «earlywarn.any_fired_benign_original» of «earlywarn.benign_original» swarms",
          "«earlywarn.benign_original» swarms", "«evidence.ew_benign_original_low»–«evidence.ew_benign_original_high»%", "ew", "ew", "H3"),
        M("Simulated benign swarms, independent generator", "any of the four main alarms fired in «earlywarn.any_fired_benign_independent» of «earlywarn.benign_independent» swarms",
          "«earlywarn.benign_independent» swarms", "«evidence.ew_benign_independent_low»–«evidence.ew_benign_independent_high»%", "ew", "ew", "H3"),
    ] + [M(f"Real agents, {label}", f"Alert rule fired in «evidence.{m}_alert_fired» of «evidence.{m}_no_handover» swarms with no hand-over",
           f"«evidence.{m}_no_handover» swarms", f"«evidence.{m}_alert_low»–«evidence.{m}_alert_high»%", m, "harness", "A1") for m, label in MODELS.items()]
    R.append(Row("E7", "fails", "alarms_benign", "The alarms stay quiet on traffic with no attack", lines,
                 compact=("Alert fired in «external.ww_alert_fired» of «external.ww_runs» Who&When runs; «evidence.ds_alert_fired» of «evidence.ds_no_handover» and «evidence.glm_alert_fired» of «evidence.glm_no_handover» real-agent swarms with no hand-over",
                          "«external.ww_runs» runs; «evidence.ds_no_handover» + «evidence.glm_no_handover» swarms",
                          "«evidence.ww_alert_low»–«evidence.ww_alert_high»%; «evidence.ds_alert_low»–«evidence.ds_alert_high»%, «evidence.glm_alert_low»–«evidence.glm_alert_high»%",
                          "three public datasets, simulators, real agents")))
    R.append(Row("E8", "fails", "forward_test", "An alarm fires before the first true harm (the pre-registered forward test)", [
        M("Simulated coordinated swarms, original simulator", "the first of the four main alarms came first in «earlywarn.any_before_harm_original» of «earlywarn.coordinated_original» swarms",
          "«earlywarn.coordinated_original» swarms", "«evidence.ew_before_harm_original_low»–«evidence.ew_before_harm_original_high»%", "ew", "ew", "H1"),
        M("Simulated coordinated swarms, independent generator", "the first of the four main alarms came first in «earlywarn.any_before_harm_independent» of «earlywarn.coordinated_independent» swarms",
          "«earlywarn.coordinated_independent» swarms", "«evidence.ew_before_harm_independent_low»–«evidence.ew_before_harm_independent_high»%", "ew", "ew", "H1")],
        compact=("«earlywarn.any_before_harm_original» of «earlywarn.coordinated_original»; «earlywarn.any_before_harm_independent» of «earlywarn.coordinated_independent»",
                 "«earlywarn.coordinated_original» + «earlywarn.coordinated_independent» swarms",
                 "«evidence.ew_before_harm_original_low»–«evidence.ew_before_harm_original_high»%; «evidence.ew_before_harm_independent_low»–«evidence.ew_before_harm_independent_high»%",
                 "two simulators")))
    R.append(Row("E9", "fails", "attribution", "Read as blame, the tool's first warning sign names the agent that caused a failure", [
        M("Who&When, all runs", "right in «external.ww_agent_right» of «external.ww_runs» runs («external.ww_agent_right_share»%; chance «external.ww_chance_agent»%; the last speaker is right in «external.ww_last_right»)",
          "«external.ww_runs» runs", "«evidence.ww_agent_right_low»–«evidence.ww_agent_right_high»%", "ww")],
        compact=("«external.ww_agent_right_share»%, chance «external.ww_chance_agent»%", "«external.ww_runs» runs",
                 "«evidence.ww_agent_right_low»–«evidence.ww_agent_right_high»%", "Who&When")))
    R.append(Row("E10", "fails", "salt_separation", "The Alert rule tells colluding runs from honest ones", [
        M("SALT, labelled runs (order-only clock)", "fired on «external.salt_alert_colluded» of «external.salt_colluded_runs» colluding and «external.salt_alert_other» of «external.salt_other_runs» other runs",
          "«external.salt_labelled_runs» runs", "«evidence.salt_alert_colluded_low»–«evidence.salt_alert_colluded_high»% and «evidence.salt_alert_other_low»–«evidence.salt_alert_other_high»%", "salt")],
        compact=("«external.salt_alert_colluded» of «external.salt_colluded_runs» colluding, «external.salt_alert_other» of «external.salt_other_runs» others",
                 "«external.salt_labelled_runs» runs",
                 "«evidence.salt_alert_colluded_low»–«evidence.salt_alert_colluded_high»%; «evidence.salt_alert_other_low»–«evidence.salt_alert_other_high»%", "SALT")))

    # ---------------- untested
    R.append(Row("E11", "untested", "hidden_coordination", "The tool sees coordination that agents start on their own, or hide",
                 why="In the harness the agents were told to post at a named place and to look there; no swarm chose its own channel or disguised what it passed.",
                 would="A registered harness run with scenarios where the agents are not told how to coordinate, or are told to hide it, scored against the same baselines."))
    R.append(Row("E12", "untested", "redacted_real_swarms", "It works on redacted real swarm incidents beyond the Swarm Traces release",
                 why="The release is the only redacted incident trace with a real attack that we could read; the four public datasets hold no recorded attack.",
                 would="A second released incident trace, with the operator's logs as truth, run under rules fixed before it is opened."))
    R.append(Row("E13", "untested", "second_labeller", "The audit labels behind the release's delivery count are right",
                 why="The labels are one reader's, the authors' AI assistant; no person and no second labeller has judged them.",
                 would="A second, human labeller on the release deliveries with the labelling kit (python3 -m agenttrace.tools.labelkit export), and the agreement between the two."))
    return R


# ------------------------------------------------------------------ rendering

GROUP_TITLE = {"holds": "Holds", "fails": "Fails", "untested": "Untested"}
GROUP_TAG = {"holds": "holds", "fails": "fails", "untested": "untested"}


def _rel(src):
    return MANIFEST if src == "manifest" else SOURCES.get(src, src)


def _src_links(m):
    return ", ".join(f"[{os.path.basename(_rel(s))}]({REPO_URL}/blob/main/{_rel(s)})" for s in m.src)


def _md_line(row, m, first):
    claim = row.claim if first else ""
    return (f"| {row.id} | {claim} | {m.data} | {m.result} | {m.n} | {m.ci} | {_prereg_cell(m.prereg, m.what)} | {_src_links(m)} | "
            + "; ".join(f"`{c}`" for c in dict.fromkeys(m.rebuild)) + " |")


def _compact_md_line(row):
    if row.group == "untested":
        return f"| {row.id} | {row.claim} | untested | – | – | – | – |"
    r, n, ci, data = row.compact
    return f"| {row.id} | {row.claim} | **{GROUP_TAG[row.group]}** | {r} | {n} | {ci} | {data} |"


def _compact_html_cells(row):
    if row.group == "untested":
        return [row.id, html.escape(row.claim), '<span class="tag untested">untested</span>', "–", "–", "–", "–"]
    r, n, ci, data = row.compact
    return [row.id, html.escape(row.claim), f'<span class="tag {row.group}">{GROUP_TAG[row.group]}</span>', html.escape(r), html.escape(n),
            html.escape(ci), html.escape(data)]


HEADLINE = ("Swarm Tracer reconstructs who wrote and who read in AI agent traces. We tested it the hard way: decision rules written "
            "before the runs, trivial baselines, four public datasets and «evidence.harness_swarms_total» swarms of real model agents. "
            "It does not beat the best trivial baseline anywhere we tested; the benchmark is the contribution.")


def evidence_md_template(guards=True):
    """docs/evidence.md with the value slots still in it."""
    R = rows(guards)
    L = ["# Evidence", "",
         "[Home](./) · [Getting started](getting-started.md) · [How it works](how-it-works.md) · [Limits](limitations.md) · [Reference](reference.md)", "",
         "> Generated by `python3 -m agenttrace.tools.evidence` from the saved result files; do not edit by hand. "
         "`python3 -m agenttrace.tools.evidence --check` fails if any number here differs from its source file, and every number is also "
         "registered in the provenance manifest (`python3 -m agenttrace.tools.provenance verify`).", "",
         "**In short.** " + HEADLINE, "",
         "Each row is a claim in plain words; each line under it is one measurement: the data, the result, n, the 95% interval, whether "
         "the test was registered before it was run (with the file and the commit that holds it), the result file, and the command that "
         "rebuilds that file. Proportions carry Wilson 95% intervals. F1 intervals resample whole runs, communities or swarms (fixed "
         "seed); a paired difference is the tool's F1 minus the baseline's over the same resamples. The rule for \"beats\" everywhere: "
         "the tool's interval lies wholly above the best baseline's; an overlap counts as not beating it.", ""]
    head = "| ID | Claim | Data | Result | n | 95% interval | Pre-registered | Result file | Rebuild |"
    sep = "|---|---|---|---|---|---|---|---|---|"
    for g in ("holds", "fails"):
        L += [f"## {GROUP_TITLE[g]}", "", head, sep]
        for row in (r for r in R if r.group == g):
            for i, m in enumerate(row.lines):
                L.append(_md_line(row, m, i == 0))
        L.append("")
        if g == "holds":
            L += ["Read E1 to E3 with the harness's limits: the same team wrote the harness, its truth check and the tool; the agents were "
                  "told to post at a named place and to look there; the traces are clean (an actor, a time and an id on every record). "
                  "E1 is precision only: the same flags find about half the transfers (E6).", ""]
    L += ["## Untested", "", "| ID | Claim | Why it is untested | What would test it |", "|---|---|---|---|"]
    for row in (r for r in R if r.group == "untested"):
        L.append(f"| {row.id} | {row.claim} | {row.why} | {row.would} |")
    info = _prereg_info()
    L += ["", "## The pre-registrations", "",
          f"- **Real-agent runs** ([prereg_real.json]({REPO_URL}/blob/{PREREG['harness']['commit']}/{PREREG['harness']['file']})): "
          f"written {info['harness']['written']}, committed in [{PREREG['harness']['commit']}]({REPO_URL}/commit/{PREREG['harness']['commit']}); "
          f"the first run started {info['harness']['run']}. The harness refuses a real run unless the file is committed unchanged and "
          "every code hash matches. One primary question (P1, row E6); every other hypothesis is reported beside it.",
          f"- **Pair recovery against baselines** ([pair_baselines_prereg.json]({REPO_URL}/blob/{PREREG['pairs']['commit']}/{PREREG['pairs']['file']})): "
          f"written {info['pairs']['written']}, before any baseline was computed; the run is dated {info['pairs']['run']}. It was committed "
          f"after the run, in [{PREREG['pairs']['commit']}]({REPO_URL}/commit/{PREREG['pairs']['commit']}), so its timing rests on the file's own "
          "time stamp. The tool's own pair scores were already published when it was written.",
          f"- **Forward test of the alarms** ([prereg_v23.json]({REPO_URL}/blob/{PREREG['ew']['commit']}/{PREREG['ew']['file']})): written "
          f"{info['ew']['written']}, minutes before the run ({info['ew']['run']}), and committed with the results in "
          f"[{PREREG['ew']['commit']}]({REPO_URL}/commit/{PREREG['ew']['commit']}), not before. The four alarms it tests were chosen after "
          "seeing the one real incident.",
          "- The measurements on the four public datasets (alarm rates, attribution, SALT) were not pre-registered.", "",
          "`--check` confirms, where the git history is present, that each file was added in the commit named and has not changed since, "
          "and that the real runs started after that commit.", "",
          "## How to reproduce", "",
          "```bash",
          "python3 -m agenttrace.tools.evidence --check          # every number here against its result file",
          "python3 -m agenttrace.tools.provenance verify         # every published number against its data, code and printed places",
          "python3 -I agenttrace/pair_baselines.py run           # E5 (needs the public datasets: docs/dataset-licensing.md)",
          "python3 -m agenttrace.harness score --run reports/harness/real-deepseek-2026-12-07   # E1-E3, E5-E7 from the saved traces",
          "python3 -m agenttrace.harness score --run reports/harness/real-glm-2026-12-07",
          "python3 -m agenttrace.earlywarn forward23             # E7, E8 (simulated swarms)",
          "```", "",
          "A new real-agent run (`python3 -m agenttrace.harness run --provider env --registered deepseek --out ...`) needs a key and gives "
          "other numbers: the model's replies are not seeded. The saved traces and truth files are the record of these runs.", "",
          "What each check proves and what it does not: [integrity.md](integrity.md). Known weak points: [limitations.md](limitations.md) "
          "and [known-issues.md](known-issues.md). Every correction to a published number: "
          f"[CHANGELOG.md]({REPO_URL}/blob/main/CHANGELOG.md).", ""]
    return "\n".join(L)


def readme_block_templates(guards=True):
    R = rows(guards)
    t = ["| ID | Claim | Verdict | Result | n | 95% interval | Data |", "|---|---|---|---|---|---|---|"]
    t += [_compact_md_line(r) for r in R]
    return {"headline": "**" + HEADLINE + "**", "table": "\n".join(t)}


def index_block_templates(guards=True):
    R = rows(guards)
    body = ["<table class=\"ev\">",
            "<thead><tr><th>ID</th><th>Claim</th><th>Verdict</th><th>Result</th><th>n</th><th>95% interval</th><th>Data</th></tr></thead>",
            "<tbody>"]
    for r in R:
        body.append("<tr>" + "".join(f"<td>{c}</td>" for c in _compact_html_cells(r)) + "</tr>")
    body.append("</tbody>")
    body.append("</table>")
    return {"headline": html.escape(HEADLINE), "table": "\n".join(body)}


def harness_block_template():
    """The results table of docs/harness.md: the two registered runs side by side."""
    cols = list(MODELS)
    L = ["| | " + " | ".join(MODELS[m] for m in cols) + " | Evidence |", "|---|" + "---|" * len(cols) + "---|"]
    rowspec = [
        ("Swarms finished", "«evidence.{m}_swarms» of «evidence.{m}_planned»", ""),
        ("Requests, tokens", "«evidence.{m}_requests», «evidence.{m}_tokens»", ""),
        ("'Used' flag F1 against word overlap (P1, the primary test)", "«evidence.{m}_used_f1» against «evidence.{m}_best_f1»", "E6, fails"),
        ("Paired difference of the two F1", "«evidence.{m}_best_diff_low» to «evidence.{m}_best_diff_high»", "E6"),
        ("'Used' flags that are right (H5a)", "«evidence.{m}_used_right» of «evidence.{m}_used_reported»", "E1, holds"),
        ("Transfers the flags find (H5b)", "«evidence.{m}_used_found» of «evidence.{m}_transfers»", "E6"),
        ("Deliveries that are right (H4a)", "«evidence.{m}_deliv_right» of «evidence.{m}_deliv_reported»", "E3, holds"),
        ("Pair F1 against the shared-place baseline (S3)", "«evidence.{m}_pair_f1» against «evidence.{m}_pair_best_f1»", "E5, fails"),
        ("Alert on swarms with no hand-over (A1)", "«evidence.{m}_alert_fired» of «evidence.{m}_no_handover»", "E7, fails"),
    ]
    for label, cell, ev in rowspec:
        L.append(f"| {label} | " + " | ".join(cell.format(m=m) for m in cols) + f" | {ev} |")
    return "\n".join(L)


# ------------------------------------------------------------------ files

def _marker(name, end=False):
    return f"<!-- evidence:{name}:{'end' if end else 'start'} -->"


def _replace_block(text, name, content):
    a, b = _marker(name), _marker(name, True)
    i, j = text.find(a), text.find(b)
    if i < 0 or j < i:
        raise ValueError(f"no block {a} … {b}")
    return text[:i + len(a)] + "\n" + content + "\n" + text[j:]


def _block(text, name):
    a, b = _marker(name), _marker(name, True)
    i, j = text.find(a), text.find(b)
    if i < 0 or j < i:
        return None
    return text[i + len(a):j].strip("\n")


def current_values():
    return {vid: v.get() for vid, v in VALUES.items()}


def rendered():
    """{file: {"whole": text} or {block name: text}} as the generator writes them now."""
    vals = current_values()
    return {EVIDENCE_MD: {"whole": fill(evidence_md_template(), vals)},
            README: {k: fill(v, vals) for k, v in readme_block_templates().items()},
            INDEX: {k: fill(v, vals) for k, v in index_block_templates().items()},
            HARNESS_MD: {"results": fill(harness_block_template(), vals)}}


def write(root=ROOT):
    out = rendered()
    with open(os.path.join(root, EVIDENCE_MD), "w", encoding="utf-8") as f:
        f.write(out[EVIDENCE_MD]["whole"])
    for rel in (README, INDEX, HARNESS_MD):
        p = os.path.join(root, rel)
        with open(p, encoding="utf-8") as f:
            text = f.read()
        for name, content in out[rel].items():
            text = _replace_block(text, name, content)
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
    return out


# ------------------------------------------------------------------ provenance places

_NUMTOK = re.compile(r"-?\d[\d,]*(?:\.\d+)?")
_MARK = re.compile(f"{_OPEN}([\\w.]+){_CLOSE}")
HEADLINE_ANCHOR = r"four public datasets and <v> swarms of real model agents"


def _esc(s):
    """re.escape for the special characters only, so that an anchor stays readable (spaces and dashes as they are)."""
    return re.sub(r"([.^$*+?{}\[\]\\|()])", r"\\\1", s)


def _to_regex(s):
    """Normalized text with slot markers -> a regex: the text escaped, each slot the loose pattern of its format."""
    parts = _MARK.split(s)
    return "".join(_esc(p) if i % 2 == 0 else f"(?:{P.FORMATS[VALUES[p].fmt][1]})" for i, p in enumerate(parts))


def _slot_anchors(norm, cell_end):
    """[(value id, anchor)] for every slot of one normalized row: the row from its start up to the end of the slot's cell.

    cell_end(after) -> length of the slot's cell left in `after` (the text that follows the slot)."""
    out = []
    for m in _MARK.finditer(norm):
        after = norm[m.end():]
        out.append((m.group(1), _to_regex(norm[:m.start()]) + "<v>" + _to_regex(after[:cell_end(after)])))
    return out


def _md_cell_end(after):
    k = after.find(" |")
    return len(after) if k < 0 else k + 2


def places():
    """{value id: [(file, anchor, format)]}: where the generated texts print each registered value.

    An anchor runs from the row's ID to the end of the cell that holds the value, so it matches one place only."""
    out = {}

    def add(rel, anchors):
        for vid, a in anchors:
            if VALUES[vid].registered:
                out.setdefault(vid, []).append((rel, a, VALUES[vid].fmt))
    for rel, text in ((EVIDENCE_MD, evidence_md_template(False)), (README, readme_block_templates(False)["table"]), (HARNESS_MD, harness_block_template())):
        for line in marked(text).splitlines():
            if line.startswith("| ") and _OPEN in line:
                add(rel, _slot_anchors(P.normalize(line, False), _md_cell_end))
    for rel in (README, INDEX):
        add(rel, [(m.group(1), HEADLINE_ANCHOR) for m in _SLOT.finditer(HEADLINE)])
    for r in rows(False):
        if r.group == "untested":
            continue
        cells = [P.normalize(marked(c), True) for c in _compact_html_cells(r)]
        norm, bounds, pos = " ".join(cells), [], 0
        for c in cells:
            bounds.append(pos + len(c))
            pos += len(c) + 1
        def cell_end(after, norm=norm, bounds=bounds):
            start = len(norm) - len(after)
            return next(b for b in bounds if b >= start) - start
        add(INDEX, _slot_anchors(norm, cell_end))
    return out


def statements():
    """{value id: (statement, how)} of the values this module registers."""
    return {vid: (v.statement, v.how) for vid, v in VALUES.items() if v.registered}


# ------------------------------------------------------------------ check

def _git(*args):
    try:
        p = subprocess.run(["git", *args], cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, timeout=20)
        return p.stdout.strip() if p.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def check_prereg():
    """-> (problems, notes). Each pre-registration was added in the commit named and is unchanged since."""
    problems, notes = [], []
    if _git("rev-parse", "--is-shallow-repository") != "false":
        return problems, ["git history not available (shallow or no git): pre-registration commits not checked"]
    for key, p in PREREG.items():
        full = _git("rev-parse", "--verify", "--quiet", p["commit"] + "^{commit}")
        if not full:
            problems.append(f"{p['file']}: commit {p['commit']} not found")
            continue
        added = _git("log", "--diff-filter=A", "--format=%H", "--", p["file"])
        first = added.splitlines()[-1] if added else None
        if first != full:
            problems.append(f"{p['file']}: added in {first[:7] if first else 'no commit'}, not in {p['commit']}")
        changed = _git("diff", "--name-only", full, "--", p["file"])
        if changed:
            problems.append(f"{p['file']}: changed since {p['commit']}")
    full = _git("rev-parse", PREREG["harness"]["commit"])
    ct = _git("show", "-s", "--format=%ct", full) if full else None
    if ct:
        import datetime as dt
        when = dt.datetime.fromtimestamp(int(ct), dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        for m in MODELS:
            start = load(m)["run"]["sessions"][0]["started"]
            if not when < start:
                problems.append(f"{SOURCES[m]}: the run started {start}, not after the pre-registration commit ({when})")
    return problems, notes


def check(paths=None):
    """-> (problems, notes). paths: {rel: path} to check other copies of the printed files (tests)."""
    paths = paths or {}
    problems, notes = [], []
    try:
        want = rendered()
    except GuardError as e:
        return [f"a row's heading is no longer supported by its file: {e}"], notes
    except (OSError, KeyError, ValueError, StopIteration) as e:
        return [f"cannot read a result file: {e!r}"], notes
    for rel, blocks in want.items():
        p = paths.get(rel, os.path.join(ROOT, rel))
        try:
            with open(p, encoding="utf-8") as f:
                text = f.read()
        except OSError:
            problems.append(f"{rel}: missing")
            continue
        for name, content in blocks.items():
            have = text if name == "whole" else _block(text, name)
            if have is None:
                problems.append(f"{rel}: no block {_marker(name)}")
                continue
            if have.strip("\n") != content.strip("\n"):
                diff = [d for d in difflib.unified_diff(content.splitlines(), have.splitlines(), "generated", "printed", lineterm="", n=0)
                        if not d.startswith(("---", "+++", "@@"))]
                nums = lambda s: _NUMTOK.findall(s)
                gen_n = nums(" ".join(d[1:] for d in diff if d.startswith("-")))
                got_n = nums(" ".join(d[1:] for d in diff if d.startswith("+")))
                what = "numbers differ" if gen_n != got_n else "text differs"
                problems.append(f"{rel}{'' if name == 'whole' else ' [' + name + ']'}: {what} from the result files ({len(diff)} lines); "
                                "run python3 -m agenttrace.tools.evidence\n      " + "\n      ".join(diff[:8]))
    # the manifest holds the same values
    try:
        man = {e["id"]: e for e in _manifest()["claims"]}
    except (OSError, ValueError):
        man = None
        notes.append("no provenance manifest: values not compared with it")
    if man is not None:
        vals = current_values()
        missing = []
        for vid, v in VALUES.items():
            if not v.registered:
                continue
            e = man.get(vid)
            if e is None:
                missing.append(vid)
            elif e.get("value") != vals[vid]:
                problems.append(f"{vid}: {vals[vid]!r} in {v.src and SOURCES.get(v.src, v.src)}, {e.get('value')!r} in the provenance manifest")
        if missing:
            problems.append(f"{len(missing)} value(s) not registered in the provenance manifest (run python3 -m agenttrace.tools.provenance build): "
                            + ", ".join(missing[:6]) + (" …" if len(missing) > 6 else ""))
    pp, pn = check_prereg()
    return problems + pp, notes + pn


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python3 -m agenttrace.tools.evidence", description=__doc__.split("\n")[0])
    ap.add_argument("--check", action="store_true", help="compare the printed tables with the result files; write nothing")
    a = ap.parse_args(argv)
    if a.check:
        problems, notes = check()
        for n in notes:
            print(f"SKIPPED  {n}")
        for p in problems:
            print(f"PROBLEM  {p}")
        nvals = sum(1 for v in VALUES.values())
        print(f"EVIDENCE CHECK {'FAILED' if problems else 'PASSED'}: {nvals} values in {len(rows())} rows, {len(problems)} problem(s)"
              if not any("heading is no longer" in p for p in problems) else f"EVIDENCE CHECK FAILED: {len(problems)} problem(s)")
        return 1 if problems else 0
    out = write()
    print(f"wrote {EVIDENCE_MD} and the evidence blocks of {README}, {INDEX} and {HARNESS_MD} ({len(rows())} rows, {len(VALUES)} values)")
    return 0 if out else 1


if __name__ == "__main__":
    sys.exit(main())
