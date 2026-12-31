import io
import os
import zipfile

import bpy
import queue
import threading
import time
from mathutils import Vector, Quaternion, Matrix
import html, json
from .Wiki import wiki_url

from ..properties.PropertyIdentifiers import CollectionProp, LightProp

from ..utils.NadeoImporter import BinaryReader, HeaderChunk

from ..utils import Constants


from ..utils.ItemsExportV2Models import * 
from ..utils.Dotnet import *
from ..utils.FunctionsV2 import *
from ..utils.ItemConfigBuilder import generate_item_config

class ConvertStep():
    def __init__(self, title, additional_infos: tuple=()):
        self.title = title
        self.additional_infos = (info for info in additional_infos)

class ConvertResult():
    def __init__(self):
        self.relative_fbx_filepath = None
        self.name_raw = None
        self.mesh_returncode = None
        self.mesh_error_message = None
        self.item_returncode = None
        self.item_error_message = None
        self.convert_has_failed = None
        self.convert_steps = ()
        self.config = None
        self.embed_size = 0.0
        self.embed_refs: dict[str, float] = {}
        self.ref_notes: list[str] = []      # folder links used / created (AssetFolderLinks)
        self.ref_warnings: list[str] = []   # references the game won't load
        # bug reports (last_convert.json): the converter input of this item
        self.fbx_filepath = ""
        self.gbx_filepath = ""
        self.icon_path = ""
        self.material_lib_path = ""
        self.target_type = ""

