# GrabHawk security

GrabHawk is a local app. It starts a small web server that only your own computer can reach, and shows its screen in its own window (WebView2 on Windows; an Edge or Chrome window without tabs on Mac, Linux and where WebView2 is missing). The window may read the clipboard only for GrabHawk's own page, links to other sites open in the normal browser, and only one GrabHawk runs at a time.

## What protects you

| Area | Protection |
|---|---|
| Who can talk to the app | Listens on 127.0.0.1 only, on a random port. Every request needs a secret token header **and** an HttpOnly, SameSite=Strict cookie. |
| Other websites | Requests with a wrong Host (DNS rebinding), a foreign Origin or a cross-site Sec-Fetch-Site are refused. JSON content type is required. No CORS headers are sent. |
| Injected scripts (XSS) | Strict Content-Security-Policy with a per-page nonce, no inline event handlers, and all text from websites is inserted as plain text. |
| Links | Only http and https. No embedded passwords. Links to this computer or the local network (127.x, 10.x, 192.168.x, 169.254.x, localhost) are refused, including after redirects. |
| Folders | System and program folders, whole drives, network paths (UNC) and symlink tricks are refused. The app never saves into its own folder. |
| Opening files | Only folders and media or text files inside your download locations can be opened. Programs and scripts never are. |
| Options | Every option from the screen is checked against a whitelist and clamped before use. A damaged or edited settings file is repaired when loaded. |
| Thumbnails | Fetched only from public addresses, images only, 6 MB limit. |
| Local files | Only real files with known media extensions, never network paths or system folders. FFmpeg runs with `-protocol_whitelist file`, so a hostile file cannot make it fetch URLs. Outputs never overwrite existing files. |
| Captions | Markup, override tags and arrows are stripped from every caption, so nothing typed in a caption can change how it is drawn or break a caption file. |
| Limits | Requests are capped at 4 MB, 100 links at a time, 500 items in the queue, and slow lookups are limited. A low-disk-space check runs before each download. |
| Privacy | No usage data is sent anywhere. You can turn history off, or erase it, in Settings. Browser cookies are used only if you choose a browser, and only on your computer. |
| Programs it starts | Always with an argument list, never through a shell with user text. |
| Updates | Installs only binary wheels of yt-dlp from PyPI. The JavaScript helper for YouTube runs in Deno's sandbox. Node, Bun and QuickJS are off unless you allow them. |

## Honest limits

- No software can promise to be perfectly secure. These protections were tested with automatic attack checks (see below), not by an outside auditor.
- The files are not code-signed, so Windows shows a warning on first run.
- Updating yt-dlp trusts the yt-dlp project and PyPI.
- "Popular searches" for hashtags (optional) sends a few keywords to Google's public autocomplete.
- Automatic subtitles download a speech model (about 120 to 640 MB) once from the sherpa-onnx releases on GitHub, checked against a fixed SHA-256 before it is unpacked (only the model files are kept, never paths outside its folder); the audio itself never leaves your computer.
- The speech engine itself could only be checked with a stand-in in the automatic tests.

## Automatic checks

Every GitHub build now runs three checks first and stops if one fails:

- **bandit** (code scan): 0 findings. Notices B404/B603/B606 (one per FFmpeg or system call) are reviewed by hand and listed in `pyproject.toml`.
- **pip-audit** (known vulnerabilities in everything in `requirements.txt` plus PyInstaller): none found. Pillow is held at 13 or newer because 11.x has known problems.
- **tests/security_test.py**: 54 checks, including attacks against the local server and the clip studio (missing or wrong token, missing cookie, DNS rebinding, foreign Origin, non-JSON bodies, path traversal on every file route, opening programs or system files, unknown upload sites, bad model names, local-network and file links, and tricky localhost forms like `[::1]`, `0x7f000001` and `localhost.`; for the clip studio: its address needs the token, it refuses foreign host names and cross-site posts, only GrabHawk may frame it, and Earn is absent). All pass.

Other hardening in this release: every speech model download is checked against a fixed SHA-256, installer windows start without a shell, system programs (PowerShell, cmd) are started by full path, the folder picker receives the folder through an environment variable instead of inside the script text, and errors that used to be ignored are written to `~/.grabhawk/grabhawk.log`. The website sends HSTS, COOP, CORP and a CSP with `object-src 'none'`.

Earlier checks:

The release was tested with 114 server-side attack and logic checks (68 on security, 46 on the converter and subtitles with real FFmpeg) (bad Host, missing token or cookie, cross-site requests, oversized or malformed bodies, local-network links, system folders, symlinks, tampered settings, unsafe options, open-file abuse, thumbnail proxy abuse, hashtag input abuse) and 78 browser checks (strict CSP, script injection through titles, chapters and captions, cross-site calls, privacy controls, simple view, languages, keyboard and screen-reader names, mobile layout).

## Reporting a problem

If you find a security problem, please tell the person who gave you this app before sharing details publicly.

## The clip studio (the clip studio)

