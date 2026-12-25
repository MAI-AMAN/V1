# v0dev

Turn a screen recording or a sentence into a website.

- **From a recording:** v0dev rebuilds the page, compares it with the recording, and repairs the differences. Each version gets a match score, and the best one is kept.
- **From a description:** it asks a few short questions, builds the page, then checks it on desktop and phone.

The first version appears while it is being written, section by section. You can then ask for changes, compare versions with the original, and download the page as a ZIP.

## Run it

You need Node 20.9+, Python 3.12+ and ffmpeg. On a Mac: `brew install node python ffmpeg`.

1. Run `./scripts/dev.sh` from the `v0dev` folder and open http://localhost:3000.
2. Paste your own [Gemini API key](https://aistudio.google.com/apikey) when the app asks for it.

Add `--production` for the optimised version of the web app.

For the best result, record one browser tab and scroll slowly through the whole page. You can start at the top or the bottom. Recordings are cut at 3 minutes.

## How the rebuild works

| Step | File |
|---|---|
| Join the video frames into one tall image | `src/rebuild/reference.py` |
| Find the sections, cut out the real pictures, and keep each part separate | `src/rebuild/parts.py` |
| Ask Gemini for the page, then for repairs of its weakest parts | `src/rebuild/loop.py`, `src/rebuild/prompts.py` |
| Show the first version while Gemini writes it | `src/rebuild/live.py` |
| Draw the page in a browser with scripts and network off | `src/rebuild/render.py` |
| Score it against the recording | `src/rebuild/score.py` |
| Save builds in `data/jobs` and serve them to the web app | `src/server/` |

The score is 50% layout, 30% colour and 20% page length. An unrelated page usually scores 30 to 40, so 0 is not the realistic floor.

If a Gemini model is busy, the next one is tried. The list is in `src/vision/gemini_client.py`.

## Limits

- Gemini's free tier allowed 20 requests per model per day when this was written. One recording uses about six.
- One page at a time, with no login areas.
- Pictures are cut from the recording, so they are only as sharp as the video. Pictures with page text on top of them are replaced by a gradient.
- Pages use HTML and CSS only, so forms and menus that need JavaScript don't work.
- Only rebuild sites you have the right to copy.

## Keys and safety

- **Everyone uses their own Gemini key.** It is saved in their browser and sent only with requests that need Gemini. The server holds it in memory while a build runs and never writes it to disk or logs.
- **Only this computer can open the app** by default. Requests from other websites, other local apps and other devices are refused.
- **Generated pages are treated as untrusted.** They run without scripts, forms or outside requests, both in the preview and in the browser that checks them. Downloads carry the same rules in a `Content-Security-Policy` line at the top. Remove that line if you add your own scripts or outside images.
- **Uploads** must be real video files up to 200 MB. Each person can run 3 builds at once.
- **Stopping** a build works at once, and an interrupted build can be continued from its best version.

### Serving other people

1. Copy `Caddyfile.example` to `Caddyfile`, put in your address, and run [Caddy](https://caddyserver.com) with it. It adds HTTPS and cuts off slow or oversized requests.
2. Start the app with `APP_ORIGIN=https://your-site ./scripts/dev.sh --production`.

Each browser gets a private cookie and only sees its own builds. There are no logins, so clearing cookies loses access to old builds. **Builds are deleted after 30 days in this mode**, so the disk can't fill up.

Limits per visitor are in `src/server/limits.py` and `src/server/jobs.py`. They stop one person or a small flood. A large attack from many machines needs a service such as Cloudflare in front. If you add one, set up Caddy's `trusted_proxies` so visitors are still told apart. This mode was attacked on one computer behind Caddy, but has not been run on a public server yet.

## Checks

```bash
.venv/bin/python -m unittest discover tests       # needs no key
cd v0dev-frontend && npm run lint && npm run build
```

`scripts/rebuild.py` runs a rebuild without the web app, using `GEMINI_API_KEY` from `v0dev/.env`, and `scripts/record_sample.py` records a test video of a page.
`scripts/analyze.py` is the original command that lists observations about a video.
