"""Tests that need no API key. Run: python -m unittest discover tests"""
import io
import json
import queue
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

import httpx
import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402
from google.genai import errors  # noqa: E402

from src.rebuild import loop, parts  # noqa: E402
from src.rebuild.live import LivePage  # noqa: E402
from src.rebuild.fonts import FONTS, add_fonts  # noqa: E402
from src.rebuild.reference import Fixed, read_frames, stitch, stitch_page  # noqa: E402
from src.rebuild.score import compare, section_edges  # noqa: E402
from src.rebuild.render import render_page  # noqa: E402
from src.server import jobs  # noqa: E402
from src.server.app import COOKIE, create_app  # noqa: E402
from src.server.jobs import JobError, JobStore, convert_video  # noqa: E402
from src.vision.gemini_client import (GeminiClient, GeminiClientError, KeyRejected, LimitReached,  # noqa: E402
                                      ModelsBusy, OutOfTime)


def sample_page(height=1500):
    blocks = np.random.default_rng(1).integers(0, 255, (height // 20, 64, 3), np.uint8)
    return blocks.repeat(20, axis=0).repeat(20, axis=1)


class StitchTest(unittest.TestCase):
    def test_rebuilds_page_when_scrolling_down_and_back_up(self):
        page = sample_page()
        frames = np.stack([page[y:y + 720] for y in (0, 0, 90, 300, 200, 500, 780, 780)])
        self.assertTrue(np.array_equal(np.asarray(stitch(lambda: frames)), page))

    def test_rebuilds_page_when_recording_starts_lower_down(self):
        page = sample_page()
        for stops in ((780, 780, 500, 200, 0), (400, 600, 780, 500, 200, 0), (400, 100, 0, 300, 600, 780)):
            with self.subTest(stops=stops):
                frames = [page[y:y + 720] for y in stops]
                self.assertTrue(np.array_equal(np.asarray(stitch(lambda: frames)), page))

    def test_shows_a_sticky_header_once(self):
        page = sample_page()
        page[:60] = 255
        frames = [page[y:y + 720].copy() for y in (780, 500, 200, 0)]
        for frame in frames:
            frame[:60] = 255
        self.assertTrue(np.array_equal(np.asarray(stitch(lambda: frames)), page))

    def test_very_long_page_keeps_its_start(self):
        page = sample_page(13000)
        frames = [page[y:y + 720] for y in range(12280, -1, -307)]
        self.assertTrue(np.array_equal(np.asarray(stitch(lambda: frames)), page[:12000]))

    def test_removes_the_mouse_pointer(self):
        page = sample_page()
        frames = [page[y:y + 720].copy() for y in range(0, 781, 60)]
        for frame in frames:
            frame[400:420, 600:615] = 255
        # The last rows are only on screen briefly, so the pointer's path is checked above them.
        self.assertTrue(np.array_equal(np.asarray(stitch(lambda: frames))[460:1100], page[460:1100]))

    def test_puts_the_screens_of_a_jump_below_each_other(self):
        page = sample_page(3000)
        page[:60] = np.random.default_rng(3).integers(0, 255, (6, 64, 3), np.uint8).repeat(10, axis=0).repeat(20, axis=1)
        frames = [page[y:y + 720].copy() for y in (0,) * 4 + (1500,) * 4 + (1600, 1700, 1800, 1800)]
        for frame in frames:
            frame[:60] = page[:60]
        result, fixed = stitch_page(lambda: frames)
        self.assertEqual(fixed.header, 60)
        self.assertTrue(np.array_equal(np.asarray(result), np.concatenate([page[:720], page[1560:2520]])))

    def test_shows_a_fixed_side_column_once(self):
        page = sample_page()
        side = np.random.default_rng(5).integers(0, 255, (36, 12, 3), np.uint8).repeat(20, axis=0).repeat(20, axis=1)
        frames = [page[y:y + 720].copy() for y in range(0, 781, 60)]
        for frame in frames:
            frame[:, :240] = side
        result, fixed = stitch_page(lambda: frames)
        result = np.asarray(result)
        self.assertEqual((fixed.left, fixed.height), (240, 720))
        self.assertTrue(np.array_equal(result[:720, :240], side))
        self.assertTrue((result[720:, :240] == result[720, :240]).all())
        self.assertTrue(np.array_equal(result[120:, 240:], page[120:, 240:]))

    def test_waits_for_pictures_that_load_late(self):
        page = sample_page()
        empty = page.copy()
        empty[320:640, 320:960] = 240
        frames = [empty[:720]] * 40 + [page[:720]] * 30
        self.assertTrue(np.array_equal(np.asarray(stitch(lambda: frames))[320:640], page[320:640]))

    def test_keeps_the_height_when_nothing_really_scrolls(self):
        page, other = sample_page(), np.random.default_rng(9).integers(0, 255, (720, 1280, 3), np.uint8)
        frames = [page[:720]] * 6 + [other] * 6
        self.assertEqual(stitch(lambda: frames).height, 720)


class ConvertTest(unittest.TestCase):
    def test_refuses_videos_without_a_usable_picture(self):
        with tempfile.TemporaryDirectory() as folder:
            source, target = Path(folder) / "in.mp4", Path(folder) / "out.mp4"
            subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=s=320x240:r=60",
                            "-frames:v", "1", str(source)], check=True)
            for data in (source.read_bytes(), b"", source.read_bytes()[:200]):
                source.write_bytes(data)
                with self.assertRaises(JobError):
                    convert_video(source, target)

    def test_reads_browser_recordings_that_store_no_length(self):
        with tempfile.TemporaryDirectory() as folder:
            source, target = Path(folder, "in.webm"), Path(folder, "out.mp4")
            # Writing to a pipe leaves the length out, as MediaRecorder does.
            data = subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=s=641x361:d=1:r=30",
                                   "-c:v", "libvpx", "-f", "webm", "-"], check=True, stdout=subprocess.PIPE).stdout
            source.write_bytes(data)
            convert_video(source, target)
            self.assertEqual(stitch(lambda: read_frames(str(target))).width, 1280)

    def test_refuses_playlists_that_point_at_other_files(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "color=red:s=320x240:d=1",
                            str(folder / "private.mp4")], check=True)
            (folder / "upload").write_text("ffconcat version 1.0\nfile private.mp4\n")
            with self.assertRaises(JobError):
                convert_video(folder / "upload", folder / "out.mp4")


