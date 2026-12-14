"""TV Board: a screen for the room. Who's home, notes, reservations, and a slideshow of the
photos in Drop's "TV" folder. Phones post to it; any screen shows it.

Pages (relative to the app's root; the platform serves it at /tv/):
  /          the phone page: leave a note, add a reservation, see the board
  /screen    the TV screen: the board, then a slideshow while nothing changes

API:
  GET    api/board                       notes, reservations, who's home, the TV folder's photos,
                                         and Trip kit's plans for around today
  POST   api/notes        {text, hours}  leave a note (gone after `hours`)
  DELETE api/notes/{id}                  remove one (your own; the admin: any)
  POST   api/reservations {title, at, place}   at = Unix seconds; gone an hour after it starts
  DELETE api/reservations/{id}
  POST   api/setup                       create the TV folder in Drop (Drop is the admin's: the
                                         admin's session is passed on)

Changes need the header "X-TV: 1" (no cross-site posts). Anyone on the hotspot may post, like a
fridge whiteboard; posts carry the poster's who's who name. "Your own" = the same who's who
person, or the same browser (a random X-TV-Owner token the page keeps). The admin (signed in to
the admin panel) can remove anything. Platform decision 0027.

Today's plans (platform decision 0036): with TRIP_URL set, the board carries Trip kit's own
events and saved outside calendars for around today; the screen keeps today's and tomorrow's
in the box's time zone. Trip kit down or not installed = no plans, never an error.
"""
import datetime as dt
import json
import logging
import os
import re
import secrets
import time
import urllib.error
import urllib.request
from pathlib import Path

import anyio
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

log = logging.getLogger("tv")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

HERE = Path(__file__).parent
DATA = Path(os.getenv("DATA_DIR", "/data"))
BOARD = DATA / "board.json"
DROP_URL = os.getenv("DROP_URL", "http://drop:8000").rstrip("/")
DROP_PATH = os.getenv("DROP_PATH", "../drop/")
FOLDER = os.getenv("TV_FOLDER", "TV")
ADMIN_URL = os.getenv("ADMIN_URL", "").rstrip("/")
TRIP_URL = os.getenv("TRIP_URL", "").rstrip("/")      # Trip kit (http://trip:8000); empty = no plans

MAX_NOTE = 280               # characters
MAX_TITLE = 80
MAX_PLACE = 80
MAX_ITEMS = 50               # notes, and reservations, each
NOTE_HOURS = (1, 4, 12, 24, 72)
RES_GRACE = 3600             # a reservation stays up this long after it starts
RES_AHEAD = 60 * 86400       # and can be at most this far ahead
POST_GAP = 2                 # seconds between one owner's posts
ID_RE = re.compile(r"^[0-9a-f]{16}$")
PID_RE = re.compile(r"^[0-9a-f]{12}$")
TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{16,128}$")
OWNER_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")
WHO_RE = re.compile(r"^[A-Za-z0-9_-]{20,64}$")
IMAGE_RE = re.compile(r"^image/(jpeg|png|webp|gif|avif)$")   # what browsers show; HEIC isn't
CACHE_S = 10
TRIP_CACHE_S = 60            # Trip kit is asked at most once a minute (failures too)
MAX_PLANS = 40
PLANS_BEFORE, PLANS_AFTER = 14 * 3600, 62 * 3600   # "today or tomorrow" somewhere on Earth
PLANS_DAYS = 2               # dated plans (all day, floating): within this many days of the UTC date
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
HHMM_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


