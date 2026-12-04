from datetime import UTC

from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import AlertRow, DeviceRow
from app.models import (
    AlertResponse,
    DeviceAlertCount,
    DeviceAnalytics,
    DeviceResponse,
    DeviceStatus,
    DeviceTypeAnalytics,
    LatestAlert,
)
from app.repositories.contracts import DeviceAlreadyExistsError


class SQLAlchemyDeviceRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    @staticmethod
    def _device(row: DeviceRow) -> DeviceResponse:
        return DeviceResponse.model_validate(
            {
                "device_id": row.device_id,
                "name": row.name,
                "device_type": row.device_type,
                "ip_address": row.ip_address,
                "status": row.status,
            }
        )

    def _get_row(self, device_id: str) -> DeviceRow | None:
        return self._session.scalar(
            select(DeviceRow).where(DeviceRow.device_id == device_id)
        )

    def add_device(self, device: DeviceResponse) -> DeviceResponse:
        self._session.add(
            DeviceRow(
                device_id=device.device_id,
                name=device.name,
                device_type=device.device_type,
                ip_address=str(device.ip_address),
                status=device.status,
            )
        )
        try:
            self._session.flush()
        except IntegrityError as error:
            if str(error.orig) == "UNIQUE constraint failed: devices.device_id":
                raise DeviceAlreadyExistsError(device.device_id) from error
            raise
        return device.model_copy(deep=True)

    def list_devices(self) -> list[DeviceResponse]:
        rows = self._session.scalars(select(DeviceRow)).all()
        return [self._device(row) for row in rows]

    def get_device(self, device_id: str) -> DeviceResponse | None:
        row = self._get_row(device_id)
        return self._device(row) if row is not None else None

    def update_status(self, device_id: str, status: DeviceStatus) -> DeviceResponse:
        row = self._get_row(device_id)
        if row is None:
            raise KeyError(device_id)
        row.status = status
        return self._device(row)

    def save_alert(self, alert: AlertResponse) -> None:
        self._session.add(
            AlertRow(
                device_id=alert.device_id,
                message=alert.message,
                timestamp=alert.timestamp,
            )
        )

    def list_alerts(self) -> list[AlertResponse]:
        rows = self._session.scalars(select(AlertRow).order_by(AlertRow.id)).all()
        return [
            AlertResponse(
                device_id=row.device_id,
                message=row.message,
                timestamp=row.timestamp.replace(tzinfo=UTC)
                if row.timestamp.tzinfo is None
                else row.timestamp,
            )
            for row in rows
        ]

    def get_analytics(self) -> DeviceAnalytics:
        total_devices = (
            self._session.scalar(select(func.count()).select_from(DeviceRow)) or 0
        )
        online_count = (
            self._session.scalar(
                select(func.count())
                .select_from(DeviceRow)
                .where(DeviceRow.status == "online")
            )
            or 0
        )
        offline_count = (
            self._session.scalar(
                select(func.count())
                .select_from(DeviceRow)
                .where(DeviceRow.status == "offline")
            )
            or 0
        )

        grouped_types = self._session.execute(
            select(DeviceRow.device_type, DeviceRow.status, func.count())
            .where(
                and_(
                    or_(DeviceRow.status == "online", DeviceRow.status == "offline"),
                    or_(
                        DeviceRow.device_type == "router",
                        DeviceRow.device_type == "switch",
                        DeviceRow.device_type == "server",
                    ),
                )
            )
            .group_by(DeviceRow.device_type, DeviceRow.status)
            .order_by(DeviceRow.device_type, DeviceRow.status)
        ).all()
        type_status_counts = {
            (device_type, device_status): count
            for device_type, device_status, count in grouped_types
        }
        device_type_counts = [
            DeviceTypeAnalytics(
                device_type=device_type,
                online_count=type_status_counts.get((device_type, "online"), 0),
                offline_count=type_status_counts.get((device_type, "offline"), 0),
            )
            for device_type in ("router", "switch", "server")
        ]

        alert_counts = self._session.execute(
            select(
                DeviceRow.device_id,
                DeviceRow.name,
                func.count(AlertRow.id).label("alert_count"),
            )
            .select_from(DeviceRow)
            .outerjoin(AlertRow, AlertRow.device_id == DeviceRow.device_id)
            .group_by(DeviceRow.device_id, DeviceRow.name)
            .order_by(DeviceRow.device_id)
        ).all()
        repeated_alerts = self._session.execute(
            select(
                DeviceRow.device_id,
                DeviceRow.name,
                func.count(AlertRow.id).label("alert_count"),
            )
            .join(AlertRow, AlertRow.device_id == DeviceRow.device_id)
            .group_by(DeviceRow.device_id, DeviceRow.name)
            .having(func.count(AlertRow.id) > 1)
            .order_by(func.count(AlertRow.id).desc(), DeviceRow.device_id)
        ).all()

        ranked_alerts = select(
            AlertRow.id.label("alert_id"),
            func.row_number()
            .over(
                partition_by=AlertRow.device_id,
                order_by=(AlertRow.timestamp.desc(), AlertRow.id.desc()),
            )
            .label("alert_rank"),
        ).subquery()
        latest_alert_rows = self._session.execute(
            select(
                AlertRow.id,
                AlertRow.device_id,
                DeviceRow.name,
                AlertRow.message,
                AlertRow.timestamp,
            )
            .join(ranked_alerts, ranked_alerts.c.alert_id == AlertRow.id)
            .join(DeviceRow, DeviceRow.device_id == AlertRow.device_id)
            .where(ranked_alerts.c.alert_rank == 1)
            .order_by(AlertRow.timestamp.desc(), AlertRow.id.desc())
            .limit(10)
        ).all()

        def alert_count_row(row) -> DeviceAlertCount:
            return DeviceAlertCount(
                device_id=row.device_id,
                device_name=row.name,
                alert_count=row.alert_count,
            )

        return DeviceAnalytics(
            total_devices=total_devices,
            online_count=online_count,
            offline_count=offline_count,
            device_type_counts=device_type_counts,
            total_alerts=self._session.scalar(
                select(func.count()).select_from(AlertRow)
            )
            or 0,
            alert_counts_per_device=[alert_count_row(row) for row in alert_counts],
            repeated_alert_devices=[alert_count_row(row) for row in repeated_alerts],
            latest_alerts=[
                LatestAlert(
                    alert_id=row.id,
                    device_id=row.device_id,
                    device_name=row.name,
                    message=row.message,
                    timestamp=row.timestamp.replace(tzinfo=UTC)
                    if row.timestamp.tzinfo is None
                    else row.timestamp,
                )
                for row in latest_alert_rows
            ],
        )
