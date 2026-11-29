"""Fetch, licence-check and normalise the real-world policy corpus (Part 2b, step 1).

    python scripts/data/fetch_real_corpus.py            # fetch (if needed) + normalise + manifest
    python scripts/data/fetch_real_corpus.py --check    # re-run in a temp dir; fail unless same

Sources are pinned to commit SHAs and each LICENSE file is pinned by sha256: if a licence file
changes, the script stops instead of continuing. Raw clones live in .cache/raw/ (gitignored) and
are treated as untrusted data: only their markdown is read, nothing in them is executed.

Licence handling (see data/real/README.md):
- github/site-policy: CC0-1.0 → normalised pages are committed.
- GitLab handbook: the repository LICENSE only covers "the GitLab Software" (MIT) and states no
  licence for the handbook text → pages are reproduced locally by this script but NOT committed
  (data/real/policies/GL-*.md is gitignored). The committed manifest pins their sha256.
"""

import argparse
import hashlib
import html
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / ".cache" / "raw"
OUT = ROOT / "data" / "real"
RETRIEVED_AT = "2026-11-28"  # when these pins were chosen; fixed so reruns are byte-identical

SOURCES = {
    "gitlab": {
        "prefix": "GL",
        "repo": "https://gitlab.com/gitlab-com/content-sites/handbook.git",
        "commit": "3f489816f1fcde506cae1427b280d744ab382621",
        "licence": "Not verified for handbook content: the repository LICENSE grants MIT only for "
        "'the GitLab Software'. Copyright GitLab B.V. Reproduced locally, not redistributed.",
        "licence_sha256": None,  # filled from the pinned LICENSE below
        "redistribute": False,
        "base": "content/handbook/",
        "url": "https://handbook.gitlab.com/handbook/{path}/",
        "paths": [
            "finance/expenses.md",
            "finance/spending-company-money.md",
            "finance/travel/_index.md",
            "finance/travel/sponsored.md",
            "legal/acceptable-use-policy.md",
            "legal/anti-corruption-policy.md",
            "legal/anti-fraud-policy.md",
            "legal/anti-retaliation-policy.md",
            "legal/policies/gifts-contributions.md",
            "people-group/acceptable-use-policy.md",
            "people-group/anti-harassment.md",
            "people-group/contracts-probation-periods.md",
            "people-group/general-onboarding/_index.md",
            "people-group/general-onboarding/onboarding-buddies.md",
            "people-group/incident-response.md",
            "people-group/offboarding/_index.md",
            "people-group/offboarding/faq.md",
            "people-group/relocation.md",
            "people-group/team-member-relations.md",
            "people-group/time-off-and-absence/_index.md",
            "people-group/time-off-and-absence/leave-types.md",
            "people-group/time-off-and-absence/time-away-philosophy.md",
            "people-group/time-off-and-absence/time-off-types.md",
            "people-group/visas.md",
            "people-policies/_index.md",
            "people-policies/france-sas/remote-work-charter.md",
            "people-policies/inc-usa.md",
            "people-policies/india-ltd/india-sexual-harassment-policy.md",
            "people-policies/ireland-ltd/right-to-disconnect-policy.md",
            "people-policies/leave-of-absence/_index.md",
            "people-policies/leave-of-absence/us.md",
            "security/password-guidelines.md",
            "security/policies_and_standards/data-classification-standard.md",
            "security/policies_and_standards/password-standard.md",
            "security/policies_and_standards/physical-security-standard-for-company-assets.md",
            "security/policies_and_standards/records-retention-deletion.md",
            "security/security-and-technology-policies/access-management-policy.md",
            "security/security-and-technology-policies/change-management-policy.md",
            "security/security-operations/sirt/sec-incident-response.md",
            "total-rewards/benefits/_index.md",
            "total-rewards/benefits/general-and-entity-benefits/financial-wellness.md",
            "total-rewards/benefits/general-and-entity-benefits/inc-benefits-us/_index.md",
            "total-rewards/benefits/general-and-entity-benefits/ltd-benefits-uk.md",
            "total-rewards/benefits/modern-health.md",
            "total-rewards/benefits/parental-leave-toolkit.md",
        ],
    },
    "github": {
        "prefix": "GH",
        "repo": "https://github.com/github/site-policy.git",
        "commit": "b9578b546d2506febda1da2cd7431644d58e512c",
        "licence": "CC0-1.0",
        "licence_sha256": None,
        "redistribute": True,
        "base": "Policies/",
        "url": "https://docs.github.com/en/site-policy/{path}",
        "paths": [
            "acceptable-use-policies/github-acceptable-use-policies.md",
            "content-removal-policies/dmca-takedown-policy.md",
            "content-removal-policies/github-private-information-removal-policy.md",
            "content-removal-policies/github-trademark-policy.md",
            "content-removal-policies/guide-to-submitting-a-dmca-counter-notice.md",
            "content-removal-policies/guide-to-submitting-a-dmca-takedown-notice.md",
            "github-company-policies/github-gifts-and-entertainment-policy.md",
            "github-terms/github-community-guidelines.md",
            "github-terms/github-terms-of-service.md",
            "other-site-policies/github-account-recovery-policy.md",
            "other-site-policies/github-deceased-user-policy.md",
            "other-site-policies/github-government-takedown-policy.md",
            "other-site-policies/github-username-policy.md",
            "other-site-policies/guidelines-for-legal-requests-of-user-data.md",
            "privacy-policies/github-general-privacy-statement.md",
        ],
    },
}
# sha256 of each pinned LICENSE file: a different licence text stops the run
LICENCE_SHA256 = {
    "gitlab": "92ccc4c4528726a949d9387aee90ac4acf3a092c11acf6f651e7fecec3a824aa",
    "github": "36ffd9dc085d529a7e60e1276d73ae5a030b020313e6c5408593a6ae2af39673",
}
LICENCE_FILES = {"gitlab": "LICENSE", "github": "LICENSE.md"}


