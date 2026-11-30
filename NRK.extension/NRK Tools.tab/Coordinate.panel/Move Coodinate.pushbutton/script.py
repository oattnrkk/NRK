# -*- coding: utf-8 -*-
"""Move piles to the Shared Coordinates typed into Pile_N / Pile_E.

Edit Pile_N / Pile_E (Properties or Schedule), run this button, and every pile
whose typed N/E differs from its real position is moved (X, Y only; Z and
rotation unchanged). Uses selected piles if any, otherwise asks for pile types.
Works on IronPython 2.7 and CPython3.
"""
import json
from pyrevit import revit, DB, forms, script
from System.Collections.Generic import List

doc = revit.doc
uidoc = revit.uidoc
output = script.get_output()

cfg = script.get_config("NRK_CreateSharedParameter")
try:
    last = json.loads(cfg.get_option("last_ne", "{}"))
except Exception:
    last = {}
# names + categories from the last run of "Create Shared Parameter"
PARAM_N = last.get("name_n") or "Pile_1_N"
PARAM_E = last.get("name_e") or "Pile_2_E"
CAT_NAMES = last.get("cats") or ["Structural Foundations"]
FT_TO_M = 0.3048
TOL_M = 0.0005  # ignore differences below 0.5 mm (rounding noise)
proj_loc = doc.ActiveProjectLocation


def get_m(p):
    """parameter value in meters (Number = meters, Length = internal feet)"""
    try:
        is_len = p.Definition.GetDataType().TypeId == DB.SpecTypeId.Length.TypeId
    except Exception:
        is_len = False
    return p.AsDouble() * FT_TO_M if is_len else p.AsDouble()


def shared_en(pt):
    """internal point -> (E, N) in Shared Coordinates (feet), same as Spot Coordinate."""
    pos = proj_loc.GetProjectPosition(pt)
    return pos.EastWest, pos.NorthSouth


def solve_internal(p0, e_target, n_target):
    """Find the internal point whose shared (E, N) equals the target.

    Uses GetProjectPosition itself (numerical 2x2 Jacobian) so rotation to
    True North needs no sign assumptions. Returns None if it cannot converge.
    """
    p = p0
    for _ in range(4):
        e0, n0 = shared_en(p)
        d_e, d_n = e_target - e0, n_target - n0
        if abs(d_e) < 1e-7 and abs(d_n) < 1e-7:
            return p
        e1, n1 = shared_en(p + DB.XYZ(1, 0, 0))
        e2, n2 = shared_en(p + DB.XYZ(0, 1, 0))
        a, c = e1 - e0, n1 - n0  # d(E,N)/dX
        b, d = e2 - e0, n2 - n0  # d(E,N)/dY
        det = a * d - b * c
        if abs(det) < 1e-9:
            return None
        dx = (d * d_e - b * d_n) / det
        dy = (-c * d_e + a * d_n) / det
        p = DB.XYZ(p.X + dx, p.Y + dy, p.Z)
    e0, n0 = shared_en(p)
    ok = abs(e_target - e0) * FT_TO_M < TOL_M and abs(n_target - n0) * FT_TO_M < TOL_M
    return p if ok else None


def skip_reason(e):
    if e.Pinned:
        return "Pinned"
    if e.GroupId != DB.ElementId.InvalidElementId:
        return "อยู่ใน Group"
    if doc.IsWorkshared:
        st = DB.WorksharingUtils.GetCheckoutStatus(doc, e.Id)
        if st == DB.CheckoutStatus.OwnedByOtherUser:
            return "Workset ถูกถือโดยคนอื่น"
    return None


# ---------------------------------------------------------------- pick piles
piles = []
for eid in uidoc.Selection.GetElementIds():
    e = doc.GetElement(eid)
    if isinstance(e, DB.FamilyInstance) and e.Category is not None \
            and e.Category.Name in CAT_NAMES:
        piles.append(e)

