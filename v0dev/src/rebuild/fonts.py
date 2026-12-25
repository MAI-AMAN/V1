"""Fonts that come with the app, so a page looks the same here, in the preview and on any device.

Pages only name a font. The files are built in when a page is shown or downloaded.
"""
import base64
import re
from functools import lru_cache
from pathlib import Path

FOLDER = Path(__file__).with_name("fonts")
# Name: what it suits, for the model to choose from.
FONTS = {
    "Inter": "neutral interface sans",
    "Plus Jakarta Sans": "friendly geometric sans",
    "DM Sans": "low-contrast geometric sans",
    "Manrope": "modern rounded sans",
    "Outfit": "round geometric sans",
    "Figtree": "clean friendly sans",
    "Montserrat": "wide geometric sans",
    "Poppins": "circular geometric sans",
    "Lato": "warm humanist sans",
    "Space Grotesk": "quirky technical sans",
    "Playfair Display": "high-contrast display serif",
    "Instrument Serif": "condensed display serif",
    "Lora": "readable text serif",
    "JetBrains Mono": "monospace",
}
NAMED = re.compile("|".join(re.escape(name) for name in FONTS), re.I)
HEAD = re.compile(r"</head>|<body\b", re.I)


@lru_cache(maxsize=None)
def _faces(name: str) -> str:
    slug = name.lower().replace(" ", "-")
    faces = []
    for path in sorted(FOLDER.glob(f"{slug}*.woff2")):
        weight = path.stem[len(slug) + 1:] or "100 900"
        data = base64.b64encode(path.read_bytes()).decode()
        faces.append(f'@font-face{{font-family:"{name}";font-weight:{weight};font-display:block;'
                     f'src:url(data:font/woff2;base64,{data}) format("woff2")}}')
    return "".join(faces)


def fonts_style(html: str) -> str:
    """The font files for every bundled font the page names."""
    used = {name.lower() for name in NAMED.findall(html)}
    faces = "".join(_faces(name) for name in FONTS if name.lower() in used)
    return f"<style>{faces}</style>" if faces else ""


def add_fonts(html: str) -> str:
    place = HEAD.search(html)
    return html[:place.start()] + fonts_style(html) + html[place.start():] if place else html


def choices() -> str:
    return ", ".join(f'"{name}" ({what})' for name, what in FONTS.items())