class ScoreTest(unittest.TestCase):
    def test_orders_pages_by_closeness(self):
        page = Image.fromarray(sample_page())
        moved = Image.fromarray(np.roll(np.asarray(page), 10, axis=0))
        blank = Image.new("RGB", page.size, "white")
        scores = [compare(page, p)["score"] for p in (page, moved, blank)]
        self.assertEqual(scores[0], 100)
        self.assertGreater(scores[1], scores[2])
        self.assertGreater(scores[0], scores[1])


    def test_finds_where_sections_start(self):
        page = Image.new("RGB", (1280, 900), "white")
        page.paste((20, 40, 90), (0, 200, 1280, 600))
        page.paste("black", (100, 700, 300, 720))  # A small detail is not a section.
        self.assertEqual(section_edges(page), [200, 600])


class ClientTest(unittest.TestCase):
    def setUp(self):
        GeminiClient._recent = {}

    def client(self, side_effect):
        client = GeminiClient(api_key="secret-key")
        client._api = mock.Mock()
        client._api.models.generate_content.side_effect = side_effect
        return client

    def test_moves_to_next_model_when_busy(self):
        busy = errors.APIError(503, {"error": {"message": "busy"}})
        client = self.client([busy, mock.Mock(text="done")])
        self.assertEqual(client.generate("hi"), "done")
        self.assertEqual(client.last_model, client.FALLBACK_MODELS[1])

    def test_new_client_starts_with_the_model_that_just_worked(self):
        self.test_moves_to_next_model_when_busy()
        client = self.client([mock.Mock(text="done")])
        client.generate("hi")
        self.assertEqual(client.last_model, client.FALLBACK_MODELS[1])

    def test_hides_key_in_errors(self):
        client = self.client([errors.APIError(400, {"error": {"message": "API key secret-key not valid"}})])
        with self.assertRaises(KeyRejected) as caught:
            client.generate("hi")
        self.assertNotIn("secret-key", str(caught.exception))

    def test_tells_a_used_up_key_from_busy_models(self):
        def failure(code):
            return errors.APIError(code, {"error": {"message": "no"}})
        with mock.patch("src.vision.gemini_client.time.sleep"):
            with self.assertRaises(LimitReached):
                self.client(lambda **_: (_ for _ in ()).throw(failure(429))).generate("hi")
            with self.assertRaises(ModelsBusy):
                self.client([failure(429), *[failure(503)] * 20]).generate("hi")
            waits = []
            patient = self.client([*[failure(503)] * 11, mock.Mock(text="done")])
            patient.on_wait = waits.append
            self.assertEqual(patient.generate("hi"), "done")
            self.assertEqual(waits, [True, False, True, False])

    def streaming(self, *attempts):
        """Each attempt is a list of texts and errors. A text of None ends the reply properly."""
        def reply(items):
            for item in items:
                if isinstance(item, Exception):
                    raise item
                thought = bool(item) and item.startswith("**")
                content = mock.Mock(parts=[mock.Mock(text=item, thought=thought)])
                yield mock.Mock(candidates=[mock.Mock(content=content, finish_reason=None if item else "STOP")])
        client = self.client([])
        client._api.models.generate_content_stream.side_effect = [reply(items) for items in attempts]
        return client

    def test_passes_text_on_and_starts_again_when_a_reply_breaks(self):
        busy = errors.APIError(503, {"error": {"message": "busy"}})
        client = self.streaming(["<p>ha", busy], ["cut o"], [httpx.ReadError("gone")], ["<p>o", "ne", None])
        seen = []
        self.assertEqual(client.generate("hi", json_output=False, on_text=seen.append), "<p>one")
        self.assertEqual(seen, [None, "<p>ha", None, "cut o", None, None, "<p>o", "ne"])
        self.assertEqual(client.last_model, client.FALLBACK_MODELS[3])

    def test_shares_thinking_titles_and_manages_without_them(self):
        refused = errors.APIError(400, {"error": {"message": "Thinking is not supported"}})
        client = self.streaming([refused], ["**Picking colours**\n\nlong private notes", "<p>one", None])
        client.on_thought = mock.Mock()
        self.assertEqual(client.generate("hi", on_text=lambda _: None), "<p>one")
        client.on_thought.assert_called_once_with("Picking colours")
        models = [c.kwargs["model"] for c in client._api.models.generate_content_stream.call_args_list]
        self.assertEqual(models, [client.DEFAULT_MODEL] * 2)

    def test_stopping_or_a_runaway_reply_ends_a_stream_at_once(self):
        client = self.streaming(["a", "b", "c", None])
        client.check_stop = mock.Mock(side_effect=[None, None, InterruptedError])
        seen = []
        with self.assertRaises(InterruptedError):
            client.generate("hi", on_text=seen.append)
        self.assertEqual(seen, [None, "a"])
        with mock.patch.object(loop, "MAX_REPLY", 5), self.assertRaises(GeminiClientError):
            loop._ask(self.streaming(["1234", "5678", AssertionError("read too far")]), [], seen.append)

    def test_quick_questions_use_fast_models_without_choosing_one_for_the_build(self):
        client = self.client([mock.Mock(text="done")])
        client.generate("hi", quick=True)
        call = client._api.models.generate_content.call_args.kwargs
        self.assertEqual((call["model"], call["config"].http_options.timeout), (client.QUICK_MODELS[0], client.QUICK_SECONDS * 1000))
        self.assertEqual((client.last_model, client.model_name, GeminiClient._recent), (None, client.DEFAULT_MODEL, {}))

    def test_the_lite_model_is_only_a_last_resort(self):
        def failure(message, code=429):
            return errors.APIError(code, {"error": {"message": message}})
        used_up = self.client([*[failure("PerDay")] * len(GeminiClient.FALLBACK_MODELS), mock.Mock(text="done")])
        self.assertEqual(used_up.generate("hi"), "done")
        self.assertEqual((used_up.last_model, used_up.model_name), (used_up.LAST_RESORT, used_up.DEFAULT_MODEL))
        # A limit per minute passes by itself, so it waits for a better model first.
        with mock.patch("src.vision.gemini_client.time.sleep"):
            waiting = self.client([*[failure("PerMinute")] * len(GeminiClient.FALLBACK_MODELS), mock.Mock(text="done")])
            self.assertEqual(waiting.generate("hi"), "done")
        self.assertEqual(waiting.last_model, waiting.DEFAULT_MODEL)

    def test_one_busy_model_does_not_hold_up_a_used_up_key(self):
        def failure(message, code=429):
            return errors.APIError(code, {"error": {"message": message}})
        others = len(GeminiClient.FALLBACK_MODELS) - 1
        client = self.client([failure("busy", 503), *[failure("PerDay")] * others, failure("busy", 503),
                              mock.Mock(text="done")])
        client.on_wait = mock.Mock()
        with mock.patch("src.vision.gemini_client.time.sleep"):
            self.assertEqual(client.generate("hi"), "done")
        asked = [c.kwargs["model"] for c in client._api.models.generate_content.call_args_list]
        self.assertEqual(asked, [*client.FALLBACK_MODELS, client.DEFAULT_MODEL, client.LAST_RESORT])
        self.assertEqual(client.on_wait.call_count, 2)  # One wait, started and ended.

    def test_stops_asking_when_the_time_is_up(self):
        client = self.client([mock.Mock(text="done")])
        with self.assertRaises(OutOfTime):
            client.generate("hi", until=time.monotonic() + 5)
        client.generate("hi", until=time.monotonic() + 60)
        self.assertLessEqual(client._api.models.generate_content.call_args.kwargs["config"].http_options.timeout, 60_000)

    def test_one_persons_model_does_not_affect_another(self):
        self.test_moves_to_next_model_when_busy()
        other = self.client([mock.Mock(text="done")])
        other._fingerprint = "someone else"
        other.generate("hi")
        self.assertEqual(other.last_model, other.DEFAULT_MODEL)


