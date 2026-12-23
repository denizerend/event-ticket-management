"""Testler her çalıştırmada geçici EtkinlikDB_Test veritabanını sıfırdan kurar."""
import os
import re
import sys
from pathlib import Path

import pyodbc
import pytest

ROOT = Path(__file__).resolve().parent.parent
# Testler parçalara bölünüp aynı anda çalıştırılacaksa her parçaya ayrı sonek verin (örn. TEST_DB_SUFFIX=2).
TEST_DB = "EtkinlikDB_Test" + re.sub(r"\W", "", os.getenv("TEST_DB_SUFFIX", ""))
os.environ["DB_NAME"] = TEST_DB
os.environ["DEMO_MODE"] = "1"
os.environ.setdefault("FLASK_SECRET_KEY", "yalnizca-test")
sys.path.insert(0, str(ROOT / "app"))

import db  # noqa: E402
import main  # noqa: E402


def _drop(cursor):
    cursor.execute(
        f"IF DB_ID(N'{TEST_DB}') IS NOT NULL BEGIN "
        f"ALTER DATABASE {TEST_DB} SET SINGLE_USER WITH ROLLBACK IMMEDIATE; DROP DATABASE {TEST_DB}; END"
    )


@pytest.fixture(scope="session", autouse=True)
def database():
    pyodbc.pooling = False
    master = pyodbc.connect(
        db.get_connection_string().replace(f"DATABASE={TEST_DB}", "DATABASE=master"), autocommit=True
    )
    _drop(master.cursor())
    master.cursor().execute(f"CREATE DATABASE {TEST_DB}")
    conn = pyodbc.connect(db.get_connection_string(), autocommit=True)
    for name in ("01_schema", "02_seed_data", "03_logic", "05_ek_ozellikler", "06_yonetim_ve_bildirim",
                 "07_koltuk_tutma", "08_etkinlik_icerigi", "09_konser_duzenleri", "09_konser_duzenleri",
                 "10_salon_planlari", "10_salon_planlari",
                 "11_organizator_takip", "11_organizator_takip",
                 "12_gecmis_gosterimler", "12_gecmis_gosterimler",
                 "13_simulasyon", "13_simulasyon",
                 "14_fotograflar", "14_fotograflar",
                 "15_elazig", "15_elazig"):
        text = (ROOT / "sql" / f"{name}.sql").read_text(encoding="utf-8").replace("USE EtkinlikDB;", "")
        for batch in re.split(r"(?mi)^\s*GO\s*$", text):
            if batch.strip():
                cursor = conn.cursor()
                cursor.execute(batch)
                while cursor.nextset():
                    pass
    conn.close()
    yield
    _drop(master.cursor())
    master.close()


@pytest.fixture(autouse=True)
def clean_state():
    main._login_failures.clear()
    db.current_actor.set(None)


class Client:
    def __init__(self, user_id=None):
        self.http = main.app.test_client()
        with self.http.session_transaction() as s:
            s["csrf_token"] = "t"
            if user_id:
                s["user_id"] = user_id

    def get(self, url, **kw):
        return self.http.get(url, **kw)

    def post(self, url, **data):
        with self.http.session_transaction() as s:
            token = s.setdefault("csrf_token", "t")
        return self.http.post(url, data={"csrf_token": token, **data})

    def user_id(self):
        with self.http.session_transaction() as s:
            return s.get("user_id")

    def flash(self):
        with self.http.session_transaction() as s:
            messages = s.pop("_flashes", [])
        return " ".join(m for _, m in messages)


@pytest.fixture
def client():
    return Client


@pytest.fixture
def sql():
    def run(query, *args):
        with db.db_session() as conn:
            cursor = conn.cursor()
            cursor.execute(query, args)
            rows = cursor.fetchall() if cursor.description else []
            conn.commit()
            return rows

    return run
