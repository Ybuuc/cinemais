"""Regression tests for defects found during practical work no. 8 (static analysis, code review)."""

import sqlite3

import pytest

from app import LoginThrottle, create_app
from tests.conftest import FormClient, login


def _rows(app, sql, params=()):
    with app.app_context():
        return [dict(row) for row in app.get_db().execute(sql, params)]


def _make_app(tmp_path, **config):
    settings = {"TESTING": True, "DATABASE": str(tmp_path / "x.db"), "SECRET_KEY": "test"}
    settings.update(config)
    application = create_app(settings)
    application.test_client_class = FormClient
    return application


# CR-01: demo accounts with public passwords are off by default (secure by default)
def test_cr01_demo_accounts_disabled_by_default(tmp_path):
    application = _make_app(tmp_path)
    assert _rows(application, "SELECT username FROM users") == []
    page = application.test_client().get("/login").get_data(as_text=True)
    assert "user123" not in page


def test_cr01_demo_accounts_can_be_enabled_explicitly(tmp_path):
    application = _make_app(tmp_path, SEED_DEMO_ACCOUNTS=True)
    assert len(_rows(application, "SELECT username FROM users")) == 4
    assert "user123" in application.test_client().get("/login").get_data(as_text=True)


def test_cr01_bootstrap_admin_from_config(tmp_path):
    application = _make_app(
        tmp_path, SEED_DEMO_ACCOUNTS=False, BOOTSTRAP_ADMIN_PASSWORD="Str0ngPass99"
    )
    users = _rows(application, "SELECT username,role FROM users")
    assert users == [{"username": "admin", "role": "admin"}]
    client = application.test_client()
    assert "Қош келдіңіз" in login(client, "admin", "Str0ngPass99").get_data(as_text=True)


def test_cr01_weak_bootstrap_password_is_rejected(tmp_path):
    with pytest.raises(Exception, match="Құпиясөз"):
        _make_app(tmp_path, SEED_DEMO_ACCOUNTS=False, BOOTSTRAP_ADMIN_PASSWORD="weak")


# CR-04: brute-force protection
def test_cr04_login_is_throttled_after_repeated_failures(client):
    for _ in range(5):
        assert login(client, "user", "wrong-pass-1").status_code == 200
    response = client.post("/login", data={"username": "user", "password": "user123"})
    assert response.status_code == 429
    assert int(response.headers["Retry-After"]) > 0


def test_cr04_throttle_is_per_username(client):
    for _ in range(5):
        login(client, "user", "wrong-pass-1")
    assert "Қош келдіңіз" in login(client, "manager", "manager123").get_data(as_text=True)


def test_cr04_success_resets_counter(client):
    for _ in range(4):
        login(client, "user", "wrong-pass-1")
    assert "Қош келдіңіз" in login(client).get_data(as_text=True)
    client.post("/logout")
    for _ in range(4):
        login(client, "user", "wrong-pass-1")
    assert client.post("/login", data={"username": "user", "password": "x1"}).status_code == 200


def test_cr04_throttle_window_expires(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr("app.time.monotonic", lambda: clock[0])
    throttle = LoginThrottle(max_failures=2, window_seconds=60)
    key = ("127.0.0.1", "user")
    throttle.register_failure(key)
    throttle.register_failure(key)
    assert throttle.retry_after(key) == 60
    clock[0] += 61
    assert throttle.retry_after(key) == 0


# CR-09: failed logins are audited, unknown and known users behave the same
def test_cr09_failed_login_is_audited(client, app):
    login(client, "user", "wrong-pass-1")
    login(client, "ghost", "wrong-pass-1")
    actions = _rows(app, "SELECT action,details FROM audit_log WHERE action='LOGIN_FAILED'")
    assert [row["details"] for row in actions] == ["username=user", "username=ghost"]


def test_cr09_same_message_for_unknown_and_known_user(client):
    known = login(client, "user", "wrong-pass-1").get_data(as_text=True)
    unknown = login(client, "ghost", "wrong-pass-1").get_data(as_text=True)
    assert "Логин немесе құпиясөз қате." in known and "Логин немесе құпиясөз қате." in unknown


# CR-05: security headers and cookie flags
def test_cr05_security_headers(client):
    headers = client.get("/").headers
    assert "script-src 'self'" in headers["Content-Security-Policy"]
    assert "frame-ancestors 'none'" in headers["Content-Security-Policy"]
    assert headers["Referrer-Policy"] == "same-origin"
    assert "Strict-Transport-Security" not in headers


def test_cr05_secure_cookie_and_hsts_when_enabled(tmp_path):
    application = _make_app(tmp_path, SESSION_COOKIE_SECURE=True)
    response = application.test_client().get("/")
    assert "max-age" in response.headers["Strict-Transport-Security"]
    assert "Secure" in response.headers["Set-Cookie"]


def test_cr05_payment_page_has_no_inline_script(client, booking):
    html = client.get(f"/tickets/{booking}/pay").get_data(as_text=True)
    assert "<script>" not in html and "payment.js" in html
    assert client.get("/static/payment.js").status_code == 200


# CR-06: bookings without payment are limited
def test_cr06_booking_quota(app, client):
    login(client)
    with app.app_context():
        db = app.get_db()
        show = db.execute("SELECT id,hall FROM showtimes ORDER BY id LIMIT 1").fetchone()
        seats = [
            r[0]
            for r in db.execute("SELECT id FROM seats WHERE hall=? ORDER BY id", (show["hall"],))
        ]
    limit = app.config["MAX_BOOKED_TICKETS"]
    for seat in seats[:limit]:
        assert client.post(f"/showtimes/{show['id']}/book/{seat}").status_code == 302
    response = client.post(f"/showtimes/{show['id']}/book/{seats[limit]}")
    assert response.status_code == 409
    assert _rows(app, "SELECT COUNT(*) AS n FROM tickets")[0]["n"] == limit


# CR-07: report day boundary uses the configured offset
def test_cr07_report_offset_is_configurable(tmp_path):
    application = _make_app(tmp_path, REPORT_UTC_OFFSET_HOURS=0, SEED_DEMO_ACCOUNTS=True)
    with application.app_context():
        db = application.get_db()
        db.execute("INSERT INTO users(username,password_hash,full_name) VALUES('u','x','Ab Cd')")
        db.execute(
            "INSERT INTO tickets(showtime_id,seat_id,user_id,customer_name,status) "
            "VALUES(1,1,1,'Ab Cd','SOLD')"
        )
        db.execute(
            "INSERT INTO payments(ticket_id,user_id,amount,status,created_at) "
            "VALUES(1,1,100,'CASH','2030-01-01 22:00:00')"
        )
        db.commit()
    client = application.test_client()
    login(client, "manager", "manager123")
    assert "2030-01-01" in client.get("/reports").get_data(as_text=True)
    application.config["REPORT_UTC_OFFSET_HOURS"] = 5
    assert "2030-01-02" in client.get("/reports").get_data(as_text=True)


# CR-11: public API used by tests/tools stays typed and available
def test_cr11_get_db_is_a_real_method(app):
    with app.app_context():
        assert isinstance(app.get_db(), sqlite3.Connection)
