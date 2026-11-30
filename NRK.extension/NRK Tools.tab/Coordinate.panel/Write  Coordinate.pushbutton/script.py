# -*- coding: utf-8 -*-
"""Write Shared Coordinates (N/E) of elements into the N / E parameters.

Parameter names and categories come from the last run of "Create Shared
Parameter" (defaults: Pile_1_N / Pile_2_E on Structural Foundations).
Number parameters get meters; Length parameters get internal feet (auto-detected).
One element per family instance with a Location Point (e.g. piles).
Works on IronPython 2.7 and CPython3.
"""
import json
from pyrevit import revit, DB, forms, script
from System.Collections.Generic import List

doc = revit.doc
output = script.get_output()
cfg = script.get_config("NRK_CreateSharedParameter")

try:
    last = json.loads(cfg.get_option("last_ne", "{}"))
except Exception:
    last = {}
PARAM_N = last.get("name_n") or "Pile_1_N"
PARAM_E = last.get("name_e") or "Pile_2_E"
CAT_NAMES = last.get("cats") or ["Structural Foundations"]
FT_TO_M = 0.3048
DECIMALS = 3  # meters, same as Spot Coordinate display


def is_length(p):
    try:
        return p.Definition.GetDataType().TypeId == DB.SpecTypeId.Length.TypeId
    except Exception:
        return False


def set_m(p, meters):
    p.Set(meters / FT_TO_M if is_length(p) else meters)


# ----------------------------------------------------------------- collect
cat_ids = List[DB.ElementId]()
for c in doc.Settings.Categories:
    if c.Name in CAT_NAMES:
        cat_ids.Add(c.Id)
if cat_ids.Count == 0:
    forms.alert("ไม่พบ Category: " + ", ".join(CAT_NAMES), exitscript=True)

found = (DB.FilteredElementCollector(doc)
         .WherePasses(DB.ElementMulticategoryFilter(cat_ids))
         .WhereElementIsNotElementType().ToElements())

groups = {}
for e in found:
    if not isinstance(e, DB.FamilyInstance):
        continue
    key = "{} : {}".format(e.Symbol.Family.Name, e.Symbol.get_Parameter(
        DB.BuiltInParameter.SYMBOL_NAME_PARAM).AsString())
    groups.setdefault(key, []).append(e)

if not groups:
    forms.alert("ไม่พบ element ใน Category: " + ", ".join(CAT_NAMES), exitscript=True)

picked = forms.SelectFromList.show(
    sorted(groups.keys()), multiselect=True,
    title="เลือก Type ที่จะเขียนค่า N/E", button_name="OK")
if not picked:
    script.exit()
elems = [e for k in picked for e in groups[k]]

# ---------------------------------------------------- check the parameters
def bad_param(e):
    pn, pe = e.LookupParameter(PARAM_N), e.LookupParameter(PARAM_E)
    if pn is None or pe is None:
        return "missing"
    if pn.StorageType != DB.StorageType.Double or pe.StorageType != DB.StorageType.Double:
        return "type"
    return None


problems = [e for e in elems if bad_param(e)]
if problems:
    kind = bad_param(problems[0])
    if kind == "missing":
        forms.alert(
            "ไม่พบ parameter {} / {} บน {} ต้น\n"
            "ใช้ปุ่ม Create Shared Parameter สร้างและผูกกับ Category นี้ก่อน".format(
                PARAM_N, PARAM_E, len(problems)), exitscript=True)
    forms.alert("{} / {} ต้องเป็นชนิดตัวเลข (Number หรือ Length)".format(
        PARAM_N, PARAM_E), exitscript=True)

# --------------------------------------------------------------- write N/E
proj_loc = doc.ActiveProjectLocation
rows, skipped = [], []
with revit.Transaction("Write N/E"):
    for e in elems:
        loc = e.Location
        if not isinstance(loc, DB.LocationPoint):
            skipped.append(e)
            continue
        pn, pe = e.LookupParameter(PARAM_N), e.LookupParameter(PARAM_E)
        if pn.IsReadOnly or pe.IsReadOnly:
            skipped.append(e)
            continue
        pos = proj_loc.GetProjectPosition(loc.Point)  # shared coords of this point
        n_val = round(pos.NorthSouth * FT_TO_M, DECIMALS)  # meters
        e_val = round(pos.EastWest * FT_TO_M, DECIMALS)
        set_m(pn, n_val)  # N first
        set_m(pe, e_val)
        mark = e.get_Parameter(DB.BuiltInParameter.ALL_MODEL_MARK).AsString() or ""
        rows.append([output.linkify(e.Id, mark or "-"),
                     "{:.3f}".format(n_val), "{:.3f}".format(e_val)])

output.print_md("## N/E (Shared Coordinates, เมตร) -> {} / {}".format(PARAM_N, PARAM_E))
output.print_md("เขียนสำเร็จ **{}** ต้น / ข้าม **{}** ต้น".format(len(rows), len(skipped)))
if rows:
    output.print_table(table_data=rows, columns=["Mark", "N", "E"])
