import sys
import tempfile

sys.path.insert(0, "/home/claude/proj/CinemaIS")
from pathlib import Path
from html.parser import HTMLParser
from app import create_app

app = create_app(
    {"TESTING": True, "DATABASE": str(Path(tempfile.mkdtemp()) / "t.db"), "SECRET_KEY": "x"}
)
PW = {"user": "user123", "cashier": "cashier123", "manager": "manager123", "admin": "admin123"}


class F(HTMLParser):
    def __init__(s):
        super().__init__()
        s.forms = []
        s.cur = None

    def handle_starttag(s, t, a):
        a = dict(a)
        if t == "form":
            s.cur = {"action": a.get("action"), "method": a.get("method", "get"), "fields": []}
            s.forms.append(s.cur)
        elif s.cur is not None and t in ("input", "select", "textarea") and a.get("name"):
            s.cur["fields"].append(a["name"])

    def handle_endtag(s, t):
        if t == "form":
            s.cur = None


def forms(role, path):
    c = app.test_client()
    if role:
        c.get("/")
        with c.session_transaction() as s:
            t = s["csrf_token"]
        c.post("/login", data={"username": role, "password": PW[role], "_csrf": t})
    p = F()
    p.feed(c.get(path).get_data(as_text=True))
    return p.forms


for role, path in [
    (None, "/login"),
    (None, "/register"),
    ("manager", "/manage"),
    ("cashier", "/cashier?showtime_id=1"),
    ("admin", "/admin/users"),
]:
    for f in forms(role, path):
        if f["method"].lower() == "post":
            print(
                f"{role or 'guest':8} {path:26} POST {f['action'] or '(same URL)'}  fields={sorted(set(f['fields']))}"
            )
