"""Compare this copy with the public release list. Never downloads or installs an update."""

import http.client
import json
from pathlib import Path
import re
import unicodedata

from .artifacts import Refused, get_https, manifest, read_folder

REPOSITORY = "GAM3RG33K/skill-guard"
FEED = f"https://raw.githubusercontent.com/{REPOSITORY}/main/docs/releases.json"
NOTES = "https://gam3rg33k.github.io/skill-guard/releases.html"
FEED_LIMIT = 131_072
VERSION = re.compile(r"(0|[1-9]\d{0,4})\.(0|[1-9]\d{0,4})\.(0|[1-9]\d{0,4})")
HOME = Path(__file__).resolve().parents[2]


def order(version):
    match = VERSION.fullmatch(version) if isinstance(version, str) else None
    if not match:
        raise Refused("Invalid release version")
    return tuple(map(int, match.groups()))


def text(value, limit):
    if (
        not isinstance(value, str)
        or not 0 < len(value) <= limit
        or any(unicodedata.category(c).startswith("C") for c in value)
    ):
        raise Refused("Invalid release text")
    return value


def releases(raw):
    """Validate the whole list. The newest release comes first."""
    if len(raw) > FEED_LIMIT:
        raise Refused("Release list too large")
    doc = json.loads(raw.decode())
    if not isinstance(doc, dict) or doc.get("schema") != 1:
        raise Refused("Unsupported release list")
    rows = doc.get("releases")
    if not isinstance(rows, list) or not 0 < len(rows) <= 200:
        raise Refused("Invalid release list")
    result = []
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("notes"), list):
            raise Refused("Invalid release entry")
        for key in ("digest", "manifest_sha256"):
            if not re.fullmatch(r"[0-9a-f]{64}", str(row.get(key))):
                raise Refused("Invalid release digest")
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(row.get("date"))) or len(row["notes"]) > 20:
            raise Refused("Invalid release entry")
        order(row.get("version"))
        result.append(
            {
                "version": row["version"],
                "date": row["date"],
                "title": text(row.get("title"), 120),
                "notes": [text(note, 400) for note in row["notes"]],
                "digest": row["digest"],
                "manifest_sha256": row["manifest_sha256"],
            }
        )
    versions = [order(r["version"]) for r in result]
    if versions != sorted(set(versions), reverse=True):
        raise Refused("Release list is out of order")
    return result


def check(fetch=get_https, root=HOME):
    files = read_folder(root)
    installed = metadata_version(files)
    result = {"installed": installed}
    try:
        rows = releases(fetch(FEED, FEED_LIMIT))
    except (OSError, ValueError, RecursionError, http.client.HTTPException):
        return dict(
            result,
            status="unknown",
            message="Could not check for updates. Nothing was changed.",
        )
    same = next((r for r in rows if r["version"] == installed), None)
    if same:
        result["matches_release"] = manifest(files)[1] == same["digest"]
    newer = [r for r in rows if order(r["version"]) > order(installed)]
    if not newer:
        return dict(result, status="current")
    latest = newer[0]
    # Links are built here. The list cannot choose where an update comes from.
    return dict(
        result,
        status="update_available",
        latest=latest["version"],
        manifest_sha256=latest["manifest_sha256"],
        archive=f"https://codeload.github.com/{REPOSITORY}/tar.gz/refs/tags/v{latest['version']}",
        notes_url=f"{NOTES}#v{latest['version']}",
        changes=[{k: r[k] for k in ("version", "date", "title", "notes")} for r in newer[:10]],
    )


def metadata_version(files):
    match = re.search(r'(?m)^  version: "([^"]+)"$', files["SKILL.md"]["text"].split("\n---", 1)[0])
    if not match:
        raise Refused("This Skill Guard copy has no version")
    order(match[1])
    return match[1]
