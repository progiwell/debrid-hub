"""Unit tests for extension/build.py icon validation, sync, and packaging."""

from __future__ import annotations

import importlib.util
import json
import struct
import tempfile
import unittest
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
BUILD_SCRIPT = REPO_ROOT / "extension" / "build.py"

_spec = importlib.util.spec_from_file_location("extension_build", BUILD_SCRIPT)
assert _spec and _spec.loader
extension_build = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(extension_build)


def _make_minimal_png(width: int, height: int) -> bytes:
    """Return minimal PNG header bytes sufficient for signature + IHDR dimension parsing."""
    ihdr_data = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I", len(ihdr_data)) + b"IHDR" + ihdr_data


class TestExtensionBuild(unittest.TestCase):
    """Verify icon asset validation, Firefox sync, and release archive contents."""

    def test_validate_icon_png_accepts_repo_icons(self) -> None:
        for size in (16, 48, 128):
            icon_path = extension_build.EXT_DIR / "icons" / f"icon-{size}.png"
            extension_build._validate_icon_png(icon_path, size)

    def test_validate_icon_png_rejects_bad_signature_dimensions_and_symlinks(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)

            bad_sig = tmp / "bad.png"
            bad_sig.write_bytes(b"NOT_A_PNG_FILE_CONTENT_LONGER_THAN_24")
            with self.assertRaises(AssertionError):
                extension_build._validate_icon_png(bad_sig, 16)

            wrong_dim = tmp / "wrong_dim.png"
            wrong_dim.write_bytes(_make_minimal_png(16, 16))
            with self.assertRaises(AssertionError):
                extension_build._validate_icon_png(wrong_dim, 48)

            target_png = tmp / "real-32.png"
            target_png.write_bytes(_make_minimal_png(32, 32))
            link_png = tmp / "link-32.png"
            link_png.symlink_to(target_png)
            with self.assertRaises(AssertionError):
                extension_build._validate_icon_png(link_png, 32)

    def test_sync_and_validate_manifests_populate_regular_firefox_files(self) -> None:
        extension_build.sync_firefox_dir()
        extension_build.validate_manifests()

        for rel_path in [*extension_build.SHARED_FILES, *extension_build.ICON_FILES]:
            ff_file = extension_build.FIREFOX_DIR / rel_path
            self.assertTrue(ff_file.is_file(), f"Missing synced Firefox asset: {ff_file}")
            self.assertFalse(ff_file.is_symlink(), f"Unexpected symlink in Firefox dir: {ff_file}")

    def test_package_extensions_outputs_only_runtime_files(self) -> None:
        extension_build.sync_firefox_dir()
        extension_build.validate_manifests()

        expected_members = {
            "manifest.json",
            *extension_build.SHARED_FILES,
            *extension_build.ICON_FILES,
        }

        with tempfile.TemporaryDirectory() as tmpdir:
            out_dir = Path(tmpdir)
            extension_build.package_extensions(output_dir=out_dir)

            for archive_name in ("debrid-hub-chrome.zip", "debrid-hub-firefox.xpi"):
                archive_path = out_dir / archive_name
                self.assertTrue(archive_path.is_file(), f"Missing packaged archive: {archive_name}")
                with zipfile.ZipFile(archive_path, "r") as zf:
                    members = set(zf.namelist())
                    self.assertEqual(members, expected_members)
                    self.assertNotIn("CHROMEWEBSTORE.md", members)
                    self.assertNotIn(".DS_Store", members)
                    self.assertFalse(any(name.startswith("tests/") for name in members))

    def test_firefox_manifest_declares_data_collection_permissions(self) -> None:
        manifest = json.loads((extension_build.FIREFOX_DIR / "manifest.json").read_text(encoding="utf-8"))
        gecko = manifest["browser_specific_settings"]["gecko"]
        self.assertGreaterEqual(float(gecko["strict_min_version"]), 140.0)
        self.assertEqual(
            gecko["data_collection_permissions"]["required"],
            ["websiteContent", "authenticationInfo"],
        )

    def test_validate_gecko_settings_rejects_invalid_min_version_and_permissions(self) -> None:
        valid = {
            "id": "debrid-hub@progiwell.com",
            "strict_min_version": "140.0",
            "data_collection_permissions": {"required": ["websiteContent", "authenticationInfo"]},
        }
        extension_build._validate_gecko_settings(valid)
        extension_build._validate_gecko_settings({**valid, "strict_min_version": "140.0.1"})

        with self.assertRaises(AssertionError):
            extension_build._validate_gecko_settings({**valid, "strict_min_version": "109.0"})

        with self.assertRaises(AssertionError):
            extension_build._validate_gecko_settings({**valid, "data_collection_permissions": {}})

        with self.assertRaises(AssertionError):
            extension_build._validate_gecko_settings(
                {**valid, "data_collection_permissions": {"required": ["none"]}}
            )

    def test_package_firefox_source_outputs_reproducible_sources(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            out_dir = Path(tmpdir)
            source_zip = extension_build.package_firefox_source(output_dir=out_dir)
            self.assertTrue(source_zip.is_file())
            with zipfile.ZipFile(source_zip, "r") as zf:
                members = set(zf.namelist())
                for required in (
                    "package.json",
                    "package-lock.json",
                    "tsconfig.json",
                    "scripts/build_frontend.mjs",
                    "extension/src/background.ts",
                    "extension/firefox/manifest.json",
                    "extension/icons/icon-128.png",
                    "BUILD_FOR_AMO.md",
                ):
                    self.assertIn(required, members)
                self.assertFalse(any(m.startswith("node_modules/") for m in members))
                self.assertFalse(any(m.startswith(".git/") for m in members))
                self.assertFalse(any(m.startswith("dist/") for m in members))
                self.assertFalse(any(m.endswith(".DS_Store") for m in members))

    def test_store_listing_copy_has_no_duplicate_opening_line(self) -> None:
        listing = (REPO_ROOT / "CHROMEWEBSTORE.md").read_text(encoding="utf-8")
        marker = "**Detailed Description**"
        self.assertIn(marker, listing)
        section = listing.split(marker, 1)[1]
        fence_start = section.index("```text\n") + len("```text\n")
        fence_end = section.index("\n```", fence_start)
        detailed_body = section[fence_start:fence_end]
        self.assertTrue(
            detailed_body.startswith("Fast, automated downloads straight to your home server or NAS.\n")
        )
        self.assertIn("not affiliated with", detailed_body)
        self.assertNotIn(
            "straight from your browser to your self-hosted Debrid Hub server—all in a couple of clicks",
            detailed_body,
        )
        self.assertIn("https://hub.docker.com/r/progiwell/debrid-hub", detailed_body)
        self.assertIn("https://progiwell.com/tools/debrid-hub/#faq", detailed_body)

    def test_popup_settings_links_server_setup_and_docker_hub(self) -> None:
        popup_html = (extension_build.EXT_DIR / "popup.html").read_text(encoding="utf-8")
        self.assertIn('id="serverSetupHelp"', popup_html)
        self.assertIn("https://progiwell.com/tools/debrid-hub/#faq", popup_html)
        self.assertIn("https://hub.docker.com/r/progiwell/debrid-hub", popup_html)


if __name__ == "__main__":
    unittest.main()