class ItemConvert(threading.Thread):
    def __init__(self, fbxfilepath: str, 
                game: str,
                icon_path: str="",
                material_lib_path: str="",
                target_type: ItemModel = ItemModel.Prefab,
                folder_links: bool = True,
                ) -> None:
        super(ItemConvert, self).__init__() #need to call init from Thread, otherwise error
        
        
        # relative (Items/...) & absolute (C:/Users...) fbx filepaths
        self.fbx_filepath           = fix_slash( fbxfilepath ) 
        self.fbx_filepath_relative  = fix_slash("Items/" + fbxfilepath.split("/Work/Items/")[-1]) 
        
        # xm filepaths located in next to the fbx file
        # self.xml_meshparams_filepath    = self.fbx_filepath.replace(".fbx", ".MeshParams.xml")
        # self.xml_item_filepath          = self.fbx_filepath.replace(".fbx", ".Item.xml")
        # self.xml_item_filepath_relative = self.fbx_filepath_relative.replace(".fbx", ".Item.xml")
        self.cfg_filepath = self.fbx_filepath.replace(".fbx", ".json")
        
        # gbx filepaths located in Documents/Items/
        self.gbx_filepath            = self.fbx_filepath.replace("/Work/Items/", "/Items/")
        self.gbx_mesh_filepath       = self.gbx_filepath.replace(".fbx", ".Mesh.Gbx")
        self.gbx_item_filepath       = self.gbx_filepath.replace(".fbx", ".Item.Gbx")
        self.gbx_trigger_filepath    = self.gbx_filepath.replace(".fbx", ".Trigger.Shape.Gbx")
        self.gbx_shape_filepath      = self.gbx_filepath.replace(".fbx", ".Shape.Gbx")
        self.gbx_shape_filepath_old  = self.gbx_filepath.replace(".fbx", ".Shape.Gbx.old")
        self.icon_path               = icon_path
        self.material_lib_path       = material_lib_path

        self.target_type = target_type
        
        # name to display in UI and error report
        self.name     = self.fbx_filepath.split("/")[-1]
        self.name_raw = self.name.replace(".fbx", "")

        # convert statistics
        self.convert_message_mesh_shape_gbx    = None   
        self.convert_message_item_gbx          = None   
        self.convert_returncode_item_gbx       = 0      # 0 good, 1 and above bad
        self.convert_returncode_mesh_shape_gbx = 0      # 0 good, 1 and above bad
        self.convert_progress:ConvertStep      = []

        self.game = game
        self.game_is_trackmania2020 = game == "Trackmania2020"
        self.game_is_maniaplanet    = game == "ManiaPlanet"

        #self.physic_hack = physic_hack

        self.convert_is_done    = False
        self.convert_has_failed = False

        self.embed_size = 0.0
        self.embed_refs: dict[str, float] = {}  # referenced files (textures, ...) -> compressed kB
        self.folder_links = folder_links
        self.ref_notes: list[str] = []
        self.ref_warnings: list[str] = []

    
    def add_progress_step(self, step: str, additional_infos: tuple=()) -> None:
        self.convert_progress.append(ConvertStep(
                # title=f"{self.name_raw}: {step}",
                title=f"{step}",
                additional_infos = additional_infos
            ))

        if not additional_infos:
            debug(step)
        else:
            debug(step, additional_infos)
        
    
    def run(self) -> None:
        """method called when method start() is called on an instance of this class"""
        debug()
        self.add_progress_step(f"""Start convert to game {self.game}""")
        
        # trackmania 2020 convert process
        if self.game_is_trackmania2020:
            try:
                self.convert_item_gbx()
            except Exception as err:
                # e.g. blendermania-dotnet.exe missing: without this the thread dies and the item counts as converted
                self.convert_has_failed       = True
                self.convert_message_item_gbx = f"{type(err).__name__}: {err}"
                self.convert_returncode_item_gbx = 1
                self.add_progress_step("Convert to .Item.gbx failed", (self.convert_message_item_gbx,))

        
        # maniaplanet convert process
        # if self.game_is_maniaplanet:
        #     self.convert_mesh_and_shape_gbx() 
            
        #     if not self.convert_has_failed and self.physic_hack:
        #         self.hack_shape_gbx()

        #     if not self.convert_has_failed: 
        #         self.convert_item_gbx()

        #     if not self.convert_has_failed:
        #         self.pascalcase_gbx_filenames()
            
            
        if not self.convert_has_failed and self.game_is_trackmania2020:
            self.check_far_references()

        if not self.convert_has_failed:
            self.embed_size = self.get_item_embed_size()
            self.embed_refs = self.get_referenced_files_sizes()
            refs_kb = sum(self.embed_refs.values())
            self.add_progress_step(f"Convert succeeded - size = {self.embed_size:.1f} kB "
                                   f"(+{refs_kb:.1f} kB in {len(self.embed_refs)} referenced files)\n\n")
        else:
            mesh_returncode = self.convert_returncode_mesh_shape_gbx
            mesh_error_msg  = bytes(self.convert_message_mesh_shape_gbx or "", "utf-8").decode("unicode_escape")
            item_returncode = self.convert_returncode_item_gbx
            item_error_msg  = self.convert_message_item_gbx #bytes(self.convert_message_item_gbx or "", "utf-8").decode("unicode_escape") 

            errors = []

            if item_returncode > 0:
                errors.append(f"Returncode: {item_returncode}")
                errors.append(f"Original Response: {item_error_msg}")
            
            if mesh_returncode > 0:
                errors.append(f"Returncode: {mesh_returncode}")
                errors.append(f"Original Response: {mesh_error_msg}")
            
            self.add_progress_step("Convert failed\n\n", errors)
 


    def pascalcase_gbx_filenames(self) -> None:
        try:   os.rename(self.gbx_item_filepath  , re.sub(r"item\.gbx$",  "Item.Gbx",  self.gbx_item_filepath  , flags=re.IGNORECASE))
        except FileNotFoundError: pass
        try:   os.rename(self.gbx_mesh_filepath  , re.sub(r"mesh\.gbx$",  "Mesh.Gbx",  self.gbx_mesh_filepath  , flags=re.IGNORECASE))
        except FileNotFoundError: pass
        try:   os.rename(self.gbx_shape_filepath , re.sub(r"shape\.gbx$", "Shape.Gbx", self.gbx_shape_filepath , flags=re.IGNORECASE))
        except FileNotFoundError: pass
        try:   os.rename(self.gbx_trigger_filepath , re.sub(r"trigger\.shape\.gbx$", "Trigger.Shape.Gbx", self.gbx_trigger_filepath , flags=re.IGNORECASE))
        except FileNotFoundError: pass
    

    def convert_mesh_and_shape_gbx(self) -> None:
        """convert fbx to shape/mesh.gbx"""
        self.add_progress_step(f"""Convert .fbx => .Mesh.gbx and Shape.gbx""")
        
        cmd = f""""{get_nadeo_importer_path()}" Mesh "{self.fbx_filepath_relative}" """ # ex: NadeoImporter.exe Mesh /Items/myblock.fbx
        self.add_progress_step(f"""Command: {cmd}""")
        
        convert_process  = subprocess.Popen(cmd, stdout=subprocess.PIPE)
        mesh_output      = convert_process.communicate() 
        mesh_returncode  = convert_process.returncode
        convert_process.wait()
        
        self.convert_has_failed                = True if mesh_returncode > 0 else False
        self.convert_message_mesh_shape_gbx    = str(mesh_output[0], encoding="ascii")
        self.convert_returncode_mesh_shape_gbx = int(mesh_returncode)

        if not self.convert_has_failed:
            self.add_progress_step(f"""Convert to .Mesh.gbx and Shape.gbx successfully""")
        else:
            self.add_progress_step(f"""Convert to .Mesh.gbx and Shape.gbx failed""")



    def convert_item_gbx(self) -> None:
        """convert fbx to item.gbx"""
        self.add_progress_step(f"""Convert .fbx => .Item.gbx""")


        material_library_path = self.material_lib_path
        target : ItemModel = self.target_type

        optimization: OptimizationOptions = OptimizationOptions.PreferNadeoImporterStructure

        self.add_progress_step(f"""Run: run_convert_fbx_to_gbx""")
        result = run_convert_fbx_to_gbx(
            fbx_path=self.fbx_filepath,
            material_library_path=material_library_path,
            item_output_path=self.gbx_item_filepath,
            icon_path=self.icon_path,
            target=target,
            optimization=optimization
        )
        self.convert_has_failed          = not result.success
        self.convert_message_item_gbx    = result.message
        #self.convert_returncode_item_gbx = result.returncode

        if not self.convert_has_failed:
            self.add_progress_step(f"""Convert to .Item.gbx successfully""")
        else:
            self.add_progress_step(f"""Convert to .Item.gbx failed""")




    def hack_shape_gbx(self) -> None:
        """
        Hacking the shape.gbx file, only necessary for maniaplanet,
        To use custom physics with nadeo materials like StadiumPlatform,
        we need to use a workaround:
        1. convert .Mesh.gbx and .Shape.gbx, while using BaseTexture=Link in .MeshParams.xml,
        2. The generated .Mesh.gbx is now invalid, but the .Shape.gbx is valid 
        3. replace BaseTexture=Link with Link=Link in .MeshParams.xml
        4. rename the generated .Shape.gbx to .Shape.gbx.old 
        5. convert .Mesh.gbx and .Shape.gbx again with valid settings (Link=Link)
        6. replace new generated .Shape.gbx with .Shape.gbx.old
        """

        self.add_progress_step(f"""Hacking .Shape.gbx for custom physic id""")            
        self.add_old_suffix_to_shape_gbx()

        self.add_progress_step(f"""Parsing .Item.xml""")
        tree = ET.parse(self.xml_meshparams_filepath)
        root = tree.getroot()
        data = root.findall(".Materials/Material")
        
        # replace BaseTexture=xyz with Link=xyz
        for mat in data:
            if "BaseTexture" in mat.attrib:
                if not "/" in mat.get("BaseTexture", ""):
                    self.add_progress_step(f"""Replace BaseTexture= with Link= for {mat.get("name")}""")
                    mat.set("Link", mat.get("BaseTexture"))
                    del mat.attrib["BaseTexture"]   # obsolete if Link is used
                    del mat.attrib["Model"]         # obsolete if Link is used
                    del mat.attrib["PhysicsId"]     # obsolete if Link is used

        self.add_progress_step(f"""Write changes to .Item.xml""")
        tree.write(self.xml_meshparams_filepath)

        if not self.convert_has_failed: self.convert_mesh_and_shape_gbx()
        if not self.convert_has_failed: self.use_old_shape_gbx()
        # end hacking
    

    def delete_old_shape_gbx(self) -> None:
        if is_file_existing(self.gbx_shape_filepath_old):
            os.remove(self.gbx_shape_filepath_old)
            self.add_progress_step(""".Shape.gbx.old deleted""")


    def deleteShapeGbx(self) -> None:
        if is_file_existing(self.gbx_shape_filepath):
            os.remove(self.gbx_shape_filepath)
            self.add_progress_step(""".Shape.gbx deleted""")


    def use_old_shape_gbx(self) -> None:
        try:
            self.deleteShapeGbx()
            os.rename(self.gbx_shape_filepath_old, self.gbx_shape_filepath)
            self.add_progress_step(f"""Renamed .Shape.gbx.old to .Shape.gbx""")
        except FileNotFoundError as e:
            self.add_progress_step(f"""Renaming .Shape.gbx.old to .Shape.gbx failed""", [e])
            self.convert_has_failed = True
            

    def add_old_suffix_to_shape_gbx(self) -> None:
        self.delete_old_shape_gbx()
        try:
            os.rename(self.gbx_shape_filepath, self.gbx_shape_filepath_old)
            self.add_progress_step(f"""Renamed .Shape.gbx to .Shape.gbx.old""")
        except FileNotFoundError as e:
            self.add_progress_step(f"""Renaming .Shape.gbx to .Shape.gbx.old failed""", [e])
            self.convert_has_failed = True


    def overwrite_icon_item_gbx(self) -> None:
        """fix icon in item.gbx"""
        self.add_progress_step(f"""Overwrite icon in .Item.gbx""")
        
        (error, msg) = set_icon(self.gbx_item_filepath, self.icon_path)
        
        self.convert_has_failed          = error != 0
        self.convert_message_item_gbx    = msg
        self.convert_returncode_item_gbx = error

        if not self.convert_has_failed:
            self.add_progress_step(f"""Overwrite icon .Item.gbx successfully""")
        else:
            self.add_progress_step(f"""Overwrite icon .Item.gbx failed""")


    def check_far_references(self) -> None:
        """the game only loads references close enough above the item (4 up, depth + up <= 10): rewrite far ones
        through a folder link to the asset library (or only warn when folder links are off), see AssetFolderLinks"""
        from .AssetFolderLinks import fix_far_refs
        try:
            self.ref_notes, self.ref_warnings = fix_far_refs(self.gbx_item_filepath, self.folder_links)
        except Exception as err:   # never fail a convert because of the check
            self.ref_warnings = [f"reference check failed: {err}"]
        for note in self.ref_notes:
            self.add_progress_step(f"Far asset reference: {note}")
        if self.ref_warnings:
            self.add_progress_step("Far asset references (the item won't work in the editor)", tuple(self.ref_warnings))

    def get_referenced_files_sizes(self) -> dict[str, float]:
        """files the item references (Texture.Gbx, images, ...), embedded into a map together with the item"""
        from .EmbedSize import referenced_files_sizes
        roots = [p for p in (self.gbx_item_filepath, self.gbx_mesh_filepath, self.gbx_shape_filepath,
                             self.gbx_trigger_filepath) if is_file_existing(p)]
        try:
            sizes = referenced_files_sizes(roots)
            sizes.update(custom_material_texture_sizes(self.cfg_filepath, self.gbx_item_filepath, sizes))
            return sizes
        except Exception as err:  # never fail a convert because of the size estimate
            debug(f"referenced files size failed: {err}")
            return {}

    def get_item_embed_size(self):

        files = []

        if is_file_existing(self.gbx_item_filepath):     files.append(self.gbx_item_filepath)
        if is_file_existing(self.gbx_mesh_filepath):     files.append(self.gbx_mesh_filepath)
        if is_file_existing(self.gbx_shape_filepath):    files.append(self.gbx_shape_filepath)
        if is_file_existing(self.gbx_trigger_filepath):  files.append(self.gbx_trigger_filepath)

        total_size = 0.0

        # debug(f"Calculating embed size for item: {self.gbx_item_filepath}")

        try:
            for gbxfile in files:

                with open(gbxfile, "r+b") as f_item:
                    # read item file
                    item_data = f_item.read()
                    
                    try:
                        byter = BinaryReader(item_data)

                        # check version
                        (version,) = byter.unpack("<3xH")
                        if version != 6:
                            raise ValueError()
                        
                        # check class_id
                        (class_id, ) = byter.unpack("<4xI")
                        if class_id != 0x2e002000:
                            raise ValueError()

                        # header chunks
                        (user_data_size, num_headerchunks) = byter.unpack("<II")

                        chunks = []
                        icon_chunk_idx = -1

                        for i in range(num_headerchunks):
                            (chunk_id, chunk_size) = byter.unpack("<II")

                            chunk_size &= 0x7FFFFFFF # remove heavy flag
                            chunks.append(HeaderChunk(chunk_id, chunk_size))

                            if chunk_id == 0x2e001004:
                                icon_chunk_idx = i

                        if icon_chunk_idx < 0:
                            raise ValueError()

                        # read until icon chunk
                        for chunk in chunks[:icon_chunk_idx]:
                            byter.index += chunk.size

                        # overwrite icon chunk
                        old_icon_chunk_size = chunks[icon_chunk_idx].size

                        gbxfile_bytes = bytearray(
                            item_data[:byter.index] + 
                            item_data[byter.index + chunks[icon_chunk_idx].size:]
                        )
                    
                    except ValueError as err:
                        gbxfile_bytes = item_data

            
                    zip_buffer = io.BytesIO()



                    with zipfile.ZipFile(zip_buffer, "a", zipfile.ZIP_DEFLATED, False) as zip_file:
                        zip_file.writestr("the-item-or-something", gbxfile_bytes)
                        zipped_size = zip_file.getinfo("the-item-or-something").compress_size / 1000 #kb
                        total_size +=  zipped_size
                        print(gbxfile.split("/")[-1] + " = " +  str(zipped_size))

        except PermissionError as err:
            total_size = -1.0
            debug(err.strerror)

        # debug(f"Total embed size for item {self.gbx_item_filepath}: {total_size}kb")

        return total_size



