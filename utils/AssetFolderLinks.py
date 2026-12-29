"""Far asset references of exported items, and folder links (junctions) that bring them close.

The game only loads the external references (Texture.Gbx, Sound.Gbx, ... in an asset library) of an item when
(in-game tests FwPlaceTest1-3, 9-12, rounds 28-37):
- the reference climbs at most MAX_CLIMB folders ("..\\" x4); with more the item can't be placed in the editor,
- item depth below Items + climb <= MAX_DEPTH_SUM (10); with more the item places but loads nothing (no particles,
  no sound): 7 deep works with "..\\" x3, not x4; 8 deep with x2, 9 with x1, 10 only with none,
- an item with shared emitter files (.ParticleModel.Gbx) climbs at most EMITTER_MAX_CLIMB folders: with x4 the game reports
  the items of a second folder using the same files as missing (FxShare6-8; textures and sounds are fine with x4),
- the item is at most 10 folders deep (11 deep, link in its own folder: the sprite came out wrong).
No crash, no log. Other ways to write the reference don't help: an AncestorLevel or Items-relative path doesn't
place, useFile 1 CRASHES the game. What works: a folder link (junction) to the library close enough above the item,
the reference goes through it (no copies, sprite and sound load). Embedded maps work at any depth.

The converter resolves links to real paths, so it always writes the far form. After a convert, fix_far_refs()
reads the item's reference table and rewrites far references through a link: an existing one (any folder up to
allowed_climb() levels above the item holding a link to the library) or a new one `_Assets_<library>` in the
highest allowed folder (4 up for items up to 6 deep, so items of one project share it). Embedded maps don't need it (EmbedItems moves items to the map root), EmbedItems 3.2+
stores the files once and makes the link again when extracting.

Reference table (uncompressed, after the header user data): num_nodes u32, num_external u32, [ancestor_level u32,
folders (count, (name, sub folders)*), (flags u32, name | resource index, node index u32, use_file u32,
folder index u32 (only with a name))*]. Folder indices are 1-based in depth-first order, 0 = the file's own folder.
"""

from __future__ import annotations

import hashlib
import json
import os
import struct
import subprocess
import threading

from . import Folders

MAX_CLIMB = 4
EMITTER_MAX_CLIMB = 3   # for items that reference shared emitter files
MAX_DEPTH_SUM = 10      # item depth below Items + climb of a reference
MAX_DEPTH = 10          # deepest item whose references load (through a link in its own folder)
LIB_MARKER = "blendermania_asset_library.json"
LINK_PREFIX = "_Assets_"

FX_EMITTER_EXT = ".particlemodel.gbx"   # emitters shared by exported items (Folders.FX_EMITTERS, converter FxEmitterSharing)

_LINK_LOCK = threading.Lock()   # converts run in parallel threads and may want the same link


# ---------------------------------------------------------------------------------------------------- ref table
def _rd_u32(b: bytes, o: int) -> tuple[int, int]:
    return struct.unpack_from("<I", b, o)[0], o + 4


def _rd_str(b: bytes, o: int) -> tuple[str, int]:
    n, o = _rd_u32(b, o)
    if n > 0x10000:
        raise ValueError("string too long")
    return b[o:o + n].decode("utf-8"), o + n


def _w_str(s: str) -> bytes:
    e = s.encode("utf-8")
    return struct.pack("<I", len(e)) + e


def read_ref_table(b: bytes):
    """(start, end, ancestor_level, refs) of a GBX v6 file; refs = [(flags, name_or_resource, node, use_file, folders)]
    with folders = list of folder names (may start with '..'); None if the file has no reference table"""
    if b[:3] != b"GBX" or struct.unpack_from("<H", b, 3)[0] != 6 or b[8:9] != b"R":
        return None
    o = 3 + 2 + 4 + 4
    user, o = _rd_u32(b, o)
    o += user
    _nodes, o = _rd_u32(b, o)
    start = o
    n_ext, o = _rd_u32(b, o)
    if n_ext == 0:
        return None
    if n_ext > 100000:
        raise ValueError("too many references")
    anc, o = _rd_u32(b, o)
    dirs: list[list[str]] = []

    def rd(o: int, parent: list[str]) -> int:
        n, o = _rd_u32(b, o)
        if n > 10000:
            raise ValueError("too many folders")
        for _ in range(n):
            name, o = _rd_str(b, o)
            full = parent + [name]
            dirs.append(full)
            o = rd(o, full)
        return o
    o = rd(o, [])
    refs = []
    for _ in range(n_ext):
        flags, o = _rd_u32(b, o)
        if flags & 4:
            res, o = _rd_u32(b, o)
            node, o = _rd_u32(b, o)
            uf, o = _rd_u32(b, o)
            refs.append((flags, res, node, uf, None))
        else:
            name, o = _rd_str(b, o)
            node, o = _rd_u32(b, o)
            uf, o = _rd_u32(b, o)
            di, o = _rd_u32(b, o)
            folders = dirs[di - 1] if 0 < di <= len(dirs) else []
            refs.append((flags, name, node, uf, list(folders)))
    return start, o, anc, refs