def page_html(name):
    return f"<!doctype html><html><head></head><body>{name}</body></html>"


def in_parts(*bodies):
    return "<!doctype html><html><head><style>body{margin:0}</style></head><body>" + "".join(
        f'<!--part {n}--><section data-part="{n}">{body}</section><!--/part {n}-->' for n, body in enumerate(bodies, 1)
    ) + "</body></html>"


def block(colour, height=200):
    return f'<div style="height:{height}px;background:{colour}"></div>'


def fake_client(*replies):
    client = mock.Mock(last_model="fake", api_key="k")
    client.generate.side_effect = list(replies)
    client.parse_json_response = GeminiClient.parse_json_response
    return client


PAGE = Image.new("RGB", (1280, 800))
KEY = "test-key-that-is-long-enough"
KEYS = {"x-gemini-key": KEY}


class LayoutTest(unittest.TestCase):
    def setUp(self):
        pixels = np.full((1600, 1280, 3), 20, np.uint8)
        pixels[600:, :] = 60
        pixels[100:300, 200:800] = np.random.default_rng(1).integers(150, 255, (200, 600, 3), np.uint8)
        self.page = Image.fromarray(pixels)

    def test_rough_positions_snap_to_real_edges(self):
        layout = parts.read_layout({
            "sections": [{"image": 1, "top": 0, "name": "Hero"}, {"image": 1, "top": 606, "name": "More"}],
            "pictures": [{"image": 1, "box": [105, 160, 294, 620], "what": "a <b>photo</b>"},
                         {"image": 1, "box": [110, 165, 290, 600], "what": "the same photo"}]}, self.page)
        self.assertEqual([p[:2] for p in layout.parts], [(0, 600), (600, 1600)])
        self.assertEqual([p.box for p in layout.pictures], [(200, 100, 800, 300)])
        self.assertNotIn("<", layout.pictures[0].what)

    def test_tall_parts_are_split_where_nothing_is_cut(self):
        pixels = np.full((3000, 1280, 3), 250, np.uint8)
        for top in range(0, 3000, 300):
            pixels[top + 40:top + 260, 100:1100] = np.random.default_rng(top).integers(0, 200, (220, 1000, 3), np.uint8)
        layout = parts.read_layout({}, Image.fromarray(pixels))
        self.assertGreater(len(layout.parts), 2)
        self.assertEqual([p[1] for p in layout.parts[:-1]], [p[0] for p in layout.parts[1:]])
        for top, bottom, _ in layout.parts:
            self.assertLessEqual(bottom - top, parts.MAX_PART)
            self.assertTrue(top % 300 <= 40 or top % 300 >= 260, top)
        beside = parts.read_layout({"sections": [{"image": 1, "top": t, "name": "x"} for t in (0, 300, 900)]},
                                   Image.fromarray(pixels), Fixed(left=200, height=700))
        self.assertGreaterEqual(beside.parts[0][1], 700)

    def test_measures_backgrounds_without_the_pictures(self):
        pixels = np.full((600, 1280, 3), (255, 255, 255), np.uint8)
        pixels[:, 640:] = (200, 180, 40)
        page, spans = Image.fromarray(pixels), [(0, 600, "a")]
        picture = [parts.Picture("picture-1", (640, 0, 1280, 600), "")]
        self.assertEqual(parts._backgrounds(page, spans, picture, Fixed()), ["#ffffff"])
        self.assertEqual(parts._backgrounds(page, spans, [parts.Picture("p", (0, 0, 1280, 600), "")], Fixed()), [""])

    def test_the_apps_styles_never_undo_the_pages_layout(self):
        layout = parts.Layout([(0, 300, "a"), (300, 600, "b")], fixed=Fixed(left=200, height=300))
        html = parts.keep_desktop(
            '<!doctype html><html><head><style>.row{display:flex;height:100px}.row div{width:200px;height:200px}'
            '@media (max-width: 1280px){.row{display:block}}</style></head><body style="padding:40px">'
            '<div style="margin-left:200px"><!--part 1--><section class="row" data-part="1"><div>a</div>'
            '<div style="background:red">b</div></section><!--/part 1--><!--part 2--><section data-part="2">c</section>'
            '<!--/part 2--></div></body></html>')
        self.assertIn("(max-width: 900px)", html)
        self.assertIn("max-width: 760px", parts.keep_desktop("@media (max-width: 760px){}"))
        image, boxes = render_page(parts.set_heights(html, layout))
        self.assertEqual(boxes, {1: (0, 300), 2: (300, 600)})
        self.assertEqual((image.getpixel((410, 150)), image.getpixel((390, 150))), ((255, 0, 0), (255, 255, 255)))

    def test_builds_in_only_the_fonts_a_page_names(self):
        page = page_html('<p style="font-family:\'Lato\',sans-serif">hi</p>')
        shown = add_fonts(page)
        self.assertEqual(shown.count("@font-face"), 2)
        self.assertNotIn("Poppins", shown)
        self.assertEqual(add_fonts(page_html("plain")), page_html("plain"))
        for name in FONTS:
            self.assertIn("@font-face", add_fonts(page_html(name)), name)

    def test_survives_nonsense(self):
        for raw in (None, [], {"sections": "x", "pictures": [None, 3, {"image": 9}, {"image": 1, "box": [1, 2]},
                    {"image": 1, "box": [900, 900, 100, 100]}, {"image": 1, "box": ["a", None, 5, 5]}]},
                    {"sections": [{"image": 1, "top": "x"}, {"top": 4}, {"image": True, "top": 500}]},
                    {"pictures": 7, "sections": True}, {"sections": [{"image": float("nan"), "top": float("inf")}]}):
            with self.subTest(raw=raw):
                layout = parts.read_layout(raw, self.page)
                self.assertEqual((layout.parts[0][0], layout.parts[-1][1], layout.pictures), (0, 1600, []))

    def test_puts_pictures_into_pages(self):
        html = '<img src="picture-1"><img src=picture-12><i style="background:url(picture-1)"></i><p>picture-1</p>'
        shown = parts.show_pictures(html, {"picture-1": b"x"}, folder="images")
        self.assertEqual(shown.count("images/picture-1.jpg"), 2)
        self.assertIn("src=picture-12", shown)
        self.assertIn("<p>picture-1</p>", shown)

    def test_refuses_parts_that_could_break_the_page(self):
        good = '<style>[data-part="2"]{color:red}</style><section data-part="2"><div>a</div></section>'
        self.assertTrue(parts.valid_part(2, good))
        for bad in ("", good.replace("</div>", ""), good.replace("</section>", ""), good + "</body>",
                    good.replace('data-part="2"><', 'data-part="3"><'), good.replace("</style>", ""),
                    "</section>" + good, good + "<section>x</section>", good + "loose text",
                    '<section data-part="2"><div></section></div>'):
            with self.subTest(bad=bad):
                self.assertFalse(parts.valid_part(2, bad))

    def test_ignores_confusing_part_markers(self):
        one, two = "<!--part 1-->a<!--/part 1-->", "<!--part 2-->b<!--/part 2-->"
        self.assertEqual(parts.split_parts(one + two), {1: "a", 2: "b"})
        self.assertEqual(parts.replace_part(one + two, 2, r"\1 \\"), one + r"<!--part 2-->\1 \\<!--/part 2-->")
        for bad in (one + one, "<!--part 1-->" + two + "<!--/part 1-->", "<!--part 1-->a", "<!--/part 1-->"):
            with self.subTest(bad=bad):
                self.assertEqual(parts.split_parts(bad), {})

    def test_hostile_replies_cannot_stall_the_parser(self):
        size = loop.MAX_REPLY
        started = time.monotonic()
        for text in ("<!--part 1-->", "<section ", "<!--" + " " * 50, "<!doctype html>", '<style id="part-heights">', "<div>"):
            text = (text * (size // len(text) + 1))[:size]
            parts.split_parts(text)
            parts.replace_part(text, 1, "x")
            parts.valid_part(1, text)
            parts.set_heights(text, parts.Layout([(0, 100, "a")]))
            parts.show_pictures(text, {})
            with self.assertRaises(GeminiClientError):
                loop.clean_html(text)
        self.assertLess(time.monotonic() - started, 15)
        with self.assertRaises(GeminiClientError):
            loop._ask(mock.Mock(generate=lambda *_, **__: "x" * (size + 1)), [])

    def test_takes_only_the_first_page_and_adds_heights_without_a_head(self):
        page = "<!doctype html><html><body>A</body></html>"
        self.assertEqual(loop.clean_html(f"text {page} more {page}"), page)
        self.assertIn("part-heights", parts.set_heights(page, parts.Layout([(0, 100, "a")])))


class LiveTest(unittest.TestCase):
    LAYOUT = parts.Layout([(0, 200, "Header"), (200, 500, "Projects")])

    def test_shows_the_same_page_however_the_text_is_cut(self):
        html = in_parts('<img src="picture-1" alt="a > b">', '<p style="background:url(picture-1)">Two</p>')
        pictures = {"picture-1": b"photo"}
        finished = parts.show_pictures(parts.set_heights(html, self.LAYOUT), pictures)
        for size in (1, 2, 3, 7, 50, 10_000):
            with self.subTest(size=size):
                live = LivePage(self.LAYOUT, pictures)
                text = f"```html\n{html}\n``` more {html}"
                for at in range(0, len(text), size):
                    live.add(text[at:at + size])
                    self.assertTrue(all(piece[-1] in ">}" for piece in live.pieces))
                self.assertEqual("".join(live.pieces), finished)
                self.assertTrue(live.finished)

    def test_says_what_is_being_written(self):
        live = LivePage(self.LAYOUT)
        seen = []
        for text in ("Sure! ", "<!doctype html><style>p{}", "</style></head><body>", '<!--part 1--><section data-part="1">',
                     "</section><!--/part 1-->", "<!--part 99-->", "<!--part 2-->"):
            live.add(text)
            seen.append((live.step, live.summary()["bottom"]))
        self.assertEqual(seen, [("", 0), ("Choosing colours and type", 0), ("Writing the page", 0), *[("Writing Header, 1 of 2", 200)] * 3,
                                ("Writing Projects, 2 of 2", 500)])
        self.assertEqual({**live.summary(), "id": ""}, {"id": "", "started": True, "finished": False, "top": 200, "bottom": 500, "height": 500})

    def test_shows_a_page_without_part_markers(self):
        live = LivePage(self.LAYOUT)
        live.add("<!doctype html><body>" + "<p>text</p>" * 400)
        self.assertEqual((live.summary()["started"], live.summary()["bottom"]), (True, 500))
        plain = LivePage()
        plain.add("<!doctype html><head>")
        self.assertFalse(plain.summary()["started"])
        plain.add("</head><body>")
        self.assertFalse(plain.summary()["started"])
        plain.add("<p>text</p>" * 60)
        self.assertTrue(plain.summary()["started"])

    def test_repeated_pictures_cannot_fill_the_memory(self):
        pictures = {"picture-1": b"x" * 1_000_000}
        page = "<!doctype html><body>" + '<img src="picture-1">' * 25_000
        self.assertLess(len(parts.show_pictures(page, pictures)), 65_000_000)
        live = LivePage(None, pictures)
        for at in range(0, len(page), 5_000):
            live.add(page[at:at + 5_000])
        self.assertLess(sum(map(len, live.pieces)), 130_000_000)


class LoopTest(unittest.TestCase):
    def test_continues_repairs_after_an_interruption(self):
        plans, saved = [], []
        client = fake_client("{}", "{}", page_html("first"), ModelsBusy("busy"))
        with mock.patch.object(loop, "build_reference", return_value=(PAGE, Fixed())), mock.patch.object(loop, "GeminiClient"), \
                mock.patch.object(loop, "describe_video", return_value={}):
            with self.assertRaises(ModelsBusy):
                loop.rebuild_video(client, "v.mp4", lambda _: None, saved.append, lambda _: None, lambda _: None,
                                   save_plan=plans.append)
        again = fake_client(page_html("second"))
        loop.continue_video(again, json.loads(json.dumps(plans[-1])), saved[-1].html, PAGE, {}, 0,
                            lambda _: None, saved.append)
        self.assertEqual([v.label for v in saved], ["First version", "Repair 1"])

    def rebuild(self, reference, *replies, **options):
        client = fake_client(*replies)
        saved = []
        with mock.patch.object(loop, "build_reference", return_value=(reference, Fixed())), \
                mock.patch.object(loop, "GeminiClient"), \
                mock.patch.object(loop, "describe_video", side_effect=GeminiClientError("busy")):
            best = loop.rebuild_video(client, "v.mp4", lambda _: None, saved.append, lambda _: None, lambda _: None, **options)
        return best, saved, client

    def test_repairs_only_weak_parts_and_keeps_only_improvements(self):
        layout = json.dumps({"sections": [{"image": 1, "top": t, "name": n} for t, n in ((0, "a"), (333, "b"), (667, "c"))]})
        reference = render_page(in_parts(block("red"), block("lime"), block("blue")))[0].crop((0, 0, 1280, 600))
        first = in_parts(block("red"), block("black"), block("navy"))
        repair = ('<!--part 2--><section data-part="2">' + block("lime") + '</section><!--/part 2-->'
                  '<!--part 3--><section data-part="3">' + block("white") + '</section><!--/part 3-->')
        best, saved, client = self.rebuild(reference, layout, first, repair, "nothing", rounds=1)
        self.assertEqual([v.label for v in saved], ["First version", "Repair 1"])
        self.assertGreater(best.score, saved[0].score)
        kept = parts.split_parts(best.html)
        self.assertIn("lime", kept[2])
        self.assertIn("navy", kept[3])
        requests = ["".join(p for p in c.args[0] if isinstance(p, str)) for c in client.generate.call_args_list[2:]]
        self.assertEqual(len(requests), 2)  # Two weak parts, repaired at the same time.
        self.assertNotIn("Part 1, a. Original", "".join(requests))
        self.assertTrue(all(c.kwargs["until"] for c in client.generate.call_args_list[2:]))

    def test_repairs_end_on_time_with_the_best_version(self):
        for late in (OutOfTime("late"), None):
            with self.subTest(late=late), mock.patch.object(loop, "REPAIR_SECONDS", 150 if late else 0):
                best, saved, _ = self.rebuild(PAGE, "{}", "{}", page_html("first"), late or page_html("second"), page_html("x"))
                self.assertEqual(len(saved), 1 if late else 2)
                self.assertIn(best.html, [v.html for v in saved])

    def test_one_failed_request_does_not_lose_the_other(self):
        def fail(error):
            raise error
        self.assertEqual(loop._all([lambda: "a", lambda: fail(ModelsBusy("busy"))]), ["a"])
        for error in (KeyRejected("no"), InterruptedError()):
            with self.assertRaises(type(error)):
                loop._all([lambda: "a", lambda e=error: fail(e)])

    def test_tells_the_model_how_far_off_a_picture_is(self):
        layout = parts.Layout([(0, 400, "a")], [parts.Picture("picture-1", (300, 50, 500, 150), "x")], fixed=Fixed(left=200, height=300))
        version = loop._draw(parts.set_heights(in_parts(
            '<img src="picture-1" style="position:absolute;left:90px;top:50px;width:200px;height:100px">'), layout),
            "x", None, {"picture-1": b"x"})
        note = loop._misplaced(layout, 1, version)
        self.assertIn("picture-1 is 200x100px at 90px from the left and 50px from the top. It must be 200x100px at 100px", note)
        version.spots = {}
        self.assertIn("picture-1 is missing", loop._misplaced(layout, 1, version))

    def test_repairs_the_whole_page_when_parts_are_missing(self):
        best, saved, client = self.rebuild(PAGE, "not json", "[]", *map(page_html, ("first", "second")))
        # The second page is no better, so there is no third.
        self.assertEqual(len(saved), 2)
        self.assertIn(best.html, [v.html for v in saved])

    def test_a_failed_repair_keeps_finished_versions(self):
        saved = []
        client = fake_client("{}", "{}", page_html("first"), ModelsBusy("busy"))
        with mock.patch.object(loop, "build_reference", return_value=(PAGE, Fixed())), mock.patch.object(loop, "GeminiClient"), \
                mock.patch.object(loop, "describe_video", return_value={}), self.assertRaises(ModelsBusy):
            loop.rebuild_video(client, "v.mp4", lambda _: None, saved.append, lambda _: None, lambda _: None)
        self.assertEqual(len(saved), 1)


class RenderTest(unittest.TestCase):
    def test_scripts_are_off_and_huge_pages_are_cut(self):
        image, boxes = render_page('<!doctype html><section data-part="1" style="height:90px"></section>'
                                   '<script>document.body.innerHTML=""</script><div style="height:9000000px"></div>')
        self.assertEqual(image.height, 15000)
        self.assertEqual(boxes[1][1] - boxes[1][0], 90)


class ServerTest(unittest.TestCase):
    PLAN = json.dumps({"title": "Oak Bakery", "questions": [
        {"question": "Which mood?", "options": ["Warm", "Bold"]}, {"question": "Broken", "options": []}]})

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        for name, value in (("render", PAGE), ("render_page", (PAGE, {}))):
            patcher = mock.patch.object(loop, name, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def app(self, *replies, site=""):
        client = fake_client(*replies)
        self.store = JobStore(Path(self.folder.name), lambda key: client)
        app = create_app(self.store, site, lambda key: client)
        return TestClient(app, base_url=site or "http://localhost", headers=KEYS), client

    def wait(self, web, job_id, status):
        for _ in range(100):
            job = web.get(f"/api/jobs/{job_id}").json()
            if job["status"] == status:
                return job
            time.sleep(0.02)
        self.fail(f"stuck: {job}")

    def test_prompt_to_download_with_a_change(self):
        web, client = self.app(self.PLAN, page_html("one"), page_html("two"), page_html("green"))
        job_id = web.post("/api/jobs", data={"prompt": "A bakery"}).json()["id"]
        job = self.wait(web, job_id, "asking")
        self.assertEqual((job["title"], len(job["questions"])), ("Oak Bakery", 1))
        web.post(f"/api/jobs/{job_id}/answers", json={"answers": {"q1": "Warm", "made-up": "x"}})
        job = self.wait(web, job_id, "done")
        self.assertEqual((job["current"], job["answers"]), (1, {"q1": "Warm"}))
        self.assertIn("Which mood? Warm", client.generate.call_args_list[1].args[0][0])
        web.post(f"/api/jobs/{job_id}/change", json={"instruction": "Make it green"})
        job = self.wait(web, job_id, "done")
        self.assertEqual([v["label"] for v in job["versions"]], ["First version", "Checked version", "Make it green"])
        archive = zipfile.ZipFile(io.BytesIO(web.get(f"/api/jobs/{job_id}/download").content))
        page = archive.read("oak-bakery/index.html").decode()
        self.assertIn("green", page)
        self.assertLess(page.index("Content-Security-Policy"), page.index("<html"))
        self.assertIn("sandbox", web.get(f"/api/jobs/{job_id}/page/0").headers["content-security-policy"])

    def test_pictures_reach_the_page_and_the_download(self):
        web, _ = self.app(json.dumps({"questions": []}), page_html('<img src="picture-1">'), page_html('<img src="picture-1">'))
        job_id = web.post("/api/jobs", data={"prompt": "A bakery"}).json()["id"]
        self.wait(web, job_id, "done")
        (Path(self.folder.name) / job_id / "picture-1.jpg").write_bytes(b"photo")
        self.assertIn("data:image/jpeg;base64,", web.get(f"/api/jobs/{job_id}/page/1").text)
        archive = zipfile.ZipFile(io.BytesIO(web.get(f"/api/jobs/{job_id}/download").content))
        self.assertEqual(archive.read([n for n in archive.namelist() if n.endswith(".jpg")][0]), b"photo")

    def test_keeps_finished_versions_when_gemini_fails(self):
        web, _ = self.app(json.dumps({"title": "X", "questions": []}), page_html("one"), LimitReached("quota"))
        job_id = web.post("/api/jobs", data={"prompt": "A bakery"}).json()["id"]
        job = self.wait(web, job_id, "done")
        self.assertEqual((job["current"], job["error"], job["problem"]), (0, LimitReached.shown, "limit"))

    def test_retry_after_failure_and_reload_from_disk(self):
        web, _ = self.app(KeyRejected("no"), self.PLAN)
        job_id = web.post("/api/jobs", data={"prompt": "A bakery"}).json()["id"]
        self.assertEqual(self.wait(web, job_id, "failed")["problem"], "key")
        web.post(f"/api/jobs/{job_id}/retry")
        self.assertIsNone(self.wait(web, job_id, "asking")["problem"])
        for name, text in (("bbbbbbbbbbbb", "{broken"), ("cccccccccccc", "[]"), ("dddddddddddd", '{"id": "../../x"}')):
            (Path(self.folder.name) / name).mkdir()
            (Path(self.folder.name) / name / "job.json").write_text(text)
        store = JobStore(Path(self.folder.name))
        self.assertEqual([j["id"] for j in store.all()], [job_id])

    def test_rejects_bad_requests(self):
        web, _ = self.app()
        self.assertEqual(web.post("/api/jobs", data={"prompt": " "}).status_code, 400)
        self.assertEqual(web.post("/api/jobs", files={"video": ("a.mp4", b"not a video")}).status_code, 400)
        self.assertEqual(web.get("/api/jobs/aaaaaaaaaaaa").status_code, 404)
        self.assertEqual(web.get("/api/jobs/..%2f..%2fetc").status_code, 404)
        for headers in ({"origin": "https://evil.example"}, {"host": "evil.example"}, {"sec-fetch-site": "cross-site"},
                        {"sec-fetch-site": "same-site"}):
            self.assertEqual(web.get("/api/jobs", headers=headers).status_code, 403, headers)
        self.assertEqual(web.post("/api/jobs/aaaaaaaaaaaa/change", content=b"x" * 200_000).status_code, 413)
        self.assertEqual(web.post("/api/jobs", headers={"content-length": "999999999"}).status_code, 413)
        self.assertEqual(web.get("/docs").status_code, 404)
        self.assertEqual(list(Path(self.folder.name).iterdir()), [])

    def test_the_key_is_required_and_never_saved(self):
        web, client = self.app(GeminiClientError(f"failed with {KEY}"))
        for key in ("", "short", "has spaces in the middle of it", "x" * 300):
            reply = web.post("/api/jobs", data={"prompt": "A bakery"}, headers={"x-gemini-key": key})
            self.assertEqual((reply.status_code, reply.json()["problem"]), (401, "key"))
        with self.assertLogs("src.server.jobs") as logs:
            job_id = web.post("/api/jobs", data={"prompt": "A bakery"}).json()["id"]
            job = self.wait(web, job_id, "failed")
        self.assertNotIn(KEY, json.dumps(job) + "".join(logs.output))
        for path in Path(self.folder.name).rglob("*"):
            self.assertFalse(path.is_file() and KEY.encode() in path.read_bytes(), path)
        client.check_key.side_effect = KeyRejected("no")
        self.assertEqual(web.post("/api/key").status_code, 400)

    def test_people_only_see_their_own_builds(self):
        site = "https://builder.example"
        first, _ = self.app(self.PLAN, site=site)
        second = TestClient(first.app, base_url=site, headers=KEYS)
        job_id = first.post("/api/jobs", data={"prompt": "A bakery"}).json()["id"]
        self.wait(first, job_id, "asking")
        self.assertEqual((len(first.get("/api/jobs").json()), second.get("/api/jobs").json()), (1, []))
        self.assertNotIn("owner", first.get(f"/api/jobs/{job_id}").json())
        for method, path in (("get", ""), ("delete", ""), ("get", "/page/0"), ("get", "/image/reference"),
                             ("get", "/download"), ("post", "/stop"), ("post", "/retry")):
            self.assertEqual(getattr(second, method)(f"/api/jobs/{job_id}{path}").status_code, 404, path)
        cookie = TestClient(first.app, base_url=site).get("/api/jobs").headers["set-cookie"].lower()
        for word in (COOKIE.lower(), "httponly", "secure", "samesite=lax"):
            self.assertIn(word, cookie)
        with self.assertRaises(ValueError):
            create_app(self.store, "http://not-secure.example")

    def split_app(self):
        """The builder as it runs behind a web app hosted elsewhere."""
        site, secret = "https://site.example", "s" * 40
        self.store = JobStore(Path(self.folder.name), lambda key: fake_client())
        app = create_app(self.store, site, lambda key: fake_client(), secret)
        patcher = mock.patch.object(self.store, "_start")
        patcher.start()
        self.addCleanup(patcher.stop)
        # Cookies are kept for the address in base_url. The builder itself has another address.
        inside = TestClient(app, base_url="https://builder.host", headers={"x-builder-secret": secret, "x-visitor": "5.5.5.5", "origin": site})
        return TestClient(app, base_url="https://builder.host"), inside, site

    def test_only_the_web_app_with_the_secret_gets_in(self):
        outside, inside, site = self.split_app()
        self.assertEqual(outside.get("/health").json()["ok"], True)
        self.assertEqual(inside.get("/api/jobs").status_code, 200)
        self.assertEqual(inside.get("/api/jobs", headers={"origin": "https://evil.example"}).status_code, 403)
        for headers in ({}, {"origin": site}, {"x-builder-secret": "s" * 39}, {"x-builder-secret": "\u00e9".encode()}):
            for path in ("/api/jobs", "/api/jobs/000000000000", "/api/tickets"):
                self.assertEqual(outside.get(path, headers=headers).status_code, 403)
        for site_address, secret in (("https://site.example", "short"), ("", "s" * 40)):
            with self.assertRaises(ValueError):
                create_app(self.store, site_address, secret=secret)

    def test_recordings_go_straight_to_the_builder_with_a_ticket(self):
        outside, inside, site = self.split_app()
        ticket = inside.post("/api/tickets", json={}).json()["ticket"]
        asked = outside.options("/api/jobs", headers={"origin": site, "access-control-request-method": "POST"})
        self.assertEqual((asked.status_code, asked.headers["access-control-allow-origin"]), (204, site))
        self.assertIn("x-ticket", asked.headers["access-control-allow-headers"])

        def send(ticket, origin=site, key=KEY):
            return outside.post("/api/jobs", data={"prompt": "A bakery"}, headers={"origin": origin, "x-ticket": ticket, "x-gemini-key": key})
        self.assertEqual([send(ticket, "https://evil.example").status_code, send("made-up").status_code], [403, 403])
        made = send(ticket)
        self.assertEqual((made.status_code, made.headers["access-control-allow-origin"]), (200, site))
        self.assertNotIn("set-cookie", made.headers)
        # It belongs to the visitor who asked for the ticket, and each ticket works once.
        self.assertEqual([job["id"] for job in inside.get("/api/jobs").json()], [made.json()["id"]])
        self.assertEqual(self.store._visitors[made.json()["id"]], "5.5.5.5")
        again = send(ticket)
        self.assertEqual((again.status_code, again.headers["access-control-allow-origin"]), (403, site))
        refused = send(inside.post("/api/tickets", json={}).json()["ticket"], key="bad")
        self.assertEqual((refused.status_code, refused.headers["access-control-allow-origin"]), (401, site))
        with mock.patch("src.server.app.TICKET_SECONDS", -1):
            self.assertEqual(send(inside.post("/api/tickets", json={}).json()["ticket"]).status_code, 403)

    def test_sleeps_only_when_nobody_needs_it(self):
        outside, inside, _ = self.split_app()
        idle = outside.app.state.is_idle
        self.assertFalse(idle())
        with mock.patch("src.server.app.IDLE_SECONDS", -1):
            self.assertTrue(idle())
            ticket = inside.post("/api/tickets", json={}).json()["ticket"]
            outside.post("/api/jobs", data={"prompt": "x"}, headers={"origin": "https://site.example", "x-ticket": ticket, "x-gemini-key": KEY})
            self.assertFalse(idle())
        self.assertEqual(outside.get("/health").json()["busy"], 1)

    def test_stops_taking_builds_when_the_saved_limit_is_reached(self):
        web, _ = self.app()
        (Path(self.folder.name) / "old").mkdir()
        (Path(self.folder.name) / "old" / "video.mp4").write_bytes(b"x" * 100)
        with mock.patch.object(jobs, "MAX_SAVED_BYTES", 50):
            self.assertEqual(web.post("/api/jobs", data={"prompt": "A bakery"}).status_code, 507)

    def slow_app(self):
        """An app whose Gemini never answers until the returned event is set."""
        web, client = self.app()
        release = threading.Event()
        self.addCleanup(release.set)

        def generate(*_, **__):
            release.wait(10)
            client.check_stop()
            return self.PLAN
        client.generate.side_effect = generate
        return web, release

    def test_stop_works_at_once_and_late_results_are_ignored(self):
        web, release = self.slow_app()
        job_id = web.post("/api/jobs", data={"prompt": "A bakery"}).json()["id"]
        self.wait(web, job_id, "running")
        job = web.post(f"/api/jobs/{job_id}/stop").json()
        self.assertEqual((job["status"], job["error"]), ("failed", "You stopped this build."))
        release.set()
        time.sleep(0.2)
        self.assertEqual(web.get(f"/api/jobs/{job_id}").json()["status"], "failed")
        web.post(f"/api/jobs/{job_id}/retry")
        self.wait(web, job_id, "asking")

    def test_deleting_a_stopped_build_leaves_nothing_behind(self):
        web, release = self.slow_app()
        job_id = web.post("/api/jobs", data={"prompt": "A bakery"}).json()["id"]
        self.assertEqual(web.delete(f"/api/jobs/{job_id}").status_code, 409)
        web.post(f"/api/jobs/{job_id}/stop")
        self.assertEqual(web.delete(f"/api/jobs/{job_id}").status_code, 200)
        release.set()
        time.sleep(0.2)
        self.assertEqual(list(Path(self.folder.name).iterdir()), [])

    def live_app(self, site=""):
        """An app whose first version arrives in steps the test controls."""
        web, client = self.app(site=site)
        steps = queue.Queue()

        def generate(*_, json_output=True, on_text=None, **__):
            if json_output:
                return json.dumps({"questions": []})
            if not on_text:
                return page_html("checked")
            text = ""
            while (step := steps.get(timeout=10)) != "end":
                if isinstance(step, Exception):
                    raise step
                on_text(step)
                text = text + step if step else ""
            return text
        client.generate.side_effect = generate
        return web, steps

    def wait_live(self, web, job_id, step):
        for _ in range(100):
            job = web.get(f"/api/jobs/{job_id}").json()
            if job["step"] == step:
                return job
            time.sleep(0.02)
        self.fail(f"stuck: {job}")

    def test_the_first_version_can_be_watched_while_it_is_written(self):
        web, steps = self.live_app()
        job_id = web.post("/api/jobs", data={"prompt": "A bakery"}).json()["id"]
        for step in (None, "<!doctype html><html><head></head><body><p>half</p>"):
            steps.put(step)
        first = self.wait_live(web, job_id, "Writing the page")["live"]["id"]
        path = f"/api/jobs/{job_id}/live/"
        with ThreadPoolExecutor(2) as pool:
            watching = pool.submit(web.get, path + first)
            time.sleep(0.3)
            steps.put(None)  # Another model starts again.
            self.assertIn("half", watching.result(5).text)
            self.assertEqual(self.wait_live(web, job_id, "Gemini stopped halfway, starting again")["live"]["started"], False)
            self.assertEqual(web.get(path + first).status_code, 404)
            steps.put("<!doctype html><html><head></head><body><p>one</p>")
            second = self.wait_live(web, job_id, "Writing the page")["live"]["id"]
            watching = pool.submit(web.get, path + second)
            steps.put("<p>two</p></body></html>")
            page = watching.result(5)
        self.assertIn("<p>one</p><p>two</p></body></html>", page.text)
        self.assertNotIn("half", page.text)
        self.assertIn("sandbox", page.headers["content-security-policy"])
        self.assertIn("no-transform", page.headers["cache-control"])
        steps.put("end")
        job = self.wait(web, job_id, "done")
        self.assertEqual((job["live"], len(job["versions"]), self.store._live), (None, 2, {}))
        self.assertNotIn("live", (Path(self.folder.name) / job_id / "job.json").read_text())

    def test_stopping_or_failing_ends_the_live_page(self):
        for ending in ("stop", LimitReached("quota")):
            with self.subTest(ending=ending):
                web, steps = self.live_app()
                job_id = web.post("/api/jobs", data={"prompt": "A bakery"}).json()["id"]
                steps.put(None)
                steps.put("<!doctype html><body><p>half</p>")
                live = self.wait_live(web, job_id, "Writing the page")["live"]["id"]
                with ThreadPoolExecutor(1) as pool:
                    watching = pool.submit(web.get, f"/api/jobs/{job_id}/live/{live}")
                    time.sleep(0.3)
                    if ending == "stop":
                        web.post(f"/api/jobs/{job_id}/stop")
                        steps.put("<p>late</p>")
                    else:
                        steps.put(ending)
                    self.assertNotIn("late", watching.result(5).text)
                job = self.wait(web, job_id, "failed")
                self.assertEqual((job["live"], job["step"], self.store._live), (None, "", {}))

    def test_live_pages_are_private_and_limited(self):
        web, steps = self.live_app(site="https://builder.example")
        job_id = web.post("/api/jobs", data={"prompt": "A bakery"}).json()["id"]
        steps.put(None)
        for _ in range(50):
            if self.store._live:
                break
            time.sleep(0.02)
        next(iter(self.store._live.values())).thought = "Picking colours"
        self.wait_live(web, job_id, "Thinking: Picking colours")
        steps.put("<!doctype html><body><p>secret</p>")
        path = f"/api/jobs/{job_id}/live/" + self.wait_live(web, job_id, "Writing the page")["live"]["id"]
        with ThreadPoolExecutor(5) as pool:
            watching = [pool.submit(web.get, path) for _ in range(5)]
            time.sleep(0.5)
            stranger = TestClient(web.app, base_url="https://builder.example")
            self.assertEqual(stranger.get(path).status_code, 404)
            web.post(f"/api/jobs/{job_id}/stop")
            pages = [w.result(5).text for w in watching]
        steps.put("end")
        self.assertEqual((sum("secret" in p for p in pages), sum("too many tabs" in p for p in pages)), (4, 1))

    def test_a_failed_change_can_be_tried_again(self):
        web, client = self.app(json.dumps({"questions": []}), page_html("one"), page_html("two"), ModelsBusy("busy"), page_html("green"))
        job_id = web.post("/api/jobs", data={"prompt": "A bakery"}).json()["id"]
        self.wait(web, job_id, "done")
        self.assertEqual(web.post(f"/api/jobs/{job_id}/retry").status_code, 409)
        web.post(f"/api/jobs/{job_id}/change", json={"instruction": "Make it green"})
        job = self.wait(web, job_id, "done")
        self.assertEqual((job["error"], job["instruction"]), (ModelsBusy.shown, "Make it green"))
        web.post(f"/api/jobs/{job_id}/retry")
        job = self.wait(web, job_id, "done")
        self.assertEqual((job["error"], job["versions"][-1]["label"]), (None, "Make it green"))

    def test_a_flood_from_one_address_does_not_block_others(self):
        site = "https://builder.example"
        web, _ = self.app(site=site)

        def ask(number, real):
            # The visitor can make up the first address, but not the one the proxy adds last.
            return web.get("/api/jobs", headers={"x-forwarded-for": f"1.1.1.{number}, {real}"}).status_code
        codes = [ask(n % 250, "6.6.6.6") for n in range(500)]
        self.assertIn(429, codes)
        self.assertEqual(ask(1, "7.7.7.7"), 200)
        with mock.patch.object(self.store, "_start"):
            made = []
            for _ in range(12):
                web.cookies.clear()
                made.append(web.post("/api/jobs", data={"prompt": "x"}, headers={"x-forwarded-for": "8.8.8.8"}).status_code)
        self.assertEqual(made.count(200), 6)

    def test_old_builds_are_only_deleted_on_a_shared_server(self):
        web, _ = self.app(self.PLAN)
        job_id = web.post("/api/jobs", data={"prompt": "A bakery"}).json()["id"]
        self.wait(web, job_id, "asking")
        path = Path(self.folder.name) / job_id / "job.json"
        path.write_text(json.dumps({**json.loads(path.read_text()), "created": time.time() - 40 * 86400}))
        self.assertEqual(len(JobStore(Path(self.folder.name)).all()), 1)
        self.assertEqual(len(JobStore(Path(self.folder.name), keep_days=30).all()), 0)
        self.assertFalse(path.exists())

    def test_limits_running_builds(self):
        web, _ = self.app()
        with mock.patch.object(self.store, "_start"):
            codes = [web.post("/api/jobs", data={"prompt": "A bakery"}).status_code for _ in range(4)]
        self.assertEqual(codes, [200, 200, 200, 429])
        with mock.patch.object(jobs, "MIN_FREE_BYTES", 10**18):
            self.assertEqual(self.app()[0].post("/api/jobs", data={"prompt": "A bakery"}).status_code, 507)
        self.assertEqual(len(list(Path(self.folder.name).iterdir())), 3)


if __name__ == "__main__":
    unittest.main()
