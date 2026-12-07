import sys
import tempfile
import traceback

sys.path.insert(0, "/home/claude/proj/orig")
from pathlib import Path
import validators
from app import create_app

orig_username = validators.username


def traced(value):
    try:
        return orig_username(value)
    except validators.ValidationError:
        traceback.print_exc()
        raise


validators.username = traced
app = create_app(
    {"TESTING": True, "DATABASE": str(Path(tempfile.mkdtemp()) / "t.db"), "SECRET_KEY": "x"}
)
c = app.test_client()
c.get("/register")
with c.session_transaction() as s:
    t = s["csrf_token"]
c.post(
    "/register",
    data={
        "_csrf": t,
        "full_name": "Ораз Димаш",
        "password": "Passw0rdX1",
        "password_confirm": "Passw0rdX1",
    },
)
