#!/usr/bin/env python3
"""MCP / skill usage statistics over pi session logs (jsonl).

Read-only. ASCII-only source (Cyrillic markers are \\u escapes).
Usage: mcp_skill_stats.py --root <sessions dir> [--days N] [--out summary.json] [--quiet]
"""
import argparse
import collections
import json
import os
import re
import sys
import time

# --- markers (unicode escapes) -------------------------------------------------
M_ERR_PREFIX = re.compile(
    r"^\s*(Error|ERROR|\*\*\*|Traceback|Command failed|Exception|MCP error)", re.S)
M_ERR_ANY = [
    "timed out", "Timeout", "is not connected", "not connected", "Unknown tool",
    "No MCP server", "Request timed out", "Failed to", "not found", "exceeded",
    "aborted", "ECONN", "EADDR", "ENOTFOUND", "MCP error(-32601)",
    "\u041e\u0448\u0438\u0431\u043a\u0430",            # Oshibka (error)
    "\u043d\u0435 \u0438\u0434\u0435\u043d\u0442\u0438\u0444\u0438\u0446\u0438\u0440\u043e\u0432\u0430\u043d",  # not identified
    "\u043d\u0435 \u043e\u0431\u043d\u0430\u0440\u0443\u0436\u0435\u043d",  # not found
]
SIGNALS = {  # signal -> skill
    "designer_no_disable_dialogs": "1c-designer-batch",
    "designer_error": "1c-designer-batch",
    "load_without_update": "db-load-xml",
    "vanessa_run": "vanessa-automation",
    "unicode_encode_error": "1c-cyrillic-safe-ops",
    "api_method_not_found": "bsl-platform-context",
    "kill_1cv8": "1c-destructive-ops-guard",
    "bsl_edited": "bsl-ls",
}
SIGNALS_RX = {
    "designer_error": re.compile(r"Command aborted|\u043d\u0435 \u0438\u0434\u0435\u043d\u0442\u0438\u0444\u0438\u0446\u0438\u0440\u043e\u0432\u0430\u043d"),
    "unicode_encode_error": re.compile(r"UnicodeEncodeError|'charmap' codec"),
    "api_method_not_found": re.compile(r"\u041c\u0435\u0442\u043e\u0434 \u043e\u0431\u044a\u0435\u043a\u0442\u0430 \u043d\u0435 \u043e\u0431\u043d\u0430\u0440\u0443\u0436\u0435\u043d"),
}
TOP_KW = {  # distinctive task keywords -> skill
    "vanessa": ("vanessa-automation", r"vanessa|gherkin|\.feature\b"),
    "xdto": ("xdto-info", r"\bXDTO\b"),
    "skd": ("skd-info", r"\bSKD\b|\u0421\u041a\u0414"),
    "plantuml": ("plantuml-render-verify", r"plantuml"),
    "sonar": ("1c-code-review", r"sonar|sonarqube"),
    "bsl_ls": ("bsl-ls", r"bsl-ls|bsl_analyze"),
    "roundtrip": ("1c-roundtrip-verify", r"round-?trip|compare_dump_dirs"),
    "check_modules": ("check-modules", r"CheckModules"),
}


def txt(content):
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    out = []
    for c in content:
        if isinstance(c, dict) and c.get("type") == "text":
            out.append(c.get("text") or "")
    return "\n".join(out)


def as_dict(a):
    if isinstance(a, dict):
        return a
    try:
        v = json.loads(a) if isinstance(a, str) else None
        return v if isinstance(v, dict) else {}
    except Exception:
        return {}


def is_err(rtext, is_error):
    head = rtext[:600]
    if is_error:
        return True
    if M_ERR_PREFIX.match(rtext):
        return True
    return any(m in head for m in M_ERR_ANY)


def err_category(t):
    h = t[:700]
    if not t.strip():
        return "empty_result"
    if re.search(r"(?i)exit code|exit status|returned non-zero|rc=\s*[1-9]", h):
        return "remote_cmd_nonzero"
    pairs = [
        ("lazy_not_connected", r"not connected yet"),
        ("gateway_misuse", r"Gateway params were nested|Unknown tool|Tool \"[^\"]+\" not found|has: |not found\. Server"),
        ("args_shape", r"must have required property|must NOT have|must be string|must be number|Expected parameters|data/\w+ must"),
        ("timeout", r"Request timed out|Timed out|timed out"),
        ("connection", r"fetch failed|SSH connection error|Failed to connect|Failed to call tool: connect|ECONN|not connected"),
        ("tool_runtime", r"ACTION_FAILED|MCP error -32|Error executing tool|INVALID_PARAMS|KEY_NOT"),
    ]
    for k, rx in pairs:
        if re.search(rx, h):
            return k
    if M_ERR_PREFIX.match(t):
        return "generic_error_prefix"
    return "other"


