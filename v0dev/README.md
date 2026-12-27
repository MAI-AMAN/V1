# V1, in detail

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

## Viewing generated code

After a version finishes, **Site** shows the page and **Code** shows the same version as read-only text. **Show assets** expands embedded image and font data. **Copy code** always copies the complete preview HTML. The preview’s security headers do not travel with copied text. Use **Download** for a ZIP with a security policy in the HTML and separate image files.

With the frontend running locally, run `.venv/bin/python scripts/check_code_view.py` from `v0dev` to check switching, retry, copying and version selection with sample data.

## Limits

- Gemini's free tier allowed 20 requests per model per day when this was written. One recording uses about three to seven: one or two on the light model that finds the sections, one to write the page, up to four repairs and one to describe the motion. When the main models are used up for the day, the light model takes over, with weaker results.
- Repairs stop after two rounds or 150 seconds, whichever comes first, and earlier if they no longer help.
- Pages use the closest of 14 bundled open fonts (licences in `src/rebuild/fonts/LICENSES.txt`), so text can look slightly different from the original.
- Record slowly: let pictures load and scroll without big jumps. Whatever never appears in the recording can't be rebuilt.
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

### Putting it online

The web app runs on Vercel. The builder can't be an ordinary Vercel function, because a build takes up to 10 minutes, uses a real browser and ffmpeg, and saves files. It runs next to it in a [Vercel Sandbox](https://vercel.com/docs/sandbox), a small machine that sleeps when nobody uses it.

**This fits Vercel's free Hobby plan**, which is for personal, non-commercial use. When the month's free hours run out, building pauses and nothing is charged.

From `v0dev-frontend`, with the [Vercel CLI](https://vercel.com/docs/cli) signed in:

```bash
npm install
vercel link
vercel env pull .env.sandbox
node --env-file=.env.sandbox scripts/deploy-builder.mjs https://your-app.vercel.app
```

The last command installs the builder and prints two settings. Add them to the Vercel project for Production, along with a secret from `openssl rand -hex 32`:

| Variable | Value |
|---|---|
| `BUILDER_URL` | Printed by the script |
| `BUILDER_SANDBOX` | Printed by the script |
| `BUILDER_SECRET` | The secret |

Then run `vercel deploy --prod` and delete `.env.sandbox` and `.env.local`. After changing the web app, deploy again. After changing the builder's Python code, run the script again. Saved builds are kept.

What to expect there:

- The builder sleeps after 3 minutes without visitors and takes a few seconds to wake.
- Vercel stops it after 45 minutes in a row. It restarts itself between builds, but a build that is cut off has to be continued with one click.
- Builds are deleted after 7 days, or sooner if they fill 6 GB.
- The machine can only reach Gemini and the web app.

Without those settings the site still opens and shows the example, but nobody can build.

The builder refuses anyone who doesn't come through the web app with the secret. Recordings are the one exception: they go straight from the browser to the builder with a one-use ticket, because Vercel limits request sizes.

**Or an always-on builder, on any host that runs a Dockerfile.** This usually costs money. Use `v0dev` as the root directory (`railway.json` sets up Railway), mount a volume at `/data`, and set `APP_ORIGIN` to the web app's address and `BUILDER_SECRET` to the same secret. On Vercel, set `BUILDER_URL` to the builder's address and leave out `BUILDER_SANDBOX`.

**Or everything on one server:** copy `Caddyfile.example` to `Caddyfile`, put in your address, run [Caddy](https://caddyserver.com) with it, then start `APP_ORIGIN=https://your-site ./scripts/dev.sh --production`.

Each browser gets a private cookie and only sees its own builds. There are no logins, so clearing cookies loses access to old builds. **On a server, builds are deleted after 30 days** unless `KEEP_DAYS` says otherwise, so the disk can't fill up.

Chromium's own sandbox is on in the Vercel setup. In the Docker image it is off because most hosts block it. The container, a user without root, and pages without scripts or network access protect the server instead.

Limits per visitor are in `src/server/limits.py` and `src/server/jobs.py`. They stop one person or a small flood. A large attack from many machines needs a service such as Cloudflare in front.

## Checks

```bash
.venv/bin/python -m unittest discover tests       # needs no key
cd v0dev-frontend && npm run lint && npm run build
```

`scripts/rebuild.py` runs a rebuild without the web app, using `GEMINI_API_KEY` from `v0dev/.env`, and `scripts/record_sample.py` records a test video of a page.
`scripts/analyze.py` is the original command that lists observations about a video.
