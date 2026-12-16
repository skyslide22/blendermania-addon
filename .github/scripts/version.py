"""Next beta version for the pre-release workflow.

Reads x.y.z from bl_info["version"] in __init__.py and the existing git tags:
- tag vx.y.z exists (full release) -> exit 1: bump bl_info["version"] in a new commit.
- otherwise beta N = 1 + highest vx.y.z-beta.N tag.

--write patches bl_info["version"] to (x, y, z, "beta.N") in the workspace (never committed).
Outputs version / tag / prev_tag to $GITHUB_OUTPUT when set, else prints them.
"""
import argparse
import ast
import os
import re
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
INIT = os.path.join(ROOT, "__init__.py")
TAG_RE = re.compile(r"^v(\d+)\.(\d+)\.(\d+)(?:-([a-z]+)\.?(\d*))?$", re.IGNORECASE)
VERSION_RE = re.compile(r'("version"\s*:\s*)\([^)]*\)')


def read_bl_version() -> tuple:
    with open(INIT, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    for node in tree.body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "bl_info":
            return tuple(ast.literal_eval(node.value)["version"])
    raise SystemExit("bl_info not found in __init__.py")


def tag_key(tag: str):
    """sort key, same order as the addon updater: betas of x.y.z before x.y.z"""
    m = TAG_RE.match(tag)
    if not m:
        return None
    major, minor, patch, pre, num = m.groups()
    return (int(major), int(minor), int(patch), 0 if pre else 1, int(num or 0))


def git_tags() -> list:
    out = subprocess.run(["git", "tag", "--list"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    return [t.strip() for t in out.splitlines() if t.strip()]


def next_beta(base: tuple, tags: list) -> tuple:
    """-> (version "x.y.z-beta.N", tag, previous addon tag or "")"""
    x, y, z = base
    if f"v{x}.{y}.{z}" in tags:
        raise ValueError(f"v{x}.{y}.{z} is already released. Bump bl_info[\"version\"] in __init__.py in a new commit.")
    betas = [tag_key(t)[4] for t in tags if tag_key(t) and tag_key(t)[:4] == (x, y, z, 0)]
    n = max(betas, default=0) + 1
    version = f"{x}.{y}.{z}-beta.{n}"
    new_key = (x, y, z, 0, n)
    older = sorted((tag_key(t), t) for t in tags if tag_key(t) and tag_key(t) < new_key)
    prev = older[-1][1] if older else ""
    return version, f"v{version}", prev


def write_version(version: str) -> None:
    base, pre = version.split("-", 1)
    x, y, z = base.split(".")
    with open(INIT, encoding="utf-8") as f:
        text = f.read()
    new_text, count = VERSION_RE.subn(lambda m: f'{m.group(1)}({x}, {y}, {z}, "{pre}")', text, count=1)
    if count != 1:
        raise SystemExit('"version" entry not found in bl_info')
    with open(INIT, "w", encoding="utf-8", newline="") as f:
        f.write(new_text)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--write", action="store_true", help="patch bl_info version in __init__.py")
    args = parser.parse_args()

    base = read_bl_version()[:3]
    try:
        version, tag, prev = next_beta(base, git_tags())
    except ValueError as e:
        print(f"::error title=Version already released::{e}")
        return 1

    if args.write:
        write_version(version)

    lines = [f"version={version}", f"tag={tag}", f"prev_tag={prev}"]
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
