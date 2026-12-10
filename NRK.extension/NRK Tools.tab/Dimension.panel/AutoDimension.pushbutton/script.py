#! python2
# -*- coding: utf-8 -*-
__title__ = "Auto Dimension\nby Pick"
__author__ = "nrk"
__doc__ = """กดปุ่มนี้ก่อน แล้วค่อยคลิกเลือก Grid หรือ Detail Line (อย่างน้อย 2 ชิ้น)
เมื่อเลือกครบให้กด Finish ที่แถบด้านบน (หรือกด Enter)

จากนั้นคลิกเลือกตำแหน่งที่ต้องการวางเส้นบอกขนาด (Dimension)
ทิศทางของเส้นจะคำนวณให้อัตโนมัติจากวัตถุที่เลือก

ระหว่างเลือกจะคลิกติดเฉพาะ Grid และ Detail Line เท่านั้น
Element อื่นจะถูกกรองทิ้งอัตโนมัติ กด Esc เพื่อยกเลิก"""

import time
from Autodesk.Revit.DB import (
    Grid,
    DetailCurve,
    Reference,
    ReferenceArray,
    Line,
    SketchPlane,
    Plane,
    XYZ,
)
from Autodesk.Revit.UI.Selection import (
    ObjectSnapTypes,
    ObjectType,
    ISelectionFilter,
)
from Autodesk.Revit.Exceptions import OperationCanceledException
from pyrevit import revit, forms

# ตั้งเป็น True ถ้าอยากให้แสดงสรุปเวลาแต่ละขั้นตอนตอนจบ (ไว้ debug)
SHOW_TIMING = False

t_start = time.time()

doc = revit.doc
uidoc = revit.uidoc
view = doc.ActiveView


# ---------------------------------------------------------------------------
# Selection filter: ให้คลิกติดเฉพาะ Grid / Detail Line (เส้นตรง) เท่านั้น
# ---------------------------------------------------------------------------
class GridAndDetailLineFilter(ISelectionFilter):
    def AllowElement(self, element):
        if isinstance(element, Grid):
            return isinstance(element.Curve, Line)
        if isinstance(element, DetailCurve):
            return isinstance(element.GeometryCurve, Line)
        return False

    def AllowReference(self, reference, position):
        return False


# 1. ให้ผู้ใช้เลือก Grid / Detail Line หลังจากกดคำสั่งแล้ว
t_select_start = time.time()
try:
    picked_refs = uidoc.Selection.PickObjects(
        ObjectType.Element,
        GridAndDetailLineFilter(),
        "เลือก Grid หรือ Detail Line อย่างน้อย 2 ชิ้น แล้วกด Finish",
    )
except OperationCanceledException:
    # ผู้ใช้กด Esc -> ออกเงียบๆ
    picked_refs = None
t_select_end = time.time()

if not picked_refs:
    import sys
    sys.exit()

# 2. เก็บ Reference และหาทิศทางของวัตถุที่เลือก (ใช้กำหนดแนวเส้น Dimension)
ref_array = ReferenceArray()
direction_vector = None

for r in picked_refs:
    element = doc.GetElement(r)

    if isinstance(element, Grid):
        ref_array.Append(Reference(element))
        curve = element.Curve
    elif isinstance(element, DetailCurve):
        ref_array.Append(Reference(element))
        curve = element.GeometryCurve
    else:
        continue

    if curve is not None and direction_vector is None:
        p0 = curve.GetEndPoint(0)
        p1 = curve.GetEndPoint(1)
        direction_vector = p1.Subtract(p0).Normalize()

if ref_array.Size < 2:
    forms.alert(
        "ต้องเลือก Grid หรือ Detail Line อย่างน้อย 2 ชิ้น\n"
        "กรุณากดคำสั่งแล้วเลือกใหม่อีกครั้ง",
        title="Auto Dimension",
        exitscript=True,
    )

# 3. บางวิว (เช่น Drafting View / Legend) ไม่มี Work Plane ผูกไว้อัตโนมัติ
#    ต้องสร้าง/กำหนด Work Plane ให้วิวก่อน ไม่งั้น PickPoint จะ error
try:
    needs_sketch_plane = view.SketchPlane is None
