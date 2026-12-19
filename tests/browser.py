"""Optional paid browser test. Requires Google Chrome and a free classroom slot."""

import sys
from pathlib import Path

from playwright.sync_api import sync_playwright


def exercise(page):
    page.locator("#lab").wait_for(state="visible", timeout=650000)
    page.wait_for_function('document.getElementById("view").naturalWidth > 50')
    assert not page.locator("#editor,#log,.tips").count()
    view = page.locator("#view")
    grips = page.locator("#grips")
    assert (
        view.bounding_box()["x"] + view.bounding_box()["width"]
        <= grips.bounding_box()["x"]
    )
    page.screenshot(path=".cache/lab.png", full_page=True)

    def command(selector, path):
        with page.expect_response("**/api/" + path) as res:
            page.locator(selector).click()
        assert res.value.ok, res.value.status
        page.wait_for_function(
            'document.querySelector("#status").textContent.includes("Working")',
            timeout=5000,
        )
        page.wait_for_function(
            'document.querySelector("#status").textContent === "Live"', timeout=90000
        )
        assert not page.locator("#feedback").text_content()
        return res.value.request.post_data_json

    command("#wave", "action")
    command("#pick", "pick")
    assert page.evaluate("pose.cube[2]") > 0.89
    command("#place", "place")
    cube = page.evaluate("pose.cube")
    assert abs(cube[0] - 0.5) < 0.035 and abs(cube[1] - 0.2) < 0.035
    print("Wave and pick-and-place passed", cube)

    page.locator("#joint").select_option("idx11_head_joint1")
    page.locator("#angle").fill("0.20")
    command("#move", "joints")
    assert abs(page.evaluate("pose.joints.idx11_head_joint1") - 0.2) < 0.05
    print("Head joint moved")
    page.set_viewport_size({"width": 375, "height": 740})
    for side in ("left", "right"):
        for opening in (0, 1):
            body = command(f'[data-arm="{side}"] [data-opening="{opening}"]', "gripper")
            assert body == {"arm": side, "opening": opening}
            bounds = view.bounding_box()
            assert bounds["y"] >= 0 and bounds["y"] + bounds["height"] <= 740
    page.screenshot(path=".cache/lab-mobile.png")
    print("Mobile gripper controls passed")


def main(url):
    password = Path(".env.classroom").read_text().strip().split("=", 1)[1]
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(viewport={"width": 1380, "height": 940})
        page.add_init_script("localStorage.setItem('g2.lang', 'th')")
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        try:
            with page.expect_response(url + "/session"):
                page.goto(url)
            field = page.locator("#password")
            field.wait_for(state="visible")
            page.wait_for_selector("#enter:enabled")
            assert (
                page.locator("#message").text_content() == "Waiting for class password"
            )
            assert page.locator("#enter").text_content() == "Enter Simulation"
            assert page.locator("input:visible, button:visible").count() == 2
            field.fill(password)
            with page.expect_response(url + "/start") as response:
                page.locator("#enter").click()
            assert response.value.ok, response.value.status
            page.wait_for_function(
                'document.querySelector(".mark img").naturalWidth > 0'
            )
            assert page.locator("html").get_attribute("lang") == "en"
            assert not page.locator("#locale, [data-th]").count()
            assert page.locator(".brand").text_content().strip() == "Humanoice"
            assert page.locator("#end").text_content().strip() == "End session"
            exercise(page)
            assert not errors, errors
        finally:
            if page.locator("#end").is_visible():
                with page.expect_response(url + "/stop") as end:
                    page.locator("#end").click()
                assert end.value.ok
            else:
                page.request.post(url + "/stop", data={})
            browser.close()


if __name__ == "__main__":
    main(sys.argv[1].rstrip("/"))
