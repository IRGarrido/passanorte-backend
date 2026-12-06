"""Reenvia uma entrega de homologação sem alterar o registro original."""

import argparse

from sqlalchemy import select

from services.notifications.app.core.provider import cipher, configured_provider
from services.notifications.app.models.notification import Notification
from services.notifications.app.models.push import Device, PushDelivery
from shared.db import service_session_factory


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("notification_id")
    args = parser.parse_args()

    with service_session_factory()() as db:
        notification = db.get(Notification, args.notification_id)
        if notification is None or notification.read_at is not None:
            raise SystemExit("O aviso precisa existir e estar não lido.")
        deliveries = db.scalars(select(PushDelivery).where(
            PushDelivery.notification_id == notification.id,
            PushDelivery.status == "sent",
        )).all()
        if len(deliveries) != 1:
            raise SystemExit("O teste exige exatamente uma entrega original confirmada.")
        delivery = deliveries[0]
        device = db.get(Device, delivery.device_id)
        if not device or not device.active or device.user_id != delivery.user_id:
            raise SystemExit("O dispositivo original não está vinculado à conta.")
        provider = configured_provider()
        if provider is None:
            raise SystemExit("O FCM está desativado.")

        print("ID original do Firebase:", delivery.provider_message_id)
        result = provider.send(cipher().decrypt(device.token_encrypted.encode()).decode(), notification)
        print("Reenvio:", result.status, result.message_id or result.error)
        if result.status != "sent":
            raise SystemExit(1)


if __name__ == "__main__":
    main()
