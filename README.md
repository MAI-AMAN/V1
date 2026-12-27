# V1

**Show it a website you like, and it builds one.** Turn a screen recording or a sentence into a finished web page.

**[Open the site](https://v1-sites.vercel.app)** · [See an example rebuild](https://v1-sites.vercel.app/example)

[![Checks](https://github.com/MAI-AMAN/V1/actions/workflows/checks.yml/badge.svg)](https://github.com/MAI-AMAN/V1/actions/workflows/checks.yml)

![V1 building a pottery studio's website from one sentence](docs/building.gif)

<sub>A saved result replayed at higher speed. A real first version takes a few minutes.</sub>

## What it does

- **Rebuilds a page from a recording.** It joins the frames into one tall image, finds the sections, cuts out the real pictures and writes the page.
- **Checks its own work.** Each version is compared with the recording and scored. The weakest sections are repaired, and only improvements are kept.
- **Builds from a sentence.** It asks a few short questions, then checks the page on desktop and phone.
- **Shows its progress.** The first version appears while it's being written.
- **Switch between Site and Code.** Inspect the selected version’s HTML and CSS. Copy code includes the full embedded images and fonts, even when their long data strings are folded.
- **Keeps going from there.** Ask for changes, compare versions, and download the page as plain HTML and CSS.

## A real result

A public template, rebuilt from a screen recording. The original is on the left and the rebuild is on the right, with a **90% match** after three repairs.

![The original page and the rebuilt page under one divider](docs/compare.jpg)

## Run it

You need Node 20.9+, Python 3.12+ and ffmpeg. On a Mac: `brew install node python ffmpeg`.

```bash
git clone https://github.com/MAI-AMAN/V1.git
cd V1/v0dev
./scripts/dev.sh
```

Open http://localhost:3000 and paste your own [Gemini API key](https://aistudio.google.com/apikey) when the app asks. It has a free tier, and the key stays in your browser.

For the best result, record one browser tab and scroll slowly through the whole page.

## How it works

```mermaid
flowchart LR
  A[Recording] --> B[One tall image]
  B --> C[Sections and pictures]
  C --> D[Gemini writes the page]
  D --> E[Drawn in a real browser]
  E --> F{Scored against the recording}
  F -->|Weak sections| D
  F -->|Best version| G[Your page]
```

| Part | Built with |
|---|---|
| Web app | Next.js, React, Tailwind CSS |
| Builder | Python, FastAPI, Playwright, ffmpeg, scikit-image |
| Model | Google Gemini, with your own key |

## Safety

Generated pages run without scripts, forms or outside requests. Keys are never saved on the server. Each visitor only sees their own builds, and limits stop one person from using up the computer. The automatic tests include hostile files, floods and forged requests.

## More

- [How it works, limits and safety in detail](v0dev/README.md)
- [Putting it online for free](v0dev/README.md#putting-it-online)

Only rebuild sites you have the right to copy.

## Credits

MIT licensed, apart from the React Bits components below. Based on [v0dev_Final](https://github.com/AntarikshRanjan/v0dev_Final), whose original code is under Manya Michelle's MIT licence. Its first interface sketch is kept in `v0dev-ui`. The example rebuilds the [Start Bootstrap Landing Page](https://github.com/StartBootstrap/startbootstrap-landing-page), also MIT licensed.

- The home page backdrop is [Cerulean](https://backdrops.fun/cerulean) by Palak Sharma, from backdrops.fun (MIT).
- The send button is adapted from [beUI](https://beui.dev)'s Prompt Input by Saurabh Chauhan (MIT).
- Spotlight Card, Shiny Text and Lattice Loader come from [React Bits](https://reactbits.dev) by David Haz (MIT with the Commons Clause, so they can't be sold or shared on their own).
