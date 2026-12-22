"""
Item export in background Blender processes, so the user can keep working.

The fbx export, uv unwrapping and icon renders need Blender's main thread. Doing them in steps between the user's
actions is no option: they change selection, positions and modes, and undo invalidates everything in between. So
hidden Blender processes (workers) open the .blend the export has just saved and do that part, several at once. This
Blender only reads their progress, runs the converter for each finished fbx (utils/CustomImporter ConvertBatch) and
takes over what an export changes in the file: generated uv maps, exported paths.

A small export is faster without starting a process: it runs directly, see should_run_in_background().
"""
import ctypes
import hashlib
import json
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from collections import deque

import bpy
import numpy as np

from ..properties.PropertyIdentifiers import CollectionProp
from . import Functions, SharedParts
from .Dotnet import BACKGROUND_PROCESS_FLAGS
from .Functions import debug, get_global_props, get_invalid_materials_props
from .FunctionsV2 import (
    EXPLICIT_EXPORT_COLLECTIONS,
    get_exportable_collection_objects,
    get_instanced_template_objects,
    get_item_collection_objects,
    parent_cache,
)
from .ObjectLookups import object_lookups
from .ItemsExportV2Models import ExportedItem

WORKER_ENV    = "BLENDERMANIA_EXPORT_WORKER"
_EVENT_PREFIX = "@@TM_EXPORT "

MIN_SECONDS         = 2.0    # shorter exports run directly (a worker needs a few seconds to start)
UNKNOWN_SECONDS     = 0.35   # guess for a collection not exported in this session yet
MAX_WORKERS         = 4
MAX_WORKERS_ICONS   = 2      # they take turns with the icon renders (half of the work), more are not faster
ITEMS_PER_WORKER    = 15     # a further worker only pays off with enough items
UV_SECONDS_PER_TICK = 0.02   # main thread time per timer tick for taking over uv maps


def is_worker() -> bool:
    return bool(os.environ.get(WORKER_ENV))


# --------------------------------------------------------------------------------------------------------------------
# in the user's Blender
# --------------------------------------------------------------------------------------------------------------------
def should_run_in_background(colls: list[bpy.types.Collection]) -> bool:
    from .ItemsExportV2 import EXPORT_SECONDS
    if bpy.app.background or is_worker() or not get_global_props().CB_exportInBackground:
        return False
    return sum(EXPORT_SECONDS.get(c.name_full, UNKNOWN_SECONDS) for c in colls) > MIN_SECONDS


class _Worker:
    def __init__(self, job_dir: str, number: int, jobs: list[tuple[int, bpy.types.Collection]]):
        self.pending = {index for index, _ in jobs}   # entries without a result yet
        self.events: queue.Queue = queue.Queue()
        self.tail: deque[str] = deque(maxlen=40)      # last output, for the error message if it dies
        self.done = False

        job_path = os.path.join(job_dir, f"job{number}.json")
        package = __package__.rsplit(".", 1)[0]
        with open(job_path, "w", encoding="utf-8") as f:
            json.dump({
                "addon":        package,
                "addon_parent": os.path.dirname(Functions.ADDON_ROOT_PATH.rstrip("/\\")),
                "scene":        bpy.context.scene.name,
                "view_layer":   bpy.context.view_layer.name,
                "nadeo_ini":    dict(Functions.nadeo_ini_settings),
                "explicit":     sorted(EXPLICIT_EXPORT_COLLECTIONS),
                "collections":  [{"index": index, "name": col.name, "library": col.library.filepath if col.library else None}
                                 for index, col in jobs],
                "uv_dir":       job_dir,
            }, f)

        self.process = subprocess.Popen(
            [bpy.app.binary_path, "-b", bpy.data.filepath, "--python-exit-code", "1",
             "--python", os.path.join(os.path.dirname(__file__), "BackgroundExportWorker.py"), "--", job_path],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            env={**os.environ, WORKER_ENV: "1"}, creationflags=BACKGROUND_PROCESS_FLAGS)
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        for raw in self.process.stdout:
            line = raw.decode("utf-8", errors="replace").rstrip()
            if line.startswith(_EVENT_PREFIX):
                try:
                    self.events.put(json.loads(line[len(_EVENT_PREFIX):]))
                except ValueError:
                    pass
            elif line:
                self.tail.append(line)
        self.events.put({"type": "exit", "code": self.process.wait()})


