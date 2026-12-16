"""Release notes for a pre-release: the [Unreleased] section of CHANGELOG.md + the commits since the previous tag.

usage: changelog.py --prev <tag or ""> --out notes.md [--repo owner/name --tag <new tag>]
Squash-merged PRs show up as one commit "Title (#12)", which GitHub links.
"""
import argparse
import os
import re
import subprocess

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def unreleased_section() -> str:
    path = os.path.join(ROOT, "CHANGELOG.md")
    if not os.path.isfile(path):
        return ""
    with open(path, encoding="utf-8") as f:
        text = f.read()
    m = re.search(r"^## \[Unreleased\][^\n]*\n(.*?)(?=^## \[|\Z)", text, flags=re.MULTILINE | re.DOTALL)
    return m.group(1).strip() if m else ""


def commits(prev: str) -> list:
    rng = f"{prev}..HEAD" if prev else "HEAD"
    cmd = ["git", "log", rng, "--no-merges", "--format=- %s (%h)"]
    if not prev:
        cmd.insert(2, "-30")
    out = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, check=True).stdout
    return [line for line in out.splitlines() if line.strip()]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--prev", default="")
    parser.add_argument("--out", required=True)
    parser.add_argument("--repo", default="")
    parser.add_argument("--tag", default="")
    args = parser.parse_args()

    parts = ["> Beta build. Install it from Blendermania's settings (Install addon version) or download the zip below. "
             "Beta builds are offered newer betas and full releases.", ""]
    notes = unreleased_section()
    parts += ["## Changes", "", notes or "_No notes in CHANGELOG.md [Unreleased] yet._", ""]
    log = commits(args.prev)
    if log:
        parts += [f"## Commits since {args.prev}" if args.prev else "## Recent commits", "", *log, ""]
    if args.repo and args.prev and args.tag:
        parts += [f"**Full diff**: https://github.com/{args.repo}/compare/{args.prev}...{args.tag}", ""]

    with open(args.out, "w", encoding="utf-8") as f:
        f.write("\n".join(parts))
    print("\n".join(parts))


if __name__ == "__main__":
    main()
