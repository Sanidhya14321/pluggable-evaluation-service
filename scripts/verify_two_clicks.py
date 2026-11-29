"""R11: from a run page, click the first failing check, then the first failing case; the case
page must show a non-empty reason. Exactly two clicks (two link follows) from the run page.
Usage: python scripts/verify_two_clicks.py <evalcore base URL> <run id>"""

import re
import sys

import httpx

base, run_id = sys.argv[1].rstrip("/"), sys.argv[2]
with httpx.Client(timeout=60, follow_redirects=True) as c:
    run = c.get(f"{base}/ui/runs/{run_id}")
    run.raise_for_status()
    check = re.search(rf'href="(/ui/runs/{run_id}/checks/[^"]+)"', run.text)
    if not check:
        sys.exit("no failing-check link on the run page")
    page1 = c.get(base + check.group(1))  # click 1
    case = re.search(rf'href="(/ui/runs/{run_id}/cases/[^"]+)"', page1.text)
    if not case:
        sys.exit("no failing-case link on the check page")
    page2 = c.get(base + case.group(1))  # click 2
    # a verdict row on the case page: <td class="fail|error">…</td><td>value</td><td>REASON</td>
    rows = re.findall(
        r'<td class="(fail|error)">[^<]*</td>\s*<td>[^<]*</td>\s*<td>([^<]*)</td>', page2.text
    )
    reasons = [r.strip() for _, r in rows if r.strip()]
    first = reasons[0] if reasons else "-"
    print(f"click 1: {check.group(1)}\nclick 2: {case.group(1)}\nreason: {first}")
    sys.exit(
        0
        if page2.status_code == 200 and reasons
        else "case page shows no failing verdict with a reason"
    )
