# v0dev, in detail

The [front page](../README.md) shows what it does and how to start it. This file covers how it works, its limits, safety and hosting.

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

The web app and the builder can run in two places. **The web app fits Vercel.** The builder doesn't: a build takes up to 10 minutes, uses a real browser and ffmpeg, and saves files, so it needs a small server that stays on.

**1. The builder, on Railway** (or any host that runs a Dockerfile)

1. Make a new project from this repository and set its root directory to `v0dev`. `railway.json` does the rest.
2. Add a volume mounted at `/data`, or saved builds disappear with every update.
3. Make a secret with `openssl rand -hex 32` and set two variables:

| Variable | Value |
|---|---|
| `APP_ORIGIN` | The web app's address, such as `https://your-app.vercel.app` |
| `BUILDER_SECRET` | The secret |

4. Give the service a public address. `https://that-address/health` should answer `{"ok":true}`.

**2. The web app, on Vercel**

1. Import this repository and set the root directory to `v0dev/v0dev-frontend`.
2. Set `BUILDER_URL` to the builder's address and `BUILDER_SECRET` to the same secret, then deploy again.

Without those two, the site still opens and shows the example, but nobody can build.

The builder refuses anyone who doesn't come through the web app with the secret. Recordings are the one exception: they go straight from the browser to the builder with a one-use ticket, because Vercel limits request sizes and times.

**Or everything on one server:** copy `Caddyfile.example` to `Caddyfile`, put in your address, run [Caddy](https://caddyserver.com) with it, then start `APP_ORIGIN=https://your-site ./scripts/dev.sh --production`.

Each browser gets a private cookie and only sees its own builds. There are no logins, so clearing cookies loses access to old builds. **Builds are deleted after 30 days in this mode**, so the disk can't fill up.

In the Docker image, Chromium's own sandbox is off because most hosts block it. The container, a user without root, and pages without scripts or network access protect the server instead.

Limits per visitor are in `src/server/limits.py` and `src/server/jobs.py`. They stop one person or a small flood. A large attack from many machines needs a service such as Cloudflare in front.

## Checks

```bash
.venv/bin/python -m unittest discover tests       # needs no key
cd v0dev-frontend && npm run lint && npm run build
```

`scripts/rebuild.py` runs a rebuild without the web app, using `GEMINI_API_KEY` from `v0dev/.env`, and `scripts/record_sample.py` records a test video of a page.
`scripts/analyze.py` is the original command that lists observations about a video.
