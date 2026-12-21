"""Tests for basalt-thinking-prefix/apply_patch.py (apply, idempotency, revert) and optional live Basalt verification."""

from __future__ import annotations

import argparse
import importlib.util
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
PATCHER_PATH = REPO_ROOT / "basalt-thinking-prefix" / "apply_patch.py"


def load_patcher():
    spec = importlib.util.spec_from_file_location("basalt_apply_patch", PATCHER_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _run_spec_roundtrip(patcher, spec_name: str, spec_map: dict):
    """Build synthetic unmodified Basalt tree from spec anchors (all variants) and test check -> apply -> idempotent -> revert."""
    max_variants = max(
        (len(old) if isinstance(old, tuple) else 1)
        for hunks in spec_map.values()
        for _, old, _ in hunks
    )
    for variant_idx in range(max_variants):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "serve").mkdir()
            originals: dict[str, str] = {}
            for rel, hunks in spec_map.items():
                parts = [
                    (old[min(variant_idx, len(old) - 1)] if isinstance(old, tuple) else old)
                    for _, old, _ in hunks
                ]
                body = "\n# --- sep ---\n".join(parts) + "\n"
                originals[rel] = body
                target = root / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(body, encoding="utf-8")

            # 1. --check succeeds without modifying files
            ok, logs = patcher.apply_to_dir(root, check_only=True)
            assert ok, f"[{spec_name} v{variant_idx}] check failed: {logs}"
            for rel, orig in originals.items():
                assert (root / rel).read_text(encoding="utf-8") == orig

            # 2. apply patches all files and creates .bak backups
            ok, logs = patcher.apply_to_dir(root, check_only=False)
            assert ok, f"[{spec_name} v{variant_idx}] apply failed: {logs}"
            for rel, hunks in spec_map.items():
                patched = (root / rel).read_text(encoding="utf-8")
                for _, old, new in hunks:
                    expected_new = new[min(variant_idx, len(new) - 1)] if isinstance(new, tuple) else new
                    assert expected_new in patched, f"Missing hunk in {rel}"
                bak = (root / rel).with_suffix((root / rel).suffix + ".bak")
                assert bak.is_file(), f"Missing backup {bak}"

            # 3. second apply is idempotent (all [済])
            ok, logs = patcher.apply_to_dir(root, check_only=False)
            assert ok, f"[{spec_name} v{variant_idx}] idempotent failed: {logs}"
            assert all(line.startswith("[済]") for line in logs), logs

            # 4. revert restores byte-for-byte original files and removes .bak
            ok, logs = patcher.revert_dir(root)
            assert ok, f"[{spec_name} v{variant_idx}] revert failed: {logs}"
            for rel, orig in originals.items():
                assert (root / rel).read_text(encoding="utf-8") == orig
                bak = (root / rel).with_suffix((root / rel).suffix + ".bak")
                assert not bak.exists()

    print(f"[PASS] {spec_name} roundtrip across {max_variants} anchor variant(s) (check -> apply -> idempotent -> revert)")


def test_patcher_roundtrip(patcher):
    _run_spec_roundtrip(patcher, "legacy (v0.6.2-v0.7.1)", patcher.PATCH_SPEC_LEGACY)
    _run_spec_roundtrip(patcher, "split (v0.7.3-v0.10.0)", patcher.PATCH_SPEC_SPLIT)


def test_against_real_basalt(patcher, basalt_dir: Path):
    """Verify --check passes against an actual Basalt directory (either unmodified or already patched)."""
    ok, logs = patcher.apply_to_dir(basalt_dir, check_only=True)
    assert ok, f"Basalt check failed:\n" + "\n".join(logs)
    print(f"[PASS] real Basalt directory check OK ({basalt_dir})")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--basalt-dir", default="", help="Optional path to a real Basalt installation to --check")
    args = ap.parse_args()

    patcher = load_patcher()
    test_patcher_roundtrip(patcher)
    if args.basalt_dir:
        test_against_real_basalt(patcher, Path(args.basalt_dir))
    print("ALL BASALT PATCHER TESTS PASSED")


if __name__ == "__main__":
    main()
