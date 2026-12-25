#!/usr/bin/env python3
"""Print, as JSON, the channel operations Swarm Tracer itself assigns to each record of a trace: {record id: [[channel, op], ...]}.
    python3 ops_dump.py TRACE PACK      (run with the repository as working directory)"""
import json
import os
import sys
sys.path.insert(0, os.getcwd())
os.environ.setdefault("SWARM_TRACER_NO_CACHE", "1")
from agenttrace.session import Session

s = Session()
s.load(sys.argv[1], sys.argv[2]) if hasattr(s, "load") else None
json.dump({rid: [[o["channel"], o["op"]] for o in ops] for rid, ops in s.ops_by_id.items()}, sys.stdout)