except Exception:
    needs_sketch_plane = False

t_wp_start = time.time()
if needs_sketch_plane:
    try:
        with revit.Transaction("Set temporary work plane for view"):
            try:
                plane_origin = view.Origin
            except Exception:
                plane_origin = XYZ.Zero

            plane = Plane.CreateByNormalAndOrigin(view.ViewDirection, plane_origin)
            temp_sketch_plane = SketchPlane.Create(doc, plane)
            view.SketchPlane = temp_sketch_plane
    except Exception as ex:
        forms.alert(
            "ไม่สามารถตั้ง Work Plane ให้วิวนี้ได้\n\nรายละเอียด error:\n{}".format(ex),
            title="Auto Dimension - Debug",
            exitscript=True,
        )
t_wp_end = time.time()

# 4. ให้ผู้ใช้คลิกเลือกตำแหน่งที่จะวางเส้น Dimension
t_before_pick = time.time()
pick_point = None
try:
    # ใช้ getattr เพราะ "None" เป็นคำสงวนของ Python
    no_snap = getattr(ObjectSnapTypes, "None")
    pick_point = uidoc.Selection.PickPoint(
        no_snap, "คลิกเลือกตำแหน่งที่จะวางเส้นบอกขนาด"
    )
except OperationCanceledException:
    # ผู้ใช้กด Esc ตอนเลือกจุด -> ออกเงียบๆ
    pick_point = None
except Exception as ex:
    forms.alert(
        "ไม่สามารถเลือกตำแหน่งได้\n\nรายละเอียด error:\n{}".format(ex),
        title="Auto Dimension - Debug",
        exitscript=True,
    )
t_after_pick = time.time()

# 5. สร้าง Dimension ตามตำแหน่งที่เลือก
if pick_point:
    t_dim_start = time.time()
    with revit.Transaction("Auto Dimension on Pick"):
        if direction_vector is None:
            dim_direction = view.RightDirection
        else:
            # เวกเตอร์ตั้งฉากกับวัตถุ (Cross Product กับ View Direction)
            cross = direction_vector.CrossProduct(view.ViewDirection)
            # ถ้าวัตถุขนานกับ View Direction -> cross ใกล้ศูนย์ ให้ fallback
            if cross.GetLength() < 1e-6:
                dim_direction = view.RightDirection
            else:
                dim_direction = cross.Normalize()

        line_end_point = pick_point.Add(dim_direction.Multiply(0.5))

        if pick_point.DistanceTo(line_end_point) < 0.01:
            forms.alert(
                "ไม่สามารถคำนวณทิศทางเส้น Dimension ได้ (จุดสองจุดใกล้กันเกินไป)\n\n"
                "dim_direction: {}\npick_point: {}".format(dim_direction, pick_point),
                title="Auto Dimension - Debug",
                exitscript=True,
            )

        line = Line.CreateBound(pick_point, line_end_point)
        doc.Create.NewDimension(view, line, ref_array)
    t_dim_end = time.time()

    if SHOW_TIMING:
        timing_report = (
            "สรุปเวลาแต่ละขั้นตอน (วินาที):\n"
            "- รอเลือก Grid/Detail Line (รวมเวลาที่ผู้ใช้เลือก): {:.2f}\n"
            "- ตั้ง Work Plane: {:.2f}\n"
            "- รอคลิกจุด (รวมเวลาที่ผู้ใช้เล็ง): {:.2f}\n"
            "- สร้าง Dimension จริง: {:.2f}\n"
            "- รวมทั้งหมดตั้งแต่กดปุ่ม: {:.2f}"
        ).format(
            t_select_end - t_select_start,
            t_wp_end - t_wp_start,
            t_after_pick - t_before_pick,
            t_dim_end - t_dim_start,
            t_dim_end - t_start,
        )
        forms.alert(
            "สร้าง Dimension เรียบร้อยแล้วครับ!\n\n" + timing_report,
            title="Auto Dimension",
        )
