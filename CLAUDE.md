# TV Board (airplanemode-tv): notes for Claude

An AirplaneMode app: a screen for the room (who's home, notes, reservations, today's and
tomorrow's plans from Trip kit, a slideshow of Drop's TV folder), and on the phone page the
*On the TV* switch for the box's HDMI TV (platform decision 0036). The platform repo is `../airplanemode` (read its `CLAUDE.md` and
`docs/app-contract.md`); this app is platform decision 0027. How it's built: `llm/`.

## Commands

```powershell
.venv\Scripts\python tests\test_tv.py      # API tests (CI runs them)
docker compose up -d --build               # standalone: http://localhost:8775, screen /screen, Drop :8766
# in the platform's dev stack (from ../airplanemode): http://localhost:8080/tv/ and /tv/screen
```

## Rules the code depends on

- Pages use **relative URLs** (`api/board`, `../drop/`); a test checks it. Both pages carry the
  home button (app contract item 10); the screen's sits in a corner that hides when idle.
- Changes need `X-TV: 1`. "Your own" post = same who's who person (`who` = their `/api/me` id)
  **or** same browser (`tok` = the page's random `X-TV-Owner`, kept in `localStorage` as
  `tv.owner`). `who`/`tok` never leave the server (`public()`); the page gets `mine`.
- The admin (am_admin cookie checked with `ADMIN_URL/api/admin/session`) may remove any post.
- Who's home comes from the platform's `GET /api/home` only (names and emoji of people here
  now). Never add times, MACs or "last seen" to the TV: that's Lost & found, admin only.
- Drop is read-only for non-admins (platform decision 0026): `api/setup` passes the admin's
  cookie on and turns Drop's 403 into a 403.
- Only a post that passes its checks counts towards the 2-second gap between posts.
- Plans come from Trip kit's `GET /api/trip` (`TRIP_URL`, no cookies, cached 60 s, failures
  too). Trip kit down, slow or odd = `plans: []`, never an error. Outside all-day `end_date`
  is the **last** day (inclusive), as Trip kit sends it. The server keeps what could be
  today/tomorrow anywhere; the screen (box's time zone) picks local today and tomorrow.
- *On the TV* talks to the platform only, with relative URLs: `../api/tv-out`,
  `PUT ../api/tv-out/app` (header `X-AirplaneMode: 1`), `../api/tv/state` (long-poll). It's
  hidden unless `kiosk` and `connected`; TV Board's server isn't involved.
- Mark anything not checked on real hardware (a real TV, the R6S's HDMI) as untested.

## Releasing

Push a `vX.Y.Z` tag. CI tests, then publishes `ghcr.io/jessewolcott/airplanemode-tv:X.Y.Z`
(arm64 + amd64). **Ask Jesse before pushing a release tag.** Then bump the pin in the platform's
`compose.yaml`. Commit messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