def write_ref_table(anc: int, refs) -> bytes:
    """reference table bytes (num_external onwards) for refs as read_ref_table returns them"""
    tree: dict = {}
    for *_, folders in refs:
        node = tree
        for d in folders or []:
            node = node.setdefault(d, {})
    order: list[tuple[str, ...]] = []

    def wr(node: dict, parent: list[str]) -> bytes:
        out = struct.pack("<I", len(node))
        for name, sub in node.items():
            order.append(tuple(parent + [name]))
            out += _w_str(name) + wr(sub, parent + [name])
        return out
    out = struct.pack("<I", len(refs)) + struct.pack("<I", anc) + wr(tree, [])
    for flags, name, node, uf, folders in refs:
        if folders is None:
            out += struct.pack("<IIII", flags, name, node, uf)
        else:
            di = order.index(tuple(folders)) + 1 if folders else 0
            out += struct.pack("<I", flags) + _w_str(name) + struct.pack("<III", node, uf, di)
    return out


# ---------------------------------------------------------------------------------------------------- paths
def _climb(rel: str) -> int:
    n = 0
    for part in rel.replace("\\", "/").split("/"):
        if part != "..":
            break
        n += 1
    return n


def _items_root(path: str) -> str | None:
    """the Items folder above path (real path), None if there is none"""
    d = os.path.dirname(path)
    while True:
        if os.path.basename(d).lower() == "items":
            return d
        parent = os.path.dirname(d)
        if parent == d:
            return None
        d = parent


def library_root(target: str, items: str) -> str:
    """folder the link points to: the asset library holding target (marker file or a .blend), else its folder"""
    d = os.path.dirname(target)
    project = Folders.project_of(d)     # _Gbx is no library: don't link the whole project because of a .blend in it
    if project is not None and os.path.relpath(d, project).split(os.sep)[0].lower() == Folders.PROJECT_GBX.lower():
        return d
    while len(d) > len(items) and d.lower().startswith(items.lower()):
        try:
            names = os.listdir(d)
        except OSError:
            names = []
        if LIB_MARKER in names or any(n.lower().endswith(".blend") for n in names):
            return d
        d = os.path.dirname(d)
    return os.path.dirname(target)


def shared_emitter_folder(item_path: str) -> str:
    """folder an exported item references its emitter files in, as the game sees it: the item's folder + the reference with
    its '..', neither shortened nor resolved. It counts a file once per such path, so once per item folder, also
    through the same folder link (FxShare8). '' if the emitters are embedded"""
    try:
        with open(item_path, "rb") as f:
            table = read_ref_table(f.read())
    except (OSError, ValueError, struct.error, IndexError, UnicodeDecodeError):
        return ""
    for _flags, name, _node, _uf, folders in table[3] if table is not None else ():
        if folders is not None and name.lower().endswith(FX_EMITTER_EXT):
            return os.path.normcase(os.path.join(os.path.normpath(os.path.dirname(item_path)), *folders))
    return ""


def _same(a: str, b: str) -> bool:
    return os.path.normcase(os.path.normpath(a)) == os.path.normcase(os.path.normpath(b))


def _link_target(path: str) -> str | None:
    """real path a folder link points to, None if path is no link"""
    try:
        if not os.path.isdir(path):
            return None
        if os.path.islink(path) or (hasattr(os.path, "isjunction") and os.path.isjunction(path)):
            return os.path.realpath(path)
    except OSError:
        pass
    return None


