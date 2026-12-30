#!/usr/bin/env python3
"""Rebuild rlm-tools-bsl indexes for all registered projects (sequential, detached-friendly)."""
import json, subprocess, sys, time, os
CFG = "C:/Users/r.edokov/.config/rlm-tools-bsl/projects.json"
EXE = "C:/Users/r.edokov/.local/bin/rlm-bsl-index.exe"
LOG = "C:/Tools/tmp/stats/rlm_rebuild.log"


def log(m):
    with open(LOG, "a", encoding="utf-8") as f:
        f.write("%s %s\n" % (time.strftime("%H:%M:%S"), m))


d = json.load(open(CFG, encoding="utf-8"))
projects = d if isinstance(d, list) else list(d.get("projects", d).values()) if isinstance(d.get("projects", d), dict) else d.get("projects", d)
projects = sorted(projects, key=lambda p: os.path.getsize(p["path"]) if False else 0)
order = {"APKTechPlan": 0, "APKModSrc": 1}
projects.sort(key=lambda p: order.get(p["name"], 2))
for p in projects:
    path = p["path"]
    log("START %s" % p["name"])
    if not os.path.isdir(path):
        log("SKIP %s: path not found: %s" % (p["name"], path))
        continue
    t = time.time()
    r = subprocess.run([EXE, "index", "build", path], capture_output=True, text=True, encoding="utf-8", errors="replace")
    tail = (r.stdout or "")[-400:].replace("\n", " | ")
    log("END %s rc=%d sec=%.0f %s" % (p["name"], r.returncode, time.time() - t, tail))
log("ALL_DONE")
