"""Attribute dropdown lists as a plain CSV (open it in Excel, edit, save):
layer,field,code,label,source
A row set for (layer, field) becomes a dropdown; layer '*' applies to any layer having that field.
The CSV wins over the GDB's own domains, so corrections made here take effect."""
import csv
import os
import re
from collections import OrderedDict
from osgeo import gdal, ogr

gdal.UseExceptions()
HEADER = ["layer", "field", "code", "label", "source", "parent_field", "parent_code"]


def _seq(first_prefix, count):
    return {str(i + 1): f"{first_prefix + i:02d}" for i in range(count)}


# class code -> sub-class code prefix (the NN of NN-MM), per SDMS layer
_BF = _seq(6, 16)
_BF.update({"17": "24", "18": "25", "19": "26", "20": "31", "21": "32", "22": "33"})
_ULU = _seq(6, 16)
_ULU.update({"17": "22", "18": "23", "19": "24", "20": "25", "21": "26", "22": "27",
             "23": "28", "24": "29", "25": "30", "26": "31", "27": "32", "28": "33"})
CLASS_PREFIX = {
    "BuildingFootprint": ("Class", _BF),
    "ULU_POLY": ("Class", _ULU),
    "ULU_Pnt": ("Class", {"1": "24", "2": "15", "3": "33"}),
}


def _tidy(domain):
    s = re.sub(r"^(Footprint|LULC)_", "", domain.strip())
    s = re.sub(r"_?(Sub_?Class|Subclass)$", "", s, flags=re.I)
    return s.replace("_", " ").strip()


