#!/usr/bin/env python3
"""Validate index.json (and optionally every listed pack zip). Stdlib only.

Usage:
  python scripts/validate_index.py            # schema checks only
  python scripts/validate_index.py --fetch    # + download zips, verify sha256,
                                              #   inspect contents (CI mode)

Mirrors the app-side rules in Textlings app/gallery.py and app/packs.py —
keep the two in sync when the pack format evolves.
"""
import hashlib
import io
import json
import re
import sys
import urllib.request
import zipfile
from pathlib import Path

INDEX_FORMAT = 1
PACK_FORMAT = 1
MAX_PACK_BYTES = 50 * 1024 * 1024
SLUG_RE = re.compile(r"^[a-z0-9_-]+$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
ALLOWED_FILES = {"soul.md", "character.json", "memories.md", "story.md", "mood.md", "lore.md",
                 "avatar.png", "avatar.jpg", "avatar.jpeg", "avatar.webp"}
REQUIRED_FIELDS = ("id", "name", "author", "description", "license", "download_url", "sha256")

errors: list[str] = []


def err(msg: str) -> None:
    errors.append(msg)
    print(f"ERROR: {msg}")


def check_entry(entry: dict, seen_ids: set[str]) -> None:
    eid = entry.get("id", "<missing id>")
    for field in REQUIRED_FIELDS:
        value = entry.get(field)
        if not isinstance(value, str) or not value.strip():
            err(f"{eid}: missing/empty required field {field!r}")
    if isinstance(entry.get("id"), str) and not SLUG_RE.match(entry["id"]):
        err(f"{eid}: id must match {SLUG_RE.pattern}")
    if entry.get("id") in seen_ids:
        err(f"{eid}: duplicate id")
    seen_ids.add(entry.get("id"))
    url = entry.get("download_url", "")
    if not url.startswith("https://"):
        err(f"{eid}: download_url must be https")
    sha = entry.get("sha256", "")
    if not SHA256_RE.match(sha.lower()):
        err(f"{eid}: sha256 must be 64 hex chars")
    if entry.get("nsfw", False) is not False:
        err(f"{eid}: this index is SFW-only (nsfw must be false)")
    if "size" in entry and not isinstance(entry["size"], int):
        err(f"{eid}: size must be an integer (bytes)")


def check_zip(entry: dict) -> None:
    eid = entry["id"]
    print(f"fetching {eid}: {entry['download_url']}")
    req = urllib.request.Request(entry["download_url"],
                                 headers={"User-Agent": "textlings-gallery-ci"})
    with urllib.request.urlopen(req, timeout=120) as resp:
        data = resp.read(MAX_PACK_BYTES + 1)
    if len(data) > MAX_PACK_BYTES:
        return err(f"{eid}: zip exceeds {MAX_PACK_BYTES} bytes")
    if hashlib.sha256(data).hexdigest() != entry["sha256"].lower():
        return err(f"{eid}: sha256 mismatch — release asset doesn't match the index")

    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        return err(f"{eid}: not a valid zip")
    names = [i.filename.replace("\\", "/") for i in zf.infolist() if not i.is_dir()]
    if "pack.json" not in names:
        return err(f"{eid}: zip has no root-level pack.json")
    try:
        manifest = json.loads(zf.read("pack.json"))
    except ValueError:
        return err(f"{eid}: pack.json is not valid JSON")
    if manifest.get("format") not in range(1, PACK_FORMAT + 1):
        err(f"{eid}: pack.json format must be 1..{PACK_FORMAT}")
    chars = manifest.get("characters")
    if not isinstance(chars, list) or not chars:
        return err(f"{eid}: pack.json must list characters")
    for name in names:
        if name == "pack.json":
            continue
        parts = name.split("/")
        ok = (len(parts) == 3 and parts[0] == "characters"
              and SLUG_RE.match(parts[1]) and parts[2] in ALLOWED_FILES)
        if not ok:
            err(f"{eid}: disallowed file in zip: {name}")
    for cid in chars:
        if not any(n.startswith(f"characters/{cid}/") for n in names):
            err(f"{eid}: manifest lists {cid!r} but zip has no characters/{cid}/")


def main() -> int:
    fetch = "--fetch" in sys.argv
    index = json.loads(Path(__file__).resolve().parent.parent.joinpath("index.json").read_text("utf-8"))
    if index.get("format") != INDEX_FORMAT:
        err(f"index format must be {INDEX_FORMAT}")
    packs = index.get("packs")
    if not isinstance(packs, list):
        err("packs must be a list")
        packs = []
    seen: set[str] = set()
    for entry in packs:
        if not isinstance(entry, dict):
            err("non-object entry in packs")
            continue
        check_entry(entry, seen)
    if fetch and not errors:
        for entry in packs:
            check_zip(entry)
    print(f"{len(packs)} pack(s), {len(errors)} error(s)")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