def make_junction(link: str, target: str) -> str | None:
    """creates a junction (no admin rights needed; a symbolic link elsewhere); error text or None"""
    try:
        if os.name == "nt":
            r = subprocess.run(["cmd", "/c", "mklink", "/J", link, target], capture_output=True, text=True,
                               encoding="oem", errors="replace",   # cmd prints in the console code page
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if r.returncode != 0 or not os.path.isdir(link):
                return (r.stdout + r.stderr).strip() or f"mklink failed ({r.returncode})"
        else:
            os.symlink(target, link, target_is_directory=True)
    except OSError as e:
        return str(e)
    return None


def _record_file(project: str, link: str) -> str:
    key = os.path.relpath(link, project).replace(os.sep, "/")
    name = hashlib.sha1(key.lower().encode("utf-8")).hexdigest()[:12]
    return os.path.join(project, Folders.PROJECT_GBX, Folders.PROJECT_LINKS, f"{name}.json")


def record_link(link: str, target: str) -> None:
    """remembers a folder link of a project (utils/Projects.py). git ignores the links (it would commit the linked files),
    a clone makes them again from the records. One file per link: nothing to merge"""
    project = Folders.project_of(os.path.dirname(link))
    if project is None:
        return
    root, items = os.path.realpath(project), os.path.realpath(project.parent)
    link = os.path.join(os.path.realpath(os.path.dirname(link)), os.path.basename(link))
    try:
        rel_target = os.path.relpath(os.path.realpath(target), items).replace(os.sep, "/")
    except ValueError:
        return                          # other drive
    if rel_target.startswith("../"):
        return
    path = _record_file(root, link)
    text = json.dumps({"link": os.path.relpath(link, root).replace(os.sep, "/"), "target": rel_target}, indent=2) + "\n"
    try:
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as f:
                if f.read() == text:
                    return
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    except OSError as e:
        print(f"Blendermania: can't write the record of the folder link {link}: {e}")


def _broken_links(project) -> list[tuple[str, str]]:
    """(link, target below Items) of the recorded links that don't lead anywhere on this PC"""
    root = os.path.realpath(project)
    folder = os.path.join(root, Folders.PROJECT_GBX, Folders.PROJECT_LINKS)
    broken = []
    for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else ():
        try:
            with open(os.path.join(folder, name), encoding="utf-8") as f:
                record = json.load(f)
            link = os.path.normpath(os.path.join(root, record["link"]))
            target = str(record["target"])
        except (OSError, ValueError, KeyError, TypeError):
            continue
        # records come with the repository: links only inside the project, only to folders in Items
        if not link.startswith(root + os.sep) or os.path.isabs(target) or os.path.splitdrive(target)[0] \
                or ".." in target.replace("\\", "/").split("/"):
            continue
        # no items there (anymore) = link not needed; a real folder in its place is left alone
        if os.path.isdir(os.path.dirname(link)) and not os.path.isdir(link):
            broken.append((link, target))
    return broken


def missing_project_links(project) -> list[str]:
    return [os.path.basename(link) for link, _target in _broken_links(project)]


def repair_project_links(project) -> tuple[int, list[str]]:
    """makes the missing folder links of a project again; (links made, problems)"""
    items = os.path.dirname(os.path.realpath(project))
    made, problems = 0, []
    for link, rel in _broken_links(project):
        target = next((p for p in (os.path.join(items, *r.split("/")) for r in (rel, *Folders.layout_alternatives(rel)))
                       if os.path.isdir(p)), None)
        if target is None:
            problems.append(f"Items/{rel} is missing (asset library not installed?)")
            continue
        with _LINK_LOCK:
            try:
                if os.path.lexists(link):       # leads to a folder that is gone; rmdir / unlink remove only the link
                    os.unlink(link) if os.path.islink(link) else os.rmdir(link)
                problem = make_junction(link, target)
            except OSError as e:
                problem = str(e)
        if problem:
            problems.append(f"{os.path.basename(link)}: {problem}")
        else:
            made += 1
    return made, list(dict.fromkeys(problems))


def link_texture_folder(emitters: str, textures: str) -> str | None:
    """folder link to a texture folder inside the folder of the shared emitter files (real paths); problem or None.

    The game follows the emitter's texture reference from the unresolved path of the emitter file, item\\..\\..\\_Assets_x\\..,
    and loads nothing when that has more than 13 folders ('..' counted, FxShare4). A link straight to the textures keeps
    it as short as an item's own texture reference, "..\\..\\Assets\\library\\Texture" would be too long."""
    name = "_".join(os.path.normpath(textures).split(os.sep)[-2:])
    with _LINK_LOCK:
        i = 1
        while True:
            link = os.path.join(emitters, name if i == 1 else f"{name}_{i}")
            if not os.path.lexists(link):
                problem = make_junction(link, textures)
                if problem and not os.path.lexists(link):
                    return f"can't create the folder link {link}: {problem}"
            target = _link_target(link)     # may be made by another export process meanwhile
            if target and _same(target, textures):
                record_link(link, textures)
                return None
            i += 1


def allowed_climb(depth: int) -> int:
    """most folders a reference of an item `depth` folders below Items may climb (-1: none loads)"""
    if depth > MAX_DEPTH:
        return -1
    return max(-1, min(MAX_CLIMB, MAX_DEPTH_SUM - depth, depth))


def _find_or_make_link(item_dir: str, lib: str, max_up: int) -> tuple[str | None, str, bool]:
    """(link path, problem, created): an existing link to lib at most max_up folders above the item (its own folder
    included), else a new one in the folder max_up levels up"""
    ups = [item_dir]
    for _ in range(max_up):
        ups.append(os.path.dirname(ups[-1]))
    with _LINK_LOCK:
        for folder in reversed(ups):
            try:
                names = os.listdir(folder)
            except OSError:
                continue
            for n in names:
                p = os.path.join(folder, n)
                t = _link_target(p)
                if t and _same(t, lib):
                    record_link(p, lib)
                    return p, "", False
        parent = ups[-1]
        base = LINK_PREFIX + os.path.basename(lib)
        link = os.path.join(parent, base)
        i = 2
        while os.path.lexists(link):
            link = os.path.join(parent, f"{base}_{i}")
            i += 1
        err = make_junction(link, lib)
        if err:
            return None, f"can't create the folder link {link}: {err}", False
        record_link(link, lib)
        return link, "", True


# ---------------------------------------------------------------------------------------------------- main
def fix_far_refs(item_path: str, make_links: bool = True) -> tuple[list[str], list[str]]:
    """checks the references of an exported item; with make_links, far ones are rewritten through folder links.
    Returns (notes, warnings): notes = links used/created, warnings = references the game won't load."""
    notes: list[str] = []
    warnings: list[str] = []
    real = os.path.realpath(item_path)
    try:
        with open(real, "rb") as f:
            data = f.read()
        table = read_ref_table(data)
    except (OSError, ValueError, struct.error, IndexError, UnicodeDecodeError) as e:
        return notes, [f"can't read the references: {e}"]
    if table is None:
        return notes, warnings
    start, end, anc, refs = table
    item_dir = os.path.dirname(real)
    items = _items_root(real)
    depth = 0 if items is None or _same(item_dir, items) else len(os.path.relpath(item_dir, items).split(os.sep))
    max_up = allowed_climb(depth) if items is not None else MAX_CLIMB
    if any(r[4] is not None and r[1].lower().endswith(FX_EMITTER_EXT) for r in refs):
        max_up = min(max_up, EMITTER_MAX_CLIMB)
    if max_up < 0:
        too_deep = (f"the item is {depth} folders below Items: the game loads its textures and sounds only up to "
                    f"{MAX_DEPTH} folders deep (it places, but shows nothing). Move it to a shallower collection")
    base = item_dir
    for _ in range(anc):
        base = os.path.dirname(base)

    new_refs = []
    changed = False
    warned: set[str] = set()
    libs: dict[str, tuple[str, bool]] = {}   # library -> (link, created by this call)
    for ref in refs:
        flags, name, node, uf, folders = ref
        if folders is None:
            new_refs.append(ref)
            continue
        target = os.path.normpath(os.path.join(base, *folders, name))
        rel = os.path.relpath(target, item_dir)
        climb = _climb(rel)
        if 0 <= climb <= max_up:
            if anc == 0:
                new_refs.append(ref)
            else:                       # the game doesn't place AncestorLevel refs: plain relative form
                parts = rel.split(os.sep)
                new_refs.append((flags, parts[-1], node, uf, parts[:-1]))
                changed = True
            continue
        short = os.path.basename(target)
        if max_up < 0:
            new_refs.append(ref)
            if too_deep not in warnings:
                warnings.append(too_deep)
            continue
        limit = (f"{short} is {climb} folders up; at {depth} folders deep the game loads files at most "
                 f"{max_up} folders up")
        if not make_links or items is None:
            new_refs.append(ref)
            if short not in warned:
                warned.add(short)
                warnings.append(f"{limit}: the item won't work in the editor. Turn on 'Folder links for far assets' "
                                "or move the item closer")
            continue
        target_real = os.path.realpath(target)             # a ref through an older link: use the library itself
        lib = os.path.realpath(library_root(target_real, os.path.realpath(items)))
        if lib in libs:
            (link, _), problem = libs[lib], ""
        else:
            link, problem, created = _find_or_make_link(item_dir, lib, max_up)
            if link:
                libs[lib] = (link, created)
        via = os.path.relpath(os.path.join(link, os.path.relpath(target_real, lib)), item_dir) if link else ""
        if not link or via.startswith("..") and _climb(via) > max_up:
            new_refs.append(ref)
            if short not in warned:
                warned.add(short)
                warnings.append(f"{limit} and no folder link fits: {problem or 'library too far'}")
            continue
        parts = via.split(os.sep)
        new_refs.append((flags, parts[-1], node, uf, parts[:-1]))
        changed = True

    for lib, (link, created) in libs.items():
        notes.append(f"{'created' if created else 'uses'} folder link {os.path.relpath(link, items)} -> "
                     f"{os.path.relpath(lib, os.path.realpath(items))}")

    if changed:
        try:
            with open(real, "wb") as f:
                f.write(data[:start] + write_ref_table(0, new_refs) + data[end:])
        except OSError as e:
            return [], [f"can't rewrite the references: {e}"]
    return notes, warnings
