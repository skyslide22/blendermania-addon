"""Script a background export worker runs: blender -b <file.blend> --python BackgroundExportWorker.py -- <job.json>
(started by utils/BackgroundExport.py, everything else is in there; importer/library_restore.py uses it too, with its
own module as job["worker"])"""
import importlib
import json
import sys

import addon_utils

with open(sys.argv[-1], encoding="utf-8") as f:
    job = json.load(f)

if job["addon_parent"] not in sys.path and not addon_utils.check(job["addon"])[1]:
    sys.path.insert(0, job["addon_parent"])     # not installed for this user (tests)
if not addon_utils.check(job["addon"])[1]:
    # registering after the file was loaded is fine: the saved properties are read then
    if addon_utils.enable(job["addon"], default_set=True) is None:
        importlib.import_module(job["addon"]).register()

importlib.import_module(f"{job['addon']}.{job.get('worker', 'utils.BackgroundExport')}").run_worker(job)
