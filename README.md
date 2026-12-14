# TV Board

A screen for the room, for [AirplaneMode](https://github.com/jessewolcott/airplanemode). Put
`http://airplane.mode:8080/tv/screen` on a TV, a laptop or a tablet and it shows:

- **the time and date**, big enough to read from the bed;
- **today and tomorrow** from [Trip kit](https://github.com/jessewolcott/airplanemode-tripkit):
  the trip's own events and its saved outside calendars (all-day, timed, floating), as many
  as fit, in the box's time zone. No Trip kit, or nothing planned: no section;
- **coming up**: reservations posted from phones ("Dinner at Luigi's · 19:30 · in 25 min"),
  gone an hour after they start;
- **notes** ("Gone to the beach, back by 5"), up for an hour to three days;
- **who's home**: the who's who name and picture of everyone whose phone is on the hotspot,
  unless they unticked it (platform decision 0027);
- **a slideshow** of the photos in Drop's **TV** folder whenever nothing new has been posted
  for a while, with the clock, the next reservation and the latest note on top. A new post
  brings the board straight back.

Phones use `http://airplane.mode:8080/tv/` to leave notes and reservations. Anyone on the
hotspot can post (posts carry their who's who name) and remove their own; the admin can remove
anything.

**On the TV** (the box's own HDMI port, platform decisions 0031, 0032, 0036): when a TV is
plugged into the box, the phone page says what's on it (TV Board, an app such as Party Quiz and
who put it there, a film or a photo slideshow) and has a button per app that has a TV page
("Show Party Quiz") and *Back to TV Board*. Anyone on the hotspot may switch it, like films.

Photos: the admin creates the TV folder (from the phone page, or in Drop) and puts JPEG, PNG,
WebP, GIF or AVIF photos in it; subfolders count too. iPhone HEIC photos don't show in a browser,
so they're skipped.

Nothing leaves the box, and it doesn't need the model. Notes and reservations live in a small
`board.json` on the app's volume.

<p align="center">
  <img src="docs/screenshots/screen.png" width="700" alt="The TV screen: the clock, coming up, notes and who's home">
</p>
<p align="center">
  <img src="docs/screenshots/phone.png" width="230" alt="The phone page: leave a note or a reservation">
</p>

<sub>Screenshots from a headless browser against stand-ins for Trip kit and the platform; not yet
tried on a real TV or the R6S's HDMI port.</sub>

## Running it

On the box it runs from the platform repo (`compose.yaml`, service `tv`, at `/tv/`).

Standalone, with Drop built from `../airplanemode-drop`:

```sh
docker compose up -d --build     # http://localhost:8775 (screen: /screen), Drop http://localhost:8766
python tests/test_tv.py          # API tests (CI runs these before building the image)
```

Standalone there's no admin service: nobody is listed as home, posts have no names and there's
no *On the TV* section. Without `TRIP_URL` there are no plans.

## Not yet

The box's kiosk (platform decision 0031) shows `/tv/screen` on a TV plugged into the R6S; that,
and the *On the TV* switch, are untested on the real hardware.
