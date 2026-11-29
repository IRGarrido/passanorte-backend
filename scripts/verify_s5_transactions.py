"""Run inside the Benefits container with its runtime credential; use synthetic records."""
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from unittest.mock import patch
from uuid import uuid4

from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError

from services.benefits.app.api.rewards import balance
from services.benefits.app.models import Coupon, LedgerEntry, Partner, PartnerAuditLog, Redemption
from services.benefits.app.models.ledger import Wallet
from services.benefits.app.use_cases.coupons import redeem
from shared import messaging
from shared.db import service_session_factory
from shared.delivery import outbox_table
from shared.errors import ApiError
from shared.settings import secret


def main() -> None:
    messaging.configure(secret("RABBITMQ_URL"), "benefits")
    factory = service_session_factory()
    marker = str(uuid4())
    with factory.begin() as db:
        partner = Partner(name="S5 transaction probe", cnpj=uuid4().hex[:14], contact="synthetic")
        db.add(partner)
        db.flush()
        coupon = Coupon(partner_id=partner.id, title="S5 rollback", benefit="Test", conditions="Test",
                        cost=1, availability=1)
        db.add_all([coupon, Wallet(tourist_id=marker), LedgerEntry(
            id=str(uuid4()), tourist_id=marker, amount=1, source_type="s5_probe", source_id=marker,
            occurred_at=datetime.now(UTC),
        )])
        db.flush()
        coupon_id = coupon.id

    def failed_outbox(*args):
        raise RuntimeError("simulated failure before commit")

    try:
        with factory.begin() as db, patch("services.benefits.app.use_cases.coupons.enqueue", failed_outbox):
            redeem(db, marker, coupon_id, "rollback")
    except RuntimeError:
        pass
    else:
        raise AssertionError("Failure injection was not reached")
    with factory.begin() as db:
        assert balance(db, marker) == 1
        assert db.get(Coupon, coupon_id).availability == 1
        assert db.scalar(select(func.count()).select_from(Redemption).where(Redemption.tourist_id == marker)) == 0
        assert db.scalar(select(func.count()).select_from(PartnerAuditLog)
                         .where(PartnerAuditLog.actor_id == marker)) == 0
        issue, created = redeem(db, marker, coupon_id, "committed")
        assert created
        issue_id = issue.id
        # Visible together before commit; no relay can consume these rows yet.
        outbox = outbox_table("benefits")
        envelopes = db.scalars(select(outbox.c.envelope)).all()
        own = [e for e in envelopes if e["payload"].get("redemption_id") == issue_id]
        assert sorted(e["event_type"] for e in own) == ["coupon.redeemed", "guarana.debited"]
    with factory.begin() as db:
        repeated, created = redeem(db, marker, coupon_id, "committed")
        assert not created and repeated.id == issue_id and balance(db, marker) == 0
        assert db.scalar(select(func.count()).select_from(LedgerEntry)
                         .where(LedgerEntry.source_id == issue_id)) == 1

    def retry(_):
        with factory.begin() as db:
            prior, created = redeem(db, marker, coupon_id, "committed")
            return prior.id, created

    with ThreadPoolExecutor(max_workers=20) as pool:
        assert list(pool.map(retry, range(20))) == [(issue_id, False)] * 20

    # Different coupons compete for the same last guarana: wallet locking must serialize both.
    with factory.begin() as db:
        db.add(LedgerEntry(id=str(uuid4()), tourist_id=marker, amount=1, source_type="s5_probe",
                           source_id=str(uuid4()), occurred_at=datetime.now(UTC)))
        original = db.get(Coupon, coupon_id)
        competitors = [Coupon(partner_id=original.partner_id, title="Wallet race", benefit="Test",
                              conditions="Test", cost=1, availability=1) for _ in range(2)]
        db.add_all(competitors)
        db.flush()
        ids = [coupon.id for coupon in competitors]

    def compete(target):
        try:
            with factory.begin() as db:
                redeem(db, marker, target, target)
            return "created"
        except ApiError as exc:
            return exc.code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(compete, ids)) == ["created", "insufficient_balance"]
    with factory.begin() as db:
        assert balance(db, marker) == 0
        assert sum(db.get(Coupon, target).availability for target in ids) == 1
    for sql in (
        "UPDATE benefits.ledger SET amount = amount WHERE false",
        "DELETE FROM benefits.audit_logs WHERE false",
        "SELECT * FROM auth.users LIMIT 0",
    ):
        try:
            with factory.begin() as db:
                db.execute(text(sql))
        except DBAPIError as exc:
            assert getattr(exc.orig, "sqlstate", None) == "42501"
        else:
            raise AssertionError("Runtime privilege unexpectedly granted")
    print("S5 PostgreSQL rollback, transactional outbox, retry, ledger/audit immutability and isolation passed.")


if __name__ == "__main__":
    main()
