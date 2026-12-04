import argparse
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import create_engine, inspect, select
from sqlalchemy.orm import Session

from app.db.models import AlertRow, DeviceRow

DEMO_PREFIX = "[DEMO H7]"


def seed_demo_alerts(session: Session) -> list[int]:
    device_ids = list(
        session.scalars(select(DeviceRow.device_id).order_by(DeviceRow.device_id))
    )
    if not device_ids:
        raise RuntimeError("Cannot seed demo alerts without existing devices.")

    repeated_device_id = next(
        (device_id for device_id in ("RTR-103", "RTR-101") if device_id in device_ids),
        device_ids[0],
    )
    other_device_ids = [
        device_id for device_id in device_ids if device_id != repeated_device_id
    ]
    single_device_ids = (other_device_ids + [repeated_device_id, repeated_device_id])[
        :2
    ]
    demo_alerts = [
        (
            repeated_device_id,
            f"{DEMO_PREFIX} repeated alert 1 for analytics verification",
        ),
        (
            repeated_device_id,
            f"{DEMO_PREFIX} repeated alert 2 for analytics verification",
        ),
        (
            single_device_ids[0],
            f"{DEMO_PREFIX} single alert 1 for analytics verification",
        ),
        (
            single_device_ids[1],
            f"{DEMO_PREFIX} single alert 2 for analytics verification",
        ),
    ]

    inserted_ids = []
    for device_id, message in demo_alerts:
        existing_id = session.scalar(
            select(AlertRow.id)
            .where(AlertRow.device_id == device_id, AlertRow.message == message)
            .limit(1)
        )
        if existing_id is not None:
            continue
        alert = AlertRow(
            device_id=device_id,
            message=message,
            timestamp=datetime.now(UTC),
        )
        session.add(alert)
        session.flush()
        inserted_ids.append(alert.id)
    return inserted_ids


def cleanup_demo_alerts(session: Session) -> int:
    demo_rows = session.scalars(
        select(AlertRow).where(AlertRow.message.startswith(DEMO_PREFIX))
    ).all()
    for alert in demo_rows:
        session.delete(alert)
    return len(demo_rows)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Seed or remove NetPulse Hands-on 7 demo alerts."
    )
    parser.add_argument(
        "--cleanup",
        action="store_true",
        help="Remove only alerts whose message starts with [DEMO H7].",
    )
    args = parser.parse_args()

    database_path = Path(__file__).resolve().parents[1] / "netpulse.db"
    if not database_path.is_file():
        raise SystemExit(f"Database not found: {database_path}")
    database_engine = create_engine(
        f"sqlite:///{database_path}", connect_args={"check_same_thread": False}
    )
    try:
        inspector = inspect(database_engine)
        if not {"devices", "alerts"}.issubset(inspector.get_table_names()):
            raise SystemExit(
                "The existing database lacks devices or alerts; no changes made."
            )

        with Session(database_engine) as session, session.begin():
            if args.cleanup:
                removed = cleanup_demo_alerts(session)
                print(f"Removed {removed} [DEMO H7] alerts.")
            else:
                inserted = seed_demo_alerts(session)
                print(f"Inserted {len(inserted)} demo alerts; IDs: {inserted}")
    finally:
        database_engine.dispose()


if __name__ == "__main__":
    main()
