#!/usr/bin/env python3
"""Track Spotify's live PS5 frontend.

--check  report whether the live frontend is supported (exit 1 if not)
--fetch  download the pinned bundles needed to build and test
--add    pin the live frontend, fetch bundles and regenerate the edit table

A frontend pinned with --add is only known to patch cleanly. Run the tests and try
it on a console before releasing.
"""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
STANDALONE = ROOT / "frontend/standalone"
PINS = STANDALONE / "frontends.json"
BUNDLES = ROOT / "frontend/bundles"
BASE_URL = "https://tv.scdn.co/ps5/v2/"


def download(url):
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(request, timeout=60) as response:
        data = response.read()
    # The CDN compresses some files even when the client did not ask for it.
    return gzip.decompress(data) if data[:2] == b"\x1f\x8b" else data


def parse_index(html):
    """Return (id, vendor file) of the frontend the index page loads."""
    scripts = re.findall(re.escape(BASE_URL) + r"([0-9a-f]{7,40})/js/(vendors\.[0-9a-f]+\.js|spotifytv\.js)\"", html)
    ids = {name for name, _ in scripts}
    vendors = {script for _, script in scripts if script.startswith("vendors.")}
    if len(ids) != 1 or len(vendors) != 1 or not any(script == "spotifytv.js" for _, script in scripts):
        raise ValueError("Unrecognised index page layout")
    return ids.pop(), vendors.pop()


def fetch(pins):
    for pin in pins:
        path = BUNDLES / pin["id"] / "spotifytv.js"
        if not path.exists():
            data = download(BASE_URL + pin["id"] + "/js/spotifytv.js")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        if hashlib.sha256(path.read_bytes()).hexdigest() != pin["source_sha256"]:
            raise SystemExit(f"{path} does not match its pinned hash")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group(required=True)
    for name in ("check", "fetch", "add"):
        mode.add_argument("--" + name, action="store_true")
    args = parser.parse_args()
    pins = json.loads(PINS.read_text())
    if args.fetch:
        fetch(pins)
        return
    name, vendor = parse_index(download(BASE_URL + "index.html").decode())
    known = any(pin["id"] == name for pin in pins)
    print(f"Live frontend {name}: {'supported' if known else 'NOT supported'}")
    if args.check or known:
        sys.exit(0 if known else 1)
    data = download(BASE_URL + name + "/js/spotifytv.js")
    pins.insert(0, {"id": name, "vendor": vendor, "source_sha256": hashlib.sha256(data).hexdigest()})
    fetch(pins)
    previous = PINS.read_bytes()
    PINS.write_bytes((json.dumps(pins, indent=2) + "\n").encode())
    if subprocess.run([sys.executable, str(STANDALONE / "build_patch.py")]).returncode:
        PINS.write_bytes(previous)
        sys.exit("The patch no longer fits this frontend; pins left unchanged. Compare the bundles by hand.")


if __name__ == "__main__":
    main()
