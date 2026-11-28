Close out the current milestone ($ARGUMENTS):
1. `make lint test` until green.
2. Launch the `core-guardian` agent; fix every FAIL it reports.
3. Launch the `test-author` agent on the new plugin.
4. Update README, docs/TECHNICAL.md (decisions, trade-offs, cuts), docs/ARCHITECTURE.md.
5. Append to AI_LOG.md: key prompts used, where the AI was wrong and how it was caught.
6. Commit with message `milestone: $ARGUMENTS`.
