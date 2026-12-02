# -*- coding: utf-8 -*-
__title__ = u"Orient\n3D"
__doc__ = (u"ตั้ง Section Box ของ 3D view ให้ตรงกับ Crop Region ของแปลนที่เปิดอยู่ "
           u"ความสูงตั้งแต่ Top ถึง View Depth ของ View Range แล้วเปิด 3D ให้เลย "
           u"(เลือก 3D view ปลายทางได้ และจำค่าล่าสุดไว้)")

# สคริปต์นี้ไม่มี shebang จึงรันด้วย IronPython engine ของ pyRevit

import re
import io
import json
from pyrevit import revit, DB, forms, script

doc = revit.doc
uidoc = revit.uidoc

VIEW_NAME = (u"{3D - " + doc.Application.Username + u"}") if doc.IsWorkshared else u"{3D}"


def _safe(s):
    return re.sub(u"[\\\\:{}\\[\\]|;<>?`~]", u"", s).strip()


FALLBACK_NAME = u"3D - " + _safe(doc.Application.Username or u"Orient")
LOOK_DOWN = True    # True = มองจากด้านบนเหมือนแปลน, False = คงมุมกล้อง 3D เดิม
PAD_FT = 0.0        # เผื่อขอบ Section Box (หน่วย ft)
TRIM_PCT = 2.0      # ตัด element ที่อยู่ไกลสุดขอบออกด้านละ x% (เฉพาะกรณีไม่ได้เปิด Crop)

OK_TYPES = (DB.ViewType.FloorPlan, DB.ViewType.CeilingPlan, DB.ViewType.EngineeringPlan)

NEW_3D_LABEL = u"+ สร้าง 3D ใหม่ (ชื่อ: {})".format(FALLBACK_NAME)


# ---------------------------------------------------------------- Settings
SETTINGS_FILE = script.get_data_file("orient3d_lastsetting", "json")


def load_settings():
    try:
        with io.open(SETTINGS_FILE, "r", encoding="utf-8") as f:
            return json.loads(f.read())
    except Exception:
        return {}


def save_settings(data):
    try:
        with io.open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            f.write(json.dumps(data, ensure_ascii=False, indent=2))
    except Exception:
        pass


# ---------------------------------------------------------------- Source plan
def get_active_plan():
    view = doc.ActiveView
    if not (isinstance(view, DB.ViewPlan) and view.ViewType in OK_TYPES):
        forms.alert(u"เปิดแปลน (Floor / Ceiling / Structural Plan) ก่อนแล้วค่อยกดปุ่มนี้ครับ",
                    exitscript=True)
    return view


# ---------------------------------------------------------------- Geometry
def get_xy_bounds(view, zmin, zmax):
    """คืน (xmin, ymin, xmax, ymax) ในพิกัดโมเดล"""
    if view.CropBoxActive:
        cb = view.CropBox
        t = cb.Transform
        xs, ys = [], []
        for x in (cb.Min.X, cb.Max.X):
            for y in (cb.Min.Y, cb.Max.Y):
                p = t.OfPoint(DB.XYZ(x, y, 0.0))
                xs.append(p.X)
                ys.append(p.Y)
        return min(xs), min(ys), max(xs), max(ys)

    items = []
    col = DB.FilteredElementCollector(doc, view.Id).WhereElementIsNotElementType()
    for el in col:
        cat = el.Category
        if cat is None or cat.CategoryType != DB.CategoryType.Model:
            continue
        bb = el.get_BoundingBox(None)
        if bb is None:
            continue
        if bb.Max.Z < zmin or bb.Min.Z > zmax:
            continue
        items.append((bb.Min.X, bb.Min.Y, bb.Max.X, bb.Max.Y))
    if not items:
        return None

    if TRIM_PCT > 0 and len(items) > 20:
        n = len(items)
        k = int(n * TRIM_PCT / 100.0)
        cxs = sorted((i[0] + i[2]) / 2.0 for i in items)
        cys = sorted((i[1] + i[3]) / 2.0 for i in items)
        xlo, xhi = cxs[k], cxs[n - 1 - k]
        ylo, yhi = cys[k], cys[n - 1 - k]
        kept = [i for i in items
                if xlo <= (i[0] + i[2]) / 2.0 <= xhi and ylo <= (i[1] + i[3]) / 2.0 <= yhi]
        if kept:
            items = kept

    return (min(i[0] for i in items), min(i[1] for i in items),
            max(i[2] for i in items), max(i[3] for i in items))


def get_z_range(view):
    """คืน (zmin, zmax, used_fallback) โดยใช้เฉพาะ Top (บน) และ View Depth (ล่าง)"""
    vr = view.GetViewRange()
    elevs = sorted(l.Elevation for l in DB.FilteredElementCollector(doc).OfClass(DB.Level))
    gen = view.GenLevel
    base = gen.Elevation if gen is not None else (elevs[0] if elevs else 0.0)

    def above(b):
        higher = [e for e in elevs if e > b + 1e-6]
        return min(higher) if higher else b + 13.0

    def below(b):
        lower = [e for e in elevs if e < b - 1e-6]
        return max(lower) if lower else b - 3.0

    def plane_z(plane, upward):
        lvl = None
        try:
            lvl = doc.GetElement(vr.GetLevelId(plane))
        except Exception:
            pass
        if lvl is not None and isinstance(lvl, DB.Level):
            return lvl.Elevation + vr.GetOffset(plane), False
        return (above(base) if upward else below(base)), True

    ztop, fb1 = plane_z(DB.PlanViewPlane.TopClipPlane, True)
    zdepth, fb2 = plane_z(DB.PlanViewPlane.ViewDepthPlane, False)

    zmin, zmax = min(ztop, zdepth), max(ztop, zdepth)
    if zmax - zmin < 0.01:
        zmax = zmin + 1.0
    return zmin, zmax, (fb1 or fb2)


