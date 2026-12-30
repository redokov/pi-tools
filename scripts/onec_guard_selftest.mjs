// Self-test for ~/.pi/agent/extensions/onec-guard.ts (pure function only).
// Run: node --experimental-strip-types C:/Tools/scripts/onec_guard_selftest.mjs
import { checkCommand } from "file:///C:/Users/r.edokov/.pi/agent/extensions/onec-guard.ts"

const cases = [
  // [command, expectBlocked, label]
  ['"C:/Program Files/1cv8/bin/1cv8.exe" DESIGNER /S"localhost/base" /LoadConfigFromFiles "src" /N"Admin"', true, "designer without flag"],
  ['1cv8 DESIGNER /S localhost/base /UpdateDBCfg /DisableStartupDialogs /Out"log.txt"', false, "designer with flag"],
  ['1cv8.exe DESIGNER /S b /UpdateDBCfg /DisableStartupDialogs', false, "designer with flag, no /Out (notify only)"],
  ['ps aux | grep "1cv8 DESIGNER"', false, "inspection"],
  ['cat log.txt | grep DESIGNER', false, "reading log"],
  ['python scripts/designer_ps.py --mode load --base b', false, "wrapper"],
  ['powershell -File db-load-xml.ps1 -ConfigDir src', false, "wrapper ps1"],
  ['taskkill /IM 1cv8.exe /F', true, "taskkill"],
  ['pkill -f 1cv8c', true, "pkill"],
  ['kill $(pgrep 1cv8)', true, "kill"],
  ['pgrep -fa "1cv8c|run1.sh"', false, "pgrep is inspection"],
  ['tasklist | grep 1cv8', false, "tasklist is inspection"],
  ['ONEC_GUARD_OFF=1 taskkill /IM 1cv8.exe /F', false, "escape hatch"],
  ['1cv8 ENTERPRISE /S b /TestManager', false, "enterprise run"],
  ['git status', false, "unrelated"],
]
let bad = 0
for (const [cmd, expect, label] of cases) {
  const got = !!checkCommand(cmd).blockReason
  if (got !== expect) {
    bad++
    console.log(`FAIL  ${label}: expected block=${expect}, got ${got}`)
  }
}
console.log(bad ? `SELFTEST FAILED: ${bad} of ${cases.length}` : `SELFTEST OK: ${cases.length} cases`)
process.exit(bad ? 1 : 0)
