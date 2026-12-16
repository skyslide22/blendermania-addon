"""CI smoke test: installs the release zip into a temp folder and checks that the addon works headless.

blender -b --factory-startup --python .github/tests/smoke.py -- <addon zip> <work dir>

1. register without exceptions (also catches files missing from the zip)
2. updater version parsing
3. export a cube item (library material) through the bundled blendermania-dotnet, read it back with read-item-info
4. unregister
No game install needed: a fake Nadeo.ini points the game folder into <work dir>. Exit code 1 on any failure.
Lives in .github/ (never shipped: release.py whitelists the zip content).
"""
import importlib
import json
import os
import sys
import traceback
import zipfile

import bpy

ADDON = "blendermania-addon"
RESULTS = []


def check(name, fn):
    try:
        res = fn()
        ok, detail = (res if isinstance(res, tuple) else (res is not False, ""))
    except Exception:
        ok, detail = False, traceback.format_exc()
    RESULTS.append((name, ok))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f"\n{detail}" if detail and not ok else (f" - {detail}" if detail else "")))
    return ok


def main(zip_path: str, work: str) -> int:
    addons_dir = os.path.join(work, "addons")
    game_dir = os.path.join(work, "Trackmania")
    for d in (addons_dir, os.path.join(game_dir, "Items"), os.path.join(game_dir, "Work", "Items")):
        os.makedirs(d, exist_ok=True)
    with zipfile.ZipFile(zip_path) as z:
        z.extractall(addons_dir)
    sys.path.insert(0, addons_dir)

    # the addon writes %APPDATA%/Blendermania/settings.json (Nadeo.ini, material lib) and files in the home folder
    # on register/export: keep them in the work dir (read at import of utils/Constants)
    home = os.path.join(work, "home")
    for var, path in (("APPDATA", os.path.join(home, "AppData", "Roaming")), ("LOCALAPPDATA", os.path.join(home, "AppData", "Local")),
                      ("USERPROFILE", home), ("HOME", home)):
        os.makedirs(path, exist_ok=True)
        os.environ[var] = path

    nadeo_ini = os.path.join(work, "Nadeo.ini")
    with open(nadeo_ini, "w", encoding="utf-8") as f:
        f.write(f"[Trackmania]\nWindowTitle=Trackmania\nDistro=AZURO\n"
                f"UserDir={game_dir}\nCommonDir={os.path.join(work, 'common')}\n")

    state = {}

    def m(name):
        return importlib.import_module(f"{ADDON}.{name}")

    def register():
        if ADDON not in bpy.context.preferences.addons:
            bpy.context.preferences.addons.new().module = ADDON
        state["addon"] = importlib.import_module(ADDON)
        state["addon"].register()
        installed = os.path.dirname(state["addon"].__file__)
        return os.path.normcase(installed).startswith(os.path.normcase(addons_dir)), f"loaded from {installed}"

    if not check("register", register):
        return 1

    def updater():
        F = m("utils.Functions")
        U = F.AddonUpdate
        assert F.parse_release_version("v4.6.0-beta.2") < F.parse_release_version("v4.6.0")
        assert F.version_label((4, 6, 0, "beta.1")) == "4.6.0-beta.1"
        return True, f"version {U.addon_version_label}, beta build: {U.is_beta_build}"

    check("updater version parsing", updater)

    def dotnet_present():
        path = m("utils.Functions").get_blendermania_dotnet_path()
        return bool(path) and os.path.isfile(path), path

    check("bundled blendermania-dotnet", dotnet_present)

    def setup():
        p = bpy.context.scene.tm_props
        p.LI_gameType = "Trackmania2020"
        p.ST_nadeoIniFile_TM = nadeo_ini
        m("utils.Functions").parse_nadeo_ini_file()
        items = m("utils.Functions").get_game_doc_path_items()
        return os.path.normcase(os.path.normpath(items)).startswith(os.path.normcase(os.path.normpath(game_dir))), items

    if not check("fake game folder", setup):
        return finish(state)

    def export_cube():
        import bmesh
        for ob in list(bpy.data.objects):
            bpy.data.objects.remove(ob)
        root = bpy.data.collections.new("CI")
        bpy.context.scene.collection.children.link(root)
        coll = bpy.data.collections.new("SmokeCube")
        root.children.link(coll)
        me = bpy.data.meshes.new("Cube")
        bm = bmesh.new()
        bmesh.ops.create_cube(bm, size=8.0)
        bm.to_mesh(me)
        bm.free()
        mat = bpy.data.materials.new("CI_PlatformTech")
        mat.gameType = "Trackmania2020"
        mat.link = "PlatformTech"
        mat.isLibraryMaterial = True
        me.materials.append(mat)
        coll.objects.link(bpy.data.objects.new("Cube", me))
        bpy.ops.wm.save_as_mainfile(filepath=os.path.join(game_dir, "Work", "Items", "ci_smoke.blend"))

        ex, ci = m("utils.ItemsExportV2"), m("utils.CustomImporter")
        items = ex.export_and_convert(collections=[coll], plan_only=True)
        if not items:
            return False, "nothing planned for export"
        p = bpy.context.scene.tm_props
        gbx = []
        for i, item in enumerate(items):
            item.assigned_index = i
            item.game = "Trackmania2020"
            item.target_type = p.LI_exportTargetType
            item.material_lib_path = p.ST_materialLibPath
            ci.generate_and_save_item_config(item)
            conv = ci.ItemConvert(fbxfilepath=item.fbx_path, game=item.game, icon_path=item.icon_path,
                                  material_lib_path=item.material_lib_path, target_type=item.target_type)
            conv.run()
            if conv.convert_has_failed or not os.path.isfile(conv.gbx_item_filepath):
                return False, (conv.convert_message_item_gbx or "")[-3000:] + f"\nno gbx at {conv.gbx_item_filepath}"
            gbx.append(conv.gbx_item_filepath)
        state["gbx"] = gbx
        return True, ", ".join(os.path.relpath(g, game_dir) for g in gbx)

    if check("export cube item", export_cube):
        def read_back():
            res = m("utils.Dotnet").run_read_item_info([{"Path": g, "IconPath": ""} for g in state["gbx"]])
            if not res.success:
                return False, res.message
            info = json.loads(res.stdout)["Items"]
            return len(info) == len(state["gbx"]), json.dumps(info)[:300]

        check("read exported item", read_back)

    return finish(state)


def finish(state) -> int:
    if "addon" in state:
        check("unregister", lambda: state["addon"].unregister())
    failed = [name for name, ok in RESULTS if not ok]
    print(f"\nSMOKE: {len(RESULTS) - len(failed)} passed, {len(failed)} failed" + (f": {', '.join(failed)}" if failed else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if len(argv) != 2:
        print("usage: blender -b --factory-startup --python smoke.py -- <addon zip> <work dir>")
        sys.exit(2)
    code = 1
    try:
        code = main(os.path.abspath(argv[0]), os.path.abspath(argv[1]))
    except Exception:
        traceback.print_exc()
    sys.stdout.flush()
    sys.exit(code)