_CONVERT_QUEUE = queue.Queue()      # (entry index, values of the entry, ConvertResult), filled by the convert threads
# converts running at once: with convert servers one takes ~0.1 s, more processes only cost memory
_CONVERT_THREADS = max(2, min(6, (os.cpu_count() or 4) - 1))

_TICK_SECONDS = 0.25
_MANY_ITEMS = 200               # from here on the scene is updated less often: writing a scene property makes Blender
_MANY_ITEMS_TICK_SECONDS = 1.0  # evaluate the whole scene again, slow in the big files such exports come from


class ConvertBatch:
    """
    One item export. The state lives here and is mirrored into the scene properties the panels draw: the user keeps
    working meanwhile, and an undo (Ctrl+Z) puts the scene properties back to an older state.
    """

    def __init__(self, exporting: bool):
        self.scene_name = bpy.context.scene.name
        self.exporting  = exporting         # a background export still delivers items
        self.cancelled  = False
        self.finished   = False
        self.started    = time.perf_counter()
        self.entries: list[dict] = []       # values of ConvertingItemsProperties
        self.dirty: set[int] = set()        # entries not mirrored yet
        self.items: dict[int, ExportedItem] = {}
        self.first_objects: dict[int, str] = {}   # for "Convert failed ones again"
        self.failed_objects: list[str] = []
        self.targets: dict[int, tuple[str, str, tuple]] = {}   # see exported_item_targets
        self.stored: list[tuple[str, str, tuple]] = []         # targets already written to their collection
        self.waiting: queue.Queue = queue.Queue()  # items to convert
        self.converting = 0                        # running convert threads
        self.lock = threading.Lock()
        self.mirrored = 0.0                        # time of the last _mirror_batch
        self.results: list[ConvertResult] = []
        self.messages: list[tuple[str, tuple]] = []            # (title, lines) of a background export

    def add_entry(self, name: str, name_raw: str) -> int:
        self.entries.append({"name": name, "name_raw": name_raw, "icon": "TIME", "failed": False, "converted": False})
        self.dirty.add(len(self.entries) - 1)
        return len(self.entries) - 1

    def set_entry(self, index: int, values: dict) -> None:
        self.entries[index].update(values)
        self.dirty.add(index)

    def add_item(self, item: ExportedItem, index: int | None = None) -> None:
        """index: entry that already waits for this item, None = new entry"""
        name = get_path_filename(item.fbx_path, remove_extension=True)
        if getattr(item.collection, CollectionProp.EXPORT_NAME, ""):
            name = item.name_raw            # several files of a batch can have the same export name
        if index is None:
            index = self.add_entry(name, item.name_raw)
        else:
            self.set_entry(index, {"name": name, "name_raw": item.name_raw})
        item.assigned_index = index
        self.items[index] = item

    def convert(self, item: ExportedItem) -> None:
        """start the convert of an item whose fbx, icon and config are written"""
        with self.lock:
            self.waiting.put(item)
            if self.converting >= _CONVERT_THREADS:
                return
            self.converting += 1
        threading.Thread(target=self._convert_waiting, daemon=True).start()

    def _convert_waiting(self) -> None:
        """convert thread: one item after the other until none waits"""
        while True:
            with self.lock:
                if self.waiting.empty():
                    self.converting -= 1      # with the lock: convert() starts a new thread for the next item
                    return
                item = self.waiting.get_nowait()
            convert_fbx(item, self)

    @property
    def converted(self) -> int:
        return sum(1 for e in self.entries if e["converted"])

    @property
    def failed(self) -> int:
        return sum(1 for e in self.entries if e["failed"])


