"""Uses the page in Chromium: by mouse, by keyboard, on a phone; and asks axe-core.

pip install playwright && playwright install chromium
python bench/check_page.py [axe.min.js] [--card site/card.png]
"""

from __future__ import annotations

import sys
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import Page, expect, sync_playwright

SITE = Path(__file__).resolve().parent.parent / "site"
CARD = """
  header p, form, .examples, .advice, .timer, footer, .nights, .player { display: none !important }
  body { max-width: none; padding: 34px 44px }
  h1 { font-size: 52px } #stage { margin-top: 26px }
"""


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *_: object) -> None:
        pass


def says(page: Page) -> list[str]:
    return page.locator(".says").all_inner_texts()


def use(page: Page, address: str) -> None:
    page.goto(address)
    expect(page.locator("#zone")).to_have_value("Europe/Berlin")  # Istanbul has no such night
    assert says(page)[2:5] == ["02:30 does not run"] * 3
    expect(page.locator("#play")).to_have_text("Pause")
    page.locator("#play").click()
    expect(page.locator("#play")).to_have_text("Play the night")

    page.get_by_role("button", name="back").click()
    assert says(page)[4] == "02:30 runs twice" and "night=1" in page.url

    page.get_by_role("button", name="in Cairo").click()
    assert says(page) == ["As usual"] * 4 + ["09:00 does not run"] + ["As usual"]
    expect(page.locator("#advice")).to_contain_text("midnight")

    page.fill("#zone", "Europe/Istanbul")
    expect(page.locator("#problem")).to_contain_text("do not change in Europe/Istanbul")
    page.fill("#zone", "<img src=x>")
    expect(page.locator("#problem")).to_contain_text("no such time zone")
    page.fill("#zone", "Europe/London")
    page.fill("#line", "61 * * * *")
    expect(page.locator("#problem")).to_contain_text("The minute is 61")
    page.fill("#line", "0 1,2 * * *")
    expect(page.locator("#problem")).to_be_empty()

    page.goto(f"{address}#line=0+2,3+*+*+*&zone=Europe/Berlin&night=0")
    page.reload()
    assert says(page)[0] == "Started 2 times at 03:00"
    page.locator("#play").click()
    page.locator("#time").focus()
    page.keyboard.press("Home")
    expect(page.locator("#now")).to_have_text("23:00")
    assert page.locator(".start.on").count() == 0
    page.keyboard.press("End")
    expect(page.locator("#now")).to_have_text("06:00")
    assert page.locator(".start.on").count() == page.locator(".start").count() > 0


def check_timer(page: Page, address: str) -> None:
    page.goto("about:blank")
    page.goto(f"{address}#timer")
    expect(page.locator("#calendar")).to_be_in_viewport()
    page.goto(f"{address}#zone=Europe/Berlin")
    page.reload()
    answer = page.locator("#timer-answer")
    expect(answer).to_contain_text("can stop for good")
    expect(answer).to_contain_text("Write *-*-* 02,14:00 instead")
    page.fill("#calendar", "OnCalendar=*-*-* 02,14:00")
    expect(answer).to_contain_text("Not one of them")
    page.fill("#calendar", "*:0/20")
    expect(answer).to_contain_text("Not one of them")
    page.get_by_role("button", name="in Cairo").click()
    expect(answer).to_contain_text("Write *:00,20,40 instead")
    page.fill("#calendar", "<img src=x>")
    expect(answer).to_contain_text("is not covered")
    page.fill("#calendar", "")
    expect(answer).to_contain_text("behind OnCalendar=")


def look(page: Page, script: Path) -> list[str]:
    page.evaluate(script.read_text(encoding="utf-8"))
    found = page.evaluate("() => axe.run()")["violations"]
    problems = [f"{v['id']}: {v['nodes'][0]['target']}" for v in found]
    if page.evaluate("document.documentElement.scrollWidth > innerWidth"):
        problems.append("wider than the screen")
    return problems


def main() -> int:
    arguments = sys.argv[1:]
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=str(SITE)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    address = f"http://127.0.0.1:{server.server_port}/"
    problems: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(
            viewport={"width": 1300, "height": 900}, timezone_id="Europe/Istanbul"
        )
        page.on("pageerror", lambda e: problems.append(f"script: {e}"))
        page.on("console", lambda m: problems.append(m.text) if m.type == "error" else None)
        page.on(
            "request",
            lambda r: None if r.url.startswith((address, "data:")) else problems.append(r.url),
        )
        use(page, address)
        check_timer(page, address)
        calm = browser.new_page(timezone_id="America/New_York", reduced_motion="reduce")
        calm.goto(address)
        expect(calm.locator("#zone")).to_have_value("America/New_York")
        expect(calm.locator("#play")).to_have_text("Play the night")
        if arguments and not arguments[0].startswith("--"):
            for width in (1300, 390, 320):
                calm.set_viewport_size({"width": width, "height": 800})
                problems += [f"{width}: {x}" for x in look(calm, Path(arguments[0]))]
        if "--card" in arguments:
            calm.goto("about:blank")
            calm.set_viewport_size({"width": 1200, "height": 630})
            calm.goto(f"{address}#line=30+2+*+*+*&zone=Europe/Berlin&night=0")
            calm.evaluate(
                "css => { const s = new CSSStyleSheet(); s.replaceSync(css);"
                "document.adoptedStyleSheets = [s]; dispatchEvent(new Event('resize')); }",
                CARD,
            )
            calm.wait_for_timeout(300)
            calm.screenshot(path=arguments[arguments.index("--card") + 1])
        browser.close()
    print("\n".join(problems) or "the page works, and asked nobody but itself")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
