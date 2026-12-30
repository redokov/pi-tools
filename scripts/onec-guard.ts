// 1C guard for pi: blocks unsafe 1C:Enterprise shell commands before they run.
//
// Blocks:
//   1. `1cv8 DESIGNER ...` launched directly without /DisableStartupDialogs.
//      Without the flag the designer opens a modal dialog and hangs the batch run.
//   2. taskkill / pkill / kill / Stop-Process aimed at 1cv8 processes. Killing 1C in the middle
//      of a batch job (restore, dump, config load) corrupts the information base.
//
// Wrapper scripts that add the flags themselves are allowed:
//   designer_ps.py, db-load-xml.ps1, load_extension.py, load_ext_full.sh.
// Commands that only inspect (grep, cat, ps, sed, head, tail, rg, find, wc, tasklist, echo, ls) pass.
// Escape hatch: prefix the command with `ONEC_GUARD_OFF=1` (or set the env var).

import type { ExtensionAPI } from "@earendil-works/pi-coding-agent"

const INSPECT = /\b(grep|rg|cat|sed|head|tail|ps|ls|echo|find|wc|tasklist|bat|less|more)\b/i
const WRAPPER = /\b(designer_ps|db-load-xml|load_extension|load_ext_full|load_ext|check_modules|run_unit_tests)\b/i
const DESIGNER = /\b1cv8[a-z]*\.?(exe)?\b[\s\S]{0,400}?\bDESIGNER\b|\bDESIGNER\b[\s\S]{0,400}?\b1cv8[a-z]*\.?(exe)?\b/i
const KILL = /\b(taskkill|pkill|kill|Stop-Process)\b[\s\S]{0,120}\b1cv8(c|\.exe)?\b|\b1cv8(c|\.exe)?\b[\s\S]{0,120}\b(taskkill|pkill|kill|Stop-Process)\b/i

export interface GuardVerdict {
  blockReason?: string
  notify?: string
}

/** Pure check of one shell command. Exported for the self-test. */
export function checkCommand(raw: string): GuardVerdict {
  const cmd = String(raw ?? "")
  if (!cmd.trim()) return {}
  if (/^\s*ONEC_GUARD_OFF=1/.test(cmd)) return {}
  const designerLine = cmd.split(/\r?\n/).find((l) => DESIGNER.test(l))
  if (designerLine && !INSPECT.test(designerLine) && !WRAPPER.test(designerLine)) {
    if (!/DisableStartupDialogs/i.test(designerLine)) {
      return {
        blockReason:
          "1C guard: 1cv8 DESIGNER is launched without /DisableStartupDialogs. The designer opens a modal " +
          "window and the batch run hangs. Add /DisableStartupDialogs (and /Out\"<log file>\"), or use the wrapper " +
          "scripts/designer_ps.py. To bypass on purpose, prefix the command with ONEC_GUARD_OFF=1.",
      }
    }
    if (!/\/Out/i.test(designerLine)) {
      return { notify: "1C guard: 1cv8 DESIGNER runs without /Out\"<log file>\"; errors will not be logged." }
    }
  }
  const killLine = cmd.split(/\r?\n/).find((l) => KILL.test(l))
  if (killLine && !INSPECT.test(killLine)) {
    return {
      blockReason:
        "1C guard: the command terminates a 1cv8 process. Killing 1C during a batch job (restore, dump, " +
        "config load) corrupts the information base. Confirm the process is idle first; if it really must be " +
        "stopped, prefix the command with ONEC_GUARD_OFF=1.",
    }
  }
  return {}
}

function extractCommand(toolName: string, input: unknown): string {
  const a = (input ?? {}) as Record<string, unknown>
  const nested = (a.args ?? {}) as Record<string, unknown>
  const c = a.command ?? nested.command
  return typeof c === "string" ? c : ""
}

const SHELL_TOOLS = new Set(["bash", "Bash", "mcp__ssh_komus", "mcp__ssh_komus_exec", "ssh", "mcp"])

export default function (pi: ExtensionAPI) {
  pi.on("tool_call", async (event) => {
    if (process.env.ONEC_GUARD_OFF === "1") return
    if (!SHELL_TOOLS.has(event.toolName)) return
    const command = extractCommand(event.toolName, event.input)
    if (!command) return
    let verdict: GuardVerdict
    try {
      verdict = checkCommand(command)
    } catch (err) {
      console.warn("[onec-guard] check failed, passing command through", err)
      return
    }
    if (verdict.blockReason) {
      return { block: true, reason: verdict.blockReason }
    }
  })
}
