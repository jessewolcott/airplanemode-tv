"""TV Board API tests.  Run: python tests/test_tv.py"""
import os
import re
import sys
import tempfile
import time
from pathlib import Path

os.environ.update(DATA_DIR=tempfile.mkdtemp(prefix="tv-test-"), ADMIN_URL="http://admin.test")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

import app as tv  # noqa: E402

A, B = "A" * 24, "B" * 24                 # two browsers' owner tokens
H = {"X-TV": "1", "X-TV-Owner": A}
HB = {"X-TV": "1", "X-TV-Owner": B}
ADMIN = "a" * 32
SAM = {"id": "1" * 16, "name": "Sam", "avatar": "🦊", "known": True}
people = {}                               # am_who cookie -> who's who answer

TVF, SUB = "f" * 16, "e" * 16
drop_state = {"items": [], "created": [], "read_only": True}


def fake_drop(method, path, body=None, cookie=None):
    if method == "GET" and path == "/api/items":
        return {"items": drop_state["items"]}
    if method == "POST" and path == "/api/folders":
        if drop_state["read_only"] and cookie != ADMIN:
            raise tv.DropRefused("Only the admin can add or change things in Drop.")
        f = {"id": "d" * 16, "kind": "folder", "name": body["name"], "parent": None}
        drop_state["items"].append(f)
        drop_state["created"].append(f)
        return f
    raise AssertionError((method, path))


def ok(r, code=200):
    assert r.status_code == code, (r.status_code, r.text)
    return r.json()


def reset():
    tv.board.notes, tv.board.reservations, tv.board.last_post = [], [], {}
    tv._cache.clear()
    c.cookies.clear()


def note(text="Gone to the beach", hours=24, headers=H):
    return c.post("/api/notes", json={"text": text, "hours": hours}, headers=headers)


def test_pages():
    for path in ("/", "/screen"):
        html = c.get(path).text
        assert '"api/board' in html and '"/api/' not in html, path
        assert not re.search(r'(src|href)="(https?:|//|/[^/])', html), (path, re.findall(r'(?:src|href)="[^"]*"', html))
        links = re.findall(r'<a class="am-home" href="([^"]*)" aria-label="AirplaneMode home"', html)
        assert links == ["../"], (path, links)


def test_notes_and_owners():
    reset()
    assert c.post("/api/notes", json={"text": "x", "hours": 24}).status_code == 403      # no header
    assert c.post("/api/notes", json={"text": "x", "hours": 24}, headers={"X-TV": "1"}).status_code == 400  # no owner
    for bad in [{"text": "   ", "hours": 24}, {"text": "x" * 281, "hours": 24}, {"text": "x", "hours": 5}]:
        assert c.post("/api/notes", json=bad, headers=H).status_code == 400, bad
    n = ok(note("  Back   by 5 \n\n\n\nkey under the plant\x07 "))
    assert n["text"] == "Back by 5\n\nkey under the plant" and n["mine"] and n["by"] is None, n
    assert "tok" not in n and "who" not in n
    assert abs(n["expires"] - time.time() - 24 * 3600) < 5
    assert note(headers=H).status_code == 429                                              # too quick
    b = ok(c.get("/api/board", headers=HB))
    assert [x["mine"] for x in b["notes"]] == [False]
    # someone else can't remove it; the poster and the admin can
    assert c.delete(f"/api/notes/{n['id']}", headers=HB).status_code == 403
    ok(c.delete(f"/api/notes/{n['id']}", headers=H))
    assert c.delete(f"/api/notes/{n['id']}", headers=H).status_code == 404
    tv.board.last_post.clear()
    n2 = ok(note(headers=HB))
    c.cookies.set("am_admin", ADMIN)
    ok(c.delete(f"/api/notes/{n2['id']}", headers=H))
    assert ok(c.get("/api/board"))["notes"] == []


def test_whos_who_names_and_ownership_across_browsers():
    reset()
    c.cookies.set("am_who", "w" * 30)
    people["w" * 30] = SAM
    n = ok(note("Pizza tonight?"))
    assert n["by"] == {"name": "Sam", "avatar": "🦊"} and n["mine"]
    # Sam on another browser (another owner token, same person): still Sam's
    tv._cache.clear()
    assert ok(c.get("/api/board", headers=HB))["notes"][0]["mine"] is True
    ok(c.delete(f"/api/notes/{n['id']}", headers=HB))
    people.clear()


