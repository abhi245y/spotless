#!/usr/bin/env python3
"""Run on the home PC; compile host checks only in an owned temporary folder."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "frontend/cache-analysis"), str(ROOT / "tools")]
from cache_record import decode_metadata


def run(command, cwd=ROOT):
    subprocess.run(command, cwd=cwd, check=True)


def main():
    # Spotify's frontend is not redistributed. Tests derive their inputs from local
    # copies of the pinned bundles, which build_patch.py verifies by hash.
    run([sys.executable, "frontend/standalone/build_patch.py"])
    frontends = [entry["id"] for entry in json.loads((ROOT / "frontend/standalone/frontends.json").read_text())]
    for name in frontends:
        # Anchors can apply cleanly and still produce a bundle that does not parse.
        run(["node", "--check", f"frontend/bundles/{name}/spotifytv.standalone.js"])
        subprocess.run(["node", "--test", "frontend/standalone/test_patch.js"], cwd=ROOT, check=True,
                       env={**os.environ, "SPOTLESS_FRONTEND": name})
    # The captured header belongs to f1b1b7e.
    original = ROOT / "frontend/bundles/f1b1b7e/spotifytv.js"
    record = ROOT / "frontend/cache-analysis/spotifytv-record.original"
    record.write_bytes((ROOT / "frontend/cache-analysis/spotifytv-record.header").read_bytes() + original.read_bytes())
    decode_metadata(record.read_bytes())
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join([str(ROOT / "tools"), str(ROOT / "frontend/cache-analysis")])
    subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"], cwd=ROOT, env=env, check=True)
    sanitizer_env=env.copy()
    sanitizer_env.update(SPOTLESS_TEST_CC="clang",SPOTLESS_TEST_SANITIZE="1")
    subprocess.run([sys.executable,"-m","unittest","discover","-s","tests","-p","test_watcher.py","-v"],cwd=ROOT,env=sanitizer_env,check=True)
    run([sys.executable, "test_cache_record.py"], ROOT / "frontend/cache-analysis")
    run([sys.executable, "test_builder.py"], ROOT / "frontend/standalone")
    for name in frontends:
        run([sys.executable, "browser_tests.py", "--timeout", "45", "--frontend", name], ROOT / "frontend/standalone")


if __name__ == "__main__":
    main()
