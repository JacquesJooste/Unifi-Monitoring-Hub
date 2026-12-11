from app.config import Settings
from app.db import database_url


def test_postgres_url_escapes_special_password_characters():
    url = database_url(Settings(database_url="", postgres_host="postgres", postgres_password="p@ss#w/rd%"))
    assert url.host == "postgres" and url.password == "p@ss#w/rd%" and url.database == "hub"
    assert url.drivername == "postgresql+psycopg"


def test_explicit_url_wins_and_sqlite_is_default():
    assert database_url(Settings(database_url="sqlite:///x.db", postgres_host="pg")).database == "x.db"
    assert database_url(Settings(database_url="", postgres_host="")).get_backend_name() == "sqlite"
