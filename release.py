import zipfile
import os
import subprocess
import shutil
import glob
import ast
import tempfile
import datetime
import argparse

ADDON_DIR = "blendermania-addon" + os.path.sep
LOCAL = True
CI = False          # --ci: no nightly timestamp (the CI patches the beta version into bl_info before)
OUT_DIR = "."       # --out: folder for the zip

# never shipped, even inside whitelisted folders
EXCLUDED_PARTS = ("__pycache__",)
EXCLUDED_SUFFIXES = (".pyc", ".pdb")

PATTERNS_TO_RELEASE = [
    # blendermania
    "__init__.py",
    "assets/**",
    "icons/**",
    "operators/**",
    "panels/**",
    "properties/**",
    "utils/**",
    "ui/**",
    "FX/**",
    "importer/**",

    # NICE
    "NICE/nice.py",
    "NICE/blender/**/*.py",
    "NICE/src/gbx_enums.py",
    "NICE/src/gbx_structs.py",
    "NICE/src/my_construct.py",
    "NICE/src/parser.py",
    "NICE/src/utils/content.py",
    "NICE/src/utils/math.py",
    "NICE/__init__.py",
    "NICE/src/__init__.py",
    "NICE/src/utils/__init__.py",
]


def get_bl_info(tmpdirname):
    with open(tmpdirname + "__init__.py", "r", encoding="UTF-8") as init_file:
        data = init_file.read()
        ast_data = ast.parse(data)
        for body in ast_data.body:
            if body.__class__ == ast.Assign:
                if len(body.targets) == 1:
                    if getattr(body.targets[0], "id", "") == "bl_info":
                        return ast.literal_eval(body.value)


def get_release_filename(tmpdirname):
    bl_info = get_bl_info(tmpdirname)

    bmv_major, bmv_minor, bmv_patch, *pre = bl_info["version"]
    blv_major, blv_minor, _ = bl_info["blender"]
    # beta builds (version (4, 6, 0, "beta.1")): the GitHub tag must be v4.6.0-beta.1 and the release marked as pre-release
    prerelease = pre[0] if pre and pre[0] else ""
    nightly = f"-{prerelease}" if prerelease else ""
    if LOCAL and not CI:
        nightly += "-nightly" + datetime.datetime.now(datetime.UTC).strftime("%Y%m%d%H%M%S")

    fname = f"blendermania-v{bmv_major}.{bmv_minor}.{bmv_patch}{nightly}-for-blender-{blv_major}.{blv_minor}.zip"
    return fname


def make_release_zip():
    with tempfile.TemporaryDirectory() as tmpdirname:
        tmpdirname += os.path.sep
        print("Using directory", tmpdirname)

        if LOCAL:
            shutil.copytree("./", tmpdirname, dirs_exist_ok=True)
        else:
            # clone the repo
            subprocess.run(
                [
                    "git",
                    "clone",
                    "--single-branch",
                    "--branch",
                    "master",
                    "--recurse-submodules",
                    "https://github.com/skyslide22/blendermania-addon.git",
                    tmpdirname,
                ],
                shell=True,
                check=True,
            )

        # get release version and clean existing zip
        release_filename = os.path.join(OUT_DIR, get_release_filename(tmpdirname))
        os.makedirs(OUT_DIR, exist_ok=True)
        if os.path.exists(release_filename):
            os.remove(release_filename)

        # generate the zip with the whitelisted files
        with zipfile.ZipFile(release_filename, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as f:
            for pattern in PATTERNS_TO_RELEASE:
                for file in glob.glob(tmpdirname + pattern, recursive=True):
                    rel = file.removeprefix(tmpdirname)
                    if file.endswith(EXCLUDED_SUFFIXES) or any(part in EXCLUDED_PARTS for part in rel.split(os.path.sep)):
                        continue
                    f.write(file, ADDON_DIR + rel)

    print("\nSuccessful Release! " + release_filename)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--ci", action="store_true", help="CI build: no nightly suffix")
    parser.add_argument("--out", default=".", help="output folder for the zip")
    args = parser.parse_args()
    CI, OUT_DIR = args.ci, args.out
    make_release_zip()
