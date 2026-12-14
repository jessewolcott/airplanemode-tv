# TV Board: how it's built

For LLMs and engineers changing this app. The code wins when this disagrees; fix the notes.
Kept out of the image by `.dockerignore`.

## Files

| File | What |
|---|---|
| `app.py` | FastAPI: the board store, calls to the admin service, Drop and Trip kit, the API, the two pages |
| `static/index.html` | Phone page (`/tv/`): *On the TV* (platform's TV switch), note and reservation forms, the board with *remove* on your own, who's home, the TV folder's status |
| `static/screen.html` | TV page (`/tv/screen`): board (with Trip kit's plans) ⇄ slideshow |
| `tests/test_tv.py` | API tests with fakes for the admin service, Drop and Trip kit |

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
- `GET TRIP_URL/api/trip` (only when `TRIP_URL` is set; no cookies, 3 s timeout) → `plans()`.
  Cached 60 s, and a failure is cached too (`_trip_or_none` returns None), so a dead Trip kit
  costs one try a minute. See *Plans* below.
Tests replace `ask_me`, `ask_home`, `check_admin_token`, `drop_call`, `ask_trip`.

## Plans (platform decision 0036)

`plans()` takes Trip kit's `events` (own: `all_day`, `date`, `start`/`end` epochs) and
`outside` (saved outside calendars: `all_day` + `date`/`end_date` where `end_date` is the last
day, inclusive; `floating` + `date`/`time`; or `start`/`end` epochs) and keeps what could be
today or tomorrow in any time zone: epochs with `start <= now + 62 h` and `(end or start) >=
now − 14 h`; dated ones (all day, floating) overlapping the UTC date ± 2 days. Each becomes
`{title (≤ 80), place (≤ 80), all_day, date, end_date, start, end, floating_time, source:
{name, color (#rrggbb or null)} | null}`; unused fields are null. Notes, `going`, ids and
owner fields are not passed on. Sorted by start (dated: UTC midnight + floating time), ≤ 40.

## API

`GET api/board` → `version`, `notes` (newest first), `reservations` (soonest first), `home`,
`photos` (`available`, `folder`, `items`), `drop_path`, `folder_name`, `plans`, `me`, `admin`,
`note_hours`. Each item has `mine` instead of `who`/`tok`.
`POST api/notes {text, hours}`, `POST api/reservations {title, at, place}`: need `X-TV: 1` and
either a who's who name or an `X-TV-Owner` token (else 400); 429 within 2 s of the same owner's
last accepted post. `DELETE api/notes/{id}`, `DELETE api/reservations/{id}`: 404 if gone, 403
unless `mine` or admin. `POST api/setup`: 403 for non-admins (Drop's answer), 503 if Drop is down.

## The screen

Polls `api/board` every 10 s, ticks every second. Board for 45 s, then (if there are photos)
up to 8 photos × 12 s, then the board again. A post that wasn't there before shows the board for
90 s. Photos load from `drop_path + api/files/<id>` into two stacked `<img>`s that cross-fade with
a slow zoom; `cover` when the photo's shape is close to the screen's, else `contain`.

Plans: the page runs in the box's time zone (the kiosk's Chromium) and splits `plans` into
*Today* (all-day events covering today; timed/floating ones starting before tomorrow that
aren't over: `end`, else start + 1 h) and *Tomorrow* (starting tomorrow; an all-day event
already under *Today* isn't repeated). All day first, then by time. With plans the board has
three columns (plans 1.3fr, coming up 1fr, notes .9fr); the plans column runs down to the
bottom of the board (who's home sits under the other two columns: grid areas "plans res notes"
/ "plans home home"), and the rows are compact (time before the title, details below; about
four rows plus both headings at 1080p and 720p). Without plans, the old two columns. `renderPlans()` runs last in
`renderBoard()` and removes rows until the column fits (tomorrow down to one, today down to
two, then tomorrow, then today), with one "+ N more in Trip kit: <addr>/trip/" line. Burn-in:
the board moves a few pixels every minute. The pointer and corner buttons hide after 3 s; a click
during the slideshow shows the board. Wake lock where the browser offers it.

## On the TV (phone page; platform decision 0036)

Only the platform is involved, with relative URLs. `loadTvOut()` reads `../api/tv-out` (on
load and every 10 s); the section shows only when `kiosk` and `connected` are true. While it
shows, `pollTvState()` long-polls `../api/tv/state?since=<v>` (the kiosk's TV player; 5 s
pause after an error) and re-reads `tv-out` whenever `v` changes. What's on: a film
(`playing.title`, `by`), else photos (`photos.title`, count, `by`), plus the app in the frame
(`app.name`, `by`, `since`; "Underneath:" when a film or photos cover it), else *TV Board*;
quiet hours when `quiet.now`. Buttons: *Show <name>* for each entry in `apps` that isn't on,
and *Back to TV Board* when an app is on: `PUT ../api/tv-out/app {"app": id | null}` with
`X-AirplaneMode: 1`; the answer is the new `tv-out`. Errors (`detail`, e.g. 409 "The TV isn't
on") go in `#tvMsg`. `show` false (TV Board switched off for the TV) = a note and no buttons.