# ---------------- the board (one small JSON file) ----------------
class Board:
    def __init__(self):
        self.notes, self.reservations, self.version = [], [], 1
        try:
            d = json.loads(BOARD.read_text(encoding="utf-8"))
            self.notes = [n for n in d.get("notes", []) if isinstance(n, dict) and PID_RE.match(str(n.get("id", "")))]
            self.reservations = [r for r in d.get("reservations", [])
                                 if isinstance(r, dict) and PID_RE.match(str(r.get("id", "")))]
        except FileNotFoundError:
            pass
        except Exception as e:   # keep the damaged file for a human; start empty
            bad = BOARD.with_name(f"board.json.bad-{int(time.time())}")
            log.warning("could not read %s (%s); kept it as %s", BOARD, e, bad.name)
            try:
                BOARD.replace(bad)
            except OSError:
                pass
        self.last_post = {}

    def save(self):
        self.version += 1
        try:
            DATA.mkdir(parents=True, exist_ok=True)
            tmp = BOARD.with_suffix(".tmp")
            tmp.write_text(json.dumps({"notes": self.notes, "reservations": self.reservations},
                                      ensure_ascii=False, indent=1), encoding="utf-8")
            tmp.replace(BOARD)
        except OSError as e:
            log.warning("could not save %s: %s", BOARD, e)

    def sweep(self, now=None):
        now = time.time() if now is None else now
        notes = [n for n in self.notes if n["expires"] > now]
        res = [r for r in self.reservations if r["at"] + RES_GRACE > now]
        if len(notes) != len(self.notes) or len(res) != len(self.reservations):
            self.notes, self.reservations = notes, res
            self.save()


board = Board()
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


# ---------------- other services: who's who, who's home, admin, Drop ----------------
def _get_json(url, headers=None, method="GET", body=None, timeout=3):
    req = urllib.request.Request(url, method=method, headers={"Content-Type": "application/json", **(headers or {})},
                                 data=json.dumps(body).encode() if body is not None else None)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def _ask_me(forwarded, who_cookie):
    """The admin service's who's who answer for this person, or None."""
    headers = {"X-Forwarded-For": forwarded} if forwarded else {}
    if who_cookie:
        headers["Cookie"] = f"am_who={who_cookie}"
    try:
        d = _get_json(f"{ADMIN_URL}/api/me", headers)
        return d if d.get("known") else None
    except Exception:
        return None


def _ask_home():
    try:
        d = _get_json(f"{ADMIN_URL}/api/home")
        return {"tracking": bool(d.get("tracking")),
                "people": [{"name": str(p["name"])[:20], "avatar": str(p["avatar"])[:8]}
                           for p in d.get("people", [])[:60] if isinstance(p, dict) and p.get("name")]}
    except Exception:
        return {"tracking": False, "people": []}


def _ask_admin(token):
    try:
        req = urllib.request.Request(f"{ADMIN_URL}/api/admin/session", headers={"Cookie": f"am_admin={token}"})
        with urllib.request.urlopen(req, timeout=3) as r:
            return r.status == 200
    except Exception:
        return False


class DropRefused(Exception):
    pass


def _drop(method, path, body=None, cookie=None):
    headers = {"X-Drop": "1"}
    if cookie:
        headers["Cookie"] = f"am_admin={cookie}"
    try:
        return _get_json(f"{DROP_URL}{path}", headers, method, body, timeout=5)
    except urllib.error.HTTPError as e:
        if e.code == 403:
            raise DropRefused(json.load(e).get("detail") or "Drop refused.") from e
        raise


def _ask_trip():
    """Trip kit's GET api/trip, asked without cookies: the same answer anyone on the hotspot gets."""
    return _get_json(f"{TRIP_URL}/api/trip", timeout=3)


ask_me, ask_home, check_admin_token, drop_call, ask_trip = _ask_me, _ask_home, _ask_admin, _drop, _ask_trip   # tests replace these
_cache = {}


async def cached(key, fn, *args, ttl=CACHE_S):
    hit = _cache.get(key)
    if hit and hit[1] > time.monotonic():
        return hit[0]
    value = await anyio.to_thread.run_sync(fn, *args)
    if len(_cache) > 512:
        _cache.clear()
    _cache[key] = (value, time.monotonic() + ttl)
    return value


