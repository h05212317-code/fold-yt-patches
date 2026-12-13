#!/usr/bin/env python3
"""Apply the foldable wide-screen feed patch to Morphe patches source.

Removes the 599dp compact responsive container width cap from ChangeFormFactorPatch
so the Phone (SMALL) form factor keeps the responsive wide-screen home feed layout
on foldable devices.

Exits non-zero if any expected code pattern is missing or if any residual symbol
remains anywhere in the codebase (fail-closed).
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

JAVA_PATH = ROOT / "extensions/youtube/src/main/java/app/morphe/extension/youtube/patches/ChangeFormFactorPatch.java"
KT_PATH = ROOT / "patches/src/main/kotlin/app/morphe/patches/youtube/layout/formfactor/ChangeFormFactorPatch.kt"
FP_PATH = ROOT / "patches/src/main/kotlin/app/morphe/patches/youtube/layout/formfactor/Fingerprints.kt"

FORBIDDEN_TOKENS = (
    "ResponsiveContainerProperties",
    "COMPACT_CONTAINER_MAX_WIDTH_DP",
    "getResponsiveContainerWidth",
)


def detect_newline(text: str) -> str:
    return "\r\n" if "\r\n" in text else "\n"


def find_balanced_end(text: str, open_idx: int, open_ch: str, close_ch: str) -> int:
    """Return index right after the matching close_ch for text[open_idx] == open_ch."""
    depth = 0
    i = open_idx
    n = len(text)
    in_str: str | None = None
    while i < n:
        ch = text[i]
        if in_str is not None:
            if ch == "\\" and in_str != '"""':
                i += 2
                continue
            if in_str == '"""' and text.startswith('"""', i):
                in_str = None
                i += 3
                continue
            if ch == in_str:
                in_str = None
            i += 1
            continue

        if text.startswith("//", i):
            nl = text.find("\n", i)
            i = n if nl == -1 else nl + 1
            continue
        if text.startswith("/*", i):
            end = text.find("*/", i + 2)
            i = n if end == -1 else end + 2
            continue
        if text.startswith('"""', i):
            in_str = '"""'
            i += 3
            continue
        if ch in ('"', "'"):
            in_str = ch
            i += 1
            continue

        if ch == open_ch:
            depth += 1
        elif ch == close_ch:
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    raise RuntimeError(f"Unbalanced {open_ch}{close_ch} starting at offset {open_idx}")


def expand_preceding_docblock(text: str, start_idx: int) -> int:
    """If start_idx is immediately preceded by a /** ... */ docblock, include it."""
    line_start = text.rfind("\n", 0, start_idx) + 1
    if line_start == 0:
        return 0
    # Inspect the line immediately preceding the declaration.
    prev_end = line_start - 1  # index of '\n'
    prev_start = text.rfind("\n", 0, prev_end) + 1
    if not text[prev_start:prev_end].rstrip().endswith("*/"):
        return line_start

    # Walk backwards to the matching opening '/**' line without crossing code.
    cur_start = prev_start
    cur_end = prev_end
    while True:
        line = text[cur_start:cur_end].lstrip()
        if line.startswith("/**"):
            return cur_start
        if cur_start == 0:
            return line_start
        if not (line.startswith("*") or line.endswith("*/")):
            return line_start
        cur_end = cur_start - 1
        cur_start = text.rfind("\n", 0, cur_end) + 1


def consume_trailing_blank_lines(text: str, end_idx: int) -> int:
    """Consume the rest of the closing line plus one trailing blank line if present."""
    n = len(text)
    i = end_idx
    while i < n and text[i] in (" ", "\t"):
        i += 1
    if i < n and text[i] == "\n":
        i += 1
    # Consume a single separating blank line if one follows.
    j = i
    while j < n and text[j] in (" ", "\t"):
        j += 1
    if j < n and text[j] == "\n":
        return j + 1
    return i


def patch_java(path: Path) -> None:
    raw = path.read_text(encoding="utf-8")
    nl = detect_newline(raw)
    text = raw.replace("\r\n", "\n")

    # 1. Remove COMPACT_CONTAINER_MAX_WIDTH_DP constant line (and adjacent blank line).
    const_re = re.compile(
        r"^[ \t]*private static final int COMPACT_CONTAINER_MAX_WIDTH_DP\s*=\s*\d+;[ \t]*\n(?:[ \t]*\n)?",
        re.MULTILINE,
    )
    text, n_const = const_re.subn("", text, count=1)
    if n_const != 1:
        raise RuntimeError(f"{path}: COMPACT_CONTAINER_MAX_WIDTH_DP constant not found")

    # 2. Remove getResponsiveContainerWidth method (with its Javadoc).
    method_m = re.search(
        r"public static int getResponsiveContainerWidth\s*\([^)]*\)\s*\{",
        text,
    )
    if not method_m:
        raise RuntimeError(f"{path}: getResponsiveContainerWidth method not found")
    brace_open = text.index("{", method_m.start())
    method_end = find_balanced_end(text, brace_open, "{", "}")
    block_start = expand_preceding_docblock(text, method_m.start())
    block_end = consume_trailing_blank_lines(text, method_end)
    text = text[:block_start] + text[block_end:]

    # 3. Remove Dim import only if Dim is no longer referenced in this file.
    dim_import_re = re.compile(r"^import app\.morphe\.extension\.shared\.ui\.Dim;\n", re.MULTILINE)
    body_without_import = dim_import_re.sub("", text, count=1)
    if not re.search(r"\bDim\b", body_without_import):
        text = body_without_import

    path.write_text(text.replace("\n", nl), encoding="utf-8")


