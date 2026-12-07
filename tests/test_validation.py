from datetime import date

import pytest
from werkzeug.security import check_password_hash

from validators import ValidationError, expiry


def registration(**overrides):
    data = {
        "username": "new_user",
        "full_name": "Ораз Дінмұхаммед",
        "password": "Secure123!",
        "password_confirm": "Secure123!",
    }
    data.update(overrides)
    return data


def rows(app, sql, params=()):
    with app.app_context():
        return [dict(row) for row in app.get_db().execute(sql, params)]


@pytest.mark.parametrize(
    "field,value",
    [
        ("username", ""),
        ("username", "ab"),
        ("username", "x" * 31),
        ("username", " new_user"),
        ("username", "new_user "),
        ("username", "new user"),
        ("username", "user\tname"),
        ("username", "user\nname"),
        ("username", "user@name"),
        ("username", "1newuser"),
        ("username", "пользователь"),
        ("username", "usеr"),  # Кириллическая «е».
        ("username", "user\u200bname"),
        ("username", "' OR 1=1--"),
        ("full_name", ""),
        ("full_name", "А"),
        ("full_name", "1 2"),
        ("full_name", "Аты123"),
        ("full_name", " Аты"),
        ("full_name", "Аты "),
        ("full_name", "Аты  Тегі"),
        ("full_name", "Аты\tТегі"),
        ("full_name", "Аты\nТегі"),
        ("full_name", "Аты\u00a0Тегі"),
        ("full_name", "Aты Тегі"),  # Латинская A.
        ("full_name", "Аты_Тегі"),
        ("full_name", "Аты🙂"),
        ("full_name", "<script>alert(1)</script>"),
        ("full_name", "-Аты"),
        ("full_name", "Аты--Тегі"),
        ("full_name", "А" * 101),
        ("password", "short1"),
        ("password", "abcdefgh"),
        ("password", "12345678"),
        ("password", "Secure 123"),
        ("password", " Secure123"),
        ("password", "Secure123 "),
        ("password", "Құпия12345"),
        ("password", "A" * 64 + "1"),
        ("password", "Secure12\n"),
        ("password_confirm", "different1"),
    ],
)
def test_registration_rejects_invalid_fields(client, app, field, value):
    data = registration(**{field: value})

    if field == "password":
        data["password_confirm"] = value

    response = client.post("/register", data=data)

    assert response.status_code == 422
    assert len(rows(app, "SELECT id FROM users")) == 4
    assert (
        rows(
            app,
            "SELECT * FROM audit_log WHERE action='REGISTER'",
        )
        == []
    )


@pytest.mark.parametrize(
    "name",
    [
        "Ораз Дінмұхаммед",
        "Әлия Ғалымқызы",
        "Анна-Мария Иванова",
        "Anne O'Neil",
        "Li Wei",
        "Ая Әли",
    ],
)
def test_registration_accepts_names(client, app, name):
    response = client.post(
        "/register",
        data=registration(full_name=name),
    )

    assert response.status_code == 302

    user = rows(
        app,
        "SELECT * FROM users WHERE username='new_user'",
    )[0]

    assert user["full_name"] == name
    assert user["role"] == "viewer"
    assert user["password_hash"] != "Secure123!"
    assert check_password_hash(user["password_hash"], "Secure123!")


@pytest.mark.parametrize("value", ["abc", "a" + "1" * 29])
def test_username_boundaries(client, value):
    response = client.post(
        "/register",
        data=registration(username=value),
    )
    assert response.status_code == 302


@pytest.mark.parametrize("value", ["Abcdefg1", "A" + "1" * 63])
def test_password_boundaries(client, value):
    response = client.post(
        "/register",
        data=registration(
            password=value,
            password_confirm=value,
        ),
    )
    assert response.status_code == 302


