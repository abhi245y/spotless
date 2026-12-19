import gzip
import io
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import update_frontend

PAGE = """<script src="https://tv.scdn.co/ps5/v2/0123abc/js/vendors.00ff.js"></script>
<script src="https://tv.scdn.co/ps5/v2/0123abc/js/spotifytv.js"></script>"""


class UpdateFrontendTests(unittest.TestCase):
    def test_index_names_frontend_and_vendor(self):
        self.assertEqual(update_frontend.parse_index(PAGE), ("0123abc", "vendors.00ff.js"))

    def test_unexpected_index_refused(self):
        mixed = PAGE.replace("0123abc/js/spotifytv", "4567def/js/spotifytv")
        for page in ("", PAGE.splitlines()[0], mixed):
            with self.assertRaisesRegex(ValueError, "Unrecognised index"):
                update_frontend.parse_index(page)

    def test_download_handles_unrequested_gzip(self):
        for raw in (b"plain", gzip.compress(b"plain")):
            with patch("urllib.request.urlopen", return_value=io.BytesIO(raw)):
                self.assertEqual(update_frontend.download("https://example.test/"), b"plain")


if __name__ == "__main__":
    unittest.main()