def patch_kt(path: Path) -> None:
    raw = path.read_text(encoding="utf-8")
    nl = detect_newline(raw)
    text = raw.replace("\r\n", "\n")

    hook_m = re.search(
        r"(?:getResponsiveContainerPropertiesFingerprint\(\)|ResponsiveContainerPropertiesFingerprint)\.method\.addInstructions\s*\(",
        text,
    )
    if not hook_m:
        raise RuntimeError(f"{path}: ResponsiveContainerPropertiesFingerprint hook not found")
    paren_open = text.index("(", hook_m.end() - 1)
    hook_end = find_balanced_end(text, paren_open, "(", ")")
    line_start = text.rfind("\n", 0, hook_m.start()) + 1
    block_end = consume_trailing_blank_lines(text, hook_end)
    text = text[:line_start] + text[block_end:]

    path.write_text(text.replace("\n", nl), encoding="utf-8")


def patch_fingerprints(path: Path) -> None:
    raw = path.read_text(encoding="utf-8")
    nl = detect_newline(raw)
    text = raw.replace("\r\n", "\n")

    # 1. Remove ResponsiveContainerPropertiesToStringFingerprint
    fp1_m = re.search(
        r"(?:private|internal)\s+object\s+ResponsiveContainerPropertiesToStringFingerprint\s*:\s*Fingerprint\s*\(",
        text,
    )
    if not fp1_m:
        raise RuntimeError(f"{path}: ResponsiveContainerPropertiesToStringFingerprint not found")
    paren_open = text.index("(", fp1_m.end() - 1)
    fp1_end = find_balanced_end(text, paren_open, "(", ")")
    start1 = expand_preceding_docblock(text, fp1_m.start())
    end1 = consume_trailing_blank_lines(text, fp1_end)
    text = text[:start1] + text[end1:]

    # 2. Remove ResponsiveContainerPropertiesFingerprint (object or fun form)
    fp2_m = re.search(
        r"(?:(?:private|internal)\s+object\s+ResponsiveContainerPropertiesFingerprint\s*:\s*Fingerprint\s*\("
        r"|(?:private|internal)\s+fun\s+getResponsiveContainerPropertiesFingerprint\(\)\s*=\s*object\s*:\s*Fingerprint\s*\()",
        text,
    )
    if not fp2_m:
        raise RuntimeError(f"{path}: ResponsiveContainerPropertiesFingerprint not found")
    paren_open = text.index("(", fp2_m.end() - 1)
    fp2_end = find_balanced_end(text, paren_open, "(", ")")
    # Handle trailing ` {}` if function form was used.
    trailing_brace = re.match(r"\s*\{\s*\}", text[fp2_end:])
    if trailing_brace:
        fp2_end += trailing_brace.end()
    start2 = expand_preceding_docblock(text, fp2_m.start())
    end2 = consume_trailing_blank_lines(text, fp2_end)
    text = text[:start2] + text[end2:]

    path.write_text(text.replace("\n", nl), encoding="utf-8")


def verify_no_residual_references() -> None:
    hits: list[str] = []
    for base_name in ("extensions", "patches"):
        base_dir = ROOT / base_name
        if not base_dir.exists():
            continue
        for file_path in base_dir.rglob("*"):
            if not file_path.is_file():
                continue
            if file_path.suffix not in (".java", ".kt", ".kts", ".xml", ".json", ".properties"):
                continue
            try:
                content = file_path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue
            for token in FORBIDDEN_TOKENS:
                if token in content:
                    hits.append(f"{file_path.relative_to(ROOT)}: {token}")
    if hits:
        raise RuntimeError("Residual forbidden references found:\n" + "\n".join(hits))


def main() -> int:
    for p in (JAVA_PATH, KT_PATH, FP_PATH):
        if not p.is_file():
            raise RuntimeError(f"Expected file not found: {p}")

    patch_java(JAVA_PATH)
    patch_kt(KT_PATH)
    patch_fingerprints(FP_PATH)
    verify_no_residual_references()
    print("Successfully applied and verified foldable feed patch (3 files).")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
