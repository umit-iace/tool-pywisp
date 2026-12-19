"""
Releases a new version of PyWisp: sets ``__version__`` in pywisp/__init__.py, commits it, tags it as ``v<version>``
and pushes both. The tag starts .github/workflows/publish.yml (tests, PyPI, GitHub release, documentation).

Usage::

    uv run scripts/release.py 1.2.0 [--remote origin] [--no-push]
"""
import argparse
import re
import subprocess
import sys
from pathlib import Path

INIT = Path(__file__).resolve().parent.parent / 'pywisp' / '__init__.py'
VERSION_LINE = re.compile(r"^__version__ = '([^']+)'$", re.MULTILINE)


def parseVersion(text):
    """ `(major, minor, patch)` of 'X.Y' or 'X.Y.Z', `None` if it is no such version """
    m = re.fullmatch(r'(\d+)\.(\d+)(?:\.(\d+))?', text)
    return (int(m[1]), int(m[2]), int(m[3] or 0)) if m else None


def git(*args):
    return subprocess.run(['git', *args], cwd=INIT.parent.parent, check=True, capture_output=True,
                          text=True).stdout.strip()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('version', help="new version, e.g. 1.2.0")
    parser.add_argument('--remote', default='origin', help="git remote to push to (default: origin)")
    parser.add_argument('--no-push', action='store_true', help="only commit and tag")
    args = parser.parse_args(argv)

    source = INIT.read_text()
    current = VERSION_LINE.search(source)[1]
    new = parseVersion(args.version)
    if new is None:
        sys.exit(f"'{args.version}' is no version like 1.2.0")
    if new <= parseVersion(current):
        sys.exit(f"{args.version} is not newer than the current version {current}")
    tag = f'v{args.version}'
    if git('tag', '--list', tag):
        sys.exit(f"tag {tag} exists already")
    if git('status', '--porcelain', '--untracked-files=no'):
        sys.exit("the working tree has uncommitted changes, commit or stash them first")

    INIT.write_text(VERSION_LINE.sub(f"__version__ = '{args.version}'", source, count=1))
    git('commit', '-q', '-m', f'Release {args.version}', '--', str(INIT))
    git('tag', '-a', tag, '-m', f'PyWisp {args.version}')
    print(f"committed and tagged {tag} on {git('rev-parse', '--abbrev-ref', 'HEAD')}")
    if args.no_push:
        print(f"push it with: git push --atomic {args.remote} HEAD {tag}")
        return
    git('push', '--atomic', args.remote, 'HEAD', tag)
    print(f"pushed to {args.remote}, the publish workflow builds and uploads {tag}")


if __name__ == '__main__':
    main()
