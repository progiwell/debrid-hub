"""Deterministic plain, ZIP, and multi-part RAR5 fixture generators for E2E tests."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path
from typing import Any


def create_e2e_fixtures(files_dir: Path, *, require_rar: bool = False) -> dict[str, Any]:
    """Create deterministic plain, ZIP, and multi-part RAR5 fixtures in `files_dir`."""
    files_dir.mkdir(parents=True, exist_ok=True)

    plain_content = "Debrid Hub E2E plain download fixture.\n" * 420
    (files_dir / "plain_sample.txt").write_text(plain_content, encoding="utf-8")

    zip_content = "Debrid Hub E2E zip archive fixture.\n" * 240
    zip_path = files_dir / "sample_bundle.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        info = zipfile.ZipInfo("hello_zip.txt")
        info.external_attr = 0o100666 << 16
        zf.writestr(info, zip_content.encode("utf-8"))

    rar_content = "Debrid Hub E2E multipart RAR fixture.\n" * 700
    rar_parts: list[str] = []
    rar_bin = shutil.which("rar")
    if rar_bin:
        with tempfile.TemporaryDirectory() as tmp_dir:
            src_file = Path(tmp_dir) / "hello_rar.txt"
            src_file.write_text(rar_content, encoding="utf-8")
            os.chmod(src_file, 0o666)
            subprocess.run(
                [rar_bin, "a", "-m0", "-ep", "-v12k", str(files_dir / "split_archive.rar"), str(src_file)],
                check=True,
                capture_output=True,
                text=True,
            )
        part_re = re.compile(r"^split_archive\.part(\d+)\.rar$", re.IGNORECASE)
        matched = [
            (int(m.group(1)), p.name)
            for p in files_dir.iterdir()
            if p.is_file() and (m := part_re.match(p.name))
        ]
        matched.sort(key=lambda item: item[0])
        rar_parts = [name for _, name in matched]
        if len(rar_parts) < 2:
            raise RuntimeError(f"Expected >= 2 split RAR volumes, found {rar_parts}")
    elif require_rar:
        raise RuntimeError("rar binary is required to build multi-part RAR fixtures")

    return {
        "plain_file": "plain_sample.txt",
        "plain_content": plain_content,
        "zip_file": "sample_bundle.zip",
        "zip_member": "hello_zip.txt",
        "zip_content": zip_content,
        "rar_parts": rar_parts,
        "rar_member": "hello_rar.txt",
        "rar_content": rar_content,
    }
