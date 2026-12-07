from .conftest import login


def test_index_is_public(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "CINEMA" in response.get_data(as_text=True)


def test_login_success_and_failure(client):
    assert "Қош келдіңіз" in login(client).get_data(as_text=True)
    client.post("/logout", follow_redirects=True)
    response = login(client, password="wrong")
    assert "Логин немесе құпиясөз қате" in response.get_data(as_text=True)


def test_viewer_can_book_and_cancel(client, app):
    login(client)
    with app.app_context():
        db = app.get_db()
        showtime = db.execute("SELECT id,hall FROM showtimes LIMIT 1").fetchone()
        seat = db.execute(
            "SELECT id FROM seats WHERE hall=? LIMIT 1", (showtime["hall"],)
        ).fetchone()
    response = client.post(f"/showtimes/{showtime['id']}/book/{seat['id']}", follow_redirects=True)
    assert "сәтті брондалды" in response.get_data(as_text=True)
    with app.app_context():
        ticket_id = app.get_db().execute("SELECT id FROM tickets LIMIT 1").fetchone()[0]
    response = client.post(f"/tickets/{ticket_id}/cancel", follow_redirects=True)
    assert "Бронь жойылды" in response.get_data(as_text=True)


def test_double_booking_is_blocked(client, app):
    login(client)
    with app.app_context():
        db = app.get_db()
        showtime = db.execute("SELECT id,hall FROM showtimes LIMIT 1").fetchone()
        seat = db.execute(
            "SELECT id FROM seats WHERE hall=? LIMIT 1", (showtime["hall"],)
        ).fetchone()
    client.post(f"/showtimes/{showtime['id']}/book/{seat['id']}")
    response = client.post(f"/showtimes/{showtime['id']}/book/{seat['id']}", follow_redirects=True)
    assert "орын бос емес" in response.get_data(as_text=True)


def test_payment_changes_booked_to_sold(client, app):
    login(client)
    with app.app_context():
        db = app.get_db()
        showtime = db.execute("SELECT id,hall FROM showtimes LIMIT 1").fetchone()
        seat = db.execute(
            "SELECT id FROM seats WHERE hall=? LIMIT 1", (showtime["hall"],)
        ).fetchone()
    client.post(f"/showtimes/{showtime['id']}/book/{seat['id']}")
    with app.app_context():
        ticket_id = app.get_db().execute("SELECT id FROM tickets LIMIT 1").fetchone()[0]
    response = client.post(
        f"/tickets/{ticket_id}/pay",
        data={
            "cardholder": "TEST USER",
            "card_number": "4242424242424242",
            "expiry": app.config["DEMO_EXPIRY"],
            "cvv": "123",
        },
        follow_redirects=True,
    )
    assert "Төлем сәтті өтті" in response.get_data(as_text=True)
    with app.app_context():
        assert (
            app.get_db()
            .execute("SELECT status FROM tickets WHERE id=?", (ticket_id,))
            .fetchone()[0]
            == "SOLD"
        )


def test_role_access(client):
    login(client)
    assert client.get("/manage").status_code == 403
    client.post("/logout")
    login(client, "manager", "manager123")
    assert client.get("/manage").status_code == 200
    assert client.get("/admin/users").status_code == 403
