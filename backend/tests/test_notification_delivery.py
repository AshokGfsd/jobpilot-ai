from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from app.db import Base
from app.models import User
from app import models, operations, memory
from app.services import notify
from app.notification_delivery import dispatch
from app.operations import NotificationDelivery


def test_opt_in_delivery_and_no_blind_retry(tmp_path, monkeypatch):
    monkeypatch.setenv("JOBPILOT_NOTIFY_EMAIL", "1")
    monkeypatch.setenv("JOBPILOT_NOTIFY_TELEGRAM", "1")
    engine = create_engine("sqlite:///" + str(tmp_path / "delivery.db"))
    Base.metadata.create_all(engine)
    sessions = sessionmaker(engine, expire_on_commit=False)
    with sessions.begin() as db:
        user = User(name="fixture", password_hash="fixture")
        db.add(user)
        db.flush()
        notify(db, user.id, "test", "Private data never goes to sender")
    calls = []
    def sender(channel):
        calls.append(channel)
        if channel == "telegram":
            raise RuntimeError("Ambiguous delivery")
    assert dispatch(sessions, sender=sender) == 1
    assert dispatch(sessions, sender=sender) == 0
    assert calls == ["email", "telegram"]
    with sessions() as db:
        assert {row.channel: row.state for row in db.scalars(select(NotificationDelivery))} == {
            "email": "sent", "telegram": "unverified"}
    engine.dispose()
