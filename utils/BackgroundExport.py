"""
Item export in background Blender processes, so the user can keep working.

The fbx export, uv unwrapping and icon renders need Blender's main thread. Doing them in steps between the user's
actions is no option: they change selection, positions and modes, and undo invalidates everything in between. So
hidden Blender processes (workers) open the .blend the export has just saved and do that part, several at once. This
Blender only reads their progress, runs the converter for each finished fbx (utils/CustomImporter ConvertBatch) and
takes over what an export changes in the file: generated uv maps, exported paths.

A worker holds the whole file. If memory could be short, the first worker starts alone and reports how much it needs,
then as many others follow as fit, see _on_worker_loaded().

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
MEMORY_RESERVE      = 0.1    # part of the memory (at least 3 GB) workers leave free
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
    def __init__(self, job_dir: str, number: int, jobs: list[tuple[int, dict]], most: int = 0):
        """jobs: (entry index, _collection_ref); most (> 0): it loads the file, reports its size and waits for
        send_jobs(), up to this many workers share the jobs then"""
        self.pending = {index for index, _ in jobs}   # entries without a result yet
        self.jobs, self.most = jobs, most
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
                "collections":  None if most else self._job_list(jobs),
                "uv_dir":       job_dir,
            }, f)

        self.process = subprocess.Popen(
            [bpy.app.binary_path, "-b", bpy.data.filepath, "--python-exit-code", "1",
             "--python", os.path.join(os.path.dirname(__file__), "BackgroundExportWorker.py"), "--", job_path],
            stdin=subprocess.PIPE if most else subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            env={**os.environ, WORKER_ENV: "1"}, creationflags=BACKGROUND_PROCESS_FLAGS)
        threading.Thread(target=self._read, daemon=True).start()

    @staticmethod
    def _job_list(jobs: list[tuple[int, dict]]) -> list[dict]:
        return [{"index": index, **ref} for index, ref in jobs]

    def send_jobs(self, jobs: list[tuple[int, dict]]) -> None:
        self.jobs, self.pending = jobs, {index for index, _ in jobs}
        try:
            self.process.stdin.write(json.dumps(self._job_list(jobs)).encode("ascii") + b"\n")
            self.process.stdin.close()
        except OSError:
            pass      # it died: its exit event reports the items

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


def _collection_ref(col: bpy.types.Collection) -> dict:
    return {"name": col.name, "library": col.library.filepath if col.library else None}


def _free_memory() -> tuple[int, int]:
    """(bytes programs can still get without slowing the computer down, all memory), (0, 0) = unknown"""
    class MemoryStatus(ctypes.Structure):
        _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                    *((name, ctypes.c_ulonglong) for name in ("total", "available", "page_total", "page_available",
                                                              "virtual_total", "virtual_available", "extended"))]
    try:
        status = MemoryStatus(dwLength=ctypes.sizeof(MemoryStatus))
        if not ctypes.WinDLL("kernel32").GlobalMemoryStatusEx(ctypes.byref(status)):
            return 0, 0
    except (OSError, AttributeError):
        return 0, 0
    # page_available: what Windows can still promise (memory + page file), can be less than the free memory
    return min(status.available, status.page_available), status.total


def _process_memory() -> int:
    """most bytes this process has needed so far, 0 = unknown"""
    class ProcessMemory(ctypes.Structure):
        _fields_ = [("cb", ctypes.c_ulong), ("faults", ctypes.c_ulong),
                    *((name, ctypes.c_size_t) for name in ("peak_working_set", "working_set", "q1", "q2", "q3", "q4",
                                                           "pagefile", "peak_pagefile"))]
    try:
        usage = ProcessMemory(cb=ctypes.sizeof(ProcessMemory))
        kernel = ctypes.WinDLL("kernel32")
        kernel.GetCurrentProcess.restype = ctypes.c_void_p
        kernel.K32GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong]
        if not kernel.K32GetProcessMemoryInfo(kernel.GetCurrentProcess(), ctypes.byref(usage), usage.cb):
            return 0
    except (OSError, AttributeError):
        return 0
    return usage.peak_pagefile


def _fitting_workers(each: int) -> int:
    """how many more workers of this size fit into the free memory"""
    free, total = _free_memory()
    reserve = max(3e9, total * MEMORY_RESERVE)
    return max(0, int((free - reserve) / (each * 1.15)))      # they grow a little while exporting


def _most_workers(colls: list[bpy.types.Collection]) -> int:
    """useful number of workers, whatever the memory"""
    if any(SharedParts.is_enabled(c) for c in colls):
        return 1     # shared part files and their index are written by one process only
    most = MAX_WORKERS_ICONS if get_global_props().CB_icon_overwriteIcons else MAX_WORKERS
    return max(1, min(most, (os.cpu_count() or 4) // 2, 1 + len(colls) // ITEMS_PER_WORKER))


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
        first_objects = [next((o.name for o in get_item_collection_objects(coll)), "") for coll in colls]

    stop_workers()
    _uv_changes.clear()
    _job_dir = tempfile.mkdtemp(prefix="blendermania-export-")

    batch = CustomImporter.begin_batch(exporting=True)
    for coll, first_object in zip(colls, first_objects):
        batch.first_objects[batch.add_entry(coll.name, coll.name)] = first_object
    CustomImporter._mirror_batch(batch, rebuild=True)

    jobs = [(index, _collection_ref(coll)) for index, coll in enumerate(colls)]
    most = _most_workers(colls)
    # a worker hardly needs more than this Blender with the same file: enough memory for all of them = start them now
    if most == 1 or os.name != "nt" or _fitting_workers(max(_process_memory(), 500_000_000)) >= most:
        debug(f"exporting {len(jobs)} collections in {most} background process(es)")
        for number in range(most):
            _start_worker(number, jobs[number::most])
    else:
        debug(f"exporting {len(jobs)} collections in up to {most} background processes, the first one shows how many fit")
        _start_worker(0, jobs, most)


def _start_worker(number: int, jobs: list[tuple[int, dict]], most: int = 0) -> None:
    from . import CustomImporter
    try:
        _workers.append(_Worker(_job_dir, number, jobs, most))
    except OSError as err:
        for index, ref in jobs:
            CustomImporter.queue_failed_entry(index, ref["name"], f"Could not start a background Blender: {err}")


def _on_worker_loaded(worker: _Worker, memory: int) -> None:
    """the first worker has the file open: its real size decides how many others start"""
    jobs = worker.jobs
    fitting = _fitting_workers(memory) if memory else 0
    count = min(worker.most, 1 + fitting)
    free, total = _free_memory()
    debug(f"exporting in {count} background process(es): each needs {memory / 1e9:.1f} GB, {free / 1e9:.1f} of "
          f"{total / 1e9:.1f} GB memory free, room for {fitting} more, useful are {worker.most}")
    worker.send_jobs(jobs[0::count])
    for number in range(1, count):
        _start_worker(number, jobs[number::count])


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
    for worker in list(_workers):     # the first one can start others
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

    elif kind == "loaded":
        _on_worker_loaded(worker, event["memory"])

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

    collections = job["collections"]
    if collections is None:
        _emit("loaded", memory=_process_memory())
        collections = json.loads(sys.stdin.buffer.readline() or b"[]")     # nothing: the user's Blender is gone
    index_of: dict[bpy.types.Collection, int] = {}
    for entry in collections:
        key = (entry["name"], entry["library"])
        if (col := bpy.data.collections.get(key)) is not None:
            index_of[col] = entry["index"]
    with parent_cache(), object_lookups():     # the export has its own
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
            item.config = None      # 1 - 2 MB with a big fx, nobody needs it any more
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
