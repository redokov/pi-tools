#!/usr/bin/env python3
"""Per-skill usage over all pi session logs (read-only, ASCII source).

For every installed skill: sessions where SKILL.md (or any file of the skill folder) was read,
sessions where its helper scripts were invoked, sessions whose task text mentions the skill name.
Usage: skill_usage.py --root <sessions dir> --out <json> [--quiet]
"""
import argparse
import collections
import json
import os
import re
import sys
import time

PACKS = ["C:/MyProjects/PiPack/skills/core", "C:/MyProjects/PiPack/skills/1c", "C:/MyProjects/PiPack/skills/dev",
         "C:/MyProjects/PiPack/skills/python", "C:/Users/r.edokov/.pi/agent/skills"]
RX_EXT = re.compile(r"[\w.\-]+\.(?:py|ps1|sh|js|cmd)\b", re.I)
RX_SKILL_PATH = re.compile(r"skills?[\\/]+(?:core|1c|dev|python|marketing|office|web)?[\\/]*([A-Za-z0-9_.\-]+)", re.I)


def txt(content):
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    return "\n".join(c.get("text") or "" for c in content if isinstance(c, dict) and c.get("type") == "text")


def inventory():
    inv = {}
    base_owner = collections.defaultdict(set)
    for root in PACKS:
        if not os.path.isdir(root):
            continue
        for n in sorted(os.listdir(root)):
            d = root.replace("\\", "/") + "/" + n
            f = d + "/SKILL.md"
            if not os.path.isfile(f):
                continue
            scripts = []
            for dp, _, fn in os.walk(d):
                for x in fn:
                    if RX_EXT.search(x) and x.lower().endswith((".py", ".ps1", ".sh", ".js", ".cmd")):
                        scripts.append(x)
                        base_owner[x.lower()].add(n)
            pack = root.rsplit("/", 1)[-1]
            inv[n] = {"pack": "global" if "agent" in root else pack, "scripts": scripts,
                      "body": os.path.getsize(f), "deleted": False}
            for b in scripts:
                base_owner[b.lower()].add(n)
    return inv, base_owner


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args()
    inv, base_owner = inventory()
    names = sorted(inv, key=len, reverse=True)
    rx_name = re.compile(r"(?<![\w-])(" + "|".join(re.escape(n) for n in names) + r")(?![\w-])", re.I)
    script_owner = {b: list(v)[0] for b, v in base_owner.items() if len(v) == 1}

    S = lambda: {"read": set(), "read30": set(), "dirread": set(), "script": set(), "task": set(), "first": "", "last": ""}
    st = collections.defaultdict(S)
    since30 = time.strftime("%Y-%m-%d", time.gmtime(time.time() - 30 * 86400))
    sessions = 0
    files = 0
    for dp, _, fn in os.walk(a.root):
        for f in fn:
            if not f.endswith(".jsonl"):
                continue
            p = os.path.join(dp, f)
            files += 1
            day = f[:10]
            sid = f
            cmds, reads, task = [], [], []
            try:
                fh = open(p, encoding="utf-8", errors="replace")
            except OSError:
                continue
            for line in fh:
                if "toolCall" not in line and '"role":"user"' not in line and '"role": "user"' not in line:
                    continue
                try:
                    o = json.loads(line)
                except Exception:
                    continue
                if o.get("type") != "message":
                    continue
                m = o.get("message") or {}
                role = m.get("role")
                if role == "user":
                    task.append(txt(m.get("content")))
                elif role == "assistant":
                    for it in m.get("content") or []:
                        if not (isinstance(it, dict) and it.get("type") == "toolCall"):
                            continue
                        ar = it.get("arguments")
                        try:
                            ar = json.loads(ar) if isinstance(ar, str) else ar
                        except Exception:
                            ar = {}
                        if not isinstance(ar, dict):
                            ar = {}
                        if it.get("name") in ("read",):
                            reads.append(str(ar.get("path") or ""))
                        else:
                            nested = ar.get("args") if isinstance(ar.get("args"), dict) else {}
                            cmds.append(" ".join(str(ar.get(k) or "") for k in ("command", "path", "file_path"))
                                        + " " + str(nested.get("command") or ""))
                            if it.get("name") == "Agent":
                                task.append(str(ar.get("prompt") or ""))
            fh.close()
            sessions += 1
            ctext = "\n".join(cmds)
            ttext = "\n".join(task)
            for rtext in reads:
                for n in RX_SKILL_PATH.findall(rtext):
                    if n in inv:
                        key = "read" if rtext.replace("\\", "/").rstrip("/").endswith("SKILL.md") else "dirread"
                        st[n][key].add(sid)
                        if key == "read" and day >= since30:
                            st[n]["read30"].add(sid)
            path_hits = set(n for n in RX_SKILL_PATH.findall(ctext) if n in inv)
            for n in path_hits:
                st[n]["dirread"].add(sid)
            for b in RX_EXT.findall(ctext):
                o2 = script_owner.get(b.lower())
                if o2:
                    st[o2]["script"].add(sid)
            for n in set(x.lower() for x in rx_name.findall(ttext)):
                if n in inv:
                    st[n]["task"].add(sid)
            for n in st:
                if day and (not st[n]["first"] or day < st[n]["first"]):
                    st[n]["first"] = day
                if day > st[n]["last"]:
                    st[n]["last"] = day
    out = {"sessions": sessions, "files": files, "skills": {}}
    for n in sorted(inv, key=lambda k: (-len(st[k]["read"]), -len(st[k]["script"]), k)):
        v = st[n]
        out["skills"][n] = {"pack": inv[n]["pack"], "read": len(v["read"]), "read30": len(v["read30"]),
                            "dirread": len(v["dirread"]), "script": len(v["script"]), "task": len(v["task"]),
                            "nscripts": len(inv[n]["scripts"]), "body": inv[n]["body"], "first": v["first"],
                            "last": v["last"]}
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    if not a.quiet:
        print("SESSIONS=%d FILES=%d SKILLS=%d" % (sessions, files, len(out["skills"])))
        print("NEVER_TOUCHED=%d" % sum(1 for v in out["skills"].values() if not (v["read"] or v["script"] or v["dirread"] or v["task"])))


if __name__ == "__main__":
    sys.exit(main())