def test_duplicate_login_case_and_role_injection(client, app):
    response = client.post(
        "/register",
        data=registration(username="USER"),
    )
    assert response.status_code == 409

    response = client.post(
        "/register",
        data=registration(role="admin"),
    )
    assert response.status_code == 302

    user = rows(
        app,
        "SELECT role FROM users WHERE username='new_user'",
    )[0]
    assert user["role"] == "viewer"


def payment_data(card, **overrides):
    """Допустимые реквизиты без привязки к TEST USER и CVV 123."""
    data = dict(card)
    data.update(
        card_number="4000 0000 1111 2222",
        cardholder="Ораз Димаш",
        expiry=f"12/{(date.today().year + 2) % 100:02d}",
        cvv="527",
    )
    data.update(overrides)
    return data


def assert_unpaid(app, booking):
    assert rows(
        app,
        "SELECT status FROM tickets WHERE id=?",
        (booking,),
    ) == [{"status": "BOOKED"}]

    assert (
        rows(
            app,
            "SELECT * FROM payments WHERE ticket_id=?",
            (booking,),
        )
        == []
    )


def assert_paid(app, booking, number):
    assert rows(
        app,
        "SELECT status FROM tickets WHERE id=?",
        (booking,),
    ) == [{"status": "SOLD"}]

    payments = rows(
        app,
        "SELECT * FROM payments WHERE ticket_id=?",
        (booking,),
    )

    assert len(payments) == 1
    assert payments[0]["status"] == "SUCCESS"
    assert payments[0]["card_last4"] == number.replace(" ", "")[-4:]


@pytest.mark.parametrize(
    "field,value",
    [
        ("card_number", ""),
        ("card_number", "4242x424242424242"),
        ("card_number", "4242-4242-4242-4242"),
        ("card_number", " 4242424242424242"),
        ("card_number", "4242424242424242 "),
        ("card_number", "4242  4242 4242 4242"),
        ("card_number", "4242\t4242 4242 4242"),
        ("card_number", "４２４２４２４２４２４２４２４２"),
        ("card_number", "424242424242424"),
        ("card_number", "42424242424242424"),
        ("cardholder", ""),
        ("cardholder", "123"),
        ("cardholder", "TEST123"),
        ("cardholder", " TEST USER"),
        ("cardholder", "TEST USER "),
        ("cardholder", "TEST  USER"),
        ("cardholder", "ТЕСТ USER"),
        ("cardholder", "TEST\nUSER"),
        ("expiry", ""),
        ("expiry", "00/30"),
        ("expiry", "13/30"),
        ("expiry", "1/30"),
        ("expiry", "12/00"),
        ("expiry", "12/2030"),
        ("expiry", "12/３０"),
        ("expiry", " 12/30"),
        ("cvv", ""),
        ("cvv", "12"),
        ("cvv", "1234"),
        ("cvv", "abc"),
        ("cvv", "１２３"),
        ("cvv", " 123"),
        ("cvv", "123 "),
    ],
)
def test_payment_rejects_invalid_fields(client, app, booking, card, field, value):
    data = payment_data(card, **{field: value})
    response = client.post(f"/tickets/{booking}/pay", data=data)

    assert response.status_code == 422
    assert_unpaid(app, booking)

    if value:
        body = response.get_data(as_text=True)
        assert 'value="' + value + '"' not in body


@pytest.mark.parametrize(
    "field",
    [
        "card_number",
        "cardholder",
        "expiry",
        "cvv",
    ],
)
def test_payment_missing_field(client, app, booking, card, field):
    data = payment_data(card)
    data.pop(field)

    response = client.post(f"/tickets/{booking}/pay", data=data)

    assert response.status_code == 422
    assert_unpaid(app, booking)


