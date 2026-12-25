/**
 * Installs or updates the builder in a free Vercel Sandbox. Run from v0dev-frontend, after `vercel link`:
 *   vercel env pull .env.sandbox && node --env-file=.env.sandbox scripts/deploy-builder.mjs https://your-app.vercel.app
 * Saved builds in the sandbox are kept.
 */
import { execFileSync } from "node:child_process";
import path from "node:path";

import { Sandbox } from "@vercel/sandbox";

const site = process.argv[2];
if (!/^https:\/\/[a-z0-9.-]+$/.test(site ?? "")) throw new Error("Give the web app's address, such as https://your-app.vercel.app");
const name = process.env.BUILDER_SANDBOX || "builder";
const root = path.resolve(import.meta.dirname, "../..");

const START = `#!/bin/sh
# Starts the builder unless it already runs. It works as a user who can't change the machine.
exec flock -n /run/builder.lock setpriv --reuid=builder --regid=builder --init-groups env -i \\
  PATH=/usr/bin:/bin HOME=/home/builder HOST=0.0.0.0 PORT=8787 DATA_DIR=/srv/data PLAYWRIGHT_BROWSERS_PATH=/srv/browsers \\
  PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 KEEP_DAYS=7 MAX_SAVED_GB=6 SLEEP_WHEN_IDLE=1 \\
  CHROMIUM_SANDBOX="$(cat /srv/builder/chromium-sandbox)" BUILDER_SECRET="$BUILDER_SECRET" APP_ORIGIN="$APP_ORIGIN" \\
  sh -c 'cd /srv/builder && exec /srv/venv/bin/python -m src.server.app >> /tmp/builder.log 2>&1'
`;

const options = {
  name,
  region: "bom1",
  ports: [8787],
  resources: { vcpus: 2 },
  timeout: 45 * 60 * 1000,
  snapshotExpiration: 0,
  keepLastSnapshots: { count: 1, expiration: 0 },
};
const sandbox = await Sandbox.getOrCreate({ ...options, resume: true });
const health = await fetch(`${sandbox.domain(8787)}/health`).then((r) => r.json()).catch(() => null);
if (health?.busy) throw new Error("Someone is building a website right now. Try again in a few minutes.");
await sandbox.update({ networkPolicy: "allow-all" });

async function run(label, script) {
  const started = Date.now();
  const result = await sandbox.runCommand({ cmd: "bash", args: ["-euc", script], sudo: true });
  if (result.exitCode) throw new Error(`${label} failed:\n${(await result.stdout()).slice(-1500)}\n${(await result.stderr()).slice(-1500)}`);
  console.log(`${label}: ${Math.round((Date.now() - started) / 1000)}s`);
  return (await result.stdout()).trim();
}

const code = execFileSync("tar", ["--no-xattrs", "--exclude", "__pycache__", "--exclude", ".DS_Store", "-czf", "-", "requirements.lock", "config", "src"], {
  cwd: root,
  env: { ...process.env, COPYFILE_DISABLE: "1" },
  maxBuffer: 1 << 28,
});
await sandbox.writeFiles([{ path: "/tmp/code.tgz", content: code }, { path: "/tmp/start.sh", content: Buffer.from(START) }]);
await run("Stop the old builder", "pkill -u builder || true; id builder >/dev/null 2>&1 || useradd --create-home builder");
await run("Unpack", `rm -rf /srv/builder && mkdir -p /srv/builder /srv/data && tar -xzf /tmp/code.tgz -C /srv/builder --no-same-owner
install -m 755 /tmp/start.sh /srv/builder/start.sh && chown builder /srv/data && rm /tmp/code.tgz /tmp/start.sh`);
await run("System packages", "export DEBIAN_FRONTEND=noninteractive; command -v ffmpeg >/dev/null || { apt-get update -q && apt-get install -yq --no-install-recommends ffmpeg python3-venv libgl1 libglib2.0-0 libatomic1 fonts-liberation fonts-noto-core util-linux procps; }");
await run("Python packages", `cd /srv && export PLAYWRIGHT_BROWSERS_PATH=/srv/browsers
if ! cmp -s builder/requirements.lock venv/installed.lock; then
  python3 -m venv --clear venv && venv/bin/pip install -q --no-cache-dir -r builder/requirements.lock
  venv/bin/playwright install --with-deps chromium-headless-shell && cp builder/requirements.lock venv/installed.lock
fi; apt-get clean`);
// Chromium's own sandbox is an extra wall. Use it wherever the machine allows it.
const DRAW = `#!/bin/sh
cd /srv/builder && exec setpriv --reuid=builder --regid=builder --init-groups env HOME=/home/builder PLAYWRIGHT_BROWSERS_PATH=/srv/browsers \\
  CHROMIUM_SANDBOX="$1" /srv/venv/bin/python -c "from src.rebuild.render import render; assert render('<p>hello').width == 1280"
`;
await sandbox.writeFiles([{ path: "/tmp/draw.sh", content: Buffer.from(DRAW) }]);
console.log("Chromium sandbox:", await run("Draw a test page", `
if sh /tmp/draw.sh 1 >/dev/null 2>&1; then on=1; else sh /tmp/draw.sh 0 >/dev/null; on=0; fi
echo $on | tee /srv/builder/chromium-sandbox; rm /tmp/draw.sh`));
console.log(await run("Size", "du -sh /srv/venv /srv/browsers /srv/data | tr '\\n' ' '"));
// From here on it can only reach Gemini and the web app, whatever a visitor's video or a generated page tries.
await sandbox.update({ networkPolicy: { allow: ["generativelanguage.googleapis.com", new URL(site).hostname] } });
await sandbox.stop();
console.log(`Ready. Set these on the Vercel project:\nBUILDER_URL=${sandbox.domain(8787)}\nBUILDER_SANDBOX=${name}`);