async def whois(request: Request):
    """{id, name, avatar} from who's who, or None (no name yet, or no admin service)."""
    if not ADMIN_URL:
        return None
    who = request.cookies.get("am_who", "")
    who = who if WHO_RE.match(who) else ""
    fwd = request.headers.get("x-forwarded-for", "")
    me = await cached(("me", fwd, who), ask_me, fwd, who)
    return {"id": me["id"], "name": me["name"], "avatar": me["avatar"]} if me else None


async def is_admin(request: Request):
    token = request.cookies.get("am_admin", "")
    if not ADMIN_URL or not TOKEN_RE.match(token):
        return False
    return await cached(("admin", token), check_admin_token, token, ttl=30)


async def home():
    if not ADMIN_URL:
        return {"tracking": False, "people": []}
    return await cached(("home",), ask_home)


def find_folder(items):
    want = FOLDER.casefold()
    return next((i for i in items if i.get("kind") == "folder" and not i.get("parent")
                 and str(i.get("name", "")).strip().casefold() == want and ID_RE.match(str(i.get("id", "")))), None)


def photos_in(items, folder_id):
    """Images in the folder or any folder below it, newest first."""
    below, todo = {folder_id}, [folder_id]
    while todo:
        fid = todo.pop()
        for i in items:
            if i.get("kind") == "folder" and i.get("parent") == fid and i.get("id") not in below \
                    and ID_RE.match(str(i.get("id", ""))):
                below.add(i["id"])
                todo.append(i["id"])
    out = [i for i in items if i.get("kind") == "file" and i.get("parent") in below
           and IMAGE_RE.match(str(i.get("type", ""))) and ID_RE.match(str(i.get("id", "")))]
    return [{"id": i["id"], "name": str(i.get("name", ""))[:200]}
            for i in sorted(out, key=lambda i: -float(i.get("created") or 0))[:500]]


async def photos():
    try:
        data = await cached(("drop",), drop_call, "GET", "/api/items", ttl=15)
    except Exception as e:
        log.warning("can't list Drop: %s", e)
        return {"available": False, "folder": None, "items": []}
    items = [i for i in data.get("items", []) if isinstance(i, dict)]
    folder = find_folder(items)
    return {"available": True, "folder": {"id": folder["id"], "name": folder["name"]} if folder else None,
            "items": photos_in(items, folder["id"]) if folder else []}


# ---------------- today's plans from Trip kit ----------------
def _day(v):
    try:
        return dt.date.fromisoformat(v) if isinstance(v, str) and DATE_RE.match(v) else None
    except ValueError:
        return None


def _epoch(v):
    return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 < v < 1e11 else None


def plan_of(e, now):
    """One Trip kit event (own or outside) -> the small shape the screen shows, or None if it
    can't be today or tomorrow anywhere (or isn't an event we understand)."""
    if not isinstance(e, dict):
        return None
    title = clean(e.get("title") or "", MAX_TITLE)
    if not title:
        return None
    src = e.get("source")
    out = {"title": title, "place": clean(e.get("place") or "", MAX_PLACE), "all_day": False, "date": None,
           "end_date": None, "start": None, "end": None, "floating_time": None,
           "source": {"name": clean(src.get("name") or "", 40),
                      "color": src["color"] if COLOR_RE.match(str(src.get("color", ""))) else None}
           if isinstance(src, dict) else None}
    today = dt.datetime.fromtimestamp(now, dt.timezone.utc).date()
    lo, hi = today - dt.timedelta(days=PLANS_DAYS), today + dt.timedelta(days=PLANS_DAYS)
    start = _epoch(e.get("start"))
    if e.get("all_day"):                         # Trip kit's end_date is the last day (inclusive)
        first = _day(e.get("date"))
        if not first:
            return None
        last = max(first, _day(e.get("end_date")) or first)
        if first > hi or last < lo:
            return None
        out.update(all_day=True, date=first.isoformat(), end_date=last.isoformat())
    elif start is not None:                      # a moment: Unix seconds
        end = _epoch(e.get("end"))
        end = end if end and end > start else None
        if start > now + PLANS_AFTER or (end or start) < now - PLANS_BEFORE:
            return None
        out.update(start=start, end=end)
    else:                                        # floating: the same clock time in any zone
        d, t = _day(e.get("date")), e.get("time")
        if not d or not isinstance(t, str) or not HHMM_RE.match(t) or not lo <= d <= hi:
            return None
        out.update(date=d.isoformat(), floating_time=t)
    return out


