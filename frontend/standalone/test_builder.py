#!/usr/bin/env python3
import hashlib
import unittest
from build_patch import BUNDLES, HERE, build_all, find_names, load_frontends, make_patch, render_shim


class BuilderTests(unittest.TestCase):
    def setUp(self):
        self.shim = (HERE / "standalone-shim.js").read_bytes()
        self.frontends = load_frontends()

    def source(self, frontend):
        return (BUNDLES / frontend["id"] / "spotifytv.js").read_bytes()

    def test_deterministic_disjoint_exact_edits_and_unchanged_original(self):
        for frontend in self.frontends:
            with self.subTest(frontend=frontend["id"]):
                source = self.source(frontend)
                result, manifest, _ = make_patch(source, self.shim, frontend)
                self.assertEqual((result, manifest), make_patch(source, self.shim, frontend)[:2])
                self.assertEqual(hashlib.sha256(source).hexdigest(), frontend["source_sha256"])
                cursor = output_cursor = 0
                for edit in manifest["edits"]:
                    offset = edit["source_byte_offset"]
                    unchanged_size = offset - cursor
                    self.assertEqual(result[output_cursor:output_cursor + unchanged_size], source[cursor:offset])
                    output_cursor += unchanged_size + edit["replacement_length"]
                    cursor = offset + edit["source_length"]
                self.assertEqual(result[output_cursor:], source[cursor:])

    def test_console_proven_patches_are_unchanged(self):
        """Consoles already run these exact bundles; a new hash would disown them."""
        proven = {"f1b1b7e": "a1657746d0b5d6df072fe95ee34d20fa6db9665578bc746eefc1d1aad05b52b4",
                  "ad3ec52": "b468200579dd9645eebacc5f44347b0c5b29cee172f16299c5c69654a016b030"}
        for frontend in self.frontends:
            if frontend["id"] in proven:
                manifest = make_patch(self.source(frontend), self.shim, frontend)[1]
                self.assertEqual(manifest["patched_sha256"], proven[frontend["id"]])

    def test_checked_in_payload_edits_are_current(self):
        self.assertEqual(build_all()[2], (HERE.parents[1] / "payload/ui_patch.h").read_text())

    def test_unknown_version_and_missing_anchor_refused(self):
        frontend = self.frontends[0]
        source = self.source(frontend)
        with self.assertRaisesRegex(ValueError, "digest mismatch"):
            make_patch(source + b"\n", self.shim, frontend)
        with self.assertRaisesRegex(ValueError, "exact anchor"):
            find_names(source.decode().replace("this.authenticationBlob,new ", "this.other,new "))
        with self.assertRaisesRegex(ValueError, "Unresolved name"):
            render_shim("__SPOTLESS_MISSING__", {"base": "a"})


if __name__ == "__main__":
    unittest.main()
