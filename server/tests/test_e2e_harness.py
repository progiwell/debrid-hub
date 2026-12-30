"""Offline unit tests for extension/tests/e2e/e2e_harness.py helpers."""

from __future__ import annotations

import importlib.util
import subprocess
import urllib.request
from pathlib import Path

from app.torrent_utils import extract_torrent_metadata

HARNESS_PATH = Path(__file__).resolve().parents[2] / "extension" / "tests" / "e2e" / "e2e_harness.py"


def _load_harness_module():
    spec = importlib.util.spec_from_file_location("e2e_harness", HARNESS_PATH)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_encrypt_cnl_v2_roundtrips_with_aes_cbc() -> None:
    harness = _load_harness_module()
    cnl_hex = bytes(range(16)).hex()
    plaintext = "https://hoster.test/part1.rar\nhttps://hoster.test/part2.rar"
    encrypted = harness.encrypt_cnl_v2(plaintext, cnl_hex)

    decrypt_script = (
        "const crypto = require('crypto');"
        "const key = Buffer.from(process.argv[1], 'hex');"
        "const decipher = crypto.createDecipheriv('aes-128-cbc', key, key);"
        "const out = Buffer.concat([decipher.update(process.argv[2], 'base64'), decipher.final()]);"
        "process.stdout.write(out.toString('utf8'));"
    )
    res = subprocess.run(
        ["node", "-e", decrypt_script, cnl_hex, encrypted],
        check=True,
        capture_output=True,
        text=True,
    )
    assert res.stdout == plaintext


def test_create_sample_torrent_produces_valid_metadata(tmp_path: Path) -> None:
    harness = _load_harness_module()
    dest, info_hash = harness.create_sample_torrent(tmp_path / "sample.torrent", name="demo.bin")
    assert dest.is_file()
    assert len(info_hash) == 40
    extracted_hash, extracted_name = extract_torrent_metadata(dest.read_bytes())
    assert extracted_hash == info_hash
    assert extracted_name == "demo.bin"


def test_cnl_test_server_serves_all_three_triggers() -> None:
    harness = _load_harness_module()
    html_page = harness.render_cnl_test_page(
        "https://hoster.test/v2.rar",
        "https://hoster.test/plain.rar",
        "https://hoster.test/fg.rar",
        bytes(range(16)).hex(),
    )
    with harness.CnlTestServer(html_page, bind_host="127.0.0.1") as srv:
        with urllib.request.urlopen(f"http://127.0.0.1:{srv.port}/health", timeout=3) as resp:
            assert resp.status == 200
            assert resp.read() == b"ok"
        with urllib.request.urlopen(f"http://127.0.0.1:{srv.port}/cnl.html", timeout=3) as resp:
            assert resp.status == 200
            body = resp.read().decode("utf-8")
            assert "addcrypted2" in body
            assert "/flash/add" in body
            assert "/flashgot?urls=" in body
