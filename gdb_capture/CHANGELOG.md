# Changelog - GDB Capture Tools

Versions follow MAJOR.MINOR.PATCH. The version is in `metadata.txt`, in the zip file name
(`gdb_capture_vX.Y.Z.zip`) and in the title of the tool windows (Help -> About).

## 0.3.1 - 2026-12-29
## 0.3.22 - 2026-12-31
- **Alt + left click** on the map makes the layer of the feature under the cursor the active layer and selects it in the Layers panel (groups open to show it), like Alt+click in MicroStation. Works with any map tool; the click is not passed on to the tool. Points and lines within 10 px win, otherwise the smallest polygon containing the click. Switch off under Plugins > GDB Capture Tools.

## 0.3.21 - 2026-12-31
- Run QC now starts from a clean slate: the old summary table, issue list, highlight and the old **QC_Errors** map layer are removed before the new run (previously every run added another QC_Errors layer, and a run with no issues left the old one on the map).

## 0.3.20 - 2026-12-31
- Instant save no longer freezes QGIS after a vertex move: a topological edit that touches several layers used to start one slow GDB write per layer back-to-back (each 0.3-1 s on the network drive). Now ONE timer waits 2 s after the last change, does nothing while the mouse button is held, then saves the changed layers one by one while keeping the window responsive ("Saving BuildingFootprint to GDB (2/3)..." in the status bar).

## 0.3.19 - 2026-12-31
- **Instant save**: every GDB layer in edit mode - however editing was started (pencil, Start Capture, the click tools) - is now saved to the GDB about 1.5 s after the last change (geometry, attribute, add or delete). Switch it off under Plugins > GDB Capture Tools > "Instant save". Note: once saved, QGIS Ctrl+Z can no longer undo that change, and "discard edits" cannot bring it back.

## 0.3.18 - 2026-12-31
- QC geometry check: the error marker is now exactly on the problem. QGIS's internal validator reported segment intersections several metres off the polygon; QC now uses the exact GEOS position, and for the internal-only errors recomputes the spot from the two segments named in the message.
- QC Issues list: an invalid-geometry error zooms to that spot at 1:120 and keeps a red circle on it until you pick another row (previously it zoomed out to the whole polygon).

## 0.3.17 - 2026-12-31
- Safety net: before the **Delete feature (click)** tool or the QC **Delete feature** button removes anything, the features are copied into `<gdb name>_Deleted_Features.gpkg` next to the GDB (one table per layer, with the time and the tool that deleted them). If the backup cannot be written, nothing is deleted. To undo: open that file in QGIS, select the feature, Ctrl+C, then Ctrl+V into the live layer in edit mode.

## 0.3.16 - 2026-12-31
- QC **Issues** list: new **Delete feature** (deletes the features behind the selected issues from the GDB after confirmation - works for features with no geometry that cannot be clicked on the map) and **Set location...** (click the map to give a point feature with missing geometry its position; saved to the GDB).

## 0.3.15 - 2026-12-31
- New informative toolbar icons (database = Open/Create GDB, pencil = Start Capture, clipboard-check = Run QC, polygon with vertices = Edit feature, table+pencil = Edit attributes, trash can = Delete feature, linked polygons = Shared vertices, tag = Label settings, ? = Help, i = About). Icons are SVG files in `gdb_capture/icons/` - replace a file to change an icon.

## 0.3.14 - 2026-12-31
- Fix: editing an attribute (or geometry) of a feature in a measured (M) layer such as Communication_Pnt failed with "OGR error setting feature N: Cannot encode M value" when the feature had an empty (NaN) M value. Empty M is now set to 0 on the edited features just before saving (click-edit tools, palette autosave, Save & Stop and the pencil Save).

## 0.3.13 - 2026-12-31
- Run QC: after a run the settings (layers, checks, options) fold away so the window shows only the result table and the Issues list. **Show settings** brings them back; **Run QC again** re-runs with the same settings.

