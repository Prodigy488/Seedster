# WireLime

A LimeWire-style desktop app: search, then download over BitTorrent with a built-in engine (libtorrent).

- **Search** the Internet Archive out of the box. Results show size, seeders, leechers and a 0-5 star health rating.
- **Popular sites in one click**: Sites ▾ (next to the search box) → Browse popular sites. Tick the ones you
  want; tick or untick sites any time from the same menu. The list (`wirelime/catalog.py`) only contains
  sites checked to work with apps. Sites that block apps need Prowlarr or Jackett.
- **Categories**: results are sorted into Movies, TV, Music, Games, Software, Books, Anime, Adult and Other. Pick one next to the search box to filter. Adult results stay hidden until you choose that category.
- **LimeWire-style window**: icon tabs along the top, Category and Site filter lists on the left, a downloads pane under the results, and a new light **Classic** theme (View → Theme).
- **Add a site by address only**: paste `https://site.example`; WireLime finds the site's search (OpenSearch, its search form, or common patterns), tries it, and adds it if it returns results.
- **Stream while it downloads**: Stream button (or right-click a result or a download, or the Stream button in the Add window). WireLime downloads the movie in order and serves it to VLC, mpv or your default player, and skipping around works.
- **New look in 0.8**: a lighter, more see-through glass, a new glossy-orb logo with a Bahnschrift wordmark, and a second glass theme, **Glass Lime**.
- **Black Glass** (the new default theme): smoked translucent panels, glossy sheens and ice-blue accents, with Windows' own blur behind the window (acrylic on Windows 11; the older blur on Windows 10). Pick another theme in View → Theme any time.
- **Play now**: the Stream window has a Play now button, and Settings can start playing straight away without waiting for buffering.
- **0.18.1**: chat messages can be selected and copied (Ctrl+C, or right-click → Copy).
- **0.19.0**: every theme now has a two-colour split backdrop, and 8 animated holiday themes (Winter, Christmas, Halloween, Valentine, New Year, Fourth of July, St Patrick's, Autumn) with a Settings switch to turn the motion off.
- **0.19.1**: in full-screen video the play bar hides when the mouse is still and comes back on any movement or key press.
- **0.20.0**: faster downloads and streaming (more peers, quicker timeouts, bigger disk queue, pieces delivered to the player the moment they arrive); VPN light in the status bar with a scanner for installed VPNs and on/off buttons, plus an optional "only download while my VPN is on" pause; seeders and size filters in search; Pause all / Resume all; tray icon, close-to-tray, start hidden, start with Windows and finish pop-ups; "when all downloads finish" (close, sleep, hibernate, shut down) with a 60-second cancel; a speed schedule; proxy (SOCKS5/HTTP) and require-encryption settings.
- **0.20.1**: pressing Stream on a download that is in progress no longer cancels the other files: the streamed file jumps to the front of the queue and everything else keeps downloading.
- **0.21.0**: Library tabs (Music is organised by artist and album with cover art from the song tags or a cover.jpg) in the left panel: Movies, TV Shows, Music and Images. They list only what is already in your linked folders (your download folder plus any you link), sorted and filterable, and you can play from them right there; images open in a viewer with arrow-key browsing.
- **0.22.0**: posters for Movies and TV Shows (Movies is a poster wall, TV Shows is grouped by show and season). Only the cleaned-up title is looked up, on Wikipedia (films) and TVmaze (shows); posters are saved on disk and the lookup can be turned off in Settings.
- **0.23.0**: an EQ button next to the play bar: ten-band equalizer (32 Hz to 16 kHz, plus 9 presets) for music; video is left untouched.
- **0.23.1**: Pause all / Resume all sit on their own row on the Downloads page so no button is squeezed on a narrow window.
- **0.18**: every download has a ▸ drop-down listing its files, on the Search tab's download box and on Downloads; double-click a song or video to play it (and the ones after it).
- **0.17.1**: Your color button works; a clear "Play songs" button on Downloads and on the Search screen's download box shows the songs or videos inside a download and plays them.
- **0.17**: pick your own chat color (Chat → Your color); everyone sees it, adjusted so it stays readable on their theme.
- **0.16.2**: chat says Connected as soon as the network answers.
- **0.16.1**: double-click on a download opens its real folder (it opened Documents before).
- **0.16**: results always sorted by most seeders first; adult content lock with your own PIN; first-run setup wizard (Help → Setup wizard to run it again).
- **0.15.1**: speed, queue and seeding limits are drop-down menus with ready-made choices (and Custom…); double-click a download to open its location.
- **0.15**: download queue (limit how many run at once, move up/down/top/bottom, Force start), details window (files with priorities, peers, trackers), per-download speed limits, Alt speed toggle in the status bar, seeding ratio/time limits, force recheck/reannounce, in-order downloading, set location.
- **0.14**: a global Chat page (serverless, over the BitTorrent DHT: public, unmoderated, ~30 s delay, mute and word filter) and a music visualizer on the play bar (Settings can hide it).
- **0.13**: a Video category (documentaries, tutorials, clips); several saved download folders — pick one in the add-download window or manage them in Settings; songs you choose to stream now download in full automatically; Settings scrolls on small windows.
- **0.12**: a Songs button on the play bar opens the full song list — click any song to jump to it; Tools → Clear search history (also in Settings).
- **0.11.2**: tick-box song picker for albums and discographies (tick a whole album or single tracks, then Play checked); an Images category; “Search every site except the Internet Archive” in the Sites menu and an Add all button in Browse popular sites; fixes for text smearing in the glass themes.
- **0.11**: new modern layout — a left sidebar (Discover / Library / More) with the logo and an always-ready “Add magnet or link” button, rounded cards, filled accent buttons for Download and Stream, and tidier tables. Works in every theme.
- **0.10**: the play bar is always on screen; video sits in a dockable box in the lower-right that shrinks the results and downloads (pop it out into its own window with ⧉, dock it back, or go full screen), with a queue list for albums and seasons; two more open sites in Browse popular sites (Torrents-CSV, BT4G); search history suggestions; and light waves in the logo that speed up with your transfer speed.
- **Built-in player (0.9)**: Stream plays inside WireLime — music on a play bar along the bottom (previous, next, seek, volume, Save), video in its own window (double-click for full screen). Albums and discographies open a track chooser: double-click a track to play it and everything after it, or tick several. If a video format isn't supported, one click hands it to VLC or your default player; you can also choose an external player in Settings. Searches are faster too (compression, shorter waits, and repeat searches are answered from memory for ten minutes).
- **Faster streams (0.8.1)**: open trackers are added to magnet links so peers are found sooner, audio and non-MP4 video start as soon as their first few MB arrive, and the engine asks the swarm for the pieces right after your play position first.
- **Stream without saving**: by default a stream only fetches what you're watching (plus about 96 MB ahead), lives in a cache folder, and is deleted when you stop it, remove it, or quit. Tick "Save what I stream" in Settings, or right-click a stream → Keep, to keep it.
- **Removing downloads** asks whether to also delete the downloaded data (ticked by default for unfinished ones). Press Delete in the list.
- **Paste a magnet link anywhere**: into the search box, Add Link, or drag it onto the window. Settings has a button to make WireLime your default torrent app (Windows asks you to confirm).
- **Add any site** (Sites tab → Add your own, or paste an address in the catalog window): paste a search URL and WireLime auto-detects the magnet links,
  sizes and seeders; or use presets for Prowlarr / Jackett (which also cover sites that block apps),
  Torznab/RSS feeds, JSON APIs, or a regex scraper. A Test button checks it before you save.
- **qBittorrent-style add window**: choosing a result (or opening a magnet link) shows the file list
  fetched from peers, lets you pick the save folder and tick which files to download.
- **Download** magnet links, `.torrent` files and `.torrent` URLs. DHT, web seeds, pause/resume,
  speed limits, and downloads survive restarts. Drag a `.torrent` or magnet onto the window to add it.
- **8 themes**: Lime Dark, Midnight, Ocean, Sunset, Rose, Hacker, Light, Paper Mono (View → Theme).
- Per-user installer, registers as a handler for `magnet:` links and `.torrent` files.

WireLime is a download client. It hosts and indexes nothing. Only download content you have the right to.

## Run from source
Needs Python 3.12 or 3.13 (libtorrent has no wheel for newer versions yet). Keep the venv path short.

    py -3.13 -m venv C:\wl-venv
    C:\wl-venv\Scripts\pip install -r requirements.txt
    C:\wl-venv\Scripts\python main.py

## Tests
    C:\wl-venv\Scripts\python -m unittest discover -s tests

## Build the installer
    C:\wl-venv\Scripts\pip install pyinstaller
    .\installer\build.ps1 -Python C:\wl-venv\Scripts\python.exe -Out C:\wl-build

Produces `C:\wl-build\WireLime-Setup.exe` (unsigned, so Windows SmartScreen may warn).

## Adding a source
Sources tab → Add source. Put `{query}` in the URL where the search text goes.

* **Torznab / RSS**: paste the feed URL.
* **JSON API**: set the results path (dots, e.g. `data.items`) and the field names for title, link,
  size, seeds. If the API has no link, use a template such as `magnet:?xt=urn:btih:{info_hash}&dn={title_q}`.
* **Web page**: a regex with named groups `(?P<title>…)` and `(?P<link>…)`, optionally `size`, `seeds`, `kind`.

Settings live in `%APPDATA%\WireLime\config.json`; torrent state in `%APPDATA%\WireLime\state`.

## Install

- **Windows:** download `WireLime-Setup.exe` from the latest release and run it (installs per user).
- **Linux:** download `WireLime-linux-x86_64.tar.gz` from the latest release, extract it, and run `./WireLime/WireLime`. You need a desktop with Qt xcb libraries (`libxcb-cursor0` on Debian/Ubuntu). Or run from source: `pip install -r requirements.txt && python main.py`.