def export_from_gdb(gdb, csv_path):
    """One row per coded-value domain entry of every field. Layers whose Sub_Class domain is
    one of many Footprint_*/LULC_* families get the merged family list (labels prefixed)."""
    ds = gdal.OpenEx(gdb, gdal.OF_VECTOR)
    fam = {"Footprint_": OrderedDict(), "LULC_": OrderedDict()}
    for n in ds.GetFieldDomainNames() or []:
        d = ds.GetFieldDomain(n)
        if d.GetDomainType() != ogr.OFDT_CODED or not re.search(r"sub_?class", n, re.I):
            continue
        nn = re.sub(r"^Footorint_", "Footprint_", n)   # the GDB has this domain name misspelt
        for pre in fam:
            if nn.startswith(pre) and "_Pnt_" not in nn and "_P&SB" not in nn:
                for c, lab in d.GetEnumeration().items():
                    fam[pre].setdefault(c.replace("_", "-"), f"{_tidy(nn)} › {lab}")
    rows = []
    for i in range(ds.GetLayerCount()):
        lyr = ds.GetLayer(i)
        defn = lyr.GetLayerDefn()
        for j in range(defn.GetFieldCount()):
            f = defn.GetFieldDefn(j)
            dn = f.GetDomainName()
            if not dn:
                continue
            d = ds.GetFieldDomain(dn)
            if d.GetDomainType() != ogr.OFDT_CODED or not len(d.GetEnumeration()):
                continue
            ent = list(d.GetEnumeration().items())
            src = f"GDB domain {dn.strip()}"
            if f.GetName().lower() == "sub_class":
                for pre in fam:
                    if dn.startswith(pre) and lyr.GetName() in ("BuildingFootprint", "ULU_POLY", "ULU_Pnt"):
                        ent = list(fam[pre].items()); src = f"GDB domains {pre}* merged"
            for c, lab in ent:
                rows.append([lyr.GetName(), f.GetName(), c, lab, src])
    names = set(ds.GetFieldDomainNames() or [])

    def dom(n):
        d = ds.GetFieldDomain(n) if n in names else None
        return list(d.GetEnumeration().items()) if d is not None and d.GetDomainType() == ogr.OFDT_CODED else []

    have = {(r[0].lower(), r[1].lower()) for r in rows}
    layers = {ds.GetLayer(i).GetName() for i in range(ds.GetLayerCount())}
    infer = [  # fields the GDB leaves without a domain
        ("BuildingFootprint", "Class", dom("Building_Footprint_Class"), "inferred: Building_Footprint_Class"),
        ("ULU_POLY", "Class", dom("LULC_Class"), "inferred: LULC_Class"),
        ("ULU_POLY", "Sub_class", list(fam["LULC_"].items()), "inferred: LULC_* domains merged"),
        ("ULU_Pnt", "Class", dom("LULC_Pnt_Class"), "inferred: LULC_Pnt_Class"),
        ("ULU_Pnt", "Sub_Class", dom("LULC_Point Sub Class"), "inferred: LULC_Point Sub Class"),
        ("Slum_Pnt", "Sub_Class", dom("LULC_Slum_Sub_Class"), "inferred: LULC_Slum_Sub_Class"),
        ("Landfill_Dumpyard_Pnt", "Sub_Class", dom("LULC_Solid_Waste_Management_Subclass"),
         "inferred: LULC_Solid_Waste_Management_Subclass"),
    ]
    for lyr, fld, ent, note in infer:
        if lyr in layers and ent and (lyr.lower(), fld.lower()) not in have:
            rows += [[lyr, fld, c, lab, note] for c, lab in ent]
    # Code carries the sub-class code, so offer the same list for it
    sub = {}
    for r in rows:
        if r[1].lower() == "sub_class":
            sub.setdefault(r[0], []).append(r)
    for lyr, rs in sub.items():
        if (lyr.lower(), "code") not in have:
            rows += [[lyr, "Code", r[2], r[3], "Code = Sub_Class code"] for r in rs]
    # corrections taken from the PDF (Drone_Design_Document, Tables 17/30/48/52)
    rows = [r for r in rows if not (r[0] == "BuildingFootprint" and r[2] == "11-09")]  # not in PDF
    src = "PDF Drone_Design_Document"
    rows += [r for r in (
        ["Garb_Coll_Pnt", "Code", "19-04", "Garbage Collection Point / Dumper", src + " Table 17"],
        ["Tree_Pnt", "Code", "27-05", "Tree", src + " Table 17"],
        ["Contour_Line", "Code", "34-01", "Contour (1 m)", src + " Table 48"],
        ["Cadastral_Poly", "Code", "36-01", "Cadastre", src + " Table 52"],
    ) if r[0] in layers]
    # cascade: which Class each sub-class code belongs to (SDMS code prefix -> class)
    out = []
    for r in rows:
        pf = pc = ""
        m = CLASS_PREFIX.get(r[0])
        if m and r[1].lower() in ("sub_class", "code") and (r[0].lower(), "sub_class") in {
                (x[0].lower(), x[1].lower()) for x in rows if x[1].lower() == "sub_class"}:
            pf = m[0]
            pc = next((cls for cls, pre in m[1].items() if r[2].startswith(pre + "-")), "")
        if pc and " › " in r[3]:      # the Class already narrows the list, so drop the group prefix
            r = r[:3] + [r[3].split(" › ", 1)[1]] + r[4:]
        out.append(r + [pf, pc])
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(HEADER)
        w.writerows(out)
    return len(out)


def load_csv(path):
    """-> {(layer_lower, field_lower): [(code, label), ...]}"""
    out = {}
    if not path or not os.path.exists(path):
        return out
    with open(path, newline="", encoding="utf-8-sig") as fh:
        for r in csv.DictReader(fh):
            if not r.get("layer") or not r.get("field") or r.get("code") is None:
                continue
            key = (r["layer"].strip().lower(), r["field"].strip().lower())
            out.setdefault(key, []).append((r["code"].strip(), (r.get("label") or r["code"]).strip()))
    return out


def load_parents(path):
    """-> {(layer_lower, field_lower): parent_field} for lists whose rows carry a parent_code."""
    out = {}
    if not path or not os.path.exists(path):
        return out
    with open(path, newline="", encoding="utf-8-sig") as fh:
        for r in csv.DictReader(fh):
            if (r.get("parent_code") or "").strip() and (r.get("parent_field") or "").strip():
                out[(r["layer"].strip().lower(), r["field"].strip().lower())] = r["parent_field"].strip()
    return out


def lookup(lists, layer, field):
    return lists.get((layer.lower(), field.lower())) or lists.get(("*", field.lower()))