def _plan_key(p):
    if p["start"] is not None:
        return p["start"]
    secs = int(dt.datetime.combine(dt.date.fromisoformat(p["date"]), dt.time(), dt.timezone.utc).timestamp())
    if p["floating_time"]:
        h, m = p["floating_time"].split(":")
        secs += int(h) * 3600 + int(m) * 60
    return secs


def _trip_or_none():
    try:
        return ask_trip()
    except Exception as e:
        log.info("can't reach Trip kit: %s", e)
        return None


async def plans(now=None):
    """Trip kit's own events and outside calendars that could be today or tomorrow somewhere,
    soonest first. [] without Trip kit (not set, down, or an answer we don't understand)."""
    if not TRIP_URL:
        return []
    data = await cached(("trip",), _trip_or_none, ttl=TRIP_CACHE_S)
    if not isinstance(data, dict):
        return []
    now = time.time() if now is None else now
    events = [e for key in ("events", "outside") if isinstance(data.get(key), list) for e in data[key]]
    out = [p for p in (plan_of(e, now) for e in events[:2000]) if p]
    return sorted(out, key=_plan_key)[:MAX_PLANS]


# ---------------- API ----------------
def need_header(request: Request):
    if request.headers.get("x-tv") != "1":
        raise HTTPException(403, "Missing request header.")


def owner_token(request: Request):
    tok = request.headers.get("x-tv-owner", "")
    return tok if OWNER_RE.match(tok) else None


def mine(item, who, tok):
    return bool((who and item.get("who") == who["id"]) or (tok and item.get("tok") == tok))


def public(item, who, tok):
    return {k: v for k, v in item.items() if k not in ("who", "tok")} | {"mine": mine(item, who, tok)}


@app.get("/api/board")
async def get_board(request: Request):
    board.sweep()
    who, tok = await whois(request), owner_token(request)
    return {"version": board.version,
            "notes": [public(n, who, tok) for n in sorted(board.notes, key=lambda n: -n["created"])],
            "reservations": [public(r, who, tok) for r in sorted(board.reservations, key=lambda r: r["at"])],
            "home": await home(), "photos": await photos(), "drop_path": DROP_PATH, "folder_name": FOLDER,
            "plans": await plans(),
            "me": who, "admin": await is_admin(request), "note_hours": list(NOTE_HOURS)}


def clean(text, limit, multiline=False):
    text = "".join(ch for ch in str(text) if ch >= " " or (multiline and ch == "\n"))
    text = "\n".join(" ".join(line.split()) for line in text.strip().split("\n")) if multiline else " ".join(text.split())
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text[:limit]


async def poster(request: Request):
    need_header(request)
    who, tok = await whois(request), owner_token(request)
    if not who and not tok:
        raise HTTPException(400, "Reload the page and try again.")
    if time.time() - board.last_post.get(who["id"] if who else tok, 0) < POST_GAP:
        raise HTTPException(429, "One moment between posts.")
    return who, tok


def new_item(who, tok, **fields):
    """A post that passed its checks (only these count towards the gap between posts)."""
    if len(board.last_post) > 1000:
        board.last_post.clear()
    board.last_post[who["id"] if who else tok] = time.time()
    return {"id": secrets.token_hex(6), "by": {"name": who["name"], "avatar": who["avatar"]} if who else None,
            "who": who["id"] if who else None, "tok": tok, "created": time.time(), **fields}