_BATCH: ConvertBatch | None = None


def get_convert_batch() -> ConvertBatch | None:
    """the running or last export of this session"""
    return _BATCH


def is_batch_running() -> bool:
    return _BATCH is not None and not _BATCH.finished


def exported_item_targets(items: dict[int, ExportedItem]) -> dict[int, tuple[str, str, tuple]]:
    """entry index -> (collection name, Item.Gbx relative to Items, origin), written to the collection when the convert
    succeeds. One target per item collection: the unscaled copy (scale 1) of scaled items, else the first exported file"""
    from .FunctionsV2 import item_gbx_relative_path
    chosen: dict[str, int] = {}
    for index, item in items.items():
        current = chosen.get(item.name_raw)
        if current is None or (items[current].scale != 1 and item.scale == 1):
            chosen[item.name_raw] = index
    return {index: (name, item_gbx_relative_path(items[index].fbx_path), tuple(items[index].origin))
            for name, index in chosen.items()}


def begin_batch(exporting: bool = False) -> ConvertBatch:
    """new batch, its progress shows in the panel and the viewport header until it is finished"""
    global _BATCH
    _CONVERT_QUEUE.queue.clear()
    _BATCH = ConvertBatch(exporting)
    CONVERT_SERVERS.open()

    tm_props = get_global_props()
    tm_props.CB_converting = True
    tm_props.CB_showConvertPanel = True
    if not bpy.app.timers.is_registered(_process_convert_queue):
        bpy.app.timers.register(_process_convert_queue, first_interval=_TICK_SECONDS)
    from .HeaderMenus import track_export_progress
    track_export_progress()
    return _BATCH


def prepare_item(item: ExportedItem) -> None:
    """settings of the current file the convert needs"""
    tm_props = get_global_props()
    item.game = GAMETYPE_TRACKMANIA2020 if is_game_trackmania2020() else GAMETYPE_MANIAPLANET
    item.target_type = ItemModel.Prefab if tm_props.LI_exportTargetType == ItemModel.Prefab else ItemModel.MeshModeler
    item.material_lib_path = tm_props.ST_materialLibPath
    item.folder_links = bool(getattr(tm_props, "CB_assetFolderLinks", True))


def start_batch_convert(items: list[ExportedItem]):
    """write the config of each exported fbx and convert it in its own thread"""
    batch = begin_batch()
    debug(f"Starting batch convert of {len(items)} items")
    for item in items:
        batch.add_item(item)
        batch.first_objects[item.assigned_index] = next((o.name for o in item.objects), "")
    batch.targets = exported_item_targets(batch.items)
    _mirror_batch(batch, rebuild=True)

    for item in items:
        prepare_item(item)
        try:
            generate_and_save_item_config(item)
        except OSError as err:   # config file locked (editor, antivirus, sync tool) or folder not writable
            queue_failed_item(item, f"Could not write the item config: {err}")
            continue
        batch.convert(item)