_workers: list[_Worker] = []
_job_dir = ""
_uv_changes: deque[dict] = deque()


def _available_workers() -> int:
    """as many as the free memory allows: each worker holds the file like this Blender does"""
    if os.name != "nt":
        return MAX_WORKERS

    class MemoryStatus(ctypes.Structure):
        _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                    *((name, ctypes.c_ulonglong) for name in ("total", "available", "page_total", "page_available",
                                                              "virtual_total", "virtual_available", "extended"))]

    class ProcessMemory(ctypes.Structure):
        _fields_ = [("cb", ctypes.c_ulong), ("faults", ctypes.c_ulong),
                    *((name, ctypes.c_size_t) for name in ("peak_working_set", "working_set", "q1", "q2", "q3", "q4",
                                                           "pagefile", "peak_pagefile"))]
    try:
        status = MemoryStatus(dwLength=ctypes.sizeof(MemoryStatus))
        usage = ProcessMemory(cb=ctypes.sizeof(ProcessMemory))
        kernel = ctypes.WinDLL("kernel32")
        kernel.GetCurrentProcess.restype = ctypes.c_void_p
        kernel.K32GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong]
        if not kernel.GlobalMemoryStatusEx(ctypes.byref(status)) or \
                not kernel.K32GetProcessMemoryInfo(kernel.GetCurrentProcess(), ctypes.byref(usage), usage.cb):
            return 1
    except (OSError, AttributeError):
        return 1
    each = max(usage.pagefile, 500_000_000)
    return max(1, min(MAX_WORKERS, int(status.available * 0.5 / each)))


