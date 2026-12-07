"""CINEMA IS — Flask қосымшасы: маршруттар, рұқсаттар, транзакциялар және бизнес-ережелер.

Құрылым (рефакторингтен кейін): барлық view-функциялар модуль деңгейінде тұр,
``create_app`` тек конфигурация мен тіркеуді орындайды.
"""

import math
import os
import re
import secrets
import sqlite3
import threading
import time
from collections import deque
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from functools import wraps
from pathlib import Path
from typing import Any, TypeVar, cast

from flask import (
    Flask,
    abort,
    current_app,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask.typing import ResponseReturnValue
from werkzeug.exceptions import (
    HTTPException,
    InternalServerError,
    ServiceUnavailable,
    TooManyRequests,
    UnprocessableEntity,
)
from werkzeug.routing import IntegerConverter
from werkzeug.security import check_password_hash, generate_password_hash

import validators as v

BASE_DIR = Path(__file__).resolve().parent

MAX_ID = v.MAX_INT_ID
ROLES = frozenset({"viewer", "cashier", "manager", "admin"})
HALLS = frozenset({"A", "B", "C"})
SEAT_ROWS = ("A", "B", "C", "D", "E")
SEATS_PER_ROW = 8
DEFAULT_REPORT_UTC_OFFSET_HOURS = 5  # Asia/Qyzylorda; config: REPORT_UTC_OFFSET_HOURS
DEFAULT_MAX_BOOKED_TICKETS = 10  # бір пайдаланушының төленбеген брондарының шегі
DEFAULT_LOGIN_MAX_FAILURES = 5
DEFAULT_LOGIN_WINDOW_SECONDS = 300
CSRF_TOKEN_BYTES = 16

# Бос уақытта қолданылатын жалған хэш: пайдаланушы жоқ болса да уақыт бірдей жұмсалады.
_DUMMY_PASSWORD_HASH = generate_password_hash("dummy-password-for-timing")

DEMO_ACCOUNTS = (
    ("user", "user123", "Көрермен", "viewer"),
    ("cashier", "cashier123", "Кассир", "cashier"),
    ("manager", "manager123", "Менеджер", "manager"),
    ("admin", "admin123", "Әкімші", "admin"),
)

CONTENT_SECURITY_POLICY = (
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
)

TICKET_DETAILS_SQL = """
    SELECT t.*,s.price,m.title,se.row_label,se.seat_number
    FROM tickets t
    JOIN showtimes s ON s.id=t.showtime_id
    JOIN movies m ON m.id=s.movie_id
    JOIN seats se ON se.id=t.seat_id
"""

F = TypeVar("F", bound=Callable[..., Any])


def safe_next_url(target: str | None) -> str | None:
    """Return `target` only if it is a local, same-site path; otherwise None.

    Prevents open redirects such as //evil.example, https://evil.example or /\\evil.example.
    """
    if not target or not target.startswith("/") or target.startswith("//"):
        return None
    if "\\" in target or re.search(r"[\x00-\x1f\x7f]", target):
        return None
    return target


class SafeIntegerConverter(IntegerConverter):
    """Целочисленный конвертер маршрутов: не более 10 цифр."""

    regex = r"[0-9]{1,10}"


class CinemaApp(Flask):
    """Flask-қосымша; ``get_db`` тесттер мен сыртқы код үшін ашық API болып қалады."""

    def get_db(self) -> sqlite3.Connection:
        """Вернуть соединение с БД текущего контекста приложения."""
        return get_db()


class LoginThrottle:
    """Ограничитель неудачных попыток входа (в памяти процесса, потокобезопасный)."""

    def __init__(self, max_failures: int, window_seconds: float) -> None:
        """Разрешить не более ``max_failures`` неудач за ``window_seconds`` секунд."""
        self._max_failures = max_failures
        self._window = window_seconds
        self._failures: dict[tuple[str, str], deque[float]] = {}
        self._lock = threading.Lock()

    def _prune(self, key: tuple[str, str], now: float) -> deque[float]:
        attempts = self._failures.setdefault(key, deque())
        while attempts and now - attempts[0] > self._window:
            attempts.popleft()
        if not attempts:
            self._failures.pop(key, None)
        return attempts

    def retry_after(self, key: tuple[str, str]) -> int:
        """Сколько секунд ждать до новой попытки (0 — можно пробовать)."""
        with self._lock:
            now = time.monotonic()
            attempts = self._prune(key, now)
            if len(attempts) < self._max_failures:
                return 0
            return max(1, math.ceil(self._window - (now - attempts[0])))

    def register_failure(self, key: tuple[str, str]) -> None:
        """Записать неудачную попытку."""
        with self._lock:
            now = time.monotonic()
            self._prune(key, now)
            self._failures.setdefault(key, deque()).append(now)

    def reset(self, key: tuple[str, str]) -> None:
        """Сбросить счётчик после успешного входа."""
        with self._lock:
            self._failures.pop(key, None)


# --------------------------------------------------------------------------- БД


def get_db() -> sqlite3.Connection:
    """Вернуть соединение с БД, одно на запрос."""
    if "db" not in g:
        connection = sqlite3.connect(current_app.config["DATABASE"], timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        g.db = connection
    db: sqlite3.Connection = g.db
    return db


def close_db(_error: BaseException | None = None) -> None:
    """Закрыть соединение с БД в конце запроса."""
    db = g.pop("db", None)
    if db is not None:
        db.close()


@contextmanager
def transaction() -> Iterator[sqlite3.Connection]:
    """Выполнить блок в транзакции с блокировкой записи (BEGIN IMMEDIATE)."""
    db = get_db()
    db.execute("BEGIN IMMEDIATE")
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise


def log_action(action: str, details: str = "") -> None:
    """Записать действие в журнал аудита."""
    get_db().execute(
        "INSERT INTO audit_log(user_id,action,details) VALUES(?,?,?)",
        (g.user["id"] if g.user else None, action, details),
    )


def _seed_accounts(db: sqlite3.Connection) -> None:
    for username, password, full_name, role in DEMO_ACCOUNTS:
        if db.execute("SELECT id FROM users WHERE username=?", (username,)).fetchone():
            continue
        db.execute(
            "INSERT OR IGNORE INTO users(username,password_hash,full_name,role) VALUES(?,?,?,?)",
            (username, generate_password_hash(password), full_name, role),
        )


def _seed_bootstrap_admin(db: sqlite3.Connection, password: str | None) -> None:
    """Создать администратора из CINEMA_ADMIN_PASSWORD, если демо-аккаунты выключены."""
    if not password or db.execute("SELECT 1 FROM users WHERE role='admin'").fetchone():
        return
    v.password(password, password)
    db.execute(
        "INSERT OR IGNORE INTO users(username,password_hash,full_name,role) VALUES(?,?,?,?)",
        ("admin", generate_password_hash(password), "Әкімші", "admin"),
    )


def _seed_catalog(db: sqlite3.Connection) -> None:
    if db.execute("SELECT COUNT(*) FROM movies").fetchone()[0] != 0:
        return
    db.executemany(
        "INSERT INTO movies(title,genre,duration,age_limit,description) VALUES(?,?,?,?,?)",
        [
            ("Dune: Part Two", "Фантастика", 166, 12, "Пол Атрейдестің Арракистегі күресі."),
            ("Inside Out 2", "Анимация", 96, 6, "Райлидің жаңа эмоциялары туралы оқиға."),
            ("Oppenheimer", "Драма", 180, 16, "Ғалымның өмірі мен тарихи шешімдері."),
        ],
    )
    movie_ids = [row[0] for row in db.execute("SELECT id FROM movies ORDER BY id")]
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    db.executemany(
        "INSERT INTO showtimes(movie_id,hall,show_date,show_time,price) VALUES(?,?,?,?,?)",
        [
            (movie_ids[0], "A", tomorrow, "18:30", 2500),
            (movie_ids[1], "B", tomorrow, "16:00", 1800),
            (movie_ids[2], "C", tomorrow, "21:00", 2800),
        ],
    )


def _seed_seats(db: sqlite3.Connection) -> None:
    for hall in sorted(HALLS):
        for row_label in SEAT_ROWS:
            for seat_number in range(1, SEATS_PER_ROW + 1):
                db.execute(
                    "INSERT OR IGNORE INTO seats(hall,row_label,seat_number) VALUES(?,?,?)",
                    (hall, row_label, seat_number),
                )


def seed_database(db: sqlite3.Connection) -> None:
    """Заполнить пустую БД: аккаунты, каталог и места."""
    if current_app.config["SEED_DEMO_ACCOUNTS"]:
        _seed_accounts(db)
    else:
        _seed_bootstrap_admin(db, current_app.config["BOOTSTRAP_ADMIN_PASSWORD"])
    _seed_catalog(db)
    _seed_seats(db)
    db.commit()


def init_db() -> None:
    """Создать схему и начальные данные."""
    db = get_db()
    db.executescript((BASE_DIR / "schema.sql").read_text(encoding="utf-8"))
    seed_database(db)


# ---------------------------------------------------------- Ортақ көмекші функциялар


def available_showtime(
    db: sqlite3.Connection, showtime_id: int, seat_id: int | None = None
) -> sqlite3.Row:
    """Вернуть сеанс, если он ещё доступен для продажи; иначе прервать запрос."""
    show: sqlite3.Row | None = db.execute(
        "SELECT s.*,m.is_active FROM showtimes s JOIN movies m ON m.id=s.movie_id WHERE s.id=?",
        (showtime_id,),
    ).fetchone()
    if not show:
        abort(404)
    if (
        not show["is_active"]
        or v.show_datetime(show["show_date"], show["show_time"]) <= datetime.now()
    ):
        abort(409, "Сеанс басталды немесе қолжетімсіз.")
    if (
        seat_id is not None
        and not db.execute(
            "SELECT id FROM seats WHERE id=? AND hall=?", (seat_id, show["hall"])
        ).fetchone()
    ):
        abort(400, "Орын бұл сеанс залына тиесілі емес.")
    return show


def owned_booking(db: sqlite3.Connection, ticket_id: int) -> sqlite3.Row:
    """Вернуть бронь текущего пользователя в статусе BOOKED; иначе прервать запрос."""
    ticket: sqlite3.Row | None = db.execute(
        TICKET_DETAILS_SQL + " WHERE t.id=?", (ticket_id,)
    ).fetchone()
    if not ticket:
        abort(404)
    if ticket["user_id"] != g.user["id"]:
        abort(403)
    if ticket["status"] != "BOOKED":
        abort(409, "Билет бұрын төленген.")
    return ticket


def login_required(view: F) -> F:
    """Требовать вход в систему."""

    @wraps(view)
    def wrapped(*args: Any, **kwargs: Any) -> Any:
        if g.user is None:
            flash("Алдымен жүйеге кіріңіз.", "warning")
            next_path = request.full_path.rstrip("?") if request.method == "GET" else None
            return redirect(url_for("login", next=next_path))
        return view(*args, **kwargs)

    return cast(F, wrapped)


def roles_required(*roles: str) -> Callable[[F], F]:
    """Требовать вход и одну из указанных ролей."""

    def decorator(view: F) -> F:
        @wraps(view)
        def wrapped(*args: Any, **kwargs: Any) -> Any:
            if g.user["role"] not in roles:
                abort(403)
            return view(*args, **kwargs)

        return cast(F, login_required(wrapped))

    return decorator


def get_schedule() -> dict[str, list[dict[str, Any]]]:
    """Сгруппировать сеансы: предстоящие, прошедшие и недоступные (кэш на запрос)."""
    if "schedule" in g:
        cached: dict[str, list[dict[str, Any]]] = g.schedule
        return cached

    now = datetime.now()
    groups: dict[str, list[dict[str, Any]]] = {"upcoming": [], "past": [], "unavailable": []}
    rows = (
        get_db()
        .execute(
            """
            SELECT s.*, m.title, m.genre, m.duration, m.age_limit, m.is_active
            FROM showtimes s
            JOIN movies m ON m.id = s.movie_id
            ORDER BY s.show_date, s.show_time, s.id
            """
        )
        .fetchall()
    )
    for row in rows:
        item = dict(row)
        start = v.show_datetime(item["show_date"], item["show_time"])
        end = start + timedelta(minutes=item["duration"])
        if start <= now:
            item["state_label"] = "Аяқталған" if end <= now else "Басталған"
            groups["past"].append(item)
        elif not item["is_active"]:
            item["state_label"] = "Фильм қолжетімсіз"
            groups["unavailable"].append(item)
        else:
            item["state_label"] = "Алдағы сеанс"
            groups["upcoming"].append(item)

    # В архиве новые сеансы идут первыми.
    groups["past"].reverse()
    g.schedule = groups
    return groups


# -------------------------------------------------------------- Request hooks


def _reject_invalid_view_args() -> None:
    if any(
        isinstance(value, int) and not 1 <= value <= MAX_ID
        for value in (request.view_args or {}).values()
    ):
        abort(400, "Идентификатор жарамсыз.")


def _load_current_user() -> None:
    if session.get("user_id"):
        g.user = (
            get_db()
            .execute("SELECT * FROM users WHERE id=? AND is_active=1", (session["user_id"],))
            .fetchone()
        )
        if g.user is None:
            session.clear()


def _verify_csrf() -> None:
    expected, supplied = session.get("csrf_token"), request.form.get("_csrf", "")
    if (
        not expected
        or not supplied
        or not secrets.compare_digest(supplied.encode(), expected.encode())
    ):
        abort(400, "CSRF-токен жарамсыз. Бетті қайта ашыңыз.")
    # Reject ambiguous duplicate parameters before any mutation.
    if any(len(request.form.getlist(key)) != 1 for key in request.form):
        abort(400, "Формада қайталанатын өрістер бар.")


def load_user_and_check_csrf() -> None:
    """Загрузить пользователя и проверить CSRF у POST-запросов."""
    g.user = None
    _reject_invalid_view_args()
    _load_current_user()
    if request.method == "POST":
        _verify_csrf()


def inject_helpers() -> dict[str, Any]:
    """Переменные шаблонов: CSRF-токен, демо-срок карты, признак демо-аккаунтов."""
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(CSRF_TOKEN_BYTES)
    return {
        "csrf_token": session["csrf_token"],
        "demo_expiry": current_app.config["DEMO_EXPIRY"],
        "demo_accounts": current_app.config["SEED_DEMO_ACCOUNTS"],
    }


def response_headers(response: Any) -> Any:
    """Добавить защитные HTTP-заголовки."""
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["Content-Security-Policy"] = CONTENT_SECURITY_POLICY
    if current_app.config["SESSION_COOKIE_SECURE"]:
        response.headers["Strict-Transport-Security"] = "max-age=31536000"
    return response


# ------------------------------------------------------------------ Аутентификация


def index() -> ResponseReturnValue:
    """Басты бет: алдағы және өткен сеанстар."""
    schedule = get_schedule()
    return render_template(
        "index.html", showtimes=schedule["upcoming"], past_showtimes=schedule["past"]
    )


def register() -> ResponseReturnValue:
    """Жаңа көрермен тіркеу."""
    if request.method != "POST":
        return render_template("register.html")
    try:
        username = v.username(request.form.get("username", ""))
        full_name = v.full_name(request.form.get("full_name", ""))
        password = v.password(
            request.form.get("password", ""), request.form.get("password_confirm", "")
        )
        with transaction() as db:
            db.execute(
                "INSERT INTO users(username,password_hash,full_name,role) VALUES(?,?,?,'viewer')",
                (username, generate_password_hash(password), full_name),
            )
            log_action("REGISTER", f"username={username}")
    except v.ValidationError as error:
        current_app.logger.warning(
            "REGISTER rejected: %s | submitted fields: %s", error, sorted(request.form.keys())
        )
        flash(str(error), "danger")
        return render_template("register.html"), 422
    except sqlite3.IntegrityError:
        current_app.logger.warning("REGISTER rejected: duplicate username")
        flash("Бұл логин бұрын тіркелген.", "danger")
        return render_template("register.html"), 409
    flash("Тіркелу сәтті аяқталды. Енді жүйеге кіріңіз.", "success")
    return redirect(url_for("login"))


def _login_throttle() -> LoginThrottle:
    throttle: LoginThrottle = current_app.extensions["login_throttle"]
    return throttle


def _record_failed_login(username: str, key: tuple[str, str]) -> None:
    _login_throttle().register_failure(key)
    with transaction():
        log_action("LOGIN_FAILED", f"username={username}")
    flash("Логин немесе құпиясөз қате.", "danger")


def _enforce_login_throttle(key: tuple[str, str]) -> None:
    wait = _login_throttle().retry_after(key)
    if wait:
        raise TooManyRequests(
            description=f"Тым көп сәтсіз әрекет. {wait} секундтан кейін қайталаңыз.",
            retry_after=wait,
        )


def _start_session(user: sqlite3.Row, key: tuple[str, str]) -> ResponseReturnValue:
    _login_throttle().reset(key)
    session.clear()
    session["user_id"] = user["id"]
    session["csrf_token"] = secrets.token_hex(CSRF_TOKEN_BYTES)
    g.user = user
    with transaction():
        log_action("LOGIN", f"username={user['username']}")
    flash(f"Қош келдіңіз, {user['full_name']}!", "success")
    requested = request.args.get("next")
    target = safe_next_url(requested)
    if requested and target is None:
        current_app.logger.warning("LOGIN: unsafe next rejected: %r", requested)
    return redirect(target or url_for("index"))


def login() -> ResponseReturnValue:
    """Жүйеге кіру (сәтсіз әрекеттер саны шектеледі)."""
    if request.method != "POST":
        return render_template("login.html")
    try:
        username = v.username(request.form.get("username", ""))
    except v.ValidationError:
        flash("Логин пішімі жарамсыз.", "danger")
        return render_template("login.html"), 422
    password = request.form.get("password", "")
    if len(password) > v.MAX_PASSWORD_LENGTH or not password:
        flash("Логин немесе құпиясөз қате.", "danger")
        return render_template("login.html"), 422

    key = (request.remote_addr or "", username)
    _enforce_login_throttle(key)

    user = get_db().execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
    # Пайдаланушы табылмаса да хэш тексірілді: жауап уақыты арқылы логинді анықтауға болмайды.
    password_ok = check_password_hash(
        user["password_hash"] if user else _DUMMY_PASSWORD_HASH, password
    )
    if user is None or not password_ok:
        _record_failed_login(username, key)
        return render_template("login.html")
    if not user["is_active"]:
        flash("Бұл аккаунт бұғатталған.", "danger")
        return render_template("login.html")
    return _start_session(user, key)


@login_required
def logout() -> ResponseReturnValue:
    """Жүйеден шығу."""
    with transaction():
        log_action("LOGOUT")
    session.clear()
    flash("Жүйеден шықтыңыз.", "info")
    return redirect(url_for("index"))


# ---------------------------------------------------------------- Билеттер


def showtime_detail(showtime_id: int) -> ResponseReturnValue:
    """Сеанс беті және орындар схемасы."""
    db = get_db()
    showtime = db.execute(
        """SELECT s.*,m.title,m.genre,m.duration,m.age_limit,m.description,m.is_active
           FROM showtimes s JOIN movies m ON m.id=s.movie_id WHERE s.id=?""",
        (showtime_id,),
    ).fetchone()
    if showtime is None:
        abort(404)
    seats = db.execute(
        """SELECT se.*,t.status,t.id AS ticket_id
           FROM seats se LEFT JOIN tickets t
           ON t.seat_id=se.id AND t.showtime_id=?
           WHERE se.hall=? ORDER BY se.row_label,se.seat_number""",
        (showtime_id, showtime["hall"]),
    ).fetchall()
    return render_template(
        "showtime.html",
        showtime=showtime,
        seats=seats,
        can_book=showtime["is_active"]
        and v.show_datetime(showtime["show_date"], showtime["show_time"]) > datetime.now(),
    )


def _ensure_booking_quota(db: sqlite3.Connection) -> None:
    limit = current_app.config["MAX_BOOKED_TICKETS"]
    booked = db.execute(
        "SELECT COUNT(*) FROM tickets WHERE user_id=? AND status='BOOKED'", (g.user["id"],)
    ).fetchone()[0]
    if booked >= limit:
        abort(
            409,
            f"Төленбеген брондар саны шектен асты ({limit}). "
            "Алдымен төлеңіз немесе бронды жойыңыз.",
        )


@login_required
def book(showtime_id: int, seat_id: int) -> ResponseReturnValue:
    """Орынды брондау."""
    try:
        with transaction() as db:
            available_showtime(db, showtime_id, seat_id)
            _ensure_booking_quota(db)
            cur = db.execute(
                "INSERT INTO tickets(showtime_id,seat_id,user_id,customer_name,status)"
                " VALUES(?,?,?,?, 'BOOKED')",
                (showtime_id, seat_id, g.user["id"], g.user["full_name"]),
            )
            log_action("BOOK_TICKET", f"ticket_id={cur.lastrowid}")
    except sqlite3.IntegrityError:
        abort(409, "Бұл орын бос емес. Басқа орынды таңдаңыз.")
    flash("Орын сәтті брондалды. Енді билетті төлеуге болады.", "success")
    return redirect(url_for("my_tickets"))


@login_required
def my_tickets() -> ResponseReturnValue:
    """Пайдаланушының билеттері."""
    tickets = (
        get_db()
        .execute(
            """SELECT t.*,m.title,s.show_date,s.show_time,s.hall,s.price,
                      se.row_label,se.seat_number
               FROM tickets t JOIN showtimes s ON s.id=t.showtime_id
               JOIN movies m ON m.id=s.movie_id JOIN seats se ON se.id=t.seat_id
               WHERE t.user_id=? ORDER BY t.created_at DESC""",
            (g.user["id"],),
        )
        .fetchall()
    )
    return render_template("tickets.html", tickets=tickets)


@login_required
def cancel_ticket(ticket_id: int) -> ResponseReturnValue:
    """Төленбеген бронды жою."""
    with transaction() as db:
        ticket = owned_booking(db, ticket_id)
        available_showtime(db, ticket["showtime_id"])
        db.execute("DELETE FROM tickets WHERE id=? AND status='BOOKED'", (ticket_id,))
        log_action("CANCEL_TICKET", f"ticket_id={ticket_id}")
    flash("Бронь жойылды, орын қайта босатылды.", "info")
    return redirect(url_for("my_tickets"))


def _process_payment(ticket_id: int, number: str, outcome: str) -> None:
    # Ownership/status are rechecked under the write lock, not just above.
    with transaction() as db:
        ticket = owned_booking(db, ticket_id)
        available_showtime(db, ticket["showtime_id"])
        db.execute(
            """INSERT INTO payments(ticket_id,user_id,amount,status,card_last4)
            VALUES(?,?,?,?,?) ON CONFLICT(ticket_id) DO UPDATE SET
            status=excluded.status, card_last4=excluded.card_last4,
            created_at=CURRENT_TIMESTAMP""",
            (ticket_id, g.user["id"], ticket["price"], outcome, number[-4:]),
        )
        if outcome == "SUCCESS":
            db.execute(
                "UPDATE tickets SET status='SOLD' WHERE id=? AND status='BOOKED'",
                (ticket_id,),
            )
        log_action("PAY_TICKET_" + outcome, f"ticket_id={ticket_id}")


@login_required
def pay_ticket(ticket_id: int) -> ResponseReturnValue:
    """Билетті тест режимінде төлеу."""
    ticket = owned_booking(get_db(), ticket_id)
    available_showtime(get_db(), ticket["showtime_id"])
    if request.method != "POST":
        return render_template("payment.html", ticket=ticket)
    try:
        number, outcome = v.payment(request.form)
    except v.ValidationError as error:
        flash(str(error), "danger")
        return render_template("payment.html", ticket=ticket), 422
    _process_payment(ticket_id, number, outcome)
    if outcome == "DECLINED":
        flash("Тест банкі төлемді қабылдамады. Бронь сақталды.", "danger")
    else:
        flash("Төлем сәтті өтті. Билет сатылды.", "success")
    return redirect(url_for("my_tickets"))


# ------------------------------------------------------------------- Касса


def _cashier_sell() -> ResponseReturnValue:
    showtime_id = v.integer(request.form.get("showtime_id", ""), 1, MAX_ID)
    seat_id = v.integer(request.form.get("seat_id", ""), 1, MAX_ID)
    customer_name = v.person_name(request.form.get("customer_name", ""))
    with transaction() as db:
        show = available_showtime(db, showtime_id, seat_id)
        cur = db.execute(
            "INSERT INTO tickets(showtime_id,seat_id,user_id,customer_name,status)"
            " VALUES(?,?,?,?,'SOLD')",
            (showtime_id, seat_id, g.user["id"], customer_name),
        )
        db.execute(
            "INSERT INTO payments(ticket_id,user_id,amount,status) VALUES(?,?,?,'CASH')",
            (cur.lastrowid, g.user["id"], show["price"]),
        )
        log_action("CASH_SALE", f"ticket_id={cur.lastrowid}")
    flash("Кассалық билет сәтті сатылды.", "success")
    return redirect(url_for("cashier", showtime_id=showtime_id))


def _selected_showtime_id() -> int | None:
    source = request.form if request.method == "POST" else request.args
    raw_id = source.get("showtime_id", "")
    if not raw_id:
        return None
    try:
        return v.integer(raw_id, 1, MAX_ID)
    except v.ValidationError:
        if request.method == "GET":
            abort(400, "Сеанс идентификаторы жарамсыз.")
    return None


def _free_seats(db: sqlite3.Connection, hall: str, showtime_id: int) -> list[sqlite3.Row]:
    return db.execute(
        """
        SELECT se.*
        FROM seats se
        WHERE se.hall = ?
          AND NOT EXISTS (
              SELECT 1 FROM tickets t WHERE t.showtime_id = ? AND t.seat_id = se.id
          )
        ORDER BY se.row_label, se.seat_number
        """,
        (hall, showtime_id),
    ).fetchall()


def _render_cashier(status: int) -> ResponseReturnValue:
    showtimes = get_schedule()["upcoming"]
    selected = _selected_showtime_id()
    selected_showtime = None
    seats: list[sqlite3.Row] = []
    if selected is not None:
        selected_showtime = next((s for s in showtimes if s["id"] == selected), None)
        if selected_showtime is None:
            flash("Бұл сеанс сатуға қолжетімсіз. Алдағы сеансты таңдаңыз.", "warning")
            selected = None
        else:
            seats = _free_seats(get_db(), selected_showtime["hall"], selected)
    return (
        render_template(
            "cashier.html",
            showtimes=showtimes,
            seats=seats,
            selected=selected,
            selected_showtime=selected_showtime,
        ),
        status,
    )


@roles_required("cashier", "admin")
def cashier() -> ResponseReturnValue:
    """Касса: қолма-қол билет сату."""
    status = 200
    if request.method == "POST":
        try:
            return _cashier_sell()
        except v.ValidationError as error:
            flash(str(error), "danger")
            status = 422
        except sqlite3.IntegrityError:
            abort(409, "Бұл орын бос емес.")
    return _render_cashier(status)


# ------------------------------------------------------------------ Басқару


def _create_movie(db: sqlite3.Connection) -> str:
    title = v.text(request.form.get("title", ""), 1, 150)
    genre = v.text(request.form.get("genre", ""), 1, 60)
    duration = v.integer(request.form.get("duration", ""), 1, 600)
    age_limit = v.integer(request.form.get("age_limit", ""), 0, 21)
    description = v.text(request.form.get("description", ""), 0, 2000)
    db.execute(
        "INSERT INTO movies(title,genre,duration,age_limit,description) VALUES(?,?,?,?,?)",
        (title, genre, duration, age_limit, description),
    )
    return "Фильм қосылды."


def _ensure_hall_free(db: sqlite3.Connection, hall: str, start: datetime, finish: datetime) -> None:
    for other in db.execute(
        "SELECT s.*,m.duration FROM showtimes s JOIN movies m ON m.id=s.movie_id WHERE s.hall=?",
        (hall,),
    ):
        other_start = v.show_datetime(other["show_date"], other["show_time"])
        if start < other_start + timedelta(minutes=other["duration"]) and other_start < finish:
            raise v.ValidationError("Бұл уақытта залда басқа сеанс бар.")


def _create_showtime(db: sqlite3.Connection) -> str:
    movie_id = v.integer(request.form.get("movie_id", ""), 1, MAX_ID)
    movie = db.execute("SELECT * FROM movies WHERE id=? AND is_active=1", (movie_id,)).fetchone()
    if not movie:
        raise v.ValidationError("Фильм табылмады.")
    hall = request.form.get("hall", "")
    if hall not in HALLS:
        raise v.ValidationError("Зал жарамсыз.")
    day, time_value = request.form.get("show_date", ""), request.form.get("show_time", "")
    start = v.show_datetime(day, time_value)
    if start <= datetime.now():
        raise v.ValidationError("Сеанс болашақта басталуы тиіс.")
    amount = v.price(request.form.get("price", ""))
    _ensure_hall_free(db, hall, start, start + timedelta(minutes=movie["duration"]))
    db.execute(
        "INSERT INTO showtimes(movie_id,hall,show_date,show_time,price) VALUES(?,?,?,?,?)",
        (movie_id, hall, day, time_value, amount),
    )
    return "Сеанс қосылды."


@roles_required("manager", "admin")
def manage() -> ResponseReturnValue:
    """Менеджер: фильмдер мен сеанстарды басқару."""
    db = get_db()
    status = 200
    if request.method == "POST":
        action = request.form.get("action")
        handlers = {"movie": _create_movie, "showtime": _create_showtime}
        if action not in handlers:
            abort(400)
        try:
            with transaction() as tx:
                message = handlers[action](tx)
                log_action("MANAGE_CONTENT", action)
        except v.ValidationError as error:
            flash(str(error), "danger")
            status = 422
        else:
            flash(message, "success")
            return redirect(url_for("manage"))
    movies = db.execute("SELECT * FROM movies ORDER BY id DESC").fetchall()
    schedule = get_schedule()
    return (
        render_template(
            "manage.html",
            movies=movies,
            upcoming_showtimes=schedule["upcoming"],
            past_showtimes=schedule["past"],
            unavailable_showtimes=schedule["unavailable"],
        ),
        status,
    )


def _update_user() -> None:
    user_id = v.integer(request.form.get("user_id", ""), 1, MAX_ID)
    role = request.form.get("role")
    active = request.form.get("is_active")
    if role not in ROLES or active not in {"0", "1"}:
        raise v.ValidationError("Рөл немесе аккаунт күйі жарамсыз.")
    with transaction() as db:
        if not db.execute("SELECT id FROM users WHERE id=?", (user_id,)).fetchone():
            abort(404)
        if user_id == g.user["id"] and (role != "admin" or active != "1"):
            raise v.ValidationError(
                "Өз әкімші құқығыңызды өшіруге немесе аккаунтыңызды бұғаттауға болмайды."
            )
        db.execute("UPDATE users SET role=?,is_active=? WHERE id=?", (role, int(active), user_id))
        log_action("UPDATE_USER", f"user_id={user_id}; role={role}; active={active}")


@roles_required("admin")
def manage_users() -> ResponseReturnValue:
    """Әкімші: пайдаланушы рөлдері мен күйін басқару."""
    status = 200
    if request.method == "POST":
        try:
            _update_user()
        except v.ValidationError as error:
            flash(str(error), "danger")
            status = 422
        else:
            flash("Пайдаланушы жаңартылды.", "success")
            return redirect(url_for("manage_users"))
    users = get_db().execute("SELECT * FROM users ORDER BY id").fetchall()
    return render_template("users.html", users=users), status


# ------------------------------------------------------------------- Есептер


def _report_by_day(db: sqlite3.Connection) -> list[sqlite3.Row]:
    offset = current_app.config["REPORT_UTC_OFFSET_HOURS"]
    return db.execute(
        """
        SELECT
            DATE(created_at, :shift) AS payment_day,
            COUNT(*) AS sold,
            SUM(CASE WHEN status = 'SUCCESS' THEN 1 ELSE 0 END) AS online_count,
            SUM(CASE WHEN status = 'CASH' THEN 1 ELSE 0 END) AS cash_count,
            ROUND(SUM(CASE WHEN status = 'SUCCESS' THEN amount ELSE 0 END), 2) AS online_revenue,
            ROUND(SUM(CASE WHEN status = 'CASH' THEN amount ELSE 0 END), 2) AS cash_revenue,
            ROUND(SUM(amount), 2) AS revenue
        FROM payments
        WHERE status IN ('SUCCESS', 'CASH')
        GROUP BY payment_day
        ORDER BY payment_day DESC
        """,
        {"shift": f"{offset:+d} hours"},
    ).fetchall()


@roles_required("manager", "admin")
def reports() -> ResponseReturnValue:
    """Менеджер есептері: билеттер, түсім, фильмдер және күндер бойынша."""
    db = get_db()
    summary = db.execute(
        """SELECT COUNT(*) AS tickets,
                  COALESCE(SUM(CASE WHEN status='SOLD' THEN 1 ELSE 0 END),0) AS sold,
                  COALESCE(SUM(CASE WHEN status='BOOKED' THEN 1 ELSE 0 END),0) AS booked
           FROM tickets"""
    ).fetchone()
    revenue = db.execute(
        "SELECT COALESCE(SUM(amount),0) AS total FROM payments WHERE status IN ('SUCCESS','CASH')"
    ).fetchone()["total"]
    by_movie = db.execute(
        """SELECT m.title,COUNT(t.id) AS tickets,
                  COALESCE(SUM(CASE WHEN p.status IN ('SUCCESS','CASH')
                                    THEN p.amount ELSE 0 END),0) AS revenue
           FROM movies m LEFT JOIN showtimes s ON s.movie_id=m.id
           LEFT JOIN tickets t ON t.showtime_id=s.id LEFT JOIN payments p ON p.ticket_id=t.id
           GROUP BY m.id ORDER BY revenue DESC"""
    ).fetchall()
    return render_template(
        "reports.html",
        summary=summary,
        revenue=revenue,
        by_movie=by_movie,
        by_day=_report_by_day(db),
    )


# --------------------------------------------------------------- Қате өңдеушілер


def handle_error(error: HTTPException) -> ResponseReturnValue:
    """Қателердің ортақ беті."""
    code = error.code or 500
    headers: dict[str, str] = {}
    if isinstance(error, TooManyRequests) and error.retry_after:
        headers["Retry-After"] = str(error.retry_after)
    return render_template("error.html", error=error), code, headers


def handle_server_error(_error: Exception) -> ResponseReturnValue:
    """500: ішкі ақпаратты жасырып, түсінікті хабарлама көрсету."""
    current_app.logger.error("Unhandled server error on %s %s", request.method, request.path)
    friendly = InternalServerError(
        description="Серверде күтпеген қате болды. Кейінірек қайталаңыз."
    )
    return render_template("error.html", error=friendly), 500


def invalid_stored_data(error: Exception) -> ResponseReturnValue:
    """Базадағы жарамсыз дерек: 422."""
    return render_template("error.html", error=UnprocessableEntity(description=str(error))), 422


def database_error(error: sqlite3.OperationalError) -> ResponseReturnValue:
    """SQLite бұғатталса — 503, басқа жағдайда қатені қайта көтеру."""
    get_db().rollback()
    if "locked" in str(error).lower():
        busy = ServiceUnavailable(description="Жүйе бос емес. Бірнеше секундтан кейін қайталаңыз.")
        return render_template("error.html", error=busy), 503
    raise error


# ------------------------------------------------------------------ Тіркеу


ROUTES: tuple[tuple[str, str, Callable[..., Any], tuple[str, ...]], ...] = (
    ("/", "index", index, ("GET",)),
    ("/register", "register", register, ("GET", "POST")),
    ("/login", "login", login, ("GET", "POST")),
    ("/logout", "logout", logout, ("POST",)),
    ("/showtimes/<int:showtime_id>", "showtime_detail", showtime_detail, ("GET",)),
    ("/showtimes/<int:showtime_id>/book/<int:seat_id>", "book", book, ("POST",)),
    ("/tickets", "my_tickets", my_tickets, ("GET",)),
    ("/tickets/<int:ticket_id>/cancel", "cancel_ticket", cancel_ticket, ("POST",)),
    ("/tickets/<int:ticket_id>/pay", "pay_ticket", pay_ticket, ("GET", "POST")),
    ("/cashier", "cashier", cashier, ("GET", "POST")),
    ("/manage", "manage", manage, ("GET", "POST")),
    ("/admin/users", "manage_users", manage_users, ("GET", "POST")),
    ("/reports", "reports", reports, ("GET",)),
)
HANDLED_HTTP_CODES = (400, 403, 404, 405, 409, 413, 422, 429, 503)


def register_routes(app: Flask) -> None:
    """Тіркеу: маршруттар, request hooks және қате өңдеушілер."""
    for rule, endpoint, view, methods in ROUTES:
        app.add_url_rule(rule, endpoint, view, methods=list(methods))
    app.teardown_appcontext(close_db)
    app.context_processor(inject_helpers)
    app.before_request(load_user_and_check_csrf)
    app.after_request(response_headers)
    for code in HANDLED_HTTP_CODES:
        app.register_error_handler(code, handle_error)
    app.register_error_handler(500, handle_server_error)
    app.register_error_handler(v.ValidationError, invalid_stored_data)
    app.register_error_handler(sqlite3.OperationalError, database_error)


def _ensure_secret_key(app: Flask) -> None:
    if app.config["SECRET_KEY"]:
        return
    key_path = Path(app.instance_path) / ".secret_key"
    try:
        with key_path.open("x", encoding="utf-8") as key_file:
            key_file.write(secrets.token_hex(32))
        key_path.chmod(0o600)
    except FileExistsError:
        pass
    app.config["SECRET_KEY"] = key_path.read_text(encoding="utf-8").strip()


def create_app(test_config: Mapping[str, Any] | None = None) -> CinemaApp:
    """Создать и настроить приложение."""
    app = CinemaApp(__name__, instance_relative_config=True)
    app.url_map.converters["int"] = SafeIntegerConverter
    app.config.from_mapping(
        SECRET_KEY=os.environ.get("CINEMA_SECRET_KEY"),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("CINEMA_SECURE_COOKIES", "0") == "1",
        MAX_CONTENT_LENGTH=64 * 1024,
        DEMO_EXPIRY=f"12/{(date.today().year + 2) % 100:02d}",
        DATABASE=str(Path(app.instance_path) / "cinema.db"),
        SEED_DEMO_ACCOUNTS=os.environ.get("CINEMA_SEED_DEMO", "0") == "1",
        BOOTSTRAP_ADMIN_PASSWORD=os.environ.get("CINEMA_ADMIN_PASSWORD"),
        REPORT_UTC_OFFSET_HOURS=DEFAULT_REPORT_UTC_OFFSET_HOURS,
        MAX_BOOKED_TICKETS=DEFAULT_MAX_BOOKED_TICKETS,
        LOGIN_MAX_FAILURES=DEFAULT_LOGIN_MAX_FAILURES,
        LOGIN_WINDOW_SECONDS=DEFAULT_LOGIN_WINDOW_SECONDS,
    )
    if test_config:
        app.config.update(test_config)

    Path(app.instance_path).mkdir(parents=True, exist_ok=True)
    _ensure_secret_key(app)
    app.extensions["login_throttle"] = LoginThrottle(
        app.config["LOGIN_MAX_FAILURES"], app.config["LOGIN_WINDOW_SECONDS"]
    )
    if app.config["SEED_DEMO_ACCOUNTS"] and not app.config.get("TESTING"):
        app.logger.warning(
            "Демо-аккаунттар қосулы (ашық құпиясөздермен). Тек оқу/демо ортасында қолданыңыз."
        )

    with app.app_context():
        init_db()
    register_routes(app)
    return app


if __name__ == "__main__":
    create_app().run(debug=False)
