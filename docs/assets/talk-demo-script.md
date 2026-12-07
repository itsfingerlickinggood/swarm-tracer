# Talk demo: a 3-minute path through the static demo

Video: `docs/assets/talk-demo.mp4` (about 2 min 45 s, 1440x900, narrated by macOS `say`, voice Samantha, 175 wpm). It is the backup for the live demo in the talk (`paper/talk.html`, notes in `paper/talk-notes.md`). The numbered sections below are the narration: `agenttrace/tools/demo_video.py` speaks every line of them except the `Screens:` lines, so stage directions stay in this header and nowhere else.

## The live path (what to click)

Open the hosted demo, or serve it locally so it works with the network off:

```
python3 -m agenttrace.tools.export_static --serve docs --port 8034     # then open http://127.0.0.1:8034/demo/
```

1. **Start** (0:00 to 0:30). Open `#tab=overview`. Point at the *Start here* strip (three steps) and the counts in the top bar (44 estimated agents, 164 messages between agents).
2. **Who talked to whom** (0:30 to 1:05). Click *Who talked to whom* in the strip (`#tab=network`). Hover the biggest hub; say the counting rule.
3. **Inspector on one delivery** (1:05 to 1:55). Click *The first message, in the Inspector* (`#tab=network&rec=R1000143`). In the Inspector: the write it is linked to (R1000127 by cred 69), *Messages in* (what the link rests on: "read in code"), *Why the tool reads it this way*.
4. **What's missing** (1:55 to 2:30). Click *What's missing* (`#tab=gaps`): the three measured blind spots, each with *Hides* and *To close it*.
5. **The benchmark** (2:30 to 3:00). Switch to slide 11 of the talk, or a terminal, and run the offline harness:

```
python3 -m agenttrace.harness run --provider fake --out /tmp/st-dry      # 15 scripted swarms, no key, about a second
python3 -m agenttrace.harness run --provider env --registered glm --out runs/glm   # a real model; refuses unless the pre-registration is committed
python3 -I agenttrace/pair_baselines.py run                               # the public datasets against the trivial baselines
```

If anything fails live, play `docs/assets/talk-demo.mp4` from the start of the section that failed. The demo swarm is simulated data that ships with the tool; the numbers spoken here are the app's own on that swarm and are checked against a server before the video is built (`--check`).

To rebuild the video: start a server on the demo swarm from the current tree, run the tool, stop the server.

```
python3 -m agenttrace serve --port 8047 --input agenttrace/samples/demo_swarm --pack auto &
python3 -m agenttrace.tools.demo_video --base http://127.0.0.1:8047 --script docs/assets/talk-demo-script.md --out docs/assets/talk-demo.mp4
kill %1
```

## 1. Start

Screens: `#tab=overview`

This is Swarm Tracer's hosted demo. It runs in the browser with no server and no network, on a simulated swarm of 1,462 records that ships with the tool, so every number you see is the app's own. The Start here strip gives the three steps of this demo: who talked to whom, one delivery in the Inspector, and what the records cannot show.

## 2. Who talked to whom

Screens: `#tab=network`

Who talked to whom. Agents here never address each other; they write to shared places, such as a Hugging Face dataset or a board folder, and others read them later. The tool links each read to the latest earlier write by a different identity. It counts each write once per reader, and an agent rerunning its own program is one sender, not two. That leaves 164 deliveries in all, 164 of them between 33 named tokens, in 133 sender-receiver pairs. The app calls them messages. A delivery shows that the content was there to read, not that anyone used it. And on real chat datasets, this pair recovery did no better than linking each speaker to the one before.

## 3. Inspector on one delivery

Screens: `#tab=network&rec=R1000143`

Click the first delivery. Record R1000143: credential 110 reads the Hugging Face dataset swarmhub, ds-juniper, at about eleven o'clock, an estimated time with a likely range. The link points back to the write: credential 69 wrote that dataset in record R1000127, about an hour earlier. The Inspector says what the link rests on, read in code, and why the tool reads the record this way, down to the text that names the place. What it cannot say is whether credential 110 used what it read. In our real-agent runs the used flag was right every time it fired, 32 of 32 and 31 of 31, but it found only about half of the real transfers, and plain word overlap did better.

## 4. What's missing

Screens: `#tab=gaps`

What would an investigator still miss? This tab measures each blind spot and says which question it limits. Here, 77 of 138 places were written but never read by another actor, 390 records use a shared key that says nothing about who acted, and 159 have no parent link. Each gap says what it hides and what data would close it. Identities are tokens, not agents, and whether an action worked cannot be measured from these records at all.

## 5. The benchmark

Screens: `paper/talk.html#s11`

To hold your own tool to the same test, run the harness. One command runs 15 scripted swarms offline, with no key. The same command with a registered model runs real agents, and refuses to start unless your pre-registration is committed. Every write, read and use is logged, every method is scored against the same trivial baselines, and four public datasets load the same way. Our two real runs, 57 swarms each, are saved with their traces and truth.

## Notes

This section is not narrated (the narration ends at the first heading that is not numbered). The first line of this file is rewritten with the video's length each time the video is rebuilt.
