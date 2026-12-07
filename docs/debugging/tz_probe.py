import sys
import tempfile
import sqlite3
from datetime import datetime, timedelta, timezone

sys.path.insert(0, "/home/claude/proj/fixed")
from pathlib import Path
from app import create_app

db = Path(tempfile.mkdtemp()) / "t.db"
app = create_app({"TESTING": True, "DATABASE": str(db), "SECRET_KEY": "x"})
astana = datetime.now(timezone(timedelta(hours=5))).replace(tzinfo=None)
start = astana - timedelta(hours=1)  # started 1 hour ago in Astana (UTC+5)
con = sqlite3.connect(db)
con.execute(
    "INSERT INTO showtimes(movie_id,hall,show_date,show_time,price) VALUES(1,'A',?,?,1000)",
    (start.strftime("%Y-%m-%d"), start.strftime("%H:%M")),
)
sid = con.execute("SELECT max(id) FROM showtimes").fetchone()[0]
con.commit()
c = app.test_client()
c.get("/")
with c.session_transaction() as s:
    t = s["csrf_token"]
c.post("/login", data={"username": "user", "password": "user123", "_csrf": t})
with c.session_transaction() as s:
    t = s["csrf_token"]
r = c.post(f"/showtimes/{sid}/book/1", data={"_csrf": t})
print(
    f"server clock={datetime.now():%H:%M}  Astana clock={astana:%H:%M}  show started {start:%H:%M} Astana -> POST book = {r.status_code}",
    "(302 = booked a show that already started!)"
    if r.status_code == 302
    else "(409 = blocked, correct)",
)
