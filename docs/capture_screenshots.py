"""Capture user-manual screenshots of a running FabLens (python start.py) with headless Chrome/Edge.

    python docs/capture_screenshots.py [--base http://127.0.0.1:5412] [name=/path ...]

(The mobile screenshot is taken separately: headless Chrome has a minimum window width.)
"""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

OUT = Path(__file__).resolve().parent / "screenshots"
PAGES = {
    "chat-connect": ("/", 900),
    "dataset": ("/dataset", 1900),
    "analysis-differences": ("/analysis/differences?query=4", 1500),
    "analysis-similar": ("/analysis/similar?query=5", 1300),
    "analysis-compare": ("/analysis/compare?query=6", 1250),
    "analysis-abnormal": ("/analysis/abnormal?query=7", 1150),
    "runs": ("/runs?outcome=fail", 1250),
    "run-detail": ("/runs/825", 950),
    "variables": ("/variables", 1250),
    "variable-detail": ("/variables/59", 1200),
    "history": ("/history", 1150),
    "history-detail": ("/history/67", 1500),
    "settings": ("/settings", 1050),
}
BROWSERS = [r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            "google-chrome", "chromium", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"]


def browser():
    for candidate in BROWSERS:
        if os.path.exists(candidate) or shutil.which(candidate):
            return candidate
    raise SystemExit("Chrome or Edge is required to capture screenshots.")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://127.0.0.1:5412")
    parser.add_argument("extra", nargs="*", help="name=/path[:height] pages to add or override")
    args = parser.parse_args()
    pages = dict(PAGES)
    for item in args.extra:
        name, path = item.split("=", 1)
        height = 1300
        if ":" in path.rsplit("/", 1)[-1]:
            path, height = path.rsplit(":", 1)
        pages[name] = (path, int(height))
    OUT.mkdir(exist_ok=True)
    exe = browser()
    with tempfile.TemporaryDirectory() as profile:
        for name, (path, size) in pages.items():
            width, height = size if isinstance(size, tuple) else (1280, size)
            target = OUT / f"{name}.png"
            subprocess.run([exe, "--headless=new", "--disable-gpu", "--hide-scrollbars",
                            f"--user-data-dir={profile}", "--force-device-scale-factor=1", "--virtual-time-budget=2500",
                            f"--window-size={width},{height}", f"--screenshot={target}",
                            args.base + path], check=True, capture_output=True, timeout=60)
            print("saved", target.name)


if __name__ == "__main__":
    main()