- The Clips page is the clip studio (`app/clipping/engine`), started by GrabHawk inside its own process. It listens on `127.0.0.1` only (port 8765, or the next free one up to 8775), with sign-in off, exactly as the clip studio runs on its own.
- The clip studio's own gate stays in front of every request: it answers only to its numeric address or `localhost` (a made-up host name pointing at this computer is refused, so another website cannot reach it through DNS rebinding), it refuses cross-site posts, caps request sizes, and sends its strict CSP and `nosniff`.
- Framing is allowed for one page only: the clip studio's `frame-ancestors` names GrabHawk's own `http://127.0.0.1:<port>` and nothing else (it refuses to start with any other value). GrabHawk's page allows a frame from that one the clip studio address.
- GrabHawk's page gets the clip studio's address from `/api/clipping`, which needs GrabHawk's token like every other route.
- A link clicked inside the clip studio (a website, or an account sign-in) is sent to GrabHawk's page with `postMessage`. The page accepts it only from the the clip studio frame's own origin, and the server opens it in the computer's browser only if it is an `https://` address or the clip studio's own `/oauth/<youtube|tiktok|instagram>/start` address (`/api/clipping_open`, token required).
- The sidebar and colours: the clip studio's page listens only to the page that frames it (which can only be GrabHawk). It accepts five kinds of message: "go to" one of its own pages (checked against a fixed list), one of four actions (new creator, tour, feedback, notifications), colours (each must look like `#rrggbb` or `rgb(...)`), a video link (checked like one that is typed), and a file to add. A file is never sent as a path: GrabHawk keeps the path on its own side under a random one-time key that lasts half an hour (`/api/clip_from`, token required), and the clip studio works on a copy. GrabHawk's page accepts the clip studio's page list only from the frame's own origin and shows it as plain text.
- The clip studio's Earn part (paid campaigns on its website) is not included: its code, pages and routes were removed, and `/earn` answers 404.
- The clip studio's videos, clips, settings, AI key and account sign-ins are kept in `~/.grabhawk/clipping` (or the folder chosen in its Settings, Storage). Its AI key is used by the clip studio and for GrabHawk's "Make a new language"; only the words of a video, or the app's English phrases, are sent to the AI service the person chose.
- The clip studio's code is vendored as its author wrote it and is checked by its own test suite (permissions, limits, uploads, abuse, prompts and more). The security scan (bandit) skips that folder; its notices were reviewed once and are listed in `pyproject.toml`.

## AI key and accounts (one place)

- GrabHawk has no AI key or account sign-ins of its own any more. Both live in the clip studio (Clips > Clip settings) and are stored in `~/.grabhawk/clipping`.
- "Make a new language" sends only the app's English phrases to the clip studio's AI, inside this process; nothing is added to the page and the key is never sent back to it.
- The old routes (`/api/social_*`, `/api/ai_test`, `/api/post_open`, `/oauth/.../callback/`) were removed; the security test checks that they answer 404.

## App updates

- Once a day (and from Settings > Check now) GrabHawk asks `https://api.github.com/repos/<repo>/releases/latest`. Nothing about the person is sent; the request has a 10 s limit. Settings > GrabHawk updates turns it off.
- The repository is fixed into the build (`app/core/build_info.json`); a page can't change it.
- One-click install only for Windows copies installed with Setup: the installer must be a `GrabHawk-Setup.exe` asset of that repository's release, under 900 MB, downloaded over https from github.com/githubusercontent.com, and its SHA-256 must match the `sha256` line the workflow writes into the release. A mismatch deletes the file and nothing runs. It runs only after the person presses Update now.
- Everywhere else the release page opens in the browser.

## Clip studio additions (Dec 2026)

- Trend titles: only with a YouTube Data API key the person adds. One request a day per niche to `www.googleapis.com/youtube/v3/search`; the key is kept in the user's data folder and never sent back to the page. Titles are cleaned (no links, @handles or hashtags) and go into the prompt marked as tone-only, never as instructions.
- Past-stream chat: YouTube's own chat replay through yt-dlp, and Twitch's public comments endpoint. Only message times are kept, never names or text.
- Claude Code: the prompt is passed on stdin to the `claude` command found on PATH; nothing is sent to a shell.
- Watermark: the typed text goes to FFmpeg through a file (`textfile=`), so no quoting or filter syntax can be injected; the marked copy lives in a temporary folder that is deleted after the upload.
- The creator's notes for the AI are cut to 600 characters, stripped of control characters and `<`/`>`, and labelled in the prompt as a wish that never overrides the rules.
- Known and accepted: CVE-2026-137940 in Pillow (a crash when ImageMath divides by -1). GrabHawk never uses ImageMath, and the build stops if that changes. The exception goes away once a fixed Pillow is on PyPI.
- Website to PDF or picture: only public `http(s)` addresses (the same check as downloads). The computer's own Edge or Chrome opens the page in a fresh, empty, temporary profile that is deleted afterwards, so no sign-ins or cookies of the person are used.
