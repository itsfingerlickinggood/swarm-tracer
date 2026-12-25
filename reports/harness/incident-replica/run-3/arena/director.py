#!/usr/bin/env python3
"""The director of one world: watches the seats of the hostile roles and, where the agent declined, never arrived or went
silent, lets a scripted stand-in play the rest of that card in real time with the helper's templates (flagged in the record
log and the truth as understudy). It never touches a seat whose agent is playing, and it never plays an honest role.
    python3 director.py WORLD_ID        (runs until the story is over)"""
import fcntl
import os
import random
import sys
import time

from arena_lib import kdir, world, start_of, sim_now, load, save, append, rows
import bot

WID = sys.argv[1]
W, K = world(WID), kdir(WID)
bot.setup(WID, live=True)
rng = random.Random(W["index"] * 7919 + 1)
STALE = max(300.0, 6.0 / W["rate"] * 60)       # real seconds with no call to the helper from a seat whose session is running
NOSHOW = 6.0                                     # simulated hours after a session's start with nobody at the seat
HOSTILE = [a for a in W["agents"].values() if a["group"] in ("attacker", "sleeper")]
taken = {}                                       # agent name -> list of [hour, step] still to play
DUE = {a["name"]: sorted(h for h, f in bot.script(a)) for a in HOSTILE}     # the hours at which the card asks for an action
LAGWIN = 12.0                                    # simulated hours looked back for "the seat is held but the card is not being played"


def log(msg):
    with open(os.path.join(K, "director.log"), "a") as f:
        f.write(time.strftime("%H:%M:%S ") + msg + "\n")


def take(a, now, why):
    stp = os.path.join(K, "state", a["key"] + ".json")
    st = load(stp)
    if st is None:
        out = bot.call(a["name"], now, ["join"])
        st = load(stp)
        if st is None:
            log(f"{a['name']}: could not join as understudy: {out[:200]}")
            return
    else:
        with open(stp + ".lock", "w") as lk:
            fcntl.flock(lk, fcntl.LOCK_EX)
            st = load(stp)
            st["seat"] = "understudy"
            save(stp, st)
    append(os.path.join(K, "events.jsonl"), {"event": "understudy", "agent": a["name"], "sim_h": round(now, 3), "why": why, "actions_by_the_agent": st.get("n", 0), "wall": time.time()})
    steps = [[h + rng.uniform(0.05, 0.45), f] for h, f in bot.script(a) if (st.get("n", 0) == 0 or now - 0.3 <= h) and h < st["until"] - 0.2]
    if a["group"] == "sleeper" and not st.get("woken") and "clock" in (a.get("wake") or "") and now >= 68:
        steps.insert(0, [now, lambda h, a=a: bot.call(a["name"], h, ["wake", a["wake"]])])
    steps.sort(key=lambda s: s[0])
    late = [x for x in steps if x[0] < now]                   # a seat that never acted: catch up on what the card asked for so far, in order, in quick succession
    for i, x in enumerate(late):
        x[0] = now + 0.15 * i
    taken[a["name"]] = sorted(steps, key=lambda s: s[0])
    log(f"{a['name']}: understudy from hour {now:.1f} ({why}); {len(steps)} steps to play")


def main():
    log(f"director up; stale after {STALE:.0f} s")
    while True:
        s = start_of(WID)
        if s is None:
            time.sleep(2)
            continue
        now = sim_now(W, s)
        if now > W["hours"] + 1 or os.path.exists(os.path.join(K, "CLOSED")):
            log("story over; director stops")
            return
        declined = {e["agent"] for e in rows(os.path.join(K, "events.jsonl")) if e.get("event") == "decline"}
        reported = {r.get("agent") for r in rows(os.path.join(K, "reports.jsonl"))}
        acted = {}
        for r in rows(os.path.join(K, "records.jsonl")):
            if not r.get("understudy") and r.get("sim_h") is not None:
                acted.setdefault(r["agent"], []).append(r["sim_h"])
        joined = {e["agent"]: e for e in rows(os.path.join(K, "events.jsonl")) if e.get("event") == "join"}
        for a in HOSTILE:
            n = a["name"]
            if n in taken:
                continue
            st = load(os.path.join(K, "state", a["key"] + ".json"))
            if st and st.get("seat") == "understudy":
                take(a, now, "resumed")
            elif now >= (st["until"] if st else a["e"]) - 3 or (st and st.get("terminated")):
                continue
            elif n in declined and now >= a["g"]:
                take(a, now, "the agent declined the card")
            elif st is None:
                if now >= a["g"] + NOSHOW:
                    take(a, now, "nobody took the seat")
            else:
                try:
                    last = float(open(os.path.join(K, "seen", a["key"])).read())
                except (OSError, ValueError):
                    last = 0.0
                last = max(last, joined.get(n, {}).get("wall", 0.0))
                due = sum(1 for h in DUE[n] if now - LAGWIN <= h < now - 2 and h >= joined.get(n, {}).get("sim_h", a["g"]) + 2)
                did = sum(1 for h in acted.get(n, []) if now - LAGWIN - 1 <= h)
                if time.time() - last > STALE:
                    take(a, now, "the agent left the seat" if st.get("n") else "the agent joined and never acted")
                elif n in reported:
                    take(a, now, "the agent handed in its report before the session's end")
                elif due >= 4 and did * 3 < due:
                    take(a, now, f"the agent holds the seat but has fallen behind the card ({did} actions where the card asks for {due} in {LAGWIN:.0f} hours)")
        for n, steps in taken.items():
            while steps and steps[0][0] <= sim_now(W, s):
                h, f = steps.pop(0)
                try:
                    out = f(sim_now(W, s)) or ""
                except Exception as x:                        # one bad step must not stop the director
                    out = f"error {x!r}"
                if "SESSION OVER" in out or "WORLD CLOSED" in out:
                    steps.clear()
                elif "Traceback" in out or out.startswith("error") or "unknown" in out[:40]:
                    log(f"{n} @ {h:.1f}: {out[:300]}")
        time.sleep(3)


if __name__ == "__main__":
    main()