@pytest.mark.parametrize(
    "field,value",
    [
        ("card_number", "4000 0000 1111 2222"),
        ("card_number", "4000000011112222"),
        ("card_number", "4242 4242 4242 4242"),
        ("card_number", "4242424242424241"),
        ("card_number", "4111111111111111"),
        ("card_number", "4000 0000 0000 0002"),
        ("card_number", "0000000000000000"),
        ("cardholder", "OTHER PERSON"),
        ("cardholder", "test user"),
        ("cardholder", "Ораз Димаш"),
        ("cardholder", "Анна-Мария Иванова"),
        ("cardholder", "Anne O'Neil"),
        ("expiry", "12/99"),
        ("cvv", "000"),
        ("cvv", "001"),
        ("cvv", "123"),
        ("cvv", "999"),
    ],
)
def test_payment_accepts_custom_details(client, app, booking, card, field, value):
    data = payment_data(card, **{field: value})
    response = client.post(f"/tickets/{booking}/pay", data=data)

    assert response.status_code == 302
    assert_paid(app, booking, data["card_number"])


@pytest.mark.parametrize("years_ahead", [0, 1, 3])
def test_payment_accepts_unexpired_dates(client, app, booking, card, years_ahead):
    today = date.today()
    value = f"{today.month:02d}/{(today.year + years_ahead) % 100:02d}"
    data = payment_data(card, expiry=value)

    response = client.post(f"/tickets/{booking}/pay", data=data)

    assert response.status_code == 302
    assert_paid(app, booking, data["card_number"])


def test_payment_correction_retry_and_no_secret_storage(client, app, booking, card):
    path = f"/tickets/{booking}/pay"

    # Ошибка реквизитов: билет остаётся забронированным.
    data = payment_data(card, cvv="12")
    assert client.post(path, data=data).status_code == 422
    assert_unpaid(app, booking)

    # Исправление ошибки позволяет оплатить ту же бронь.
    data["cvv"] = "527"
    assert client.post(path, data=data).status_code == 302
    assert_paid(app, booking, data["card_number"])

    payment_before = rows(
        app,
        "SELECT * FROM payments WHERE ticket_id=?",
        (booking,),
    )

    # Повторная оплата и отмена проданного билета запрещены.
    assert client.post(path, data=data).status_code == 409
    assert client.post(f"/tickets/{booking}/cancel").status_code == 409

    assert_paid(app, booking, data["card_number"])

    assert (
        rows(
            app,
            "SELECT * FROM payments WHERE ticket_id=?",
            (booking,),
        )
        == payment_before
    )

    # Полный номер карты не должен попадать в базу.
    with app.app_context():
        db = app.get_db()
        columns = {row[1].lower() for row in db.execute("PRAGMA table_info(payments)")}

        assert "cvv" not in columns
        assert "card_number" not in columns

        dump = "\n".join(db.iterdump())

    assert data["card_number"] not in dump
    assert data["card_number"].replace(" ", "") not in dump


def test_expiry_month_boundary():
    assert expiry("09/26", date(2026, 9, 30)) == "09/26"

    with pytest.raises(ValidationError):
        expiry("08/26", date(2026, 9, 1))


def test_full_name_max_boundary(client):
    name = "А" * 49 + " " + "А" * 50

    response = client.post(
        "/register",
        data=registration(full_name=name),
    )
    assert response.status_code == 302


@pytest.mark.parametrize(
    "field",
    [
        "username",
        "full_name",
        "password",
        "password_confirm",
    ],
)
def test_registration_missing_fields(client, app, field):
    data = registration()
    data.pop(field)

    response = client.post("/register", data=data)

    assert response.status_code == 422
    assert len(rows(app, "SELECT id FROM users")) == 4


@pytest.mark.parametrize(
    "name",
    [
        "ОразДимаш",
        "Димаш",
        "Ораз  Димаш",
        " Ораз Димаш",
        "Ораз Димаш ",
        "Ораз Д",
    ],
)
def test_full_name_requires_words(client, name):
    response = client.post(
        "/register",
        data=registration(full_name=name),
    )
    assert response.status_code == 422
