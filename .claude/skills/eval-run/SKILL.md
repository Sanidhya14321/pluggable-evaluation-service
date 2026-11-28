---
name: eval-run
description: Run an evaluation end to end and capture certified / not-certified evidence for the README.
---
1. Start the target: `make serve-<plugin>` (or use the deployed URL).
2. `evalcore run --plugin <p> --set <set>@<version> --target <url> --out docs/examples/<p>/<name>.json`
3. Check exit code (`echo $?`): 0 certified, 1 not.
4. Run it a second time and diff verdicts — they must match (reproducibility).
5. Open the report URL; confirm a failing case is reachable in two clicks.
6. Paste command + exit code + summary into README "Example runs".