class ConvertOverview:
    """what the panel shows of the converted items. It redraws often and an export can have thousands of items:
    read once per change, only some rows"""
    MAX_ROWS = 100

    def __init__(self, rows, sort: str = "EXPORT"):
        self.items_kb = 0.0
        self.shared_refs: dict[str, float] = {}     # files used by several items are embedded once per map
        self.warnings: dict[str, list[str]] = {}    # far reference warning / note -> names of the items
        self.notes: dict[str, list[str]] = {}
        seen, failed, waiting, done = set(), [], [], []
        for index, item in enumerate(rows):
            self.items_kb += item.embed_size
            refs = item.embed_refs
            if refs and refs not in seen:
                seen.add(refs)
                for line in refs.splitlines():
                    kb, _, path = line.partition("|")
                    try:
                        self.shared_refs[path.lower()] = float(kb)
                    except ValueError:
                        pass
            for lines, found in ((item.ref_warnings, self.warnings), (item.ref_notes, self.notes)):
                for line in lines.splitlines() if lines else ():
                    found.setdefault(line, []).append(item.name)
            (failed if item.failed else done if item.converted else waiting).append(index)
        self.count = len(failed) + len(waiting) + len(done)
        if sort == "NAME":
            names = [item.name.lower() for item in rows]
            order = sorted(range(self.count), key=names.__getitem__)
        elif sort == "SIZE":
            sizes = [item.embed_size + item.embed_refs_size for item in rows]
            order = sorted(range(self.count), key=sizes.__getitem__, reverse=True)
        elif sort == "FAILED" or self.count > self.MAX_ROWS:    # never cut off the failed ones
            order = failed + waiting + done
        else:
            order = range(self.count)
        self.rows = order[:self.MAX_ROWS]


_overview: tuple = (None, None)     # (state it was made for, ConvertOverview)


def get_convert_overview() -> ConvertOverview:
    global _overview
    scene = bpy.context.scene
    tm_props, rows = scene.tm_props, scene.tm_props_convertingItems
    key = (scene.as_pointer(), id(_BATCH), len(rows), tm_props.NU_convertedRaw, tm_props.NU_convertedError,
           _BATCH.mirrored if _BATCH is not None else 0.0, tm_props.LI_convertSort)
    if _overview[0] != key:
        _overview = (key, ConvertOverview(rows, tm_props.LI_convertSort))
    return _overview[1]


def cancel_batch() -> None:
    """stop the running export: items not converted yet count as failed ("Convert failed ones again" continues)"""
    if not is_batch_running():
        return
    from . import BackgroundExport
    _BATCH.cancelled = True
    BackgroundExport.stop_workers()
    CONVERT_SERVERS.kill()
    _BATCH.exporting = False


def _mirror_batch(batch: ConvertBatch, rebuild: bool = False) -> None:
    """batch state -> scene properties"""
    scene = bpy.data.scenes.get(batch.scene_name)
    if scene is None:
        return
    tm_props, rows = scene.tm_props, scene.tm_props_convertingItems

    if rebuild or len(rows) > len(batch.entries):
        rows.clear()
    if len(rows) == 0:
        batch.dirty.update(range(len(batch.entries)))
    while len(rows) < len(batch.entries):
        rows.add()
    for index in sorted(batch.dirty):
        for key, value in batch.entries[index].items():
            setattr(rows[index], key, value)
    batch.dirty.clear()

    count, converted, failed = len(batch.entries), batch.converted, batch.failed
    values = {
        "CB_converting":           not batch.finished,
        "NU_convertCount":         count,
        "NU_convertedRaw":         converted,
        "NU_converted":            int(converted / count * 100) if count else 0,
        "NU_convertedError":       failed,
        "NU_convertedSuccess":     converted - failed,
    }
    if not batch.finished:
        values["NU_convertDurationSinceStart"] = int(time.perf_counter() - batch.started)
    for key, value in values.items():
        if getattr(tm_props, key) != value:
            setattr(tm_props, key, value)

    failed_objects = scene.tm_props_failed_converts.objects
    if rebuild or len(failed_objects) != len(batch.failed_objects):
        failed_objects.clear()
        for name in batch.failed_objects:
            failed_objects.add().object = bpy.data.objects.get(name)


@bpy.app.handlers.persistent
def _on_undo(*_args) -> None:
    """undo / redo restored older scene properties: progress, and where the exported items are"""
    if _BATCH is None:
        try:
            get_global_props().CB_converting = False
        except AttributeError:
            pass
        return
    from .FunctionsV2 import store_exported_item_info
    _mirror_batch(_BATCH, rebuild=not _BATCH.finished)
    for target in _BATCH.stored:
        store_exported_item_info(*target)


@bpy.app.handlers.persistent
def _on_load_pre(*_args) -> None:
    """another file is opened: its scene has nothing to do with the running export"""
    global _BATCH, _overview
    from . import BackgroundExport
    _overview = (None, None)
    cancel_batch()
    BackgroundExport.clean_up(discard_uvs=True)
    _BATCH = None


def _handlers():
    handlers = bpy.app.handlers
    return ((handlers.undo_post, _on_undo), (handlers.redo_post, _on_undo), (handlers.load_pre, _on_load_pre))


def register_convert_batch() -> None:
    for handler_list, func in _handlers():
        handler_list.append(func)


def unregister_convert_batch() -> None:
    _on_load_pre()
    CONVERT_SERVERS.kill()
    for handler_list, func in _handlers():
        if func in handler_list:
            handler_list.remove(func)
    if bpy.app.timers.is_registered(_process_convert_queue):
        bpy.app.timers.unregister(_process_convert_queue)