def _worker_count(colls: list[bpy.types.Collection]) -> int:
    if any(SharedParts.is_enabled(c) for c in colls):
        return 1     # shared part files and their index are written by one process only
    most = MAX_WORKERS_ICONS if get_global_props().CB_icon_overwriteIcons else MAX_WORKERS
    return max(1, min(most, _available_workers(), (os.cpu_count() or 4) // 2, 1 + len(colls) // ITEMS_PER_WORKER))


def _has_invalid_materials(colls: list[bpy.types.Collection]) -> bool:
    """an invalid material stops the whole export: check before anything starts, the panel lists them"""
    from .ItemsExportV2 import _only_in_attachments
    from .Materials import is_material_exportable, save_mat_props_json
    invalid = get_invalid_materials_props()
    invalid.clear()
    get_global_props().CB_showInvalidMatsPanel = False
    seen = set()
    for coll in colls:
        objs = get_exportable_collection_objects(get_item_collection_objects(coll))
        for obj in list(objs) + get_instanced_template_objects(objs):
            if _only_in_attachments(obj):
                continue
            for slot in obj.material_slots:
                if slot.material in seen:
                    continue
                seen.add(slot.material)
                if is_material_exportable(slot.material):
                    save_mat_props_json(slot.material)
                else:
                    invalid.add().material = slot.material
    get_global_props().CB_showInvalidMatsPanel = len(invalid) > 0
    return len(invalid) > 0


def start(colls: list[bpy.types.Collection]) -> None:
    global _job_dir
    from . import CustomImporter

    colls = list(colls)
    with parent_cache(), object_lookups():
        if _has_invalid_materials(colls):
            debug("Export stopped, found invalid materials")
            return

    stop_workers()
    _uv_changes.clear()
    _job_dir = tempfile.mkdtemp(prefix="blendermania-export-")

    batch = CustomImporter.begin_batch(exporting=True)
    for coll in colls:
        index = batch.add_entry(coll.name, coll.name)
        batch.first_objects[index] = next((o.name for o in get_item_collection_objects(coll)), "")
    CustomImporter._mirror_batch(batch, rebuild=True)

    count = _worker_count(colls)
    debug(f"exporting {len(colls)} collections in {count} background process(es)")
    jobs = list(enumerate(colls))
    for number in range(count):
        try:
            _workers.append(_Worker(_job_dir, number, jobs[number::count]))
        except OSError as err:
            for index, coll in jobs[number::count]:
                CustomImporter.queue_failed_entry(index, coll.name, f"Could not start a background Blender: {err}")


def stop_workers() -> None:
    for worker in _workers:
        if worker.process.poll() is None:
            try:
                worker.process.kill()
            except OSError:
                pass
    _workers.clear()


def process_events(batch) -> None:
    """main thread, called by the batch timer while workers run"""
    from . import CustomImporter
    for worker in _workers:
        while not worker.events.empty():
            event = worker.events.get_nowait()
            try:
                _handle_event(batch, worker, event)
            except Exception as err:    # an exception would end the timer and leave the export running forever
                traceback.print_exc()
                if event["type"] == "exit":
                    worker.done = True
                elif event["type"] == "collection":
                    worker.pending.discard(event["index"])
                    CustomImporter.queue_failed_entry(event["index"], batch.entries[event["index"]]["name"],
                                                      f"{type(err).__name__}: {err}")
    if all(worker.done for worker in _workers):
        _workers.clear()
        batch.exporting = False


def _handle_event(batch, worker: _Worker, event: dict) -> None:
    from . import CustomImporter
    kind = event["type"]
    if kind == "message":
        debug(f"export message: {event['title']}: {event['infos']}")
        batch.messages.append((event["title"], tuple(event["infos"])))

    elif kind == "collection":
        _take_over_collection(batch, event)
        worker.pending.discard(event["index"])

    elif kind == "exit":
        worker.done = True
        if not worker.pending:
            return
        output = "\n".join(worker.tail)
        debug(f"export worker ended early (exit code {event['code']}):\n{output}")
        for index in sorted(worker.pending):
            CustomImporter.queue_failed_entry(index, batch.entries[index]["name"],
                                              f"The background Blender stopped (exit code {event['code']}).\n{output}")


def _take_over_collection(batch, event: dict) -> None:
    from . import CustomImporter
    from .ItemsExportV2 import EXPORT_SECONDS
    index = event["index"]
    name = batch.entries[index]["name_raw"]
    EXPORT_SECONDS[event["name_full"]] = event["seconds"]
    if event["uvs"]:
        _uv_changes.extend(event["uvs"])
        if not bpy.app.timers.is_registered(_take_over_uvs):
            bpy.app.timers.register(_take_over_uvs, first_interval=0.05)

    col = bpy.data.collections.get(name)
    if event["part_files"] is not None and col is not None and col.library is None:
        setattr(col, CollectionProp.SHARED_PART_FILES, event["part_files"])

    if not event["items"]:
        CustomImporter.queue_failed_entry(index, name, event["error"] or "Skipped, see the export messages")
        return

    items = {}
    for number, data in enumerate(event["items"]):
        error = data.pop("error")
        item = ExportedItem()
        for key, value in data.items():
            setattr(item, key, value)
        item.config = item.fbx_path.replace(".fbx", ".json")   # path instead of the config: only the report reads it
        batch.add_item(item, index if number == 0 else None)
        batch.first_objects[item.assigned_index] = batch.first_objects.get(index, "")
        items[item.assigned_index] = item
        if error:
            CustomImporter.queue_failed_item(item, error)
        else:
            batch.convert(item)
    batch.targets.update(CustomImporter.exported_item_targets(items))


# ---- uv maps: the export creates missing uv maps and (option) lightmaps, this file keeps them as after a direct export
def _uv_state(mesh: bpy.types.Mesh) -> str:
    h = hashlib.sha1()
    corners = np.empty(len(mesh.loops), dtype=np.int32)
    mesh.loops.foreach_get("vertex_index", corners)
    h.update(corners.tobytes())
    for layer in mesh.uv_layers:
        h.update(layer.name.encode())
        h.update(_uvs(layer).tobytes())
    return h.hexdigest()


def _uvs(layer) -> np.ndarray:
    uvs = np.empty(len(layer.uv) * 2, dtype=np.float32)
    layer.uv.foreach_get("vector", uvs)
    return uvs


def _take_over_uvs():
    """timer: applies generated uv maps, a few per tick"""
    from .ItemsExportV2 import _fix_uv_layers_name
    started, waiting = time.perf_counter(), []
    while _uv_changes and time.perf_counter() - started < UV_SECONDS_PER_TICK:
        change = _uv_changes.popleft()
        mesh = bpy.data.meshes.get(change["mesh"])
        obj  = bpy.data.objects.get(change["object"])
        if mesh is None or mesh.library is not None or obj is None or obj.data != mesh:
            continue
        if mesh.is_editmode:
            waiting.append(change)
            continue
        try:
            if _uv_state(mesh) != change["before"]:     # changed meanwhile: the user's version wins
                continue
            _fix_uv_layers_name([obj])
            if [layer.name for layer in mesh.uv_layers] != change["layers"]:
                continue
            with np.load(change["file"]) as arrays:
                for number, layer in enumerate(mesh.uv_layers):
                    layer.uv.foreach_set("vector", arrays[f"{change['key']}_{number}"])
            mesh.uv_layers.active_index = change["active"]
            mesh.update()
        except (OSError, KeyError, RuntimeError) as err:
            debug(f"generated uv maps of <{change['mesh']}> not taken over: {err}")
    _uv_changes.extend(waiting)
    if _uv_changes:
        return 0.05 if len(_uv_changes) > len(waiting) else 1.0   # only meshes in edit mode left: wait for its end
    if not _workers:
        _remove_job_dir()
    return None


def clean_up(discard_uvs: bool = False) -> None:
    """the export is over; uv maps still waiting (mesh in edit mode) keep their files until they are taken over"""
    if discard_uvs:
        _uv_changes.clear()
    if not _uv_changes:
        _remove_job_dir()


def _remove_job_dir() -> None:
    global _job_dir
    if _job_dir:
        shutil.rmtree(_job_dir, ignore_errors=True)
        _job_dir = ""


# --------------------------------------------------------------------------------------------------------------------
# in the worker
# --------------------------------------------------------------------------------------------------------------------
def _emit(kind: str, **values) -> None:
    line = f"\n{_EVENT_PREFIX}{json.dumps({'type': kind, **values})}\n"
    try:
        sys.stdout.flush()
        os.write(1, line.encode("ascii"))
    except OSError:
        os._exit(1)     # the user's Blender is gone


class _UvRecorder:
    """uv maps of the item meshes before the export, to hand over the ones it changed"""

    def __init__(self, colls: list[bpy.types.Collection], folder: str):
        self.folder = folder
        self.before: dict[str, str] = {}
        for coll in colls:
            for obj in self._objects(coll):
                if obj.data.name not in self.before:
                    self.before[obj.data.name] = _uv_state(obj.data)

    @staticmethod
    def _objects(coll) -> list[bpy.types.Object]:
        objs = get_item_collection_objects(coll)
        return [o for o in list(objs) + get_instanced_template_objects(objs)
                if o.type == "MESH" and o.data.library is None]

    def changes(self, coll, index: int) -> list[dict]:
        changes, arrays = [], {}
        path = os.path.join(self.folder, f"uv{index}.npz")
        for obj in self._objects(coll):
            mesh, before = obj.data, self.before.get(obj.data.name)
            if before is None or (after := _uv_state(mesh)) == before:
                continue
            key = f"m{len(changes)}"
            for number, layer in enumerate(mesh.uv_layers):
                arrays[f"{key}_{number}"] = _uvs(layer)
            changes.append({"mesh": mesh.name, "object": obj.name, "before": before, "file": path, "key": key,
                            "layers": [layer.name for layer in mesh.uv_layers], "active": mesh.uv_layers.active_index})
            self.before[mesh.name] = after
        if changes:
            np.savez(path, **arrays)
        return changes


class _SharedLock:
    """lock between the workers of one export (Windows mutex, freed by the system if its owner dies)"""

    def __init__(self, name: str):
        self._kernel = ctypes.WinDLL("kernel32")
        self._kernel.CreateMutexW.restype = ctypes.c_void_p
        self._kernel.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
        self._kernel.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        self._kernel.ReleaseMutex.argtypes = [ctypes.c_void_p]
        self._handle = self._kernel.CreateMutexW(None, 0, name)

    def __enter__(self):
        self._kernel.WaitForSingleObject(self._handle, 60_000)   # never hang on a stuck worker

    def __exit__(self, *exc):
        self._kernel.ReleaseMutex(self._handle)
        return False


def run_worker(job: dict) -> None:
    from . import ItemsIconV2
    from .CustomImporter import generate_and_save_item_config, prepare_item
    from .ItemsExportV2 import export_collections, sync_name_and_properties

    Functions.POPUP_SINK = lambda title, infos, icon: _emit("message", title=str(title), infos=[str(i) for i in infos])
    if os.name == "nt":
        ItemsIconV2.RENDER_LOCK = _SharedLock(f"Local\\{os.path.basename(job['uv_dir'])}")
    window = bpy.context.window
    window.scene = bpy.data.scenes[job["scene"]]
    window.view_layer = window.scene.view_layers[job["view_layer"]]
    Functions.nadeo_ini_settings.update(job["nadeo_ini"])
    EXPLICIT_EXPORT_COLLECTIONS.update(job["explicit"])
    sync_name_and_properties()

    index_of: dict[bpy.types.Collection, int] = {}
    for entry in job["collections"]:
        key = (entry["name"], entry["library"])
        if (col := bpy.data.collections.get(key)) is not None:
            index_of[col] = entry["index"]
    recorder = _UvRecorder(list(index_of), job["uv_dir"])
    reported: set[int] = set()

    def report(coll, items: list[ExportedItem], seconds: float, error: str = "") -> None:
        started, sent = time.perf_counter(), []
        for item in items:
            prepare_item(item)
            failure = ""
            try:
                generate_and_save_item_config(item)
            except OSError as err:
                failure = f"Could not write the item config: {err}"
            sent.append({
                "name": item.name, "name_raw": item.name_raw, "r_path": item.r_path, "item_path": item.item_path,
                "icon_path": item.icon_path, "fbx_path": item.fbx_path, "material_lib_path": item.material_lib_path,
                "game": item.game, "scale": item.scale, "target_type": item.target_type.value,
                "folder_links": item.folder_links, "origin": list(item.origin), "error": failure,
            })
        index = index_of[coll]
        reported.add(index)
        has_parts = any(item.part_files is not None for item in items)
        _emit("collection", index=index, name_full=coll.name_full, items=sent, error=error,
              uvs=recorder.changes(coll, index), seconds=seconds + time.perf_counter() - started,
              part_files=getattr(coll, CollectionProp.SHARED_PART_FILES) if has_parts else None)

    remaining = list(index_of)
    while remaining:
        try:
            export_collections(remaining, on_exported=report)
            break
        except Exception as err:   # one broken item must not stop the others
            traceback.print_exc()
            left = [c for c in remaining if index_of[c] not in reported]
            if not left:
                break
            report(left[0], [], 0.0, f"{type(err).__name__}: {err}")
            remaining = left[1:]
    sys.stdout.flush()
