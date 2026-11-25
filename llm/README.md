# TV Board: how it's built

For LLMs and engineers changing this app. The code wins when this disagrees; fix the notes.
Kept out of the image by `.dockerignore`.

## Files

| File | What |
|---|---|
| `app.py` | FastAPI: the board store, calls to the admin service and Drop, the API, the two pages |
| `static/index.html` | Phone page (`/tv/`): note and reservation forms, the board with *remove* on your own, who's home, the TV folder's status |
| `static/screen.html` | TV page (`/tv/screen`): board ⇄ slideshow |
| `tests/test_tv.py` | API tests with fakes for the admin service and Drop |

## Data

`/data/board.json`: `{"notes": [...], "reservations": [...]}`, written atomically (`.tmp` then
replace) on every change. A damaged file is renamed `board.json.bad-<time>` and the board starts
empty. Items: `id` (12 hex), `by` (`{name, avatar}` or null), `who` (who's who id or null),
`tok` (browser owner token or null), `created`; notes add `text` (≤ 280, newlines kept, runs of
blank lines folded) and `expires` (`hours` ∈ 1/4/12/24/72); reservations add `title` (≤ 80),
`place` (≤ 80), `at` (Unix seconds, from now − 1 h to now + 60 days). `sweep()` drops notes past
`expires` and reservations an hour after `at`; at most 50 of each.

## Other services (all optional: the board works without them)

- `GET ADMIN_URL/api/me` with the request's `X-Forwarded-For` and `am_who` cookie → poster's
  name/picture and `who` id (`whois()`, cached 10 s).
- `GET ADMIN_URL/api/home` → `{tracking, people: [{name, avatar}]}` (cached 10 s).
- `GET ADMIN_URL/api/admin/session` with `am_admin` → admin or not (cached 30 s).
- `GET DROP_URL/api/items` (cached 15 s) → the top-level folder named `TV_FOLDER` (any case) and
  the images below it (`image/jpeg|png|webp|gif|avif`, newest first, ≤ 500). HEIC is skipped.
- `POST DROP_URL/api/folders` from `api/setup`, with the admin's cookie.
Tests replace `ask_me`, `ask_home`, `check_admin_token`, `drop_call`.

## API

`GET api/board` → `version`, `notes` (newest first), `reservations` (soonest first), `home`,
`photos` (`available`, `folder`, `items`), `drop_path`, `folder_name`, `me`, `admin`,
`note_hours`. Each item has `mine` instead of `who`/`tok`.
`POST api/notes {text, hours}`, `POST api/reservations {title, at, place}`: need `X-TV: 1` and
either a who's who name or an `X-TV-Owner` token (else 400); 429 within 2 s of the same owner's
last accepted post. `DELETE api/notes/{id}`, `DELETE api/reservations/{id}`: 404 if gone, 403
unless `mine` or admin. `POST api/setup`: 403 for non-admins (Drop's answer), 503 if Drop is down.

## The screen

Polls `api/board` every 10 s, ticks every second. Board for 45 s, then (if there are photos)
up to 8 photos × 12 s, then the board again. A post that wasn't there before shows the board for
90 s. Photos load from `drop_path + api/files/<id>` into two stacked `<img>`s that cross-fade with
a slow zoom; `cover` when the photo's shape is close to the screen's, else `contain`. Burn-in:
the board moves a few pixels every minute. The pointer and corner buttons hide after 3 s; a click
during the slideshow shows the board. Wake lock where the browser offers it.