## 0.3.12 - 2026-12-31
- New **Shared vertices move together** on/off button (Ctrl+Alt+T). OFF = only the polygon you pick changes (neighbours snapped to the same vertex stay put) - use it to fix duplicate-vertex and geometry errors in a single polygon. ON (default) keeps shared boundaries joined.

## 0.3.11 - 2026-12-31
- **Run QC** now has an **Issues** list under the summary table: click a row to zoom to (and select) the error, Prev/Next to walk through them, **Mark fixed** to remove an issue you have corrected, **Re-check** to let QC re-run and remove the ones that are really fixed. Filter by check. The summary counts and the QC_Errors map layer update as you go.

## 0.3.10 - 2026-12-31
- **Edit feature (click)**: layers whose polygons or lines share a boundary with the picked feature (e.g. ULU_POLY, Road_Poly, BuildingFootprint, Cadastral) are switched to edit mode too, so with topological editing the shared vertices move together in every layer - no more editing each polygon separately.

## 0.3.9 - 2026-12-31
- New **Delete feature (click)** tool (Ctrl+Alt+K): click a feature of any GDB layer, confirm in the dialog, and it is deleted and saved to the GDB.

## 0.3.8 - 2026-12-31
- New **Edit attributes (click)** tool (Ctrl+Alt+A): click inside a polygon (or on a line / point) of any GDB layer and its capture form (dropdowns, mandatory fields) opens; OK saves to the GDB automatically. Small polygons (e.g. buildings) win over the larger land use beneath them.

## 0.3.7 - 2026-12-31
- Fix: Save & Stop via the Ctrl+Alt+X hotkey (and the palette button) left the edited feature selected/highlighted; every Save & Stop now clears all selections.

## 0.3.6 - 2026-12-31
- **Save & Stop Capture** (and Ctrl+Alt+X) now saves and stops editing on every layer being edited (including click-edit layers), clears selections and returns to Pan.

## 0.3.5 - 2026-12-31
- New **Edit feature (click)** tool (Ctrl+Alt+E): click any visible feature of any GDB layer; its layer becomes editable, the feature is selected, snapping + topological editing switch on, the Vertex tool is activated, and every edit is saved to the GDB automatically. No need to select layers first.

## 0.3.3 - 2026-12-31
- New **Label settings** button: choose what the map labels show - code, readable name, or any other field - plus order, text size and the scale labels appear at. The choice is remembered and used by "Apply standard style".

## 0.3.2 - 2026-12-31
- Standard style: map labels now show the **code and the readable name** (e.g. `28-01` / `Cropland`) from the lists CSV, so QC while panning needs no legend. Falls back to the code alone when the CSV has no names.

- New **Help / User guide** (help.html) opened from the toolbar, the Plugins menu, the Open GDB window and the QC window; **About** shows the version; version shown in window titles.
- Release zips are versioned (`gdb_capture_vX.Y.Z.zip`, kept in `releases/`) and this changelog is included in the plugin.

## 0.3.0 - 2026-12-29
- QC: new check **bld_cut** - building straddles two land-use polygons or lies outside land use (cut the land use at the building).
- QC: new check **bld_class** - building Class must equal the Class of the land use it sits in.
- QC: new check **lu_review** - review list of Vacant land that contains buildings, is small, or is mostly surrounded by Residential.

## 0.2.4 - 2026-12-28
- Capture forms are rebuilt automatically when the lists CSV changes (fixes missing dropdown entries such as Agricultural Land).

## 0.2.3 - 2026-12-28
- Fix: blank capture form on layers without "reuse last value" fields (Road_Poly, Administrative_Bnd_Poly).

## 0.2.2 - 2026-12-25
- Fix: wrong enum name for the form pop-up setting (error when loading layers).

## 0.2.1 - 2026-12-25
- Capture form and its pop-up are set up automatically when capture starts on a layer that has none (for example data captured on another PC).

## 0.2.0 - 2026-12-24
- First release: open/create GDB, capture forms, Capture Palette with autosave and hotkeys, standard style, Run QC.
