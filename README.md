# TV Board

A screen for the room, for [AirplaneMode](https://github.com/jessewolcott/airplanemode). Put
`http://airplane.mode:8080/tv/screen` on a TV, a laptop or a tablet and it shows:

- **the time and date**, big enough to read from the bed;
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

<sub>Screenshots from the laptop dev stack; not yet tried on a real TV or the R6S's HDMI port.</sub>

## Running it

On the box it runs from the platform repo (`compose.yaml`, service `tv`, at `/tv/`).

Standalone, with Drop built from `../airplanemode-drop`:

```sh
docker compose up -d --build     # http://localhost:8775 (screen: /screen), Drop http://localhost:8766
python tests/test_tv.py          # API tests (CI runs these before building the image)
```

Standalone there's no admin service: nobody is listed as home and posts have no names.

## Not yet

The R6S has an HDMI port: showing `/tv/screen` there by itself when a TV is plugged in (a kiosk
browser) is the next step, and needs the hardware to test.
