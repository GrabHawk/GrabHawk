# GrabHawk

Download videos, audio, thumbnails and subtitles from YouTube, Instagram, TikTok, Facebook, X and 1,000+ more sites,
convert video and audio, make automatic and animated subtitles, and turn long videos and live streams into captioned
9:16 clips with **The clip studio** (the whole clip studio, built in). A simple view with big buttons, three languages
(English, Roman Urdu, Urdu), read-aloud help and screen-reader support. Windows, macOS and Linux. Powered by yt-dlp.

## Folders

```
GrabHawk/
├── app/                      the app itself
│   ├── grabhawk.py           starts GrabHawk: the local server and the app window
│   ├── ui.html               the app's screen
│   ├── core/                 shared parts: settings, job queue, security checks, FFmpeg tools, languages, updates
│   ├── download/             downloading from links (yt-dlp)
│   ├── convert/              converting video and audio
│   ├── subtitles/            Subtitle Studio, the speech engine, Hindi/Urdu in Roman letters
│   ├── clipping/             the clip studio (engine/) and the code that shows it on the Clips page
│   ├── posting/              captions and hashtags
│   └── assets/               the app icon
├── docs/                     USER-GUIDE.txt, START-HERE.txt (Roman Urdu), SECURITY.md, THIRD_PARTY_NOTICES.txt
├── packaging/                build recipes: GrabHawk.spec, GrabHawk.iss, stamp_build.py, make_site_zip.bat
├── tests/                    smoke_test.py and security_test.py
├── website/                  the Netlify landing page
├── Install on Windows.bat    Windows: double-click
├── Install on Mac.command    macOS: double-click (first time: right-click > Open)
├── Install on Linux.sh       Linux: bash "Install on Linux.sh"
├── requirements.txt          what GrabHawk needs (the build files install it)
├── pyproject.toml            settings for the security scanner
└── LICENSE
```

- **Install:** run the "Install on ..." file for your computer. It gets Python, FFmpeg and the parts, builds the app and
  installs it: Windows opens `GrabHawk-Setup.exe` (Start menu and desktop shortcut), macOS puts `GrabHawk.app` in
  Applications, Linux adds GrabHawk to the apps menu and an `grabhawk` command. Each also leaves a file to share in `release/`.
- **Run from source:** `pip install -r requirements.txt`, then `python app/grabhawk.py`.
- **Tests:** `python tests/smoke_test.py` and `python tests/security_test.py`.

## The clip studio

The Clips page is GrabHawk's clip studio (`app/clipping/engine`). GrabHawk starts it in the background on this
computer's own address (`127.0.0.1`, port 8765, or the next free one up to 8775) with sign-in off, keeps its videos and
clips in `~/.grabhawk/clipping` (movable from Clip settings, Storage) and lets it use the same speech model folder as
Subtitle Studio, so the 480 MB model is downloaded once.

- **Look:** inside GrabHawk the studio's page gets `html.grabhawk` and a skin (`<style id="grabhawk-skin">` in
  `app/clipping/engine/web/index.html`): GrabHawk's colours, font, dark/light theme and accent, sent live by GrabHawk.
  The generated half of the skin is re-made with `python app/clipping/make_skin.py`.
- **Sidebar:** the studio's pages (Clips home, All videos, each creator with Rec/Live, New creator, AI, Clip settings,
  the tour) are listed under Clips in GrabHawk's sidebar. The two pages talk with `postMessage`.
- **Clips by hand:** `studio/handpick.py` gets a video ready, and turns up to 10 parts marked by the person into clips.
- Links and account sign-ins clicked inside it open in the computer's own browser.
- **One settings place:** AI key, accounts clips are posted to and storage live in **Clips > Clip settings**.
- GrabHawk stays open in the background while clips are still being made or a stream is being recorded.

| Feature | Where |
|---|---|
| Niche packs (Auto, Gaming, IRL, Podcast, Teaching, Sports, Custom) plus the creator's own notes, added to every AI prompt | `studio/niches.py`, `brain._rules`, creator Setup > Clips |
| 9-part score (hook, emotion, surprise, humor, clarity, payoff, talkability, shareability, rewatch), shown on each clip | `brain.SCHEMA["parts"]`, clip dialog |
| Swipe review: new clips one by one, best score first; skip, keep or post (arrow keys, P) | `openSwipe()` in `web/index.html` |
| Watermark at post time, per creator, per platform; the library clip stays clean | `studio/watermark.py`, `posting._post` |
| Quiet hours for posting | `posting._quiet`, creator Setup > Posting |
| Punch-in zoom on the loudest moment of each clip | `render.loudest_moment`, `render._punch` |
| A local AI command line login as the AI (no key) | `ai._claude_code` |
| Chat spikes for past streams (YouTube live chat replay, Twitch VOD comments) | `studio/vodchat.py` |
| Trend titles from your own YouTube Data API key | `studio/trends.py`, Clip settings > AI |

