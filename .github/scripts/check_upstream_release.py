#!/usr/bin/env python3
"""Check MorpheApp/morphe-patches for a newer published release (stable or dev)."""

from __future__ import annotations

import json
import os
import re
import sys
import urllib.request
from pathlib import Path

UPSTREAM_REPO = "MorpheApp/morphe-patches"
UPSTREAM_TAG_FILE = Path(__file__).resolve().parents[2] / ".upstream-tag"

SEMVER_RE = re.compile(
    r"^v?(?P<major>\d+)\.(?P<minor>\d+)\.(?P<patch>\d+)(?:-(?P<pre>[A-Za-z]+)\.?(?P<prenum>\d+))?$"
)


def parse_semver(tag: str) -> tuple[int, int, int, int, str, int] | None:
    m = SEMVER_RE.match(tag.strip())
    if not m:
        return None
    pre = m.group("pre")
    prenum = int(m.group("prenum")) if m.group("prenum") else 0
    # Stable release (pre is None) sorts higher than prerelease of the same major.minor.patch.
    is_stable = 1 if pre is None else 0
    return (
        int(m.group("major")),
        int(m.group("minor")),
        int(m.group("patch")),
        is_stable,
        pre or "",
        prenum,
    )


def fetch_latest_upstream_tag() -> str:
    url = f"https://api.github.com/repos/{UPSTREAM_REPO}/releases?per_page=20"
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "fold-yt-patches-sync",
    }
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"

    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as resp:
        releases = json.loads(resp.read().decode("utf-8"))

    candidates: list[tuple[tuple[int, int, int, int, str, int], str]] = []
    for rel in releases:
        if rel.get("draft"):
            continue
        tag = rel.get("tag_name") or ""
        key = parse_semver(tag)
        if key is not None:
            candidates.append((key, tag))

    if not candidates:
        raise RuntimeError(f"No valid semver releases found in {UPSTREAM_REPO}")

    candidates.sort(key=lambda item: item[0], reverse=True)
    return candidates[0][1]


def write_github_output(values: dict[str, str]) -> None:
    out_path = os.environ.get("GITHUB_OUTPUT")
    if not out_path:
        for k, v in values.items():
            print(f"{k}={v}")
        return
    with open(out_path, "a", encoding="utf-8") as f:
        for k, v in values.items():
            f.write(f"{k}={v}\n")


def main() -> int:
    current_tag = UPSTREAM_TAG_FILE.read_text(encoding="utf-8").strip() if UPSTREAM_TAG_FILE.exists() else ""
    override_tag = os.environ.get("TARGET_TAG", "").strip()
    dry_run = os.environ.get("DRY_RUN", "false").strip().lower() == "true"

    if override_tag:
        target_tag = override_tag
        should_update = True
        reason = f"Manual override target_tag={target_tag} (current={current_tag or 'none'})"
    else:
        target_tag = fetch_latest_upstream_tag()
        cur_key = parse_semver(current_tag) if current_tag else None
        new_key = parse_semver(target_tag)
        if new_key is None:
            raise RuntimeError(f"Cannot parse upstream tag: {target_tag}")
        if cur_key is None or new_key > cur_key:
            should_update = True
            reason = f"New upstream release found: {current_tag or 'none'} -> {target_tag}"
        else:
            should_update = False
            reason = f"Already up to date (current={current_tag}, upstream_latest={target_tag})"

    print(reason)
    if dry_run and override_tag:
        print("Dry-run mode enabled: will verify sync and patch without pushing.")

    write_github_output({
        "should_update": "true" if should_update else "false",
        "current_tag": current_tag,
        "target_tag": target_tag,
    })
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