def test_reservations():
    reset()
    now = time.time()
    for bad in [{"title": "", "at": now + 600}, {"title": "Dinner", "at": now - 7200}, {"title": "Dinner", "at": now + 61 * 86400}]:
        assert c.post("/api/reservations", json=bad, headers=H).status_code == 400, bad
    later = ok(c.post("/api/reservations", json={"title": "Ferry", "at": now + 7200, "place": "Pier 3"}, headers=H))
    tv.board.last_post.clear()
    soon = ok(c.post("/api/reservations", json={"title": " Dinner  at Luigi's ", "at": now + 600}, headers=H))
    assert soon["title"] == "Dinner at Luigi's" and soon["place"] == "" and later["place"] == "Pier 3"
    assert [r["title"] for r in ok(c.get("/api/board"))["reservations"]] == ["Dinner at Luigi's", "Ferry"]   # soonest first
    # an hour after it started, it's gone
    tv.board.sweep(now + 600 + tv.RES_GRACE + 1)
    assert [r["title"] for r in tv.board.reservations] == ["Ferry"]
    assert c.delete(f"/api/reservations/{later['id']}", headers=HB).status_code == 403
    ok(c.delete(f"/api/reservations/{later['id']}", headers=H))


def test_notes_expire_and_survive_a_restart():
    reset()
    n = ok(note("Keys on the hook", hours=1))
    tv.board.last_post.clear()
    ok(c.post("/api/reservations", json={"title": "Museum", "at": time.time() + 3600}, headers=H))
    again = tv.Board()
    assert [x["text"] for x in again.notes] == ["Keys on the hook"] and len(again.reservations) == 1
    again.sweep(time.time() + 3601)
    assert again.notes == [] and len(again.reservations) == 1
    ok(c.delete(f"/api/notes/{n['id']}", headers=H))


def test_a_damaged_board_is_kept_not_overwritten():
    reset()
    tv.BOARD.write_text("{not json", encoding="utf-8")
    b = tv.Board()
    assert b.notes == [] and not tv.BOARD.exists()
    assert any(p.name.startswith("board.json.bad-") for p in tv.DATA.iterdir())


def test_whos_home_and_photos():
    reset()
    tv.ask_home = lambda: {"tracking": True, "people": [{"name": "Kim", "avatar": "🐙"}]}
    drop_state["items"] = [
        {"id": TVF, "kind": "folder", "name": "tv", "parent": None},
        {"id": SUB, "kind": "folder", "name": "Beach", "parent": TVF},
        {"id": "1" * 16, "kind": "file", "name": "a.jpg", "type": "image/jpeg", "parent": TVF, "created": 1},
        {"id": "2" * 16, "kind": "file", "name": "b.webp", "type": "image/webp", "parent": SUB, "created": 3},
        {"id": "3" * 16, "kind": "file", "name": "c.heic", "type": "image/heic", "parent": TVF, "created": 2},
        {"id": "4" * 16, "kind": "file", "name": "d.mp4", "type": "video/mp4", "parent": TVF, "created": 4},
        {"id": "5" * 16, "kind": "file", "name": "e.jpg", "type": "image/jpeg", "parent": None, "created": 5},
    ]
    b = ok(c.get("/api/board"))
    assert b["home"]["people"] == [{"name": "Kim", "avatar": "🐙"}]
    assert b["photos"]["folder"] == {"id": TVF, "name": "tv"} and b["drop_path"] == "../drop/"
    assert [p["name"] for p in b["photos"]["items"]] == ["b.webp", "a.jpg"]   # images below TV only, newest first, no HEIC
    # Drop down: the board still works
    tv._cache.clear()
    tv.drop_call = lambda *a, **k: (_ for _ in ()).throw(OSError("refused"))
    try:
        b = ok(c.get("/api/board"))
        assert b["photos"] == {"available": False, "folder": None, "items": []}
    finally:
        tv.drop_call = fake_drop
    # no admin service: nobody home, nobody named, posting still works
    tv.ADMIN_URL = ""
    try:
        tv._cache.clear()
        assert ok(c.get("/api/board"))["home"] == {"tracking": False, "people": []}
        ok(note("standalone"))
    finally:
        tv.ADMIN_URL = "http://admin.test"


def test_setup_needs_the_admin():
    reset()
    drop_state["items"], drop_state["created"] = [], []
    assert c.post("/api/setup").status_code == 403                                  # header
    r = c.post("/api/setup", headers=H)
    assert r.status_code == 403 and "admin" in r.json()["detail"], r.text
    c.cookies.set("am_admin", ADMIN)
    f = ok(c.post("/api/setup", headers=H))["folder"]
    assert f["name"] == "TV" and len(drop_state["created"]) == 1
    ok(c.post("/api/setup", headers=H))                                               # there already
    assert len(drop_state["created"]) == 1
    assert ok(c.get("/api/board"))["photos"]["folder"]["name"] == "TV"


def fake_me(fwd, who):
    return people.get(who)


if __name__ == "__main__":
    tv.ask_me = fake_me
    tv.check_admin_token = lambda t: t == ADMIN
    tv.ask_home = lambda: {"tracking": False, "people": []}
    tv.drop_call = fake_drop
    with TestClient(tv.app) as c:
        for name, fn in list(globals().items()):
            if name.startswith("test_"):
                fn()
                print("ok  ", name)