## Convert anything, and the right-click menu

The Convert page takes video, sound, pictures (also iPhone HEIC, via pi-heif), caption files, documents, PDFs (pages to
PNG/JPG or text via pypdfium2, to Word via LibreOffice) and archives (ZIP/TAR always, 7Z/RAR with 7-Zip) and lists every type the chosen file can become
(`app/convert/formats.py`). Video and sound use FFmpeg, pictures use Pillow, documents use LibreOffice in the background
(free; the page has an install button). The Windows installer adds an **GrabHawk** submenu to the File Explorer right-click
menu of these files (`packaging/make_context_menu.py` writes it into `GrabHawk.iss`). A pick there converts straight away
next to the original, using the running GrabHawk if it is open.

## Browser button, copied links and problem reports

- **Browser button** (`extension/`, installed next to the app as `browser-extension`): a Chrome or Edge extension that adds
  a Download button under YouTube videos and Shorts, and "Download with GrabHawk" to the right-click menu. It opens an
  `grabhawk://download?url=...&kind=video|audio` link, which the Windows installer (and `Install on Linux.sh`) registers.
  GrabHawk then only offers the link; nothing downloads until Download is pressed in the app. Add it with
  chrome://extensions > Developer mode > Load unpacked (Settings > General > Browser button shows the steps).
- **Copied links:** while the window is in front, GrabHawk looks at the clipboard every few seconds. Only a single web
  link is ever read back (`core/helpers.py`); it offers to download it. Settings > General > Notice copied links turns it off.
- **Report a problem:** Settings > General, or the Report button on an error. The person reads the whole text first; keys,
  tokens, cookies and the home folder are hidden. Sending opens a new GitHub issue with it.
- **yt-dlp in the built app:** pip cannot run inside the exe, so `core/ytdlp_live.py` checks once a day for a newer yt-dlp
  release, downloads the official `yt-dlp` package, checks its SHA-256 and uses it from the next start. If that copy is
  broken, the built-in one is used and the copy removed.

## If links do not download

YouTube now needs the **Deno** helper and the `yt-dlp[default]` package. Open **Settings > Check my setup**, run the check and press the button next to anything red.

## Updates (popup in every installed GrabHawk)

- Each build gets a version from its build time (`packaging/stamp_build.py` writes `app/core/build_info.json`: version + GitHub repo,
  taken from GitHub Actions or the git `origin` remote).
- `app/core/update.py` asks `api.github.com/repos/<repo>/releases/latest` once a day. If the release's `GrabHawk-version:` is newer,
  the app shows "A new GrabHawk is ready" (Update now / Later / Skip this version). Settings > GrabHawk updates turns it off or checks now.
- Windows copies installed with GrabHawk-Setup.exe update in one click: the new Setup.exe is downloaded, checked against the
  `sha256` line in the release, run silently, and GrabHawk opens again. Other copies (portable, Mac, Linux) open the release page.
- **To send an update:** push your changes to GitHub, open Actions > Build Windows app > Run workflow, tick
  "Publish as an update" and write what changed. The workflow builds, then makes the release with the version and checksums.
  Running from source (`python app/grabhawk.py`) never checks; update it with git.

## Publish on Netlify

1. Run `packaging\make_site_zip.bat` after any change to the app files (it rebuilds `website/downloads/GrabHawk.zip` and `website/checksums.txt`).
2. Drag the whole `website` folder to https://app.netlify.com/drop
3. Share the address Netlify gives you. The Download button downloads the zip directly.

For a one-click `.exe` instead (no Python needed by users) run `Install on Windows.bat`, put the resulting zip in `website/downloads`, and point `DOWNLOAD_URL` in `website/site.js` to it. Large files may hit your host's limits; GitHub Releases is a good place for them.

## Responsible use

Use GrabHawk only for content you own, that is licensed for reuse, or that you have permission to download.