# ------------------------------------------------------------------ fetch
def git(*args: str, cwd: Path) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout


def fetch(name: str, src: dict) -> Path:
    """Shallow, sparse fetch of exactly the pinned commit (reused if already present)."""
    dest = RAW / name
    if (dest / ".git").exists():
        try:
            if git("rev-parse", "HEAD", cwd=dest).strip() == src["commit"]:
                return dest
        except subprocess.CalledProcessError:
            pass
    dest.mkdir(parents=True, exist_ok=True)
    if not (dest / ".git").exists():
        git("init", "-q", cwd=dest)
        git("remote", "add", "origin", src["repo"], cwd=dest)
    patterns = [f"/{LICENCE_FILES[name]}"] + [f"/{src['base']}{p}" for p in src["paths"]]
    git("sparse-checkout", "set", "--no-cone", *patterns, cwd=dest)
    git("fetch", "-q", "--depth", "1", "--filter=blob:none", "origin", src["commit"], cwd=dest)
    git("-c", "advice.detachedHead=false", "checkout", "-q", "FETCH_HEAD", cwd=dest)
    return dest


def check_licence(name: str, repo: Path) -> str:
    digest = hashlib.sha256((repo / LICENCE_FILES[name]).read_bytes()).hexdigest()
    want = LICENCE_SHA256[name]
    if want != "PIN_ON_FIRST_RUN" and digest != want:
        sys.exit(
            f"STOP: {name} licence file changed (sha256 {digest[:12]} != pinned {want[:12]}). "
            "Re-verify the licence by hand before continuing."
        )
    return digest


# ------------------------------------------------------------------ normalise
_FRONT = re.compile(r"\A---\n(.*?)\n---\n", re.S)
_SHORTCODE_ATTR = re.compile(r'(?:summary|header|title|name|text)="([^"]*)"')
_DROP_SHORTCODES = ("youtube", "include-remote", "toc", "vimeo", "figure", "gdoc", "sheets")


def _front_title(raw: str) -> tuple[str, str]:
    m = _FRONT.match(raw)
    if not m:
        return "", raw
    title = ""
    for line in m.group(1).splitlines():
        if line.startswith("title:"):
            title = line.split(":", 1)[1].strip().strip('"').strip("'")
    return title, raw[m.end() :]


def _shortcode(m: re.Match) -> str:
    """{{% details summary="X" %}} → **X**; closing tags vanish; media shortcodes are dropped."""
    body = m.group(1).strip()
    if body.startswith("/"):
        return "\n"
    name = body.split()[0] if body.split() else ""
    if name in _DROP_SHORTCODES:
        return ""
    attrs = _SHORTCODE_ATTR.findall(body)
    return f"\n\n**{attrs[0]}**\n\n" if attrs and attrs[0].strip() else "\n"


