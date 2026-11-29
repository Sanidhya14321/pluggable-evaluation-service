"""Publish testsets/assistant/journeys from the human-reviewed chat/assistant_journeys.

The core runner requires testset.plugin == plugin.name, so the assistant plugin needs its own
set name. The cases are copied byte-for-byte WITH the user's review marks, and only when every
case's content hash equals its reviewed_hash (so nothing unreviewed can pass this way). The
case checksum is identical to the source's; the description records the source.
Run: python scripts/testsets/derive_assistant_journeys.py"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from evalcore import testsets  # noqa: E402
from evalcore.models import TestSet  # noqa: E402

SOURCE, TARGET = "chat/assistant_journeys", "assistant/journeys"


def main() -> None:
    src = testsets.load_published(SOURCE)
    testsets.verify(src)
    if bad := [c.id for c in src.cases if not testsets.is_reviewed(c)]:
        sys.exit(f"refusing: cases {bad} are not human-reviewed in {SOURCE}")
    if testsets.published_versions(TARGET):
        sys.exit(f"{TARGET} is already published; fork it to change it")
    draft = TestSet(
        name=TARGET,
        plugin="assistant",
        description=f"Derived from {SOURCE}@v{src.version} (case checksum {src.checksum}); the "
        "same human-reviewed cases, for the assistant plugin's trace checks.",
        cases=src.cases,
    )
    testsets.save_draft(draft)
    ts = testsets.publish(TARGET)
    assert ts.checksum == src.checksum, "derived checksum must equal the source's"
    print(f"published {TARGET} v{ts.version} checksum {ts.checksum[:12]} (= {SOURCE})")


if __name__ == "__main__":
    main()