def plan_item(item: ExportedItem) -> dict | None:
    """save config next to the (already exported) fbx and run the dotnet planner, no gbx is generated"""
    item.game = GAMETYPE_TRACKMANIA2020 if is_game_trackmania2020() else GAMETYPE_MANIAPLANET
    item.material_lib_path = get_global_props().ST_materialLibPath
    item.for_plan = True
    generate_and_save_item_config(item)

    res = run_plan_fbx_to_gbx(
        fbx_path=item.fbx_path,
        material_library_path=item.material_lib_path,
        item_output_path=item.item_path,
        icon_path=item.icon_path,
        target=ItemModel.Prefab,
        optimization=OptimizationOptions.PreferNadeoImporterStructure,
    )
    if not res.success:
        debug(f"plan failed for {item.name}: {res.message}")
        return None
    return json.loads(res.stdout)  # stdout only, never res.message

CUSTOM_MATERIAL_IMAGE_FIELDS = ("ColorImage", "NormalImage", "RoughnessImage", "SelfIllumImage", "EnergyImage")


def custom_material_texture_sizes(cfg_filepath: str, item_filepath: str, known: dict[str, float]) -> dict[str, float]:
    """own .dds files of custom materials (ImgFile assets), embedded into maps with the item.
    They are plain path strings in the material (UserTextures), not in the GBX reference table, so the reference
    scan misses them; read from the item config instead. Game textures (GameTexture) ship with the game."""
    import os
    from .EmbedSize import compressed_size_kb
    try:
        with open(cfg_filepath, encoding="utf-8") as f:
            cfg = json.load(f)
    except (OSError, ValueError):
        return {}
    assets = {a.get("Id"): a for a in cfg.get("Assets") or []}
    known_keys = {os.path.normcase(os.path.abspath(p)) for p in known}
    item_dir = os.path.dirname(os.path.realpath(item_filepath))  # converter writes paths for the real location
    result: dict[str, float] = {}
    for mat in cfg.get("Materials") or []:
        if mat.get("Type") != "Custom":
            continue
        for field in CUSTOM_MATERIAL_IMAGE_FIELDS:
            asset = assets.get(mat.get(field))
            if not asset or asset.get("Type") != "ImgFile" or not asset.get("Path"):
                continue
            path = asset["Path"]
            if not os.path.isabs(path):
                path = os.path.join(item_dir, path)
            path = os.path.normpath(path)
            key = os.path.normcase(path)
            if key in known_keys or not os.path.isfile(path):
                continue
            known_keys.add(key)
            result[path] = compressed_size_kb(path)
    return result


def generate_and_save_item_config(item: ExportedItem) -> None:
    """generate item config and save it to json file next to the fbx"""
    item.config = generate_item_config(item)
    cfg_save_path = item.fbx_path.replace(".fbx", ".json")
    _save_item_config(item.config, cfg_save_path)
    _report_asset_problems(item.name_raw or item.name)


def _report_asset_problems(item_name: str) -> None:
    """assets (bitmaps/images of texture sets, trees, particle fx) the config could not resolve,
    and values the config generation had to leave out (unknown ids, references to objects that are not exported)"""
    from .ItemConfigBuilder import DROPPED_ASSETS, CONFIG_WARNINGS, TREE_UV_WARNINGS
    if not DROPPED_ASSETS and not CONFIG_WARNINGS and not TREE_UV_WARNINGS:
        return
    problems = list(DROPPED_ASSETS)
    warnings = list(CONFIG_WARNINGS)
    uv_hints = list(TREE_UV_WARNINGS)
    for name, hint in uv_hints:
        debug(f"tree uv maps in {item_name}: {name}: {hint}")
    for name, reason in problems:
        debug(f"asset problem in {item_name}: {name}: {reason}")
    for name, reason in warnings:
        debug(f"config warning in {item_name}: {name}: {reason}")
    from . import Functions
    if Functions.POPUP_SINK is not None:
        for title, entries in (("Assets can't be used in game", problems), ("Settings left out of the export", warnings),
                               ("Tree UV maps don't fit the texture set kind", uv_hints)):
            if entries:
                show_report_popup(f"<{item_name}>: {title}", tuple(f"{name}: {text}" for name, text in entries))
        return
    if bpy.app.background:
        return

    def draw(self, context):
        lay = self.layout
        if problems:
            lay.label(text=f"<{item_name}>: {len(problems)} asset(s) can't be used in game:")
            for name, reason in problems[:12]:
                lay.label(text=f"  - {name}: {reason}", icon="ERROR")
            if len(problems) > 12:
                lay.label(text=f"  ... and {len(problems) - 12} more")
            lay.label(text="Missing libraries: Asset Library panel > Check Missing Files")
        if uv_hints:
            lay.label(text=f"<{item_name}>: tree UV maps don't fit the texture set kind (exported anyway):")
            for name, hint in uv_hints[:12]:
                lay.label(text=f"  - {name}: {hint}", icon="UV")
            if len(uv_hints) > 12:
                lay.label(text=f"  ... and {len(uv_hints) - 12} more")
            lay.label(text="UV maps count by position: 1 texture, 2 unwrap (Bark) / card data (Leaves), 3 extra")
        if warnings:
            lay.label(text=f"<{item_name}>: {len(warnings)} setting(s) were left out of the export:")
            for name, reason in warnings[:12]:
                lay.label(text=f"  - {name}: {reason}", icon="ERROR")
            if len(warnings) > 12:
                lay.label(text=f"  ... and {len(warnings) - 12} more")

    bpy.context.window_manager.popup_menu(draw, title="Asset problems" if problems else "Export warnings", icon="ERROR")

def _save_item_config(config: ItemConfig, filepath: str) -> None:
    """save item config to json file"""
    cfg_dict = item_config_to_dict(config)
    with open(filepath, "w", encoding="utf-8") as f:
        # one-shot dumps without indent = C encoder; json.dump / indent use the Python one (~1 s per item with a big fx)
        f.write(json.dumps(cfg_dict, ensure_ascii=False, separators=(",", ":")))

