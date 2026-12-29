# GDB Capture Tools (QGIS plugin)

Capture and check features for a File Geodatabase (.gdb) in QGIS 3.28+ / QGIS 4 (Qt6).

- **Open / Create GDB** - load any .gdb as grouped layers, or create an empty GDB that copies a template's schema and domains.
- **Capture form** - dropdowns from GDB domains and a lists CSV, Class -> Sub_Class cascade, mandatory fields, defaults (survey date, area, length), ward lookup from a polygon layer, reuse of last value.
- **Capture Palette** - one-click start per layer, autosave (default every 10 min), hotkeys Ctrl+Alt+1..9, 0 (resume), S (save), X (save and stop), D (palette).
- **Standard style** - colour by Sub_Class, hollow polygons (raster shows through), different line styles and point symbols per class, Code labels; buttons "Set up loaded GDB layers" and "Apply standard style" work on layers dragged in from the Browser.
- **Run QC** - checks loaded GDB layers (CRS, schema vs reference GDB, list values, Code = Sub_Class, mandatory fields, geometry, duplicates, overlaps) and writes a CSV report and a `QC_Errors` GeoPackage layer beside the GDB.

## Install
Plugins -> Manage and Install Plugins -> Install from ZIP -> the highest `releases/gdb_capture_vX.Y.Z.zip` in the repository (also copied to the team plugins folder). Open **Help** in the plugin for the user guide; release notes are in `CHANGELOG.md`, then restart QGIS.

## Dropdown lists CSV
`attribute_lists.csv` columns: `layer,field,code,label,source,parent_field,parent_code`. A row set for a layer and field becomes a dropdown; layer `*` applies to any layer with that field; rows with `parent_field` and `parent_code` appear only when the parent field has that value (Class -> Sub_Class). `attribute_lists_example.csv` shows the format.
No lists file is bundled. Copy `attribute_lists_example.csv`, replace the rows with your project's lists (for example from its specification), and choose it with *Use lists CSV...* or save it as `<gdb name>.gdb.lists.csv` beside the GDB. Edit it in Excel as text (do not double-click the CSV: Excel turns codes such as `07-01` into dates). Use *Export dropdown lists (CSV)...* to build one from the domains of a GDB.

Status: experimental (0.3.0).

## Building vs land-use checks (0.3.0)
- **bld_cut** - every building must sit inside ONE land-use polygon; a building straddling a boundary (or outside land use) is flagged so the land use can be cut at the building.
- **bld_class** - building Class must equal the Class of the land use it sits in (specification: buildings take the class of the land use they fall in).
- **lu_review** - review list of Vacant land polygons that contain buildings, are small (< 600 sq m), or are mostly surrounded by Residential. These are candidates for "Move to Residential Area/Colony / Government Asset / Private Vacant" client comments; a reviewer still decides.