def classify_call(name, args):
    """-> (kind, server, tool, key)"""
    if name.startswith("mcp__"):
        parts = name.split("__", 2)
        server = parts[1] if len(parts) > 1 else "?"
        tool = parts[2] if len(parts) > 2 else "?"
        return "mcp", server, tool, server + "/" + tool
    if name == "mcp":
        act = args.get("action")
        if act and act != "tool":
            return "mcp-meta", args.get("server") or "-", str(act), "-"
        tool = args.get("tool") or "?"
        return "mcp", args.get("server") or "?", tool, (args.get("server") or "?") + "/" + tool
    return None, None, None, None


def skill_of_path(p):
    if not p:
        return None
    if re.search(r"(?i)skills?[\\/][^\\/]+[\\/]SKILL\.md$", p.replace("\\", "/")):
        return os.path.basename(os.path.dirname(p.replace("\\", "/")))
    return None


def skill_dir_hit(p):
    m = re.search(r"(?i)skills?[\\/]([^\\/]+)[\\/]", (p or "").replace("\\", "/"))
    return m.group(1) if m else None


def new_mcp():
    return {"calls": 0, "ok": 0, "err": 0, "repeated": 0, "fallback_bash": 0,
            "sessions": set(), "err_samples": collections.Counter()}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    ap.add_argument("--days", type=float, default=30)
    ap.add_argument("--out")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args()

    since = time.time() - a.days * 86400
    mcp = collections.defaultdict(new_mcp)
    mcp_srv = collections.defaultdict(new_mcp)
    skill = collections.defaultdict(lambda: {"loads": 0, "sessions": set(), "late_sessions": set(),
                                             "post_violation_sessions": set(), "bytes": 0})
    models = collections.defaultdict(lambda: {"sessions": 0, "calls": 0, "mcp": 0, "mcp_err": 0,
                                              "skill_loads": 0, "mcp_miss": 0, "in": 0, "out": 0, "cost": 0.0})
    agents = collections.Counter()
    agent_fail = collections.Counter()
    signals = collections.defaultdict(lambda: {"hits": 0, "sessions": set(), "missed": set(),
                                               "late": set(), "post": set()})
    kw = collections.defaultdict(lambda: {"sessions": set(), "missed": set()})
    tools = collections.Counter()
    tool_err = collections.Counter()
    sessions = 0
    one_c_sessions = set()
    one_c_zero_skill = set()
    total_skill_bytes = collections.Counter()
    unmapped = collections.Counter()
    err_cats = collections.Counter()
    err_cats_srv = collections.defaultdict(collections.Counter)

    files = []
    for dp, _, fn in os.walk(a.root):
        for f in fn:
            if f.endswith(".jsonl"):
                p = os.path.join(dp, f)
                try:
                    if os.path.getmtime(p) >= since:
                        files.append(p)
                except OSError:
                    pass
    files.sort()

    for path in files:
        sess_id = os.path.basename(path)[:19] + "@" + os.path.basename(os.path.dirname(path))[-24:]
        try:
            fh = open(path, encoding="utf-8", errors="replace")
        except OSError:
            continue
        sessions += 1
        calls = collections.OrderedDict()   # id -> dict(kind, server, tool, key, name, idx, cmd, path)
        results = {}                        # toolCallId -> (is_err, rtext)
        user_text = []
        model = None
        pending = {}                        # call id -> idx for ordering
        idx = 0
        loaded_at = {}                      # skill -> first idx
        sig_at = collections.defaultdict(list)  # signal -> [idx]
        ed_agents = []
        is_one_c = False
        for line in fh:
            try:
                o = json.loads(line)
            except Exception:
                continue
            if o.get("type") == "model_change":
                model = (o.get("provider"), o.get("modelId"))
                continue
            if o.get("type") != "message":
                continue
            m = o.get("message") or {}
            role = m.get("role")
            if role == "user":
                t = txt(m.get("content"))
                user_text.append(t)
                continue
            if role == "assistant":
                u = m.get("usage") or {}
                mk = model or ("?", "?")
                mm = models[mk]
                c = u.get("input") or 0
                if c or u.get("output"):
                    mm["in"] += c
                    mm["out"] += u.get("output") or 0
                    try:
                        mm["cost"] += float(((u.get("cost") or {}).get("total")) or 0)
                    except Exception:
                        pass
                for item in m.get("content") or []:
                    if not isinstance(item, dict) or item.get("type") != "toolCall":
                        continue
                    idx += 1
                    name = item.get("name") or "?"
                    args = as_dict(item.get("arguments"))
                    tools[name] += 1
                    mm["calls"] += 1
                    kind, server, tool, key = classify_call(name, args)
                    nested = args.get("args") if isinstance(args.get("args"), dict) else {}
                    cmd = args.get("command") if isinstance(args.get("command"), str) else (
                        nested.get("command") if isinstance(nested.get("command"), str) else None)
                    pth = args.get("path") if isinstance(args.get("path"), str) else None
                    rec = {"kind": kind, "server": server, "tool": tool, "key": key, "name": name,
                           "idx": idx, "cmd": cmd, "path": pth, "args": args}
                    calls[item.get("id")] = rec
                    if kind == "mcp":
                        mm["mcp"] += 1
                        if server == "?":
                            unmapped[tool] += 1
                    elif kind == "mcp-meta":
                        pass
                    if name in ("Agent", "SubagentWorkflow"):
                        ag = "agent:" + str(args.get("model") or "default") + "/" + str(args.get("subagent_type") or "")
                        agents[ag] += 1
                        ed_agents.append((item.get("id"), ag))
                    if name in ("bash", "Bash") and cmd:
                        mm2 = re.search(r"(?i)skills?[\\/][^\\/\s'\";]+[\\/]SKILL\.md", cmd)
                        if mm2 and re.search(r"(?i)\b(cat|head|sed|less|more|type|Get-Content)\b", cmd):
                            mm["skill_loads"] += 1
                            sk = skill.setdefault(os.path.basename(os.path.dirname(mm2.group(0).replace("\\", "/"))),
                                                  {"loads": 0, "sessions": set(), "bytes": 0})
                            sk["loads"] += 1
                            sk["sessions"].add(sess_id)
                    if name in ("edit", "write") and pth and re.search(r"\.(bsl|os)$", pth, re.I):
                        sig_at["bsl_edited"].append(idx)
                    if name == "read":
                        s = skill_of_path(pth)
                        if s:
                            mm["skill_loads"] += 1
                            sk = skill[s]
                            sk["loads"] += 1
                            sk["sessions"].add(sess_id)
                            loaded_at.setdefault(s, idx)
                            try:
                                sk["bytes"] = max(sk["bytes"], os.path.getsize(pth))
                            except OSError:
                                pass
                            total_skill_bytes[sess_id] += sk["bytes"]
                    if re.search(r"1cv8|\.bsl|/cfe/|\\cfe\\|\b1C\b|1\u0421", (cmd or "") + " " + (pth or ""), re.I):
                        is_one_c = True
                        is_one_c = True
                continue
            if role == "toolResult":
                cid = m.get("toolCallId")
                rtext = txt(m.get("content"))
                bad = is_err(rtext, m.get("isError"))
                results[cid] = (bad, rtext)
                tn = m.get("toolName") or "?"
                if bad:
                    tool_err[tn] += 1
                if tn in ("Agent", "SubagentWorkflow") and (bad or not rtext.strip() or rtext.strip() in ("null", "Skipped by user.")):
                    agent_fail[tn] += 1
        fh.close()

        # --- strict signals: only real launches and the result of that very call ---
        MON = re.compile(r"(\bgrep\b|\brg\b|\bcat\b|\bsed\b|\bhead\b|\btail\b|\bps\b|\bls\b|\becho\b|\bfind\b|\bwc\b|tasklist)", re.I)
        WRAP = re.compile(r"(designer_ps|db-load-xml|load_extension|load_ext_full)", re.I)
        RUN = re.compile(r"\bpython3?\b|\bbash\b|\bsh\b|powershell|\.py\b|\.sh\b", re.I)
        load_seen = False
        upd_seen = False
        for cid, rec in calls.items():
            low = rec["cmd"] or ""
            rbad, rtext = results.get(cid, (False, ""))
            mon = bool(MON.search(low))
            launched_1c = bool(re.search(r"\b1cv8[a-z]*\b|\bibcmd\b", low)) and not mon
            launched_designer = launched_1c and bool(re.search(r"DESIGNER", low))
            if re.search(r"UpdateDBCfg|-UpdateDB\b", low) and not mon:
                upd_seen = True
            if launched_designer:
                if not re.search(r"DisableStartupDialogs", low, re.I):
                    sig_at["designer_no_disable_dialogs"].append(rec["idx"])
                if re.search(r"LoadConfigFromFiles", low, re.I):
                    load_seen = True
                if rbad and SIGNALS_RX["designer_error"].search(rtext[:8000]):
                    sig_at["designer_error"].append(rec["idx"])
            if not mon and WRAP.search(low) and re.search(r"LoadConfigFromFiles|\.ps1|\.py", low):
                load_seen = True
            if not mon and RUN.search(low) and re.search(r"run_va_feature|vrunner|run1\.sh|TestManager|RunFeature", low, re.I):
                sig_at["vanessa_run"].append(rec["idx"])
            if re.search(r"\bpython3?\b", low) and SIGNALS_RX["unicode_encode_error"].search(rtext[:8000]):
                sig_at["unicode_encode_error"].append(rec["idx"])
            runtime = launched_1c or (not mon and re.search(r"vrunner|run_va_feature|run1\.sh|ibcmd", low)) \
                or rec["server"] in ("local_mcp", "local-mcp") or "vanessa" in (rec["tool"] or "").lower()
            if runtime and SIGNALS_RX["api_method_not_found"].search(rtext[:8000]):
                sig_at["api_method_not_found"].append(rec["idx"])
            if not mon and re.search(r"(taskkill|pkill|kill\b)[^\n]{0,80}(1cv8|1cv8c)", low, re.I):
                sig_at["kill_1cv8"].append(rec["idx"])
        if load_seen and not upd_seen:
            sig_at["load_without_update"].append(idx)

        mk = model or ("?", "?")
        models[mk]["sessions"] += 1
        if is_one_c:
            one_c_sessions.add(sess_id)
            if not loaded_at:
                one_c_zero_skill.add(sess_id)
        ut = "\n".join(user_text).lower()
        for k, (sk, pat) in TOP_KW.items():
            if re.search(pat, ut, re.I):
                kw[k]["sessions"].add(sess_id)
                if sk not in loaded_at:
                    kw[k]["missed"].add(sess_id)
        for sig, sk in SIGNALS.items():
            hits = sig_at.get(sig)
            if not hits:
                continue
            s = signals[sig]
            s["hits"] += len(hits)
            s["sessions"].add(sess_id)
            first, last = hits[0], hits[-1]
            if sk not in loaded_at:
                s["missed"].add(sess_id)
            else:
                if loaded_at[sk] > first:
                    s["late"].add(sess_id)
                if loaded_at[sk] < last:
                    s["post"].add(sess_id)
        # MCP effectiveness
        seq = list(calls.values())
        for i, rec in enumerate(seq):
            if rec["kind"] != "mcp":
                continue
            bad, rtext = results.get([k for k, v in calls.items() if v is rec][0], (False, ""))
            tgt = mcp[rec["key"]]
            tgt["calls"] += 1
            tgt["sessions"].add(sess_id)
            src = mcp_srv[rec["server"]]
            src["calls"] += 1
            src["sessions"].add(sess_id)
            models[mk]["mcp"] += 0
            models[mk]["mcp"] += 1
            if bad or not rtext.strip():
                tgt["err"] += 1
                src["err"] += 1
                models[mk]["mcp_err"] += 1
                head = re.sub(r"\s+", " ", rtext[:110]) or "(empty result)"
                cat = err_category(rtext)
                err_cats[cat] += 1
                err_cats_srv[rec["server"]][cat] += 1
                if cat in ("args_shape", "gateway_misuse", "lazy_not_connected"):
                    models[mk]["mcp_miss"] += 1
                tgt["err_samples"][head] += 1
            nxt = seq[i + 1:i + 4]
            dig = json.dumps(rec["args"], sort_keys=True, ensure_ascii=False)[:300]
            if any(n["key"] == rec["key"] and json.dumps(n["args"], sort_keys=True, ensure_ascii=False)[:300] == dig for n in nxt):
                tgt["repeated"] += 1
                src["repeated"] += 1
            if bad and any(n["name"] == "bash" for n in nxt):
                tgt["fallback_bash"] += 1
                src["fallback_bash"] += 1

    out = {
        "root": a.root, "days": a.days, "files": len(files), "sessions": sessions,
        "one_c_sessions": len(one_c_sessions), "one_c_zero_skill": len(one_c_zero_skill),
        "tools": dict(tools.most_common()), "tool_err": dict(tool_err.most_common()),
        "mcp": {k: dict(calls=v["calls"], ok=v["calls"] - v["err"], err=v["err"], repeated=v["repeated"],
                        fallback_bash=v["fallback_bash"], sessions=len(v["sessions"]),
                        top_err=v["err_samples"].most_common(3))
                for k, v in sorted(mcp.items(), key=lambda kv: -kv[1]["calls"])},
        "mcp_by_server": {k: dict(calls=v["calls"], ok=v["calls"] - v["err"], err=v["err"], repeated=v["repeated"],
                                  fallback_bash=v["fallback_bash"], sessions=len(v["sessions"]))
                          for k, v in sorted(mcp_srv.items(), key=lambda kv: -kv[1]["calls"])},
        "mcp_gateway_unmapped": dict(unmapped.most_common()),
        "mcp_err_categories": dict(err_cats.most_common()),
        "mcp_err_by_server": {k: dict(v.most_common()) for k, v in err_cats_srv.items()},
        "skills": {k: dict(loads=v["loads"], sessions=len(v["sessions"]), bytes=v["bytes"],
                           missed_sessions=len(v.get("missed", set())), late_sessions=len(v.get("late", set())),
                           post_sessions=len(v.get("post", set())))
                   for k, v in sorted(skill.items(), key=lambda kv: -kv[1]["loads"])},
        "signals": {k: dict(hits=v["hits"], sessions=len(v["sessions"]), skill=SIGNALS[k],
                            missed=len(v["missed"]), late=len(v["late"]), post=len(v["post"]))
                    for k, v in sorted(signals.items(), key=lambda kv: -kv[1]["hits"])},
        "task_keywords": {k: dict(skill=TOP_KW[k][0], sessions=len(v["sessions"]), missed=len(v["missed"]))
                          for k, v in sorted(kw.items(), key=lambda kv: -len(kv[1]["sessions"]))},
        "models": {"%s/%s" % k: dict(sessions=v["sessions"], calls=v["calls"], mcp=v["mcp"],
                                     mcp_err=v["mcp_err"], mcp_miss=v["mcp_miss"], skill_loads=v["skill_loads"],
                                     skill_per_sess=round(v["skill_loads"] / v["sessions"], 2) if v["sessions"] else 0,
                                     in_tokens=v["in"], out_tokens=v["out"], cost=round(v["cost"], 2))
                   for k, v in sorted(models.items(), key=lambda kv: -kv[1]["sessions"])},
        "mcp_total_calls": sum(v["calls"] for v in mcp.values()),
        "mcp_attention_err": sum(err_cats[k] for k in ("args_shape", "gateway_misuse", "lazy_not_connected")),
        "models_by_name": {},
        "agents": dict(agents.most_common()), "agent_failed_results": dict(agent_fail),
        "avg_skill_bytes_per_session": int(sum(total_skill_bytes.values()) / len(total_skill_bytes)) if total_skill_bytes else 0,
        "sessions_loading_skills": len(total_skill_bytes),
    }
    by = collections.defaultdict(lambda: [0, 0, 0, 0, 0])
    for k, v in models.items():
        b = by[k[1]]
        b[0] += v["sessions"]; b[1] += v["mcp"]; b[2] += v["mcp_err"]; b[3] += v["mcp_miss"]; b[4] += v["skill_loads"]
    out["models_by_name"] = {n: dict(sessions=b[0], mcp=b[1], mcp_err=b[2], miss=b[3], skill=b[4],
                                     skill_per_sess=round(b[4] / b[0], 2) if b[0] else 0)
                             for n, b in sorted(by.items(), key=lambda kv: -kv[1][0])}
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=1)
    if not a.quiet:
        print("FILES=%d SESSIONS=%d ONE_C=%d ONE_C_ZERO_SKILL=%d SKILL_SESSIONS=%d AVG_SKILL_BYTES=%d" % (
            out["files"], out["sessions"], out["one_c_sessions"], out["one_c_zero_skill"],
            out["sessions_loading_skills"], out["avg_skill_bytes_per_session"]))
        print("TOOLS", json.dumps(out["tools"], ensure_ascii=False))
        print("TOOL_ERR", json.dumps(out["tool_err"], ensure_ascii=False))
        print("MCP_BY_SERVER", json.dumps(out["mcp_by_server"], ensure_ascii=False))
        print("MCP_TOP", json.dumps(dict(list(out["mcp"].items())[:25]), ensure_ascii=False))
        print("MCP_ERR_CATS", json.dumps(out["mcp_err_categories"]), json.dumps(out["mcp_err_by_server"], ensure_ascii=False))
        print("SKILLS", json.dumps(out["skills"], ensure_ascii=False))
        print("SIGNALS", json.dumps(out["signals"], ensure_ascii=False))
        print("KW", json.dumps(out["task_keywords"], ensure_ascii=False))
        print("MODELS", json.dumps(out["models"], ensure_ascii=False))
        print("AGENTS", json.dumps(out["agents"], ensure_ascii=False), json.dumps(out["agent_failed_results"], ensure_ascii=False))


if __name__ == "__main__":
    sys.exit(main())
