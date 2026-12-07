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


def payment_data(card, **overrides):
    """Свежие данные с действующим сроком, без фиксированных реквизитов."""
    data = dict(card)

    data.update(
        {
            "card_number": "4000 0000 1111 2222",
            "cardholder": "Ораз Димаш",
            "expiry": f"12/{(date.today().year + 2) % 100:02d}",
            "cvv": "527",
        }
    )

    data.update(overrides)
    return data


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
        ("full_name", "Aты Тегі"),  # Смешение алфавитов.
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
    users_before = len(rows(app, "SELECT id FROM users"))

    data = registration(**{field: value})

    if field == "password":
        data["password_confirm"] = value

    response = client.post("/register", data=data)

    assert response.status_code == 422
    assert len(rows(app, "SELECT id FROM users")) == users_before

    assert (
        rows(
            app,
            "SELECT * FROM audit_log WHERE action = 'REGISTER'",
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
        "SELECT * FROM users WHERE username = ?",
        ("new_user",),
    )[0]

    assert user["full_name"] == name
    assert user["role"] == "viewer"
    assert user["password_hash"] != "Secure123!"

    assert check_password_hash(
        user["password_hash"],
        "Secure123!",
    )


@pytest.mark.parametrize(
    "value",
    [
        "abc",
        "a" + "1" * 29,
    ],
)
def test_username_boundaries(client, value):
    response = client.post(
        "/register",
        data=registration(username=value),
    )

    assert response.status_code == 302


@pytest.mark.parametrize(
    "value",
    [
        "Abcdefg1",
        "A" + "1" * 63,
    ],
)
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
    # USER совпадает с существующим user без учёта регистра.
    response = client.post(
        "/register",
        data=registration(username="USER"),
    )

    assert response.status_code == 409

    # Переданный клиентом role=admin должен игнорироваться.
    response = client.post(
        "/register",
        data=registration(role="admin"),
    )

    assert response.status_code == 302

    user = rows(
        app,
        "SELECT role FROM users WHERE username = ?",
        ("new_user",),
    )[0]

    assert user["role"] == "viewer"


def test_full_name_max_boundary(client):
    # 49 букв + пробел + 50 букв = 100 символов.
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
    users_before = len(rows(app, "SELECT id FROM users"))

    data = registration()
    data.pop(field)

    response = client.post("/register", data=data)

    assert response.status_code == 422
    assert len(rows(app, "SELECT id FROM users")) == users_before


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


@pytest.mark.parametrize(
    "field,value",
    [
        # Неверный формат номера.
        ("card_number", ""),
        ("card_number", "4242x424242424242"),
        ("card_number", "4242-4242-4242-4242"),
        ("card_number", " 4242424242424242"),
        ("card_number", "4242424242424242 "),
        ("card_number", "4242  4242 4242 4242"),
        ("card_number", "4242\t4242 4242 4242"),
        ("card_number", "４２４２４２４２４２４２４２４２"),
        ("card_number", "424242424242424"),  # 15 цифр.
        ("card_number", "42424242424242424"),  # 17 цифр.
        # Неверный формат имени владельца.
        ("cardholder", ""),
        ("cardholder", "123"),
        ("cardholder", "TEST123"),
        ("cardholder", " TEST USER"),
        ("cardholder", "TEST USER "),
        ("cardholder", "TEST  USER"),
        ("cardholder", "ТЕСТ USER"),  # Смешение алфавитов.
        ("cardholder", "TEST\nUSER"),
        # Неверный формат или истёкший срок.
        ("expiry", ""),
        ("expiry", "00/30"),
        ("expiry", "13/30"),
        ("expiry", "1/30"),
        ("expiry", "12/00"),
        ("expiry", "12/2030"),
        ("expiry", "12/３０"),
        ("expiry", " 12/30"),
        # CVV должен содержать ровно три ASCII-цифры.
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

    response = client.post(
        f"/tickets/{booking}/pay",
        data=data,
    )

    assert response.status_code == 422

    ticket = rows(
        app,
        "SELECT status FROM tickets WHERE id = ?",
        (booking,),
    )[0]

    assert ticket["status"] == "BOOKED"

    assert (
        rows(
            app,
            "SELECT * FROM payments WHERE ticket_id = ?",
            (booking,),
        )
        == []
    )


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

    response = client.post(
        f"/tickets/{booking}/pay",
        data=data,
    )

    assert response.status_code == 422

    ticket = rows(
        app,
        "SELECT status FROM tickets WHERE id = ?",
        (booking,),
    )[0]

    assert ticket["status"] == "BOOKED"

    assert (
        rows(
            app,
            "SELECT * FROM payments WHERE ticket_id = ?",
            (booking,),
        )
        == []
    )


@pytest.mark.parametrize(
    "number",
    [
        "4000 0000 1111 2222",
        "4000000011112222",
        "4242 4242 4242 4242",
        "4242424242424241",
        "4111111111111111",
        "4000 0000 0000 0002",
        "0000000000000000",
    ],
)
def test_payment_accepts_different_numbers(client, app, booking, card, number):
    # В симуляторе проверяется формат, а не существование карты.
    data = payment_data(card, card_number=number)

    response = client.post(
        f"/tickets/{booking}/pay",
        data=data,
    )

    assert response.status_code == 302

    ticket = rows(
        app,
        "SELECT status FROM tickets WHERE id = ?",
        (booking,),
    )[0]

    assert ticket["status"] == "SOLD"

    payments = rows(
        app,
        "SELECT * FROM payments WHERE ticket_id = ?",
        (booking,),
    )

    assert len(payments) == 1
    assert payments[0]["status"] == "SUCCESS"

    normalized_number = number.replace(" ", "")
    assert payments[0]["card_last4"] == normalized_number[-4:]


@pytest.mark.parametrize(
    "name",
    [
        "Ораз Димаш",
        "DINMUKHAMMED ORAZ",
        "Анна Иванова",
        "Anne O'Neil",
        "OTHER PERSON",
    ],
)
def test_payment_accepts_different_cardholders(client, app, booking, card, name):
    data = payment_data(card, cardholder=name)

    response = client.post(
        f"/tickets/{booking}/pay",
        data=data,
    )

    assert response.status_code == 302

    payment_record = rows(
        app,
        "SELECT status FROM payments WHERE ticket_id = ?",
        (booking,),
    )[0]

    assert payment_record["status"] == "SUCCESS"


@pytest.mark.parametrize(
    "cvv",
    [
        "000",
        "001",
        "123",
        "527",
        "999",
    ],
)
def test_payment_accepts_different_cvv(client, app, booking, card, cvv):
    data = payment_data(card, cvv=cvv)

    response = client.post(
        f"/tickets/{booking}/pay",
        data=data,
    )

    assert response.status_code == 302

    payment_record = rows(
        app,
        "SELECT status FROM payments WHERE ticket_id = ?",
        (booking,),
    )[0]

    assert payment_record["status"] == "SUCCESS"


@pytest.mark.parametrize(
    "years_ahead,month",
    [
        (0, None),  # Текущий месяц ещё действителен.
        (1, 1),
        (3, 11),
    ],
)
def test_payment_accepts_different_expiry_dates(client, app, booking, card, years_ahead, month):
    today = date.today()

    selected_month = today.month if month is None else month
    selected_year = today.year + years_ahead

    expiration = f"{selected_month:02d}/{selected_year % 100:02d}"

    data = payment_data(card, expiry=expiration)

    response = client.post(
        f"/tickets/{booking}/pay",
        data=data,
    )

    assert response.status_code == 302

    payment_record = rows(
        app,
        "SELECT status FROM payments WHERE ticket_id = ?",
        (booking,),
    )[0]

    assert payment_record["status"] == "SUCCESS"


def test_payment_custom_details_and_no_secret_storage(client, app, booking, card):
    path = f"/tickets/{booking}/pay"
    data = payment_data(card)

    response = client.post(path, data=data)

    assert response.status_code == 302

    ticket = rows(
        app,
        "SELECT status FROM tickets WHERE id = ?",
        (booking,),
    )[0]

    assert ticket["status"] == "SOLD"

    payments = rows(
        app,
        "SELECT * FROM payments WHERE ticket_id = ?",
        (booking,),
    )

    assert len(payments) == 1

    payment_record = payments[0]

    assert payment_record["status"] == "SUCCESS"
    assert payment_record["card_last4"] == "2222"

    # Повторная оплата запрещена.
    assert client.post(path, data=data).status_code == 409

    # Проданный билет нельзя отменить как неоплаченную бронь.
    assert client.post(f"/tickets/{booking}/cancel").status_code == 409

    # Повторные запросы не создали дополнительный платёж.
    assert (
        len(
            rows(
                app,
                "SELECT * FROM payments WHERE ticket_id = ?",
                (booking,),
            )
        )
        == 1
    )

    with app.app_context():
        db = app.get_db()

        columns = {row[1] for row in db.execute("PRAGMA table_info(payments)")}

        dump = "\n".join(db.iterdump())

    assert "cvv" not in columns
    assert "card_number" not in columns

    # Полный номер карты не должен сохраняться.
    assert "4000000011112222" not in dump
    assert "4000 0000 1111 2222" not in dump


def test_expiry_month_boundary():
    # Карта действительна до конца указанного месяца.
    assert (
        expiry(
            "09/26",
            date(2026, 9, 30),
        )
        == "09/26"
    )

    # Предыдущий месяц уже истёк.
    with pytest.raises(ValidationError):
        expiry("08/26", date(2026, 9, 1))
