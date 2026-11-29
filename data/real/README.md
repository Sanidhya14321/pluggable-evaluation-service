# Real-world policy corpus (Part 2b)

A second corpus of real policy documents, used to check that the evaluation core and the `rag`
plugin cope with messy real documents without code changes. **It is not the certification set**:
the synthetic corpus in `data/policies/` stays the certification set, and this one has its own
test set (`testsets/rag/real_policies/`).

```bash
python scripts/data/fetch_real_corpus.py           # fetch at the pinned commits, normalise, write manifest
python scripts/data/fetch_real_corpus.py --check   # rebuild in a temp dir; exit 1 unless byte-identical
```

`manifest.json` lists every document with its sha256, source path, source URL and whether it is
committed. Raw clones go to `.cache/raw/` (gitignored).

## Sources, licences and attribution

### GitHub site policies: committed (`GH-001` … `GH-015`)
- Source: <https://github.com/github/site-policy>, pinned to commit
  `b9578b546d2506febda1da2cd7431644d58e512c`.
- Licence: **CC0 1.0 Universal** (public-domain dedication). This was verified from the repo's
  `LICENSE.md` and from GitHub's licence API. The script pins the licence file by sha256 and stops
  if it changes.
- Credit: © GitHub, Inc. CC0 doesn't require attribution, but we credit the source anyway.
  Rendered pages are at <https://docs.github.com/en/site-policy>.

### GitLab Handbook: reproduced locally, NOT committed (`GL-001` … `GL-045`)
- Source: <https://gitlab.com/gitlab-com/content-sites/handbook>, pinned to commit
  `3f489816f1fcde506cae1427b280d744ab382621`. Rendered at <https://handbook.gitlab.com>.
- Licence: **not verified for the handbook text.**
  - The repository's only `LICENSE` grants MIT for "the GitLab Software". Its copyright line is
    "Copyright (c) 2011-present GitLab B.V.".
  - No licence for the written content is stated in the README, the rendered pages or the project
    metadata. `CONTRIBUTING.md` covers only contributors' DCO grant to GitLab B.V.
- Decision (human, 2026-11-28): **don't redistribute.** The script reproduces the 45 pages
  locally at the pinned commit. `data/real/policies/GL-*.md` is gitignored, and the committed
  manifest pins each page's sha256, so anyone can rebuild and verify the exact same files.
- Caveat: the real test set's `source_quote` fields contain single-sentence excerpts from these
  pages so reviewers can check gold labels. They're kept as short as the brief allows.

## Normalisation
Every page becomes `policies/<DOC_ID>.md`, with front matter of `doc_id`, `title`, `source`,
`source_url`, `source_path`, `licence`, `retrieved_at` and `source_commit_sha`. Doc ids follow
sorted source paths within each source.
- **Removed:** site front matter, Hugo shortcodes (their titles are kept as bold lines; videos and
  remote includes are dropped), Liquid tags, HTML comments, embeds and inline HTML.
- **Changed:** links become their text, and autolinks keep their address.
- **Tables:** markdown and HTML tables become `Header: value; Header: value` lines. Tables are
  converted before `<br>` handling. An earlier version split rows at a `<br>` inside a header cell
  and paired UK benefit prices with the wrong tiers.
- **Kept:** headings, lists and emphasis.
