---
name: testset-publish
description: How to draft, review and publish a frozen, checksummed test set.
---
1. Draft cases into `testsets/<plugin>/draft.json`. Any case written by an LLM (including you)
   gets `"source": "llm", "reviewed": false`.
2. Ask the human to review. Only the human runs `evalcore testset review <set> --case <id>`
   (or `--all-after-reading`). Never mark cases reviewed yourself.
3. `evalcore testset publish <set>` → computes checksum, writes `v<N>.json` read-only.
   It must refuse if any case is unreviewed.
4. To change a published set, run `evalcore testset fork <set>`; edit the new draft; re-publish
   as v<N+1>. Never edit a published file.
