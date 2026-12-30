#!/usr/bin/env python3
"""Print a compact brief from mcp_skill_stats.py JSON. Usage: stats_brief.py <json>"""
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
print("SESSIONS=%d ONE_C=%d ONE_C_ZERO_SKILL=%d SKILL_SESSIONS=%d AVG_SKILL_BYTES=%d" % (
    d["sessions"], d["one_c_sessions"], d["one_c_zero_skill"], d["sessions_loading_skills"], d["avg_skill_bytes_per_session"]))
print("ERR_CATS", json.dumps(d.get("mcp_err_categories")))
print("ERR_BY_SERVER", json.dumps(d.get("mcp_err_by_server"), ensure_ascii=False))
srv = d["mcp_by_server"]
norm = {}
for k, v in srv.items():
    n = k.replace("_", "-")
    if n.startswith("local-mcp"): n = "local-mcp"
    a = norm.setdefault(n, [0, 0, 0, 0])
    a[0] += v["calls"]; a[1] += v["ok"]; a[2] += v["err"]; a[3] += v["sessions"]
print("SERVER calls ok err% sessions")
for k, (c, ok, e, s) in sorted(norm.items(), key=lambda kv: -kv[1][0]):
    if c >= 3:
        print("  %-22s %5d %5d %3d%% %3d" % (k, c, ok, 100 * e // c, s))
print("TOP TOOLS")
for k, v in list(d["mcp"].items())[:18]:
    if v["calls"] >= 3:
        print("  %-44s %4d err=%-3d rep=%-3d sess=%d" % (k, v["calls"], v["err"], v["repeated"], v["sessions"]))
print("SKILLS loads sess bytes")
for k, v in d["skills"].items():
    print("  %-34s %3d %3d %6d" % (k, v["loads"], v["sessions"], v["bytes"]))
print("SIGNALS")
for k, v in d["signals"].items():
    print("  %-36s %-24s hits=%-5d sess=%-3d no_skill=%d" % (k, v["skill"], v["hits"], v["sessions"], v["missed"]))
print("KW", json.dumps(d["task_keywords"], ensure_ascii=False))
print("MODELS sess calls mcp mcp_err% miss skill/sess")
for k, v in d["models"].items():
    if v["sessions"] >= 5:
        print("  %-52s %4d %6d %5d %s %3d %.2f" % (k, v["sessions"], v["calls"], v["mcp"],
              ("%3d%%" % (100 * v["mcp_err"] // v["mcp"])) if v["mcp"] else "  -", v["mcp_miss"], v["skill_per_sess"]))
ag = d["agents"]
tot = sum(ag.values())
fam = {}
for k, v in ag.items():
    m = k.split("/")[1]
    if m not in ("default", "zai", "deepseek", "xiaom", "erpband", "wormsoft", "deepseek-ai", "anthropic"):
        pass
    key = ("mimo" if "mimo" in k else "glm-5.4" if "glm-5.4" in k else "opus-5.5" if "claude-opus-5" in k
           else "deepseek-flash" if "deepseek-v4.1-flash" in k else "default/unspecified" if m == "default" else "other")
    fam[key] = fam.get(key, 0) + v
print("AGENTS total=%d" % tot, json.dumps(dict(sorted(fam.items(), key=lambda kv: -kv[1]))), "failed_results", d["agent_failed_results"])