def _process_convert_queue():
    """timer (main thread): take over finished converts, returns None (stops) when the batch is done"""
    batch = _BATCH
    if batch is None or batch.finished:
        return None

    if batch.exporting:
        from . import BackgroundExport
        BackgroundExport.process_events(batch)

    from .FunctionsV2 import store_exported_item_info
    # before reading the queue: a thread that ended by now has queued its result
    working = batch.exporting or batch.converting > 0
    if working and len(batch.entries) > _MANY_ITEMS and time.perf_counter() - batch.mirrored < _MANY_ITEMS_TICK_SECONDS:
        return _TICK_SECONDS

    while not _CONVERT_QUEUE.empty():
        index, values, result = _CONVERT_QUEUE.get_nowait()
        batch.results.append(result)
        batch.set_entry(index, values)
        if values["failed"]:
            batch.failed_objects.append(batch.first_objects.get(index, ""))
        elif (target := batch.targets.get(index)) is not None:
            store_exported_item_info(*target)
            batch.stored.append(target)

    if not working:
        _finish_batch(batch)
    _mirror_batch(batch)
    batch.mirrored = time.perf_counter()
    return None if batch.finished else _TICK_SECONDS


def _finish_batch(batch: ConvertBatch) -> None:
    from . import BackgroundExport
    batch.finished = True
    CONVERT_SERVERS.close()
    BackgroundExport.clean_up()
    for index, entry in enumerate(batch.entries):
        if not entry["converted"]:
            message = "Cancelled" if batch.cancelled else "The export of this item stopped unexpectedly"
            batch.results.append(_failed_result(entry["name"], message))
            batch.set_entry(index, _failed_values(entry["name"]))
            batch.failed_objects.append(batch.first_objects.get(index, ""))

    tm_props = get_global_props()
    tm_props.NU_prevConvertDuration = int(time.perf_counter() - batch.started)
    debug(f"export finished: {len(batch.entries)} items, {batch.failed} failed, "
          f"{time.perf_counter() - batch.started:.1f} s")

    _write_convert_report(results=batch.results)
    try:
        from .BugReport import save_last_convert
        save_last_convert(batch.results)
    except Exception as e:
        debug(f"saving last convert info for bug reports failed: {e}")
    if batch.messages:
        show_export_messages(batch)


def show_export_messages(batch: ConvertBatch) -> None:
    """warnings and skipped items of a background export, together in one popup"""
    lines: list[str] = []
    for title, infos in batch.messages:
        lines += [f"{title}:", *(f"    {info}" for info in infos)]
    limit = 40
    more = (f"... and {len(lines) - limit} more lines (see the log)",) if len(lines) > limit else ()
    show_report_popup(f"Export messages ({len(batch.messages)})", (*lines[:limit], *more), "ERROR")


import html
import json

REPORT_EXTRA_CSS = """
.result-wrapper {
    display: grid !important;
    grid-template-columns: minmax(0, 1fr) minmax(0, 1.5fr);
    gap: 16px 24px;
    align-items: start;
}
.result-wrapper .full-row { grid-column: 1 / -1; }
.config-box {
    font-family: Consolas, Menlo, monospace;
    font-size: 0.85rem;
    line-height: 1.45;
    padding: 12px 16px;
    background: rgba(0,0,0,.35);
    border-radius: 6px;
    max-height: 600px;
    overflow: auto;
    box-sizing: border-box;
}
.config-box div { white-space: pre-wrap; overflow-wrap: anywhere; }
pre.item-error-message {
    white-space: pre-wrap !important;
    word-break: break-word;
    padding: 10px 12px;
    border-left: 3px solid #e55;
    background: rgba(255,80,80,.08);
}
@media (max-width: 1000px) {
    .result-wrapper { grid-template-columns: minmax(0, 1fr); }
}
"""


def _esc(value) -> str:
    return html.escape(str(value if value is not None else ""))


def _html_steps(steps) -> str:
    out = ""
    for step in steps:
        subs = "".join(
            f"<li>{_esc(s).replace(chr(10), '<br />')}</li>"
            for s in step.additional_infos
        )
        sub_ul = f"<ul>{subs}</ul>" if subs else ""
        out += f"<li>{_esc(step.title)}{sub_ul}</li>"
    return out


def _html_error(r: "ConvertResult") -> str:
    msg = (r.item_error_message or "").strip()
    if not msg:
        return "<h3>Error</h3><p>Convert failed, no error message returned.</p>"
    return f"""
        <h3>Error</h3>
        <pre class="item-error-message">{_esc(msg)}</pre>"""


def _config_to_text(config) -> str:
    if isinstance(config, str):   # path of the config file (item of a background export)
        with open(config, encoding="utf-8") as f:
            return json.dumps(json.load(f), indent=2, ensure_ascii=False)

    cfg = item_config_to_dict(config)

    # in case the converter already returned a JSON string
    if isinstance(cfg, str):
        try:
            cfg = json.loads(cfg)
        except ValueError:
            return cfg

    return json.dumps(cfg, indent=2, default=str, ensure_ascii=False)


def _html_config(config) -> str:
    if config is None:
        return ""
    try:
        text = _config_to_text(config)
    except Exception as e:
        text = f"<config could not be serialized: {e}>"

    lines = []
    for line in text.split("\n"):
        indent  = len(line) - len(line.lstrip(" "))
        content = html.escape(line.strip()) or "&nbsp;"
        lines.append(f'<div style="padding-left:{indent}ch">{content}</div>')

    return f"""
        <h3>Config</h3>
        <div class="config-box">{"".join(lines)}</div>"""


def _html_result(r: "ConvertResult") -> str:
    path  = _esc(r.relative_fbx_filepath).replace("/", "<span class='slash'>/</span>")
    steps = _html_steps(r.convert_steps)

    steps_block = f"""
        <div class="result-text full-row">
            <h3>Conversion Log:</h3>
            <ul class="progress-steps">{steps}</ul>
        </div>""" if steps else ""

    return f"""
    <div class="result-wrapper">
        <div class="result-text full-row">
            <h2 class="item-name">{_esc(r.name_raw)}</h2>
            <p class="item-path">{path}</p>
            <hr>
        </div>

        <div class="result-text">
            {_html_error(r)}
        </div>

        <div class="result-text">
            {_html_config(r.config)}
        </div>

        {steps_block}
    </div>"""