if not piles:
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
        forms.alert("ไม่พบ Structural Foundation ในโมเดล", exitscript=True)
    picked = forms.SelectFromList.show(
        sorted(groups.keys()), multiselect=True,
        title="เลือก Type ของเสาเข็ม", button_name="OK")
    if not picked:
        script.exit()
    piles = [e for k in picked for e in groups[k]]

# ----------------------------------------------------- work out what to move
plan, skipped, failed = [], [], []
for e in piles:
    pn, pe = e.LookupParameter(PARAM_N), e.LookupParameter(PARAM_E)
    loc = e.Location
    if pn is None or pe is None or not isinstance(loc, DB.LocationPoint):
        continue
    if not (pn.HasValue and pe.HasValue):
        continue
    cur_e, cur_n = [v * FT_TO_M for v in shared_en(loc.Point)]  # meters
    if pn.StorageType != DB.StorageType.Double or pe.StorageType != DB.StorageType.Double:
        continue
    t_e, t_n = get_m(pe), get_m(pn)  # meters
    if abs(t_e - cur_e) <= TOL_M and abs(t_n - cur_n) <= TOL_M:
        continue  # already in place
    reason = skip_reason(e)
    if reason:
        skipped.append((e, reason))
        continue
    new_pt = solve_internal(loc.Point, t_e / FT_TO_M, t_n / FT_TO_M)
    if new_pt is None:
        failed.append(e)
        continue
    plan.append((e, loc.Point, new_pt, (cur_n, cur_e), (t_n, t_e)))

if not plan:
    forms.alert("ไม่มีเสาเข็มที่ค่า N/E ต่างจากตำแหน่งจริง\n(ข้าม {} ต้น, คำนวณไม่ได้ {} ต้น)".format(
        len(skipped), len(failed)), exitscript=True)

if not forms.alert("จะย้ายเสาเข็ม {} ต้นไปตามค่า {} / {}\n(Ctrl+Z ย้อนได้ทั้งหมด)".format(
        len(plan), PARAM_N, PARAM_E), yes=True, no=True):
    script.exit()

# ------------------------------------------------------------------- move
rows, errors = [], []
with revit.Transaction("Move Piles to N/E"):
    for e, old_pt, new_pt, old_ne, new_ne in plan:
        try:
            DB.ElementTransformUtils.MoveElement(
                doc, e.Id, DB.XYZ(new_pt.X - old_pt.X, new_pt.Y - old_pt.Y, 0))
        except Exception as ex:
            errors.append((e, str(ex)))
            continue
        mark = e.get_Parameter(DB.BuiltInParameter.ALL_MODEL_MARK).AsString() or "-"
        dist = old_pt.DistanceTo(DB.XYZ(new_pt.X, new_pt.Y, old_pt.Z)) * FT_TO_M
        rows.append([output.linkify(e.Id, mark),
                     "{:.3f}".format(old_ne[0]), "{:.3f}".format(old_ne[1]),
                     "{:.3f}".format(new_ne[0]), "{:.3f}".format(new_ne[1]),
                     "{:.3f}".format(dist)])

output.print_md("## Move Pile to N/E (Shared Coordinates, เมตร)")
output.print_md("ย้ายแล้ว **{}** ต้น / ข้าม **{}** / คำนวณไม่ได้ **{}** / error **{}**".format(
    len(rows), len(skipped), len(failed), len(errors)))
if rows:
    output.print_table(table_data=rows,
                       columns=["Mark", "N เดิม", "E เดิม", "N ใหม่", "E ใหม่", "ระยะย้าย (m)"])
if skipped:
    output.print_md("### ข้าม")
    output.print_table(table_data=[[output.linkify(e.Id), r] for e, r in skipped],
                       columns=["Element", "เหตุผล"])
if failed:
    output.print_md("### คำนวณพิกัดไม่ได้")
    output.print_table(table_data=[[output.linkify(e.Id)] for e in failed], columns=["Element"])
if errors:
    output.print_md("### Error")
    output.print_table(table_data=[[output.linkify(e.Id), m] for e, m in errors],
                       columns=["Element", "ข้อความ"])
