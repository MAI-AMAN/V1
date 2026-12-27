"""Run against a local V1 frontend. Uses no Gemini key, saved jobs or system clipboard."""
import sys

from playwright.sync_api import expect, sync_playwright


def check(url: str) -> None:
    job = dict(id="sample", title="Sample", mode="prompt", status="done", current=0,
               prompt="A test", reference=False, versions=[
                   dict(number=n, label=f"Draft {n}", score=None, parts=None) for n in range(2)
               ])
    asset = "data:font/woff2;base64," + "A" * 1024
    pages = [
        f'<!doctype html><style>/* {asset} */</style>\n<h1>First</h1>',
        '<!doctype html><h1>Second</h1>\n<script>window.ran = true</script>',
    ]
    reads = []

    def respond(route):
        request = route.request
        path = request.url.split("/api/jobs/sample")[-1]
        if path == "/choose":
            job["current"] = request.post_data_json["number"]
        elif path.startswith("/page/"):
            n = int(path.rsplit("/", 1)[1])
            if request.resource_type == "fetch":
                assert "x-gemini-key" not in request.headers
                reads.append(n)
                if len(reads) == 1:
                    return route.fulfill(status=503, json={"error": "Offline"})
            return route.fulfill(content_type="text/html", body=pages[n])
        elif path:
            return route.fulfill(status=404)
        return route.fulfill(json=job)

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 360, "height": 800})
        page.route("**/api/**", respond)
        page.add_init_script("""Object.defineProperty(navigator, 'clipboard', {value: {
          async writeText(text) { if (window.blockCopy) throw Error(); window.copied = text; }
        }});""")
        page.goto(url.rstrip("/") + "/build/sample")

        def button(name):
            return page.get_by_role("button", name=name, exact=True)

        expect(button("Site")).to_have_attribute("aria-pressed", "true")
        expect(button("Compare")).to_have_count(0)
        expect(page.frame_locator("iframe").locator("h1")).to_have_text("First")
        assert not reads
        button("Code").click()
        button("Try again").click()
        code = page.locator("pre code")
        expect(code).to_contain_text("base64,…")
        button("Copy code").click()
        assert page.evaluate("window.copied") == pages[0]
        button("Show assets").click()
        assert code.text_content() == pages[0]
        button("Site").click()
        button("Code").click()
        assert reads == [0, 0]
        page.get_by_role("button", name="Version 2, Draft 1").click()
        expect(code).to_contain_text("Second")
        assert code.text_content() == pages[1] and not page.evaluate("window.ran")
        assert reads == [0, 0, 1]
        page.evaluate("window.blockCopy = true")
        button("Copy code").click()
        expect(page.get_by_text("Clipboard access blocked", exact=False)).to_be_visible()
        assert page.evaluate("window.getSelection().toString()") == pages[1]
        button("Site").click()
        expect(page.frame_locator("iframe").locator("h1")).to_have_text("Second")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        browser.close()


if __name__ == "__main__":
    check(sys.argv[1] if len(sys.argv) > 1 else "http://localhost:3000")
    print("Site and Code checks passed.")
