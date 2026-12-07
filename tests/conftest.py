import shutil
import sys
from pathlib import Path

import pytest
from flask.testing import FlaskClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import create_app

TEST_CONFIG = {"TESTING": True, "SECRET_KEY": "test", "SEED_DEMO_ACCOUNTS": True}


class FormClient(FlaskClient):
    """Real CSRF from a rendered page; raw open() is used for missing-token tests."""

    def post(self, path, *args, **kwargs):
        data = dict(kwargs.pop("data", {}) or {})
        with self.session_transaction() as state:
            token = state.get("csrf_token")
        if not token:
            self.get("/").get_data(as_text=True)
            with self.session_transaction() as state:
                token = state["csrf_token"]
        data.setdefault("_csrf", token)
        return super().post(path, *args, data=data, **kwargs)


@pytest.fixture(scope="session")
def seed_db(tmp_path_factory):
    path = tmp_path_factory.mktemp("seed") / "cinema.db"
    create_app(TEST_CONFIG | {"DATABASE": str(path)})
    return path


@pytest.fixture()
def app(tmp_path, seed_db):
    path = tmp_path / "test.db"
    shutil.copyfile(seed_db, path)
    application = create_app(TEST_CONFIG | {"DATABASE": str(path)})
    application.test_client_class = FormClient
    return application


@pytest.fixture()
def client(app):
    return app.test_client()


def login(client, username="user", password="user123"):
    return client.post(
        "/login", data={"username": username, "password": password}, follow_redirects=True
    )


@pytest.fixture()
def booking(client, app):
    login(client)
    with app.app_context():
        db = app.get_db()
        show = db.execute("SELECT id,hall FROM showtimes ORDER BY id LIMIT 1").fetchone()
        seat = db.execute(
            "SELECT id FROM seats WHERE hall=? ORDER BY id LIMIT 1", (show["hall"],)
        ).fetchone()
    response = client.post(f"/showtimes/{show['id']}/book/{seat['id']}")
    assert response.status_code == 302
    with app.app_context():
        return app.get_db().execute("SELECT id FROM tickets").fetchone()[0]


@pytest.fixture()
def card(app):
    return dict(
        cardholder="TEST USER",
        card_number="4242424242424242",
        expiry=app.config["DEMO_EXPIRY"],
        cvv="123",
    )
