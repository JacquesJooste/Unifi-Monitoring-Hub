from unittest.mock import Mock

import pytest
from sqlalchemy.engine import make_url
from sqlalchemy.exc import OperationalError

from app import db
from app.config import Settings
from app.db import database_url


def test_postgres_url_escapes_special_password_characters():
    url = database_url(Settings(database_url="", postgres_host="postgres", postgres_password="p@ss#w/rd%"))
    assert url.host == "postgres" and url.password == "p@ss#w/rd%" and url.database == "hub"
    assert url.drivername == "postgresql+psycopg"


def test_explicit_url_wins_and_sqlite_is_default():
    assert database_url(Settings(database_url="sqlite:///x.db", postgres_host="pg")).database == "x.db"
    assert database_url(Settings(database_url="", postgres_host="")).get_backend_name() == "sqlite"


def test_postgres_engine_sets_connection_timeout(monkeypatch):
    create_engine = Mock()
    monkeypatch.setattr(db, "create_engine", create_engine)
    db._make_engine(make_url("postgresql+psycopg://postgres/hub?connect_timeout=0"))
    assert create_engine.call_args.kwargs["connect_args"] == {"connect_timeout": 2}

    db._make_engine(make_url("sqlite:///hub.db"))
    assert create_engine.call_args.kwargs["connect_args"] == {"check_same_thread": False}


def test_retry_stops_at_deadline(monkeypatch):
    engine = Mock()
    engine.connect.side_effect = OperationalError("connect", {}, Exception("connection timed out"))
    monkeypatch.setattr(db, "engine", engine)
    monkeypatch.setattr(db.time, "monotonic", Mock(side_effect=[0, 1, 3, 59]))
    sleep = Mock()
    monkeypatch.setattr(db.time, "sleep", sleep)

    with pytest.raises(RuntimeError, match="after 2 attempts: connection timed out"):
        db.wait_for_db(attempts=30)
    assert engine.connect.call_count == 2
    sleep.assert_called_once_with(2.0)


def test_retry_stops_if_sleep_passes_deadline(monkeypatch):
    engine = Mock()
    engine.connect.side_effect = OperationalError("connect", {}, Exception("connection timed out"))
    monkeypatch.setattr(db, "engine", engine)
    monkeypatch.setattr(db.time, "monotonic", Mock(side_effect=[0, 1, 61]))
    monkeypatch.setattr(db.time, "sleep", Mock())

    with pytest.raises(RuntimeError, match="after 1 attempts: connection timed out"):
        db.wait_for_db(attempts=30)
    assert engine.connect.call_count == 1


def test_retry_preserves_password_error(monkeypatch):
    engine = Mock()
    engine.connect.side_effect = OperationalError("connect", {}, Exception("password authentication failed"))
    monkeypatch.setattr(db, "engine", engine)

    with pytest.raises(RuntimeError, match="database rejected the password"):
        db.wait_for_db(attempts=2)
    assert engine.connect.call_count == 1
