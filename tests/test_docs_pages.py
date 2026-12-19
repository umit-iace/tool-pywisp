import importlib.util
import json
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("pages", Path(__file__).parents[1] / "docs" / "pages.py")
pages = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pages)


def build(path, text):
    path.mkdir()
    (path / "index.html").write_text(text)
    (path / "_static").mkdir()
    return path


def test_update(tmp_path):
    site = tmp_path / "site"
    site.mkdir()
    pages.update(site, build(tmp_path / "m", "master 1"), "master")
    # without a release the start page is master
    assert 'url=master/' in (site / "index.html").read_text()
    assert (site / ".nojekyll").exists() and (site / "master" / "_static").is_dir()

    for version in ("v1.9.0", "v1.10.0", "v1.2.1"):
        pages.update(site, build(tmp_path / version, version), version)
    listed = pages.update(site, build(tmp_path / "m2", "master 2"), "master")

    # numbers sorted as numbers, newest release first, master last
    assert [entry["name"] for entry in listed] == ["v1.10.0", "v1.9.0", "v1.2.1", "master"]
    assert listed[0]["title"] == "v1.10.0 (latest release)"
    assert json.loads((site / "versions.json").read_text()) == listed
    assert 'url=v1.10.0/' in (site / "index.html").read_text()
    # a version replaces its folder, the others stay
    assert (site / "master" / "index.html").read_text() == "master 2"
    assert (site / "v1.9.0" / "index.html").read_text() == "v1.9.0"


@pytest.mark.parametrize("version", ["..", "a/b", "", "v1 2"])
def test_update_rejects_names_outside_the_site(tmp_path, version):
    with pytest.raises(ValueError):
        pages.update(tmp_path, tmp_path, version)
