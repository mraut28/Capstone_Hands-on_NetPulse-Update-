from datetime import UTC, datetime

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.db.database import Base
from app.db.models import AlertRow, DeviceRow
from scripts.seed_demo_alerts import cleanup_demo_alerts, seed_demo_alerts


def test_demo_alert_seeding_is_idempotent_and_cleanup_is_scoped(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'seed-test.db'}")
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as session, session.begin():
            session.add_all(
                [
                    DeviceRow(
                        device_id="RTR-101",
                        name="Router",
                        device_type="router",
                        ip_address="192.168.10.1",
                        status="online",
                    ),
                    DeviceRow(
                        device_id="SW-102",
                        name="Switch",
                        device_type="switch",
                        ip_address="192.168.10.2",
                        status="offline",
                    ),
                ]
            )
            session.add(
                AlertRow(
                    device_id="RTR-101",
                    message="Existing learner alert",
                    timestamp=datetime(2026, 12, 1, tzinfo=UTC),
                )
            )

        with Session(engine) as session, session.begin():
            first_ids = seed_demo_alerts(session)
        with Session(engine) as session, session.begin():
            second_ids = seed_demo_alerts(session)
        assert len(first_ids) == 4
        assert second_ids == []

        with Session(engine) as session, session.begin():
            total_before_cleanup = session.scalar(
                select(func.count()).select_from(AlertRow)
            )
            assert total_before_cleanup == 5
            assert cleanup_demo_alerts(session) == 4
        with Session(engine) as session:
            assert session.scalar(select(func.count()).select_from(AlertRow)) == 1
            assert (
                session.scalar(select(AlertRow.message).where(AlertRow.id == 1))
                == "Existing learner alert"
            )
    finally:
        engine.dispose()