# Liquid tags ({% … %}) but never the inside of a Hugo shortcode ({{% … %}})
_L = r"(?<!\{)\{%-?\s*"
_R = r"\s*-?%\}(?!\})"
_LIQUID_BRANCH = re.compile(
    _L + r"(ifversion|if|unless)\b[^%]*?" + _R + r"(.*?)" + _L + r"end(?:ifversion|if|unless)" + _R,
    re.S,
)


def _liquid(t: str) -> str:
    t = re.sub(_L + "comment" + _R + ".*?" + _L + "endcomment" + _R, "", t, flags=re.S)
    while True:  # innermost-first is not needed: non-greedy + repeat handles nesting well enough
        new = _LIQUID_BRANCH.sub(
            lambda m: re.split(_L + r"(?:else|elsif|elsifversion)\b[^%]*?" + _R, m.group(2))[0], t
        )
        if new == t:
            break
        t = new
    return re.sub(_L + r".*?" + _R, "", t, flags=re.S)  # any remaining Liquid tag


def _cells(line: str) -> list[str]:
    """Split a pipe-table row on '|' that are not inside `inline code` or escaped (\\|)."""
    cells, cur, in_code, prev = [], [], False, ""
    for ch in line.strip().strip("|"):
        if ch == "`":
            in_code = not in_code
        if ch == "|" and not in_code and prev != "\\":
            cells.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
        prev = ch
    return [*cells, "".join(cur)]


def _table(block: str) -> str:
    """A markdown pipe table → one 'Header: value; Header: value' line per row."""
    rows = [[re.sub(r"\s+", " ", c).strip() for c in _cells(line)] for line in block.splitlines()]
    rows = [r for r in rows if not all(re.fullmatch(r":?-{2,}:?", c or "--") for c in r)]
    if len(rows) < 2:
        return block
    head, out = rows[0], []
    for r in rows[1:]:
        pairs = [f"{h}: {v}" for h, v in zip(head, r, strict=False) if v]
        if pairs:
            out.append("; ".join(pairs))
    return "\n\n".join(out)


def _html_table(m: re.Match) -> str:
    rows = re.findall(r"<tr[^>]*>(.*?)</tr>", m.group(0), re.S | re.I)

    def expand(row: str) -> list[str]:
        out = []
        for attrs, body in re.findall(r"<t[dh]([^>]*)>(.*?)</t[dh]>", row, re.S | re.I):
            span = re.search(r'colspan\s*=\s*["\']?(\d+)', attrs, re.I)
            out += [re.sub(r"<[^>]+>", "", body).strip()] * (int(span.group(1)) if span else 1)
        return out

    cells = [expand(r) for r in rows]
    cells = [c for c in cells if any(c)]
    if len(cells) < 2:
        return " ".join(" ".join(c) for c in cells)
    md = "\n".join("| " + " | ".join(c) + " |" for c in cells)
    return "\n\n" + _table(md) + "\n\n"