def _write_convert_report(results: list["ConvertResult"]) -> None:
    """generate status html file of converted fbx files"""
    failed      = [r for r in results if r.convert_has_failed]
    errors      = len(failed)
    converted   = len(results)
    result_list = "".join(_html_result(r) for r in failed)
    addon       = get_addon_path()

    full_html = f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Convert Report</title>
    <link rel="stylesheet" href="file://{addon}assets/convert_report/google-code-prettify/prettify.css">
    <script src="file://{addon}assets/convert_report/google-code-prettify/run_prettify.js?autoload=true&amp;skin=sunburst&amp;lang=css"></script>
    <link rel="stylesheet" href="file://{addon}assets/convert_report/google-code-prettify/sunburst.css">
    <link rel="stylesheet" href="file://{addon}assets/convert_report/report.css">
    <style>{REPORT_EXTRA_CSS}</style>
</head>
<body>
    <main>
        <header><h1>Failed converts: {errors} of {converted}</h1></header>
        {result_list}
    </main>

    <div id="this-is-fine"></div>

    <div id="help-buttons">
        <a href="https://discord.com/channels/891279104794574948/921509901077975060" class="btn" target="_blank" id="ask-for-help">Help on Discord</a>
        <a href="{wiki_url("troubleshooting", extended=True)}" target="_blank" class="btn" id="documentation">Open Documentation</a>
        <a href="#" onclick="focusBlenderAndCloseErrorReport(); return false;" class="btn" id="close-page">Back to Blender</a>
    </div>

    <script>
    window.focusBlenderAndCloseErrorReport = async function() {{
        try {{
            await fetch("http://localhost:42069/focus_blender", {{ mode: "no-cors" }});  // opaque response, the server sends no CORS header
            window.close();
        }} catch {{
            alert("error: blender server is not running");
        }}
    }};
    </script>
</body>
</html>"""

    try:
        with open(fix_slash(PATH_CONVERT_REPORT), "w", encoding="utf-8") as f:
            f.write(full_html)
    except FileNotFoundError:
        show_report_popup(
            "Writing file failed",
            [
                "Can not write report file in user dir",
                "Try to run Blender once as administrator",
            ],
        )

def _failed_result(name: str, message: str) -> ConvertResult:
    result = ConvertResult()
    result.name_raw = name
    result.relative_fbx_filepath = ""
    result.item_error_message = message
    result.item_returncode = 1
    result.mesh_returncode = 0
    result.convert_has_failed = True
    result.convert_steps = [ConvertStep("Export failed", (message,))]
    return result


def _failed_values(name: str) -> dict:
    return {"name": name, "icon": "FILE_FONT", "failed": True, "converted": True, "convert_duration": 0,
            "embed_size": 0.0, "embed_refs_size": 0.0, "embed_refs": ""}


def queue_failed_entry(index: int, name: str, message: str) -> None:
    """an entry whose export failed before there was anything to convert"""
    _CONVERT_QUEUE.put((index, _failed_values(name), _failed_result(name, message)))


def queue_failed_item(item: ExportedItem, message: str) -> None:
    """report an item as failed without starting a convert (shows up in the panel and the convert report)"""
    result = _failed_result(get_path_filename(item.fbx_path, remove_extension=True), message)
    result.relative_fbx_filepath = fix_slash("Items/" + item.fbx_path.split("/Work/Items/")[-1])
    result.fbx_filepath = fix_slash(item.fbx_path)
    result.config = getattr(item, "config", None)
    _CONVERT_QUEUE.put((item.assigned_index, _failed_values(result.name_raw), result))


def convert_fbx(item: ExportedItem, batch: ConvertBatch) -> None:
    try:
        _convert_fbx(item, batch)
    except Exception as err:   # without a result the entry would wait until the end of the batch
        queue_failed_item(item, f"{type(err).__name__}: {err}")


def _convert_fbx(item: ExportedItem, batch: ConvertBatch) -> None:

    name = get_path_filename(item.fbx_path, remove_extension=True)

    conversion = ItemConvert(
        fbxfilepath=item.fbx_path, 
        game=item.game, 
        icon_path=item.icon_path,
        material_lib_path=item.material_lib_path,
        target_type=item.target_type,
        folder_links=getattr(item, "folder_links", True))
    if batch.cancelled:
        return
    current_convert_timer = Timer()
    current_convert_timer.start()
    conversion.start() #start the convert (call internal run())
    conversion.join()  #waits until the thread terminated (function/convert is done..)

    result = ConvertResult()
    result.name_raw = conversion.name_raw
    result.relative_fbx_filepath = conversion.fbx_filepath_relative
    result.mesh_error_message    = conversion.convert_message_mesh_shape_gbx
    result.mesh_returncode       = conversion.convert_returncode_mesh_shape_gbx
    result.item_error_message    = conversion.convert_message_item_gbx
    result.item_returncode       = conversion.convert_returncode_item_gbx
    result.convert_steps         = conversion.convert_progress
    result.convert_has_failed    = conversion.convert_has_failed
    result.config                = item.config
    result.embed_size            = conversion.embed_size
    result.embed_refs            = conversion.embed_refs
    result.ref_notes             = conversion.ref_notes
    result.ref_warnings          = conversion.ref_warnings
    result.fbx_filepath          = conversion.fbx_filepath
    result.gbx_filepath          = conversion.gbx_item_filepath
    result.icon_path             = conversion.icon_path or ""
    result.material_lib_path     = conversion.material_lib_path or ""
    result.target_type           = str(getattr(conversion.target_type, "value", conversion.target_type) or "")

    debug(f"convert done for index {item.assigned_index}, embed size: {result.embed_size}kb")

    failed = True if conversion.convert_has_failed else False
    icon   = "CHECKMARK" if not failed else "FILE_FONT"
    

    update = {
        "name": name,
        "icon": icon,
        "failed": failed,
        "converted": True,
        "convert_duration": int(current_convert_timer.stop()),
        "embed_size": result.embed_size,
        "embed_refs_size": sum(result.embed_refs.values()),
        "embed_refs": "\n".join(f"{kb:.3f}|{path}" for path, kb in result.embed_refs.items()),
        "ref_notes": "\n".join(result.ref_notes),
        "ref_warnings": "\n".join(result.ref_warnings),
    }

    if not batch.cancelled or not failed:   # a convert stopped by the cancel is reported as cancelled
        _CONVERT_QUEUE.put((item.assigned_index, update, result))
