"""Record a local Chromium walkthrough with synthetic leads and preview delivery."""
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(".demo-tools").resolve()))
import imageio_ffmpeg
from playwright.sync_api import sync_playwright

url = "http://127.0.0.1:18787"
with tempfile.TemporaryDirectory() as tmp:
    env = dict(os.environ, CRM_DB=str(Path(tmp)/"demo.db"), PORT="18787",
               DELIVERY="preview", REMINDER_SECONDS="5", BOOKING_URL=url,
               MIN_BUDGET="10000", MAX_DAYS="30", RELAY_PASSWORD="", RELAY_DATABASE_URL="")
    server = subprocess.Popen([sys.executable, "app.py"], env=env)
    try:
        for _ in range(60):
            try:
                with urllib.request.urlopen(url, timeout=1):
                    break
            except OSError:
                time.sleep(.25)
        assert server.poll() is None
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="chrome", headless=True)
            page = browser.new_page(viewport={"width": 1366, "height": 900})
            page.set_default_timeout(6000)
            page.on("pageerror", lambda e: print(e))
            page.goto(url)
            page.wait_for_selector("#new")
            video = subprocess.Popen([imageio_ffmpeg.get_ffmpeg_exe(), "-loglevel", "error",
                "-y", "-f", "image2pipe", "-framerate", "8", "-i", "-", "-pix_fmt",
                "yuv420p", "-vcodec", "libx264", "-movflags", "+faststart", "demo.mp4"], stdin=subprocess.PIPE)

            def capture(seconds):
                for _ in range(round(seconds*8)):
                    start = time.monotonic()
                    video.stdin.write(page.screenshot(type="jpeg", quality=90))
                    time.sleep(max(0, 0.125-(time.monotonic()-start)))

            try:
                capture(1)
                page.click("#new")
                page.click("#sample")
                capture(2)
                page.click("button[type=submit]")
                capture(2)
                page.get_by_role("button", name="Follow-ups").click()
                capture(6)
                page.locator("a").nth(1).wait_for()
                assert page.locator("a").count() == 2
                page.locator("a").first.click()
                page.wait_for_selector("[data-slot]")
                capture(3)
                page.locator("[data-slot]").first.click()
                page.wait_for_selector("text=Appointment confirmed")
                capture(2)
                page.goto(url)
                page.wait_for_selector("td .Booked")
                capture(2)
                page.get_by_role("button", name="Appointments").click()
                capture(3)
                page.click("#new")
                page.click("#sample")
                page.fill("[name=name]", "Sam Lee")
                page.fill("[name=email]", "sam@example.test")
                page.fill("[name=message]", "Please help with my password reset")
                capture(2)
                page.click("button[type=submit]")
                page.wait_for_selector("text=Saved · Review")
                capture(3)
            finally:
                video.stdin.close()
                assert video.wait() == 0
                browser.close()
    finally:
        server.terminate()
        server.wait()