def normalise(raw: str) -> tuple[str, str]:
    """Return (title, clean markdown body)."""
    title, t = _front_title(raw.replace("\r\n", "\n"))
    t = re.sub(r"<!--.*?-->", "", t, flags=re.S)
    t = _liquid(t)
    # innermost shortcodes first (no "{{" or "}}" inside), repeated: a shortcode nested in another
    # shortcode's attribute used to leave '" >}}' debris
    while True:
        new = re.sub(r"\{\{[<%]\s*((?:(?!\{\{|\}\}).)*?)\s*[%>]\}\}", _shortcode, t, flags=re.S)
        if new == t:
            break
        t = new
    t = re.sub(r"<table.*?</table>", _html_table, t, flags=re.S | re.I)
    # Pipe tables BEFORE <br> handling: a <br> inside a header cell used to split the row, which
    # lost the real header and paired values with the wrong labels (e.g. UK benefit tiers).
    t = re.sub(
        r"(?:^[ \t]*\|.*\|[ \t]*\n?)+",
        lambda m: _table(re.sub(r"<br\s*/?>", " ", m.group(0), flags=re.I)) + "\n",
        t,
        flags=re.M,
    )
    t = re.sub(r"<(script|style)\b.*?</\1>", "", t, flags=re.S | re.I)
    t = re.sub(r"</?(iframe|embed|video|audio|source)\b[^>]*>", "", t, flags=re.I)  # media embeds
    t = re.sub(
        r"<((?:https?://|mailto:)[^>\s]+|[\w.+-]+@[\w-]+(?:\.[\w-]+)+)>", r"\1", t
    )  # autolinks
    t = re.sub(
        r"<summary[^>]*>(.*?)</summary>",
        lambda m: f"\n\n**{m.group(1).strip()}**\n\n",
        t,
        flags=re.S | re.I,
    )
    t = re.sub(r"<br\s*/?>", "\n", t, flags=re.I)
    t = re.sub(
        r"</?(details|div|span|ins|i|b|em|strong|p|a|u|sup|sub|small|center|img)\b[^>]*>",
        "",
        t,
        flags=re.I,
    )
    t = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", t)  # images
    t = re.sub(r"\[([^\]]+)\]\((?:[^()]|\([^)]*\))*\)", r"\1", t)  # links → text
    t = re.sub(r"\[([^\]]+)\]\[[^\]]*\]", r"\1", t)  # reference links
    t = re.sub(r"^\[[^\]]+\]:\s*\S+.*$", "", t, flags=re.M)  # link definitions
    t = re.sub(r"^(#{1,6}\s+.*?)\s*\{#[^}]*\}\s*$", r"\1", t, flags=re.M)  # heading anchors
    t = html.unescape(t)
    t = "\n".join(line.rstrip() for line in t.splitlines())
    t = re.sub(r"\n{3,}", "\n\n", t).strip() + "\n"
    return title, t


def source_url(src: dict, path: str) -> str:
    p = path.removesuffix(".md").removesuffix("/_index").removesuffix("_index")
    return src["url"].format(path=p.rstrip("/"))


def build(out: Path) -> dict:
    """Normalise every selected page into out/policies and return the manifest."""
    (out / "policies").mkdir(parents=True, exist_ok=True)
    manifest = {"retrieved_at": RETRIEVED_AT, "sources": {}, "docs": []}
    for name, src in SOURCES.items():
        repo = fetch(name, src)
        lic = check_licence(name, repo)
        manifest["sources"][name] = {
            "repo": src["repo"],
            "commit": src["commit"],
            "licence": src["licence"],
            "licence_file": LICENCE_FILES[name],
            "licence_sha256": lic,
            "redistributed": src["redistribute"],
        }
        for i, path in enumerate(sorted(src["paths"]), start=1):
            doc_id = f"{src['prefix']}-{i:03d}"
            title, body = normalise((repo / src["base"] / path).read_text(encoding="utf-8"))
            front = {
                "doc_id": doc_id,
                "title": title or Path(path).stem.replace("-", " ").title(),
                "source": name,
                "source_url": source_url(src, path),
                "source_path": src["base"] + path,
                "licence": src["licence"],
                "retrieved_at": RETRIEVED_AT,
                "source_commit_sha": src["commit"],
            }
            text = (
                "---\n" + "".join(f"{k}: {json.dumps(v)}\n" for k, v in front.items()) + "---\n\n"
            )
            text += f"# {front['title']}\n\n{body}"
            data = text.encode("utf-8")
            (out / "policies" / f"{doc_id}.md").write_bytes(data)
            manifest["docs"].append(
                {
                    **{
                        k: front[k]
                        for k in ("doc_id", "title", "source", "source_path", "source_url")
                    },
                    "sha256": hashlib.sha256(data).hexdigest(),
                    "words": len(body.split()),
                    "committed": src["redistribute"],
                }
            )
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="rebuild in a temp dir and compare")
    args = ap.parse_args()
    if args.check:
        with tempfile.TemporaryDirectory() as tmp:
            fresh = build(Path(tmp))
        committed = json.loads((OUT / "manifest.json").read_text())
        same = fresh == committed
        print("manifest identical" if same else "MANIFEST DIFFERS")
        sys.exit(0 if same else 1)
    m = build(OUT)
    n_gl = sum(d["source"] == "gitlab" for d in m["docs"])
    print(f"{len(m['docs'])} docs ({n_gl} GitLab, {len(m['docs']) - n_gl} GitHub) → {OUT}/policies")
    for name, s in m["sources"].items():
        print(f"  {name}: commit {s['commit'][:12]} licence_sha256 {s['licence_sha256'][:12]}")


if __name__ == "__main__":
    main()
