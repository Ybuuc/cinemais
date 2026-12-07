"""Regression tests for defects found during practical work no. 7 (debugging)."""

import ast
from html.parser import HTMLParser
from pathlib import Path

from .conftest import login

ROOT = Path(__file__).resolve().parents[1]


class FormFields(HTMLParser):
    def __init__(self):
        super().__init__()
        self.fields = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in ("input", "select", "textarea") and attrs.get("name"):
            self.fields.append(attrs["name"])


def rendered_fields(client, path):
    parser = FormFields()
    parser.feed(client.get(path).get_data(as_text=True))
    return parser.fields


def test_dbg01_register_form_has_username_field(client):
    assert "username" in rendered_fields(client, "/register")


def test_dbg01_register_through_rendered_form_and_login(client):
    fields = rendered_fields(client, "/register")
    values = {
        "username": "oraz_d",
        "full_name": "Ораз Димаш",
        "password": "Passw0rdX1",
        "password_confirm": "Passw0rdX1",
    }
    data = {name: values[name] for name in fields if name in values}
    assert set(data) == set(values), "form must render every field the server requires"
    assert client.post("/register", data=data).status_code == 302
    page = login(client, "oraz_d", "Passw0rdX1").get_data(as_text=True)
    assert "Қош келдіңіз" in page


def test_dbg01_register_keeps_username_after_error(client):
    response = client.post(
        "/register",
        data={
            "username": "oraz_d",
            "full_name": "Ораз",
            "password": "Passw0rdX1",
            "password_confirm": "Passw0rdX1",
        },
    )
    assert response.status_code == 422
    assert 'value="oraz_d"' in response.get_data(as_text=True)


def test_dbg02_login_returns_to_requested_page(client):
    redirect = client.get("/tickets")
    assert redirect.headers["Location"] == "/login?next=/tickets"
    response = client.post("/login?next=/tickets", data={"username": "user", "password": "user123"})
    assert response.status_code == 302 and response.headers["Location"] == "/tickets"


def test_dbg02_login_rejects_external_next(client):
    for bad in ("//evil.example", "https://evil.example", "/\\evil.example", "evil", "/a\nb"):
        client.get("/")
        response = client.post(
            "/login", query_string={"next": bad}, data={"username": "user", "password": "user123"}
        )
        assert response.headers["Location"] == "/", bad
        client.post("/logout")


def test_dbg02_post_to_protected_route_does_not_add_next(client):
    response = client.post("/showtimes/1/book/1")
    assert response.status_code == 302
    assert response.headers["Location"] == "/login"


def test_dbg02_safe_next_url_unit():
    from app import safe_next_url

    assert safe_next_url("/tickets?x=1") == "/tickets?x=1"
    assert safe_next_url(None) is None and safe_next_url("") is None
    assert safe_next_url("//x") is None and safe_next_url("http://x") is None


def test_dbg03_wrong_method_uses_custom_error_page(client):
    login(client)
    response = client.get("/logout")
    body = response.get_data(as_text=True)
    assert response.status_code == 405
    assert "CINEMA IS" in body and "Басты бетке" in body


def test_dbg04_payment_page_html_is_well_formed(client, booking):
    html = client.get(f"/tickets/{booking}/pay").get_data(as_text=True)
    assert '}}"' not in html
    body = html.split("<script>")[0]
    assert body.count("<div") == body.count("</div>")


def test_dbg05_no_unreachable_statements_in_app():
    tree = ast.parse((ROOT / "app.py").read_text(encoding="utf-8"))
    for func in ast.walk(tree):
        if isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for stmt in func.body[:-1]:
                assert not isinstance(stmt, (ast.Return, ast.Raise)), (
                    f"unreachable code after line {stmt.lineno} in {func.name}()"
                )