class Note(BaseModel):
    text: str
    hours: int = 24


@app.post("/api/notes")
async def add_note(body: Note, request: Request):
    who, tok = await poster(request)
    text = clean(body.text, MAX_NOTE + 1, multiline=True)
    if not text:
        raise HTTPException(400, "Write something first.")
    if len(text) > MAX_NOTE:
        raise HTTPException(400, f"Keep it to {MAX_NOTE} characters.")
    if body.hours not in NOTE_HOURS:
        raise HTTPException(400, "Pick how long it stays up.")
    board.sweep()
    note = new_item(who, tok, text=text, expires=time.time() + body.hours * 3600)
    board.notes = (board.notes + [note])[-MAX_ITEMS:]
    board.save()
    return public(note, who, tok)


class Reservation(BaseModel):
    title: str
    at: float
    place: str = ""


@app.post("/api/reservations")
async def add_reservation(body: Reservation, request: Request):
    who, tok = await poster(request)
    title, place = clean(body.title, MAX_TITLE), clean(body.place, MAX_PLACE)
    if not title:
        raise HTTPException(400, "What's the reservation for?")
    now = time.time()
    if not (now - RES_GRACE < body.at < now + RES_AHEAD):
        raise HTTPException(400, "Pick a time in the next 60 days.")
    board.sweep()
    res = new_item(who, tok, title=title, place=place, at=float(int(body.at)))
    board.reservations = sorted(board.reservations + [res], key=lambda r: r["at"])[:MAX_ITEMS]
    board.save()
    return public(res, who, tok)


async def remove(kind, iid, request):
    need_header(request)
    items = getattr(board, kind)
    item = next((i for i in items if i["id"] == iid), None) if PID_RE.match(iid) else None
    if not item:
        raise HTTPException(404, "It's already gone.")
    if not mine(item, await whois(request), owner_token(request)) and not await is_admin(request):
        raise HTTPException(403, "Only whoever posted it (or the admin) can take it down.")
    setattr(board, kind, [i for i in items if i["id"] != iid])
    board.save()
    return {"ok": True}


@app.delete("/api/notes/{iid}")
async def delete_note(iid: str, request: Request):
    return await remove("notes", iid, request)


@app.delete("/api/reservations/{iid}")
async def delete_reservation(iid: str, request: Request):
    return await remove("reservations", iid, request)


@app.post("/api/setup")
async def setup(request: Request):
    """Create the TV folder in Drop. Drop is the admin's (platform decision 0026), so the
    person's admin session is passed on; anyone else gets Drop's 403."""
    need_header(request)
    token = request.cookies.get("am_admin", "")
    try:
        data = await anyio.to_thread.run_sync(drop_call, "GET", "/api/items")
        folder = find_folder([i for i in data.get("items", []) if isinstance(i, dict)])
        if not folder:
            folder = await anyio.to_thread.run_sync(
                lambda: drop_call("POST", "/api/folders", {"name": FOLDER, "parent": None},
                                  cookie=token if TOKEN_RE.match(token) else None))
            log.info("created the %s folder in Drop", FOLDER)
    except DropRefused as e:
        raise HTTPException(403, str(e))
    except Exception as e:
        log.warning("Drop setup failed: %s", e)
        raise HTTPException(503, "Can't reach Drop right now. Is it running?")
    _cache.pop(("drop",), None)
    return {"folder": {"id": folder["id"], "name": folder["name"]}}


@app.exception_handler(HTTPException)
async def http_error(_req, exc):
    return JSONResponse({"detail": exc.detail}, status_code=exc.status_code, headers=exc.headers)


@app.get("/")
async def index():
    return FileResponse(HERE / "static" / "index.html", headers={"Cache-Control": "no-cache"})


@app.get("/screen")
async def screen():
    return FileResponse(HERE / "static" / "screen.html", headers={"Cache-Control": "no-cache"})
