"""Build every generated release detail from SKILL.md and docs/releases.json.

    python3 -I -B tools/release.py           write the generated files
    python3 -I -B tools/release.py --check   fail if anything is out of date

It never commits, tags, pushes or contacts the network. See AGENTS.md for the checklist.
"""

import datetime
import hashlib
import html
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "integration"))
import host
from guardcore.release import metadata_version, releases

FEED = ROOT / "docs/releases.json"
PROMPT = re.compile(r"(```text\n)(.*?)(\n```)", re.S)


def stop(message):
    raise SystemExit(f"release: {message}")


def once(pattern, value, text, where):
    text, count = re.subn(pattern, lambda m: m[1] + value + m[2], text, flags=re.S)
    if count != 1:
        stop(f"expected one match for {pattern!r} in {where}, found {count}")
    return text


def tagged(version):
    out = subprocess.run(["git", "tag", "--list", f"v{version}"], cwd=ROOT,
                         capture_output=True, text=True, check=True)
    return bool(out.stdout.strip())


def day(value):
    d = datetime.date.fromisoformat(value)
    return f"{d.day} {d:%B} {d.year}"


def bullets(row, indent):
    return "\n".join(f"{indent}<li>{html.escape(note, quote=False)}</li>" for note in row["notes"])


def landing(row):
    return f'''
    <p class="number" aria-hidden="true">{row["version"]}</p>
    <div>
      <h2 id="new-title">New in version {row["version"]}</h2>
      <ul>
{bullets(row, "        ")}
      </ul>
      <a href="releases.html">See all release notes</a>
    </div>
    '''


def article(row):
    return f'''
    <article id="v{row["version"]}">
      <h2 class="number">{row["version"]}</h2>
      <div>
        <h3>{html.escape(row["title"], quote=False)}</h3>
        <p><time datetime="{row["date"]}">{day(row["date"])}</time></p>
        <ul>
{bullets(row, "          ")}
        </ul>
        <p class="hash">SHA-256 of integration/manifest.json<br><code>{row["manifest_sha256"]}</code></p>
      </div>
    </article>'''


def build():
    """Return the expected text of every generated file."""
    version = metadata_version(host.read_folder(host.SKILL))
    doc = json.loads(FEED.read_text(encoding="utf-8"))
    row = doc["releases"][0]
    if row["version"] != version:
        stop(f"SKILL.md is {version} but the newest entry in docs/releases.json is {row['version']}")
    bundle = host.bundle()
    # Windows lists names in a different order. The manifest bytes must not depend on that.
    bundle["integration"] = dict(sorted(bundle["integration"].items()))
    manifest = host.encoded(bundle)
    fresh = {"digest": bundle["digest"], "manifest_sha256": hashlib.sha256(manifest).hexdigest()}
    if tagged(version) and any(row[k] != v for k, v in fresh.items()):
        stop(f"v{version} is already released. Add a new version instead of changing it.")
    row.update(fresh)
    feed = host.encoded(doc)
    rows = releases(feed)

    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    readme = once(r"(\nRelease: v)[^\n]*(\n)", version, readme, "README.md")
    readme = once(r"(\nSHA-256 of integration/manifest\.json: )[^\n]*(\n)", fresh["manifest_sha256"], readme, "README.md")
    readme = once(r"(Resolve the tag v)\S+( )", version, readme, "README.md")
    readme = once(r"(\*\*Version )[^*]*?( · )", version, readme, "README.md")
    prompt = PROMPT.search(readme)[2]

    page = (ROOT / "docs/index.html").read_text(encoding="utf-8")
    page = once(r'(<pre id="prompt">).*?(</pre>)', html.escape(prompt, quote=False), page, "index.html")
    page = once(r"(<!-- release -->).*?(<!-- /release -->)", landing(rows[0]), page, "index.html")
    page = once(r"(<span data-version>)[^<]*(</span>)", version, page, "index.html")
    notes = (ROOT / "docs/releases.html").read_text(encoding="utf-8")
    notes = once(r"(<!-- releases -->).*?(\n    <!-- /releases -->)", "".join(map(article, rows)), notes, "releases.html")
    return {
        ROOT / "integration/manifest.json": manifest,
        FEED: feed,
        ROOT / "README.md": readme.encode(),
        ROOT / "docs/index.html": page.encode(),
        ROOT / "docs/releases.html": notes.encode(),
    }


def main():
    if sys.argv[1:] not in ([], ["--check"]):
        stop("use no arguments, or --check")
    stale = [path for path, data in build().items() if path.read_bytes() != data]
    names = ", ".join(str(p.relative_to(ROOT)) for p in stale)
    if sys.argv[1:]:
        if stale:
            stop(f"out of date: {names}. Run tools/release.py")
        print("Release files are up to date.")
        return
    for path, data in build().items():
        path.write_bytes(data)
    print(f"Updated: {names}" if stale else "Nothing to update.")


if __name__ == "__main__":
    main()
