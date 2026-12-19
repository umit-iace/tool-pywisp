"""
Updates the site of the documentation on GitHub Pages (the gh-pages branch), see .github/workflows/docs.yml.

Each version is a folder: ``master`` and one per release tag. The built version replaces its folder, the others stay.
``versions.json`` lists them for the switcher in the sidebar (``_templates/versions.html``), the start page leads to
the newest release, or to master as long as there is none.

    python docs/pages.py <site> <built html> <version>
"""
import json
import re
import shutil
import sys
from pathlib import Path

MASTER = "master"
#: tags of releases, e.g. v1.2.0, sorted by their numbers
RELEASE = re.compile(r"v?(\d+(?:\.\d+)*)")

INDEX = """<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8">
  <title>pyWisp documentation</title>
  <meta http-equiv="refresh" content="0; url={start}/">
  <link rel="canonical" href="{start}/">
</head>
<body>
  <p><a href="{start}/">pyWisp documentation</a></p>
</body>
</html>
"""


def versions(site):
    """ the versions on the site, newest release first, then other tags and master, for the switcher """
    names = [path.name for path in site.iterdir() if path.is_dir() and (path / "index.html").exists()]
    releases = sorted((name for name in names if RELEASE.fullmatch(name)),
                      key=lambda name: tuple(map(int, RELEASE.fullmatch(name).group(1).split("."))), reverse=True)
    others = sorted(name for name in names if name not in releases and name != MASTER)
    result = [{"name": name, "title": name} for name in releases + others]
    if releases:
        result[0]["title"] += " (latest release)"
    if MASTER in names:
        result.append({"name": MASTER, "title": f"{MASTER} (development)"})
    return result


def update(site, html, version):
    """ puts the built html of the given version into the site and updates the list of versions and the start page """
    # the name of a branch or tag becomes a folder, it must stay in the site
    if not re.fullmatch(r"[\w.+-]+", version) or set(version) == {"."}:
        raise ValueError(f"Not a version name for a folder: {version!r}")
    site, html = Path(site), Path(html)
    target = site / version
    shutil.rmtree(target, ignore_errors=True)
    shutil.copytree(html, target)
    # served as it is, jekyll would leave out the folders of sphinx that start with "_"
    (site / ".nojekyll").touch()
    listed = versions(site)
    (site / "versions.json").write_text(json.dumps(listed, indent=2) + "\n")
    start = next((entry["name"] for entry in listed if RELEASE.fullmatch(entry["name"])), MASTER)
    (site / "index.html").write_text(INDEX.format(start=start))
    return listed


if __name__ == "__main__":
    update(*sys.argv[1:4])
