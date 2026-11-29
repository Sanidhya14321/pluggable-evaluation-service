"""Create the versioned evalcore tables and seed all checksum-verified test sets."""

from sqlalchemy import text
from sqlmodel import Session

from evalcore import db, testsets


def main() -> None:
    published = [
        testsets.load_published(name, version)
        for name in testsets.names()
        for version in testsets.published_versions(name)
    ]
    engine = db.get_engine(migrate=True)
    try:
        with Session(engine) as session:
            session.execute(text("SELECT pg_advisory_xact_lock(420001)"))
            for item in published:
                db.add_testset(session, item)
            session.commit()
        print(f"Schema v1. Seeded or verified {len(published)} published test sets.")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