# ---------------------------------------------------------------- 3D view
def find_default_view3d(cands):
    for v in cands:
        if v.Name == VIEW_NAME:
            return v
    for v in cands:
        if v.Name == FALLBACK_NAME:
            return v
    return None


def create_view3d():
    vft = None
    for t in DB.FilteredElementCollector(doc).OfClass(DB.ViewFamilyType):
        if t.ViewFamily == DB.ViewFamily.ThreeDimensional:
            vft = t
            break
    if vft is None:
        return None
    v3 = DB.View3D.CreateIsometric(doc, vft.Id)
    v3.Name = FALLBACK_NAME
    return v3


def pick_target_view3d(settings):
    """ให้ผู้ใช้เลือก 3D view ปลายทาง คืน (View3D หรือ None ถ้าต้องสร้างใหม่)"""
    cands = [v for v in DB.FilteredElementCollector(doc).OfClass(DB.View3D)
             if not v.IsTemplate]

    last_view = None
    last_uid = settings.get("view3d_uid")
    if last_uid:
        try:
            el = doc.GetElement(last_uid)
            if el is not None and isinstance(el, DB.View3D) and not el.IsTemplate:
                last_view = el
        except Exception:
            last_view = None

    # ถ้าไม่เคยเลือกมาก่อน ให้ default 3D ของ user ขึ้นบนสุด
    if last_view is None:
        last_view = find_default_view3d(cands)

    mapping = {}
    for v in cands:
        key = v.Name
        if last_view is not None and v.Id == last_view.Id:
            key = u"★ " + key
        mapping[key] = v

    names = sorted(mapping.keys(), key=lambda k: (not k.startswith(u"★"), k.lower()))

    # ถ้าไม่มี default/last เลย ให้ "สร้างใหม่" อยู่บนสุด
    if last_view is None:
        names = [NEW_3D_LABEL] + names
    else:
        names = names + [NEW_3D_LABEL]

    chosen = forms.SelectFromList.show(names, title=u"เลือก 3D view ปลายทาง",
                                       button_name=u"ตกลง", multiselect=False)
    if not chosen:
        script.exit()
    if chosen == NEW_3D_LABEL:
        return None
    return mapping[chosen]


# ---------------------------------------------------------------- Main
def main():
    settings = load_settings()
    view = get_active_plan()
    v3_target = pick_target_view3d(settings)

    zmin, zmax, fallback = get_z_range(view)
    bounds = get_xy_bounds(view, zmin, zmax)
    if bounds is None:
        forms.alert(u"ไม่พบขอบเขตของแปลนนี้ (ไม่มี Crop และไม่มี element ในมุมมอง)",
                    exitscript=True)
    xmin, ymin, xmax, ymax = bounds

    t = DB.Transaction(doc, "Orient 3D to plan")
    t.Start()
    try:
        v3 = v3_target
        if v3 is None:
            # ถ้ามี view สำรองชื่อเดียวกันอยู่แล้วให้ใช้ซ้ำ ไม่สร้างซ้ำ
            existing = [v for v in DB.FilteredElementCollector(doc).OfClass(DB.View3D)
                        if not v.IsTemplate and v.Name == FALLBACK_NAME]
            v3 = existing[0] if existing else create_view3d()
        if v3 is None:
            raise Exception(u"ไม่พบ View Family Type แบบ 3D ในโปรเจกต์")

        try:
            if v3.IsLocked:
                v3.Unlock()
        except Exception:
            pass

        bb = DB.BoundingBoxXYZ()
        bb.Min = DB.XYZ(xmin - PAD_FT, ymin - PAD_FT, zmin)
        bb.Max = DB.XYZ(xmax + PAD_FT, ymax + PAD_FT, zmax)
        v3.IsSectionBoxActive = False
        doc.Regenerate()
        v3.SetSectionBox(bb)
        v3.IsSectionBoxActive = True
        doc.Regenerate()

        if LOOK_DOWN:
            eye = DB.XYZ((xmin + xmax) / 2.0, (ymin + ymax) / 2.0, zmax + 10.0)
            v3.SetOrientation(DB.ViewOrientation3D(eye, DB.XYZ(0, 1, 0), DB.XYZ(0, 0, -1)))
        t.Commit()
    except Exception as ex:
        t.RollBack()
        forms.alert(u"สร้าง/อัปเดต 3D ไม่สำเร็จ:\n{}".format(ex), exitscript=True)

    # สำเร็จแล้วค่อย Save Last Setting
    settings["view3d_uid"] = v3.UniqueId
    settings["view3d_name"] = v3.Name
    save_settings(settings)

    try:
        uidoc.ActiveView = v3
    except Exception:
        uidoc.RequestViewChange(v3)
    for uv in uidoc.GetOpenUIViews():
        if uv.ViewId.Equals(v3.Id):
            uv.ZoomToFit()
            break

    if fallback:
        forms.alert(u"Top หรือ View Depth ของแปลนนี้เป็น Unlimited\n"
                    u"ความสูง Section Box จึงประมาณจาก Level ถัดไป/ก่อนหน้าแทนครับ")


main()