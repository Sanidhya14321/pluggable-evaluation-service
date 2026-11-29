"""scripts/data/fetch_real_corpus.py: normaliser behaviour (offline) + pinned reproducibility."""

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location(
    "fetch_real", ROOT / "scripts" / "data" / "fetch_real_corpus.py"
)
fr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fr)


def norm(raw: str) -> str:
    return fr.normalise(raw)[1]


def test_front_matter_title_and_noise_removed():
    title, body = fr.normalise(
        '---\ntitle: "Spending"\nredirect_from:\n  - /x\n---\n\n## A\n\nText.\n'
    )
    assert title == "Spending" and body == "## A\n\nText.\n"


def test_hugo_shortcodes_keep_content_and_titles():
    raw = (
        '{{% details summary="How to apply" %}}\nApply in Workday.\n{{% /details %}}\n'
        '{{< youtube abc >}}\n{{% alert title="Note" color="info" %}}Be careful.{{% /alert %}}'
    )
    out = norm(raw)
    assert "**How to apply**" in out and "Apply in Workday." in out
    assert "**Note**" in out and "Be careful." in out
    assert "{{" not in out and "youtube" not in out


def test_pipe_table_with_br_in_header_keeps_values_aligned():
    # regression: <br> in a header cell split the row and paired prices with the wrong tiers
    raw = (
        "| Tier | Total| Cover <br> BIK Value |\n|---|:---:|:---:|\n"
        "| Team Member Only | £1,099.00 | £1,099.00 |\n| Family | £2,967.00 | £2,332.08 |\n"
    )
    out = norm(raw)
    assert "Tier: Team Member Only; Total: £1,099.00; Cover BIK Value: £1,099.00" in out
    assert "Tier: Family; Total: £2,967.00; Cover BIK Value: £2,332.08" in out
    assert "|" not in out


def test_html_table_links_autolinks_entities_embeds():
    raw = (
        "<table><tr><th>Leave</th><th>Days</th></tr><tr><td>Sick</td><td>10</td></tr></table>\n"
        "See [the policy](/handbook/x/) or <https://example.com/a> or <copyright@github.com>.\n"
        'R&amp;D <iframe src="https://player.vimeo.com/v" width="1"></iframe> done.\n'
        "<!-- hidden -->![logo](a.png)"
    )
    out = norm(raw)
    assert "Leave: Sick; Days: 10" in out
    assert "See the policy or https://example.com/a or copyright@github.com." in out
    assert "R&D  done." in out and "iframe" not in out and "hidden" not in out and "logo" not in out


def test_headings_kept_and_anchors_stripped():
    out = norm("## 3.1 Out of Policy {#oop}\n\n#### Airfare\n\nBook early.\n")
    assert out.startswith("## 3.1 Out of Policy\n") and "#### Airfare" in out


def test_source_urls():
    gl, gh = fr.SOURCES["gitlab"], fr.SOURCES["github"]
    assert (
        fr.source_url(gl, "finance/travel/_index.md")
        == "https://handbook.gitlab.com/handbook/finance/travel/"
    )
    assert fr.source_url(gh, "github-terms/github-terms-of-service.md") == (
        "https://docs.github.com/en/site-policy/github-terms/github-terms-of-service"
    )


def test_committed_manifest_matches_policy_and_licences():
    m = json.loads((ROOT / "data" / "real" / "manifest.json").read_text())
    assert (
        m["sources"]["github"]["licence"] == "CC0-1.0" and m["sources"]["github"]["redistributed"]
    )
    assert m["sources"]["gitlab"]["redistributed"] is False
    assert [d["doc_id"] for d in m["docs"] if d["source"] == "github"] == [
        f"GH-{i:03d}" for i in range(1, 16)
    ]
    assert sum(d["source"] == "gitlab" for d in m["docs"]) == 45
    for d in m["docs"]:  # committed files match their recorded hash
        p = ROOT / "data" / "real" / "policies" / f"{d['doc_id']}.md"
        if d["committed"]:
            import hashlib

            assert hashlib.sha256(p.read_bytes()).hexdigest() == d["sha256"], d["doc_id"]


def test_gitlab_pages_are_never_committable():
    r = subprocess.run(
        ["git", "check-ignore", "data/real/policies/GL-001.md"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, "GL-*.md must be gitignored (handbook licence not verified)"


@pytest.mark.skipif(not os.environ.get("RUN_NETWORK_TESTS"), reason="set RUN_NETWORK_TESTS=1")
def test_pinned_fetch_is_byte_identical():
    r = subprocess.run(
        [sys.executable, "scripts/data/fetch_real_corpus.py", "--check"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0 and "manifest identical" in r.stdout
