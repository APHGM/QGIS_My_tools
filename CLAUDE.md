# QGIS plugin project (HAP tools)

Repo: `APHGM/QGIS_My_tools`, branch `main`. Target: **QGIS 4.x (Qt6, Python 3.12)**, profile `%APPDATA%\QGIS\QGIS4\profiles\default`.
Deployed builds for the team: `P:\COMMON\Arun\QGIS\plugins` (not a git repo). There is **no permanent local clone** -
clone fresh into a scratch folder, work, push to `main`, deploy.

## Plugins in the repo
| Folder | Notes |
|---|---|
| `gdb_capture/` | **GDB Capture Tools** (main project): open/create File GDBs, capture forms from domains + lists CSV, palette + autosave, standard style + labels, click-to-edit / edit-attributes / delete tools, Run QC with issue list. Versioned (`metadata.txt`, `CHANGELOG.md`), help in `help.html`. |
| `HAP_Streetview/` | Google Street View in one reusable dock (patched from saccon/streetview-plugin, GPL-3). |
| `ToggleLayerVisibility/` | Isolate selected layers/groups, press again to restore (v1.2). |
| `HAPAutoSaver`, `HAPGo2Next`, `HAPMultiselect`, `LoadfromFolder`, `MergeByElementtype`, `MeasurementPlugin`, `Vertex_Navigator` | Smaller tools; each has source folder + zip. |

## Rules (standing)
- Always push work to GitHub (`main`) and rebuild/deploy zips to `P:\COMMON\Arun\QGIS\plugins`.
- Keep **only the final version** of each build (gdb_capture zip + PDF guide); delete superseded ones.
- Never put point clouds (`.laz/.las/.e57`) or data files (xlsx/csv/gdb) in the repo.
- Every gdb_capture release: bump `version=` and `changelog=` in `metadata.txt`, add a `CHANGELOG.md` entry (newest first),
  update `help.html` if behaviour changed, then run the build script. Zip name `gdb_capture_vX.Y.Z.zip`.
- Commit identity if none is set: `-c user.name=APHGM -c user.email=APHGM@users.noreply.github.com`.

## Build / test
- `"C:\Program Files\QGIS 4.4.0\apps\Python312\python.exe" tools/build_release.py [--deploy]` - zip + PDF (Edge headless), prune old, optionally deploy to P:.
- `tools\run_qgis_python.bat script.py` - run a headless QGIS script (no QGIS window) for tests. There is no system Python.
- Test on a **copy** of a GDB (`shutil.copytree`), never the shipment/working GDB. Test GDBs live under
  `P:\08_2026-27\00_GC_PILOT\01_GCGEN\PRJ_GCXX_26270XXX_20261221\` (`07_SHIPMENT`, `05_QA_&_REPORT`).
- The lists CSV QGIS uses: `...\01_Input\SOI\For reference\Ref_Data\GDB\attribute_lists.csv` (keep a `.bak-` copy before editing).

## gdb_capture gotchas learned
- Qt6/QGIS 4 enums are scoped (`QgsEditFormConfig.FeatureFormSuppress`, `Qt.CursorShape.CrossCursor`, ...).
- Form config is stored in the *project*, not the GDB. `configure_layer` must call `setLayout()` **before** grabbing `invisibleRootContainer()` (copy-on-write). `ensure_form` rebuilds stale forms (lists CSV signature in layer property `gdb_capture/lists_sig`).
- Layers are *measured* (PointM/MultiPolygonM). GDAL cannot re-save a feature with NaN M ("Cannot encode M value") - `mfix.fix_nan_m` sets NaN M to 0 before every commit.
- QGIS topological editing only moves neighbours that are in **edit mode**: the click-edit tool opens touching layers too; toggle (Ctrl+Alt+T) edits one polygon only.
- QC: `bld_cut`, `bld_class`, `lu_review` compare building vs land-use; class comparison is by normalised label because ULU and building Class codes differ.
- Hotkeys: Ctrl+Alt+E edit feature, A edit attributes, K delete, T shared vertices on/off, X save & stop, S save, D palette.
