"""Driver: browser-like POST to /register (only fields that the form really renders)."""

import sys
import tempfile

sys.path.insert(0, "/home/claude/proj/orig")
from pathlib import Path
from app import create_app

app = create_app(
    {"TESTING": True, "DATABASE": str(Path(tempfile.mkdtemp()) / "t.db"), "SECRET_KEY": "x"}
)
client = app.test_client()
client.get("/register")
with client.session_transaction() as s:
    token = s["csrf_token"]
resp = client.post(
    "/register",
    data={
        "_csrf": token,
        "full_name": "Ораз Димаш",  # username field does not exist in the HTML form
        "password": "Passw0rdX1",
        "password_confirm": "Passw0rdX1",
    },
)
print("HTTP status:", resp.status_code)
