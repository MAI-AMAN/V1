"""A page while it is still being written, cut into pieces that are safe to show at once."""
import re
import secrets
from typing import Optional

from src.rebuild.fonts import fonts_style
from src.rebuild.parts import MARKER, MAX_BUILT_IN, Layout, heights_style, show_pictures

START = re.compile(r"<!doctype html", re.I)
END = re.compile(r"</html>", re.I)
BODY = re.compile(r"</head>|<body\b", re.I)
# How much of the page may arrive without part markers before it is shown anyway.
UNMARKED = 2500
# An empty page would flash white, so wait for something to see.
FIRST_LOOK = 600
# Keeps the newest lines in view while the page grows, without any script. Scrolling up stops it.
FOLLOW = ('<style>html{scroll-snap-type:y proximity!important;scroll-behavior:auto!important}'
          'html::after{content:"";display:block;height:1px;scroll-snap-align:end}</style>')


class LivePage:
    """One attempt at writing a page. One thread adds text while any number of viewers read `pieces`."""

    def __init__(self, layout: Optional[Layout] = None, pictures: Optional[dict[str, bytes]] = None):
        self.id = secrets.token_hex(6)
        self.layout, self.pictures = layout, pictures or {}
        self.pieces: list[str] = []
        self.closed = False
        self.part = 0
        self.thought = ""
        self._waiting = ""  # Received, but not safe to show yet.
        self._size = 0
        self._begun = self._ended = False
        self._body: Optional[int] = None  # Characters of the body so far, or None before it starts.

    def add(self, text: str) -> None:
        if self.closed or self._ended:
            return
        self._waiting += text
        if not self._begun:
            start = START.search(self._waiting)
            if not start:
                return
            self._begun, self._waiting = True, self._waiting[start.start():]
        end = END.search(self._waiting)
        # Stop after a > or }, so a picture name or a part marker is never cut in half.
        cut = end.end() if end else max(self._waiting.rfind(">"), self._waiting.rfind("}")) + 1
        if not cut:
            return
        piece, self._waiting = self._waiting[:cut], self._waiting[cut:]
        self._ended = bool(end)
        if self._body is not None:
            self._body += len(piece)
        elif place := BODY.search(piece):
            self._body = len(piece) - place.start()
            extra = fonts_style("".join(self.pieces) + piece) + (heights_style(self.layout) if self.layout else FOLLOW)
            piece = piece[:place.start()] + extra + piece[place.start():]
        piece_shown = show_pictures(piece, self.pictures if self._size < MAX_BUILT_IN else {})
        self._size += len(piece_shown)
        self.pieces.append(piece_shown)
        if self.layout:
            for marker in MARKER.finditer(piece):
                if not marker[1] and int(marker[2]) <= len(self.layout.parts):
                    self.part = max(self.part, int(marker[2]))

    def close(self) -> None:
        self.closed = True

    @property
    def finished(self) -> bool:
        return self.closed or self._ended

    @property
    def _unmarked(self) -> bool:
        return not self.part and (self._body or 0) > UNMARKED

    @property
    def step(self) -> str:
        """What is being written now, or nothing before the first text."""
        if self.part and self.layout:
            return f"Writing {self.layout.parts[self.part - 1][2]}, {self.part} of {len(self.layout.parts)}"
        if self._body is not None:
            return "Writing the page"
        if self._begun:
            return "Choosing colours and type"
        return f"Thinking: {self.thought}" if self.thought else ""

    def summary(self) -> dict:
        """What the web app needs to place the page over the recording. Positions are in page pixels."""
        if not self.layout:
            return {"id": self.id, "started": (self._body or 0) > FIRST_LOOK or self._ended, "finished": self.finished,
                    "top": 0, "bottom": 0, "height": 0}
        height = self.layout.parts[-1][1]
        top, bottom = self.layout.parts[self.part - 1][:2] if self.part else (0, height if self._unmarked else 0)
        return {"id": self.id, "started": bottom > 0, "finished": self.finished,
                "top": top, "bottom": bottom, "height": height}
