# -*- coding: utf-8 -*-
"""View Range 3D
เปิดแปลนค้างไว้ แล้วกดปุ่ม จะได้ 3D view จริงของโมเดล พร้อมแผ่นระนาบโปร่งใส
ครบทั้ง 4 ระนาบ (Top / Cut Plane / Bottom / View Depth) ปรับค่าแล้วขยับตามทันที
กด "ใช้ค่า" เพื่อเขียนกลับเข้า View Range ของแปลน
เมื่อกดปุ่ม จะมีหน้าต่างให้เลือก 3D View (มีช่อง Search) และจำ View ล่าสุดไว้ใช้ครั้งต่อไป

Engine: IronPython (ต้องใช้ IronPython engine ของ pyRevit)
"""
__title__ = "View Range\n3D"
__author__ = "NRK"
__persistentengine__ = True   # จำเป็นสำหรับหน้าต่าง modeless + DirectContext3D server

# --- bootstrap: รันโค้ดจริงใน namespace ส่วนตัว ---------------------------------
# pyRevit ล้างตัวแปร/ฟังก์ชัน global ของสคริปต์ทั้งหมดหลังสคริปต์หลักรันจบ
# แต่ callback ของ Revit (DirectContext3D) และ WPF ถูกเรียกทีหลัง -> NameError
# จึง exec โค้ดทั้งไฟล์ใน dict ของเราเอง ซึ่ง pyRevit ล้างไม่ได้
import sys as _sys0
if "__nrk_inner__" not in globals():
    _src = open(__file__, "rb").read()
    if _src[:3] == b"\xef\xbb\xbf":
        _src = _src[3:]
    # compile() ของ IronPython ไม่เคารพ coding cookie ของ str -> ภาษาไทยเพี้ยน
    # จึง decode เป็น unicode เอง และตัดบรรทัด coding ออก (unicode source ห้ามมี cookie)
    _lines = _src.decode("utf-8").split(u"\n")
    for _i in range(min(2, len(_lines))):
        if u"coding" in _lines[_i] and _lines[_i].lstrip().startswith(u"#"):
            _lines[_i] = u"#"
    _ns = {"__nrk_inner__": True, "__name__": "nrk_viewrange_inner", "__file__": __file__}
    exec(compile(u"\n".join(_lines), __file__, "exec"), _ns)
    _sys0.exit()
# ------------------------------------------------------------------------------


import os
import sys
import types
import tempfile
import traceback

import System
from System import Guid
from pyrevit import revit, DB, UI, forms, script

from Autodesk.Revit.DB import (
    Transaction, FilteredElementCollector, Level, View3D, ViewFamily,
    ViewFamilyType, BoundingBoxXYZ, XYZ, Transform, ElementId, ViewPlan,
    ViewType, PlanViewPlane, PlanViewRange, Outline, ColorWithTransparency,
    WorksharingUtils, CheckoutStatus, BuiltInParameter,
)
from Autodesk.Revit.DB.ExternalService import (
    ExternalServiceRegistry, ExternalServices, MultiServerService,
)
from Autodesk.Revit.DB.DirectContext3D import (
    DrawContext, VertexFormat, VertexFormatBits, VertexBuffer, IndexBuffer,
    EffectInstance, PrimitiveType, VertexPositionColored, IndexTriangle,
    IndexLine,
)
try:
    from Autodesk.Revit.DB.DirectContext3D import IDirectContext3DServer
except ImportError:
    from Autodesk.Revit.DB.ExternalService import IDirectContext3DServer

doc = revit.doc
uidoc = revit.uidoc

MM = 304.8                      # 1 ft = 304.8 mm
SERVER_GUID = Guid("6f3b9c1e-8a42-4d7b-9e15-2c4a7d0b5f31")
VIEW3D_NAME = "NRK_ViewRange_3D"
STATE_KEY = "__nrk_viewrange_state__"
from System.IO import Path as _NPath, File as _NFile, Directory as _NDir
import json
LOG_PATH = _NPath.Combine(_NPath.GetTempPath(), "nrk_viewrange.log")

KEYS = ["top", "cut", "bot", "depth"]
PLANES = {
    "top": PlanViewPlane.TopClipPlane,
    "cut": PlanViewPlane.CutPlane,
    "bot": PlanViewPlane.BottomClipPlane,
    "depth": PlanViewPlane.ViewDepthPlane,
}
LABELS = {
    "top": u"Top (ระนาบบนสุด)",
    "cut": u"Cut Plane (ระนาบตัด)",
    "bot": u"Bottom (ระนาบล่าง)",
    "depth": u"View Depth (ความลึกมอง)",
}
# สี R, G, B
COLORS = {
    "top": (229, 57, 53),
    "cut": (30, 136, 229),
    "bot": (251, 140, 0),
    "depth": (142, 36, 170),
}
# ชุดสีสำเร็จรูป (R, G, B)
PALETTES = {
    "default": dict(COLORS),
    "okabe": {      # Okabe-Ito: แยกออกได้แม้ตาบอดสี
        "top": (213, 94, 0), "cut": (0, 114, 178),
        "bot": (0, 158, 115), "depth": (204, 121, 167),
    },
    "blue": {       # โทนน้ำเงินไล่เฉดจากเข้ม (บน) ไปอ่อน (ล่าง)
        "top": (13, 71, 161), "cut": (33, 150, 243),
        "bot": (100, 181, 246), "depth": (160, 200, 235),
    },
}
PALETTE_NAMES = [
    ("default", u"ค่าเริ่มต้น (แดง/น้ำเงิน/ส้ม/ม่วง)"),
    ("okabe", u"ตาบอดสีแยกได้ (Okabe-Ito)"),
    ("blue", u"โทนน้ำเงินไล่เฉด"),
    ("custom", u"กำหนดเอง"),
]
# ตัวเลือกพิเศษที่แต่ละระนาบมีใน Revit
SPECIALS = {
    "top": ["above", "unlimited"],
    "cut": [],
    "bot": ["below"],
    "depth": ["below", "unlimited"],
}


LOG_BUF = []
LOG_INFO = [LOG_PATH]
LOG_FILE_ERR = [u""]


def _restore():
    """pyRevit ล้างตัวแปร global ของสคริปต์หลังรันจบ (เช่น uidoc, KEYS, MM, LOG_BUF)
    -> เรียกต้นทุก callback เพื่อใส่กลับจาก snapshot ที่เก็บไว้ใน sys.modules"""
    try:
        _sys = __import__("sys")
        st = _sys.modules.get("__nrk_viewrange_state__")
        snap = getattr(st, "snap", None)
        if snap:
            g = globals()
            added = []
            for k, v in snap.items():
                if k not in g:
                    g[k] = v
                    added.append(k)
            if added:
                st.n_restore = getattr(st, "n_restore", 0) + 1
                st.restored = sorted(set(getattr(st, "restored", [])) | set(added))
    except Exception:
        pass


def log(msg):
    _restore()
    try:
        LOG_BUF.append(msg)
        if len(LOG_BUF) > 60:
            del LOG_BUF[0]
    except Exception:
        pass
    try:
        _NFile.AppendAllText(LOG_PATH, u"{}\r\n".format(msg))
    except Exception as ex:
        try:
            LOG_FILE_ERR[0] = u"{}".format(ex)
        except Exception:
            pass


def eid_val(e):
    try:
        return int(e.Value)
    except AttributeError:
        return int(e.IntegerValue)


def special_id(name):
    try:
        return getattr(PlanViewRange, name)
    except Exception:
        return None


SP_IDS = {
    "unlimited": special_id("Unlimited"),
    "above": special_id("LevelAbove"),
    "below": special_id("LevelBelow"),
}
SP_VALS = dict((k, eid_val(v)) for k, v in SP_IDS.items() if v is not None)


# --------------------------------------------------------------------------
# ExternalEvent: ทุกอย่างที่แตะ API ต้องผ่านตัวนี้
# --------------------------------------------------------------------------
class ActionHandler(UI.IExternalEventHandler):
    def __init__(self):
        self.queue = []

    def Execute(self, uiapp):
        _restore()
        # pyRevit (persistent engine) ล้างตัวแปร uidoc/doc ของสคริปต์หลังรันจบ
        # -> ใส่กลับทุกครั้งจาก uiapp ก่อนรัน callback (ไม่งั้น NameError: uidoc)
        try:
            _g = globals()
            _g["uidoc"] = uiapp.ActiveUIDocument
            _g["doc"] = uiapp.ActiveUIDocument.Document
        except Exception:
            log("ActionHandler cannot restore uidoc/doc:\n" + traceback.format_exc())
        items = self.queue
        self.queue = []
        for fn in items:
            try:
                fn(uiapp)
            except Exception:
                log("ActionHandler error:\n" + traceback.format_exc())

    def GetName(self):
        return "NRK View Range 3D"


# --------------------------------------------------------------------------
# DirectContext3D server: วาดแผ่นระนาบโปร่งใส + เส้นขอบ ใน 3D view ที่กำหนด
# --------------------------------------------------------------------------
class _Buf(object):
    pass


# --------------------------------------------------------------------------
# สร้างรูปทรงของระนาบ (Python ล้วน แยกจาก Revit เพื่อให้ทดสอบง่าย)
# --------------------------------------------------------------------------
def _unit2(ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    L = (dx * dx + dy * dy) ** 0.5
    if L < 1e-9:
        return 0.0, 0.0
    return dx / L, dy / L


def _shrink(poly, d):
    """หดรูปสี่เหลี่ยมเข้าด้านในระยะ d ตามแนวขอบ (มุมฉาก)"""
    if d <= 0:
        return list(poly)
    n = len(poly)
    sides = []
    for i in range(n):
        a, b = poly[i], poly[(i + 1) % n]
        sides.append(((b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2) ** 0.5)
    d = min(d, 0.45 * min(sides))
    out = []
    for i in range(n):
        p, nx, pv = poly[i], poly[(i + 1) % n], poly[i - 1]
        u1 = _unit2(p[0], p[1], nx[0], nx[1])
        u2 = _unit2(p[0], p[1], pv[0], pv[1])
        out.append((p[0] + d * (u1[0] + u2[0]), p[1] + d * (u1[1] + u2[1])))
    return out


def _lerp2(p, q, t):
    return (p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t)


def _dash_segments(L, dash, gap):
    segs, pos = [], 0.0
    while pos < L:
        segs.append((pos / L, min(pos + dash, L) / L))
        pos += dash + gap
    return segs


def build_geometry(rect, planes, keys, alpha, border_ft, highlight, show_zones):
    """คืน (verts, tris)
    verts = [(x, y, z, r, g, b, transparency)], tris = [(i0, i1, i2)]
    planes = [(z, (r, g, b))] เรียงตาม keys; transparency 0 = ทึบ .. 255 = ใสหมด"""
    verts, tris = [], []

    def quad(pts, col, t):
        t = max(0, min(255, int(t)))
        base = len(verts)
        for (x, y, z) in pts:
            verts.append((x, y, z, int(col[0]), int(col[1]), int(col[2]), t))
        # สองด้าน (ไม่พึ่งการ cull)
        tris.append((base, base + 1, base + 2))
        tris.append((base, base + 2, base + 3))
        tris.append((base, base + 2, base + 1))
        tris.append((base, base + 3, base + 2))

    n = len(planes)
    if n == 0:
        return verts, tris
    w = max(float(border_ft), 0.01)
    zs = [p[0] for p in planes]
    m = len(rect)

    # --- ผนังโซนช่วงระดับ + เสามุม (วาดก่อน ให้แผ่นระนาบทับด้านบน) ---
    if show_zones and n == 4:
        def wall_ring(z0, z1, col, t):
            if z1 - z0 < 1e-4:
                return
            for i in range(m):
                a, b = rect[i], rect[(i + 1) % m]
                quad([(a[0], a[1], z0), (b[0], b[1], z0),
                      (b[0], b[1], z1), (a[0], a[1], z1)], col, t)
        zt, zb, zd = zs[0], zs[2], zs[3]
        wall_ring(zb, zt, (76, 175, 80), 240)       # ช่วงที่แปลนมองเห็นปกติ
        wall_ring(zd, zb, (96, 125, 139), 236)      # ช่วง View Depth
        lo, hi = min(zs), max(zs)
        pw = w * 0.5
        for (x, y) in rect:
            quad([(x - pw, y, lo), (x + pw, y, lo), (x + pw, y, hi), (x - pw, y, hi)],
                 (90, 90, 90), 90)
            quad([(x, y - pw, lo), (x, y + pw, lo), (x, y + pw, hi), (x, y - pw, hi)],
                 (90, 90, 90), 90)

    # ระนาบที่ z เท่ากัน -> ตัวหลังหดเข้าด้านใน เห็นกรอบซ้อนกัน ไม่ทับจนสีเดียว
    seen, inset = {}, []
    for z in zs:
        key = int(round(z * 1000))
        idx = seen.get(key, 0)
        seen[key] = idx + 1
        inset.append(idx * 2.6 * w)

    for i in range(n):
        key = keys[i] if i < len(keys) else None
        z, col = planes[i]
        is_hl = (highlight is not None and highlight == key)
        dim = (highlight is not None and not is_hl)
        if is_hl:
            ft, bt, ww = alpha * 0.55, 0, w * 1.6
        elif dim:
            ft, bt, ww = min(252, alpha + (255 - alpha) * 0.45), 125, w
        else:
            ft, bt, ww = alpha, 55, w
        out_poly = _shrink(rect, inset[i])
        in_poly = _shrink(rect, inset[i] + ww)
        # เนื้อในแผ่น (อยู่ในกรอบ ไม่ซ้อนกับกรอบ -> ไม่มี z-fighting)
        quad([(x, y, z) for (x, y) in in_poly], col, ft)
        # กรอบ: แถบสามเหลี่ยม (Top/Bottom เป็นเส้นประ, Cut/Depth เป็นเส้นทึบ)
        dashed = key in ("top", "bot")
        for e in range(len(out_poly)):
            o0, o1 = out_poly[e], out_poly[(e + 1) % len(out_poly)]
            i0, i1 = in_poly[e], in_poly[(e + 1) % len(in_poly)]
            L = ((o1[0] - o0[0]) ** 2 + (o1[1] - o0[1]) ** 2) ** 0.5
            if L < 1e-6:
                continue
            segs = _dash_segments(L, 8 * ww, 5 * ww) if (dashed and L > 8 * ww) else [(0.0, 1.0)]
            for (ta, tb) in segs:
                a0, a1 = _lerp2(o0, o1, ta), _lerp2(o0, o1, tb)
                b0, b1 = _lerp2(i0, i1, ta), _lerp2(i0, i1, tb)
                quad([(a0[0], a0[1], z), (a1[0], a1[1], z),
                      (b1[0], b1[1], z), (b0[0], b0[1], z)], col, bt)
    return verts, tris


class PlaneServer(IDirectContext3DServer):
    def __init__(self, guid):
        self._guid = guid
        self._view_val = None
        self._data = None          # (rect[(x,y)*4], [(z, (r,g,b)) ...])
        self._dirty = True
        self._bufs = []
        self._logged = False
        self.n_can = 0          # จำนวนครั้งที่ Revit เรียก CanExecute
        self.n_can_true = 0
        self.n_render = 0       # จำนวนครั้งที่ Revit เรียก RenderScene
        self.n_flush = 0        # จำนวนครั้งที่สั่งวาดสำเร็จ
        self.last_err = u""
        self.last_seen = u"-"
        self.n_bbox = 0
        self.n_tp = 0
        self.n_err = 0
        self.n_can_3d = 0       # จำนวนครั้งที่ Revit ถามถึง 3D view ของเรา
        self.views = {}         # "ชื่อ view#id" -> จำนวนครั้งที่ถูกถาม
        self.alpha = 217        # ความโปร่งใส 0 (ทึบ) .. 255 (ใส)
        self.border_ft = 0.5    # ความกว้างกรอบ (ฟุต)
        self.highlight = None   # key ของระนาบที่ไฮไลต์
        self.show_zones = True  # ผนังโซนช่วงระดับ + เสามุม
        self.diag_on = False    # เก็บข้อมูลวินิจฉัยเฉพาะตอนเปิดแถบ "วินิจฉัย"

    # ---- IExternalServer ----
    def GetServerId(self):
        return self._guid

    def GetVendorId(self):
        return "NRK"

    def GetServiceId(self):
        return ExternalServices.BuiltInExternalServices.DirectContext3DService

    def GetName(self):
        return "NRK View Range Planes"

    def GetDescription(self):
        return "Draws View Range planes in a 3D view"

    def GetApplicationId(self):
        return ""

    def GetSourceId(self):
        return ""

    # ---- IDirectContext3DServer ----
    def UsesHandles(self):
        return False

    def CanExecute(self, view):
        _restore()
        try:
            self.n_can += 1
            vid = eid_val(view.Id)
            ok = self._view_val is not None and vid == self._view_val
            if not ok:
                # กันกรณี Revit ส่ง view คนละ id แต่ชื่อเดียวกัน (เช็กเฉพาะ 3D view)
                try:
                    ok = (str(view.ViewType) == "ThreeD" and view.Name == VIEW3D_NAME)
                except Exception:
                    ok = False
            if ok:
                self.n_can_true += 1
                self.n_can_3d += 1
                if self.n_can_3d <= 3:
                    log("CanExecute 3D #{}: view={} target={} -> {}".format(
                        self.n_can_3d, vid, self._view_val, ok))
            if self.diag_on:            # งานเสริมเฉพาะตอนเปิดดูวินิจฉัย
                self.last_seen = u"{} (id {}, {})".format(view.Name, vid, view.ViewType)
                key = u"{}#{}".format(view.Name, vid)
                self.views[key] = self.views.get(key, 0) + 1
            return ok
        except Exception:
            self.last_err = traceback.format_exc()
            log("CanExecute error:\n" + self.last_err)
            return False

    def GetBoundingBox(self, view):
        _restore()
        try:
            self.n_bbox += 1
            d = self._data
            if d is None:
                log("GetBoundingBox: no data yet")
                return Outline(XYZ(0, 0, 0), XYZ(1, 1, 1))
            rect, planes = d
            xs = [p[0] for p in rect]
            ys = [p[1] for p in rect]
            zs = [p[0] for p in planes]
            # เผื่อกล่องให้กว้าง กัน Revit ตัดทิ้งจากการเช็คการตัดกับ view
            lo = XYZ(min(xs) - 500.0, min(ys) - 500.0, min(zs) - 500.0)
            hi = XYZ(max(xs) + 500.0, max(ys) + 500.0, max(zs) + 500.0)
            if self.n_bbox <= 10:
                log("GetBoundingBox: ({:.1f},{:.1f},{:.1f}) - ({:.1f},{:.1f},{:.1f})".format(
                    lo.X, lo.Y, lo.Z, hi.X, hi.Y, hi.Z))
            return Outline(lo, hi)
        except Exception:
            self.last_err = traceback.format_exc()
            log("GetBoundingBox error:\n" + self.last_err)
            return Outline(XYZ(0, 0, 0), XYZ(1, 1, 1))

    def UseInTransparentPass(self, view):
        _restore()
        self.n_tp += 1
        if self.n_tp <= 3:
            log("UseInTransparentPass #{}".format(self.n_tp))
        return True

    def RenderScene(self, view, displayStyle):
        _restore()
        try:
            self.n_render += 1
            if self.n_render == 1:
                log("RenderScene first call")
            if self._data is None:
                return
            if self._dirty:
                self._rebuild()
            # Revit เรียก RenderScene ทั้งใน opaque pass และ transparent pass
            # ถ้าวาดทั้งสอง pass แผ่นจะถูกวาดทึบใน opaque pass -> ดูไม่โปร่ง
            # จึงวาดเฉพาะใน transparent pass เท่านั้น
            try:
                is_t = bool(DrawContext.IsTransparentPass())
            except Exception:
                is_t = True
            self.n_pass_t = getattr(self, "n_pass_t", 0) + (1 if is_t else 0)
            self.n_pass_o = getattr(self, "n_pass_o", 0) + (0 if is_t else 1)
            if self.n_render <= 6:
                log("RenderScene #{} IsTransparentPass={}".format(self.n_render, is_t))
            if not is_t:
                return
            for b in self._bufs:
                self._flush(b)
                self.n_flush += 1
        except Exception:
            self.last_err = traceback.format_exc()
            self.n_err += 1
            if self.n_err <= 10:        # log 10 ครั้งแรก กัน log ท่วม
                log("RenderScene error #{}:\n{}".format(self.n_err, self.last_err))

    # ---- helpers ----
    def set_alpha(self, transparency):
        self.alpha = max(0, min(254, int(transparency)))
        self._dirty = True

    def set_style(self, border_ft=None, show_zones=None):
        if border_ft is not None:
            self.border_ft = max(0.01, float(border_ft))
        if show_zones is not None:
            self.show_zones = bool(show_zones)
        self._dirty = True

    def set_highlight(self, key):
        self.highlight = key
        self._dirty = True

    def set_view(self, view_id):
        self._view_val = eid_val(view_id)

    def set_data(self, rect, planes):
        self._data = (rect, planes)
        self._dirty = True

    def _rebuild(self):
        rect, planes = self._data
        self._bufs = []
        verts, tris = build_geometry(rect, planes, KEYS, self.alpha, self.border_ft,
                                     self.highlight, self.show_zones)
        nv, nt = len(verts), len(tris)
        if nv == 0 or nt == 0:
            self._dirty = False
            return
        vsize = VertexPositionColored.GetSizeInFloats()
        vb = VertexBuffer(nv * vsize)
        vb.Map(nv * vsize)
        vs = vb.GetVertexStreamPositionColored()
        for (x, y, z, r, g, b, t) in verts:
            vs.AddVertex(VertexPositionColored(XYZ(x, y, z), ColorWithTransparency(r, g, b, t)))
        vb.Unmap()
        isize = IndexTriangle.GetSizeInShortInts()
        ib = IndexBuffer(nt * isize)
        ib.Map(nt * isize)
        ist = ib.GetIndexStreamTriangle()
        for (a, b_, c) in tris:
            ist.AddTriangle(IndexTriangle(a, b_, c))
        ib.Unmap()
        buf = _Buf()
        buf.vb, buf.vcount = vb, nv                 # จำนวน vertex (ไม่ใช่จำนวน float)
        buf.ib, buf.icount = ib, nt * isize
        buf.vf = VertexFormat(VertexFormatBits.PositionColored)
        buf.eff = EffectInstance(VertexFormatBits.PositionColored)
        buf.ptype = PrimitiveType.TriangleList
        buf.prims = nt
        self._bufs.append(buf)
        self._dirty = False

    def _flush(self, b):
        # Revit API: DrawContext.FlushBuffer(vertexBuffer, vertexCount, indexBuffer,
        #   indexCount, vertexFormat, effectInstance, primitiveType, start, primitiveCount)
        # vertexCount = จำนวน vertex, indexCount = จำนวน short int ใน index buffer
        DrawContext.FlushBuffer(
            b.vb, b.vcount, b.ib, b.icount, b.vf, b.eff, b.ptype, 0, b.prims)


# --------------------------------------------------------------------------
# ข้อมูลจาก Revit (snapshot เป็น Python ล้วน ให้ UI thread ใช้ได้ปลอดภัย)
# --------------------------------------------------------------------------
def collect_levels():
    lvls = []
    for l in FilteredElementCollector(doc).OfClass(Level).ToElements():
        try:
            pe = l.ProjectElevation
        except Exception:
            pe = l.Elevation
        lvls.append({"id": l.Id, "val": eid_val(l.Id), "name": l.Name,
                     "elev": l.Elevation, "pelev": pe})
    lvls.sort(key=lambda d: d["elev"])
    return lvls


def get_footprint(plan):
    """คืน rect 4 มุม [(x,y)] ในพิกัดโมเดล"""
    try:
        if plan.CropBoxActive:
            cb = plan.CropBox
            t = cb.Transform
            mn, mx = cb.Min, cb.Max
            pts = [t.OfPoint(XYZ(mn.X, mn.Y, 0)), t.OfPoint(XYZ(mx.X, mn.Y, 0)),
                   t.OfPoint(XYZ(mx.X, mx.Y, 0)), t.OfPoint(XYZ(mn.X, mx.Y, 0))]
            return [(p.X, p.Y) for p in pts]
    except Exception:
        log("crop error:\n" + traceback.format_exc())
    xmin = ymin = 1e12
    xmax = ymax = -1e12
    cnt = 0
    try:
        for e in FilteredElementCollector(doc, plan.Id).WhereElementIsNotElementType():
            bb = e.get_BoundingBox(None)
            if bb is None:
                continue
            xmin, ymin = min(xmin, bb.Min.X), min(ymin, bb.Min.Y)
            xmax, ymax = max(xmax, bb.Max.X), max(ymax, bb.Max.Y)
            cnt += 1
            if cnt > 6000:
                break
    except Exception:
        pass
    if cnt == 0 or xmax <= xmin or ymax <= ymin:
        h = 30000.0 / MM
        xmin, ymin, xmax, ymax = -h, -h, h, h
    pad = 1000.0 / MM
    xmin, ymin, xmax, ymax = xmin - pad, ymin - pad, xmax + pad, ymax + pad
    return [(xmin, ymin), (xmax, ymin), (xmax, ymax), (xmin, ymax)]


def read_plan_range(plan, levels):
    """อ่าน View Range -> {key: (kind, level_val, offset_mm)}"""
    vr = plan.GetViewRange()
    base_val = eid_val(plan.GenLevel.Id) if plan.GenLevel else levels[0]["val"]
    out = {}
    for k in KEYS:
        pl = PLANES[k]
        lid = vr.GetLevelId(pl)
        off = vr.GetOffset(pl) * MM
        v = eid_val(lid)
        kind, lval = "level", base_val
        for nm, sv in SP_VALS.items():
            if v == sv:
                kind, lval = nm, None
        if kind == "level":
            lval = v if any(l["val"] == v for l in levels) else base_val
        out[k] = (kind, lval, off)
    return out


def view_range_blocker(plan):
    """เหตุผลที่แก้ View Range ไม่ได้ (หรือ None)"""
    try:
        tid = plan.ViewTemplateId
        if tid is not None and eid_val(tid) != -1:
            tpl = doc.GetElement(tid)
            free = [eid_val(i) for i in tpl.GetNonControlledTemplateParameterIds()]
            if eid_val(ElementId(BuiltInParameter.PLAN_VIEW_RANGE)) not in free:
                return (u"View Template \"{}\" คุม View Range อยู่ "
                        u"ต้องแก้ที่ template หรือปลดการควบคุมก่อน").format(tpl.Name)
    except Exception:
        pass
    try:
        if doc.IsWorkshared:
            st = WorksharingUtils.GetCheckoutStatus(doc, plan.Id)
            if st == CheckoutStatus.OwnedByOtherUser:
                return u"แปลนนี้ถูกผู้ใช้อื่นยึดอยู่ (workshared) แก้ไม่ได้"
    except Exception:
        pass
    return None



# --------------------------------------------------------------------------
# Settings (Save Last Setting) + รายการ 3D view + หน้าต่างเลือก View
# --------------------------------------------------------------------------
def _settings_path():
    from System import Environment
    base = Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData)
    return _NPath.Combine(_NPath.Combine(base, "NRK"), "viewrange3d_settings.json")


def load_settings():
    try:
        p = _settings_path()
        if _NFile.Exists(p):
            d = json.loads(_NFile.ReadAllText(p))
            if isinstance(d, dict):
                return d
    except Exception:
        log("load_settings error:\n" + traceback.format_exc())
    return {}


def save_settings(d):
    try:
        p = _settings_path()
        _NDir.CreateDirectory(_NPath.GetDirectoryName(p))
        _NFile.WriteAllText(p, json.dumps(d))     # ensure_ascii -> ภาษาไทยปลอดภัย
    except Exception:
        log("save_settings error:\n" + traceback.format_exc())


def collect_3d_views():
    out = []
    for v in FilteredElementCollector(doc).OfClass(View3D).ToElements():
        try:
            if v.IsTemplate:
                continue
            try:
                persp = bool(v.IsPerspective)
            except Exception:
                persp = False
            out.append({"id": v.Id, "val": eid_val(v.Id), "name": u"{}".format(v.Name),
                        "uid": u"{}".format(v.UniqueId), "persp": persp})
        except Exception:
            pass
    out.sort(key=lambda d: d["name"].lower())
    return out


def find_last_view(views, settings):
    """หา view ที่ใช้ครั้งล่าสุด: ลอง UniqueId ก่อน แล้วค่อยชื่อ"""
    uid = settings.get("last_view_uid")
    nm = settings.get("last_view_name")
    for v in views:
        if uid and v["uid"] == uid:
            return v
    for v in views:
        if nm and v["name"] == nm:
            return v
    return None


def build_picker_xaml():
    return u"""
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="เลือก 3D View" Width="440" Height="500" Topmost="True"
        WindowStartupLocation="CenterScreen" ResizeMode="NoResize" FontSize="12">
  <Grid Margin="14">
    <Grid.RowDefinitions>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="*"/>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="Auto"/>
    </Grid.RowDefinitions>
    <TextBlock Grid.Row="0" Text="เลือก 3D View ที่จะใช้แสดงระนาบ View Range"
               FontWeight="Bold" TextWrapping="Wrap"/>
    <Grid Grid.Row="1" Margin="0,8,0,0">
      <Grid.ColumnDefinitions>
        <ColumnDefinition Width="*"/>
        <ColumnDefinition Width="Auto"/>
      </Grid.ColumnDefinitions>
      <TextBox x:Name="TxtSearch" Grid.Column="0" Padding="4"/>
      <Button x:Name="BtnSearch" Grid.Column="1" Content="Search" Padding="14,4" Margin="6,0,0,0"/>
    </Grid>
    <ListBox x:Name="Lst" Grid.Row="2" Margin="0,8,0,0"/>
    <TextBlock x:Name="TxtCount" Grid.Row="3" Margin="0,6,0,0" Foreground="#888888"/>
    <CheckBox x:Name="ChkSkip" Grid.Row="4" Margin="0,8,0,0">
      <TextBlock TextWrapping="Wrap"
                 Text="ครั้งต่อไปใช้ View นี้เลย ไม่ต้องถามอีก (เปลี่ยนได้จากปุ่ม เลือก / เปลี่ยน 3D View ในหน้าต่างหลัก)"/>
    </CheckBox>
    <StackPanel Grid.Row="5" Orientation="Horizontal" HorizontalAlignment="Right" Margin="0,10,0,0">
      <Button x:Name="BtnOk" Content="ตกลง" Padding="18,5" Margin="0,0,6,0" IsDefault="True"/>
      <Button x:Name="BtnCancel" Content="ยกเลิก" Padding="14,5" IsCancel="True"/>
    </StackPanel>
  </Grid>
</Window>"""


class ViewPicker(forms.WPFWindow):
    """หน้าต่างเลือก 3D view (modal) พร้อมช่องค้นหา"""
    def __init__(self, views, last_view, skip_dialog):
        forms.WPFWindow.__init__(self, build_picker_xaml(), literal_string=True)
        self.views = views
        self.last_key = last_view["uid"] if last_view else None
        self.result = None          # dict ของ view | "new" | None (ยกเลิก)
        self.skip = False
        self.shown = []
        self._filling = False
        self.ctl("ChkSkip").IsChecked = bool(skip_dialog)
        self.ctl("TxtSearch").TextChanged += self._on_text
        self.ctl("BtnSearch").Click += self._on_search
        self.ctl("BtnOk").Click += self._on_ok
        self.ctl("BtnCancel").Click += self._on_cancel
        self.ctl("Lst").MouseDoubleClick += self._on_dbl
        self.Loaded += self._on_loaded
        self.refill(self.last_key)

    def ctl(self, name):
        return self.FindName(name)

    def _current_key(self):
        i = self.ctl("Lst").SelectedIndex
        if 0 <= i < len(self.shown):
            return self.shown[i]["uid"]
        return None

    def refill(self, select_key=None):
        _restore()
        q = self.ctl("TxtSearch").Text or u""
        toks = [t for t in q.lower().split() if t]
        lst = self.ctl("Lst")
        self._filling = True
        lst.Items.Clear()
        self.shown = []
        for v in self.views:
            nm = v["name"].lower()
            if all(t in nm for t in toks):
                self.shown.append(v)
                label = v["name"]
                if v["persp"]:
                    label += u"   [Perspective]"
                if v["uid"] == self.last_key:
                    label = u"\u2605 " + label + u"   (ใช้ล่าสุด)"
                lst.Items.Add(label)
        idx = -1
        if select_key is not None:
            for i, v in enumerate(self.shown):
                if v["uid"] == select_key:
                    idx = i
        if idx < 0 and self.shown:
            idx = 0
        lst.SelectedIndex = idx
        if idx >= 0:
            try:
                lst.ScrollIntoView(lst.Items[idx])
            except Exception:
                pass
        self._filling = False
        self.ctl("TxtCount").Text = u"พบ {} จาก {} view".format(
            len(self.shown), len(self.views))

    def _on_loaded(self, s, e):
        _restore()
        try:
            self.ctl("TxtSearch").Focus()
        except Exception:
            pass

    def _on_text(self, s, e):
        _restore()
        try:
            self.refill(self._current_key())
        except Exception:
            log("picker text error:\n" + traceback.format_exc())

    def _on_search(self, s, e):
        _restore()
        try:
            self.refill(self._current_key())
            self.ctl("Lst").Focus()
        except Exception:
            log("picker search error:\n" + traceback.format_exc())

    def _accept(self):
        i = self.ctl("Lst").SelectedIndex
        if i < 0 and self.shown:
            i = 0
        if i < 0 or i >= len(self.shown):
            forms.alert(u"ยังไม่ได้เลือก 3D view", title="View Range 3D")
            return
        self.result = self.shown[i]
        self.skip = bool(self.ctl("ChkSkip").IsChecked)
        self.Close()

    def _on_ok(self, s, e):
        _restore()
        try:
            self._accept()
        except Exception:
            log("picker ok error:\n" + traceback.format_exc())

    def _on_dbl(self, s, e):
        _restore()
        try:
            if self.ctl("Lst").SelectedIndex >= 0:
                self._accept()
        except Exception:
            log("picker dblclick error:\n" + traceback.format_exc())

    def _on_new(self, s, e):
        _restore()
        self.result = "new"
        self.skip = bool(self.ctl("ChkSkip").IsChecked)
        self.Close()

    def _on_cancel(self, s, e):
        _restore()
        self.result = None
        self.Close()


def pick_view(views, settings, owner=None):
    """แสดงหน้าต่างเลือก; คืน (choice, skip_flag) หรือ (None, None) ถ้ายกเลิก"""
    last = find_last_view(views, settings)
    dlg = ViewPicker(views, last, settings.get("skip_dialog", False))
    if owner is not None:
        try:
            dlg.Owner = owner
            dlg.WindowStartupLocation = System.Windows.WindowStartupLocation.CenterOwner
        except Exception:
            pass
    dlg.ShowDialog()
    return dlg.result, dlg.skip


def remember_choice(settings, choice, skip):
    d = dict(settings)
    d["skip_dialog"] = bool(skip)
    if choice == "new":
        d["last_mode"] = "new"
    else:
        d["last_mode"] = "existing"
        d["last_view_uid"] = choice["uid"]
        d["last_view_name"] = choice["name"]
    save_settings(d)
    return d


# --------------------------------------------------------------------------
# WPF
# --------------------------------------------------------------------------
def build_xaml():
    rows = ""
    for k in KEYS:
        r, g, b = COLORS[k]
        extra = u""
        if k == "cut":
            extra = (u'<CheckBox x:Name="ChkLinkTop" Content="ผูกกับ Top" Margin="8,0,0,0" '
                     u'VerticalAlignment="Center" ToolTip="ปรับ Top แล้ว Cut Plane ตามไปด้วย (และกลับกัน)"/>')
        elif k == "depth":
            extra = (u'<CheckBox x:Name="ChkLinkBot" Content="ผูกกับ Bottom" Margin="8,0,0,0" '
                     u'VerticalAlignment="Center" ToolTip="ปรับ Bottom แล้ว View Depth ตามไปด้วย (และกลับกัน)"/>')
        rows += u"""
        <Border x:Name="Row_{k}" Background="Transparent" BorderBrush="#DDDDDD"
                BorderThickness="0,0,0,1" Padding="0,5,0,5">
          <StackPanel>
            <StackPanel Orientation="Horizontal">
              <Border x:Name="Clr_{k}" Width="24" Height="16" Margin="0,0,8,0" CornerRadius="3"
                      BorderBrush="#666666" BorderThickness="1" Cursor="Hand"
                      ToolTip="คลิกเพื่อเปลี่ยนสีของระนาบนี้"/>
              <TextBlock Text="{label}" FontWeight="Bold" Width="170" VerticalAlignment="Center"/>
              <TextBlock x:Name="Lbl_{k}" Foreground="#666666" Width="92" VerticalAlignment="Center"/>
              {extra}
            </StackPanel>
            <Grid Margin="0,3,0,0">
              <Grid.ColumnDefinitions>
                <ColumnDefinition Width="215"/>
                <ColumnDefinition Width="*"/>
                <ColumnDefinition Width="58"/>
                <ColumnDefinition Width="28"/>
              </Grid.ColumnDefinitions>
              <ComboBox x:Name="Cmb_{k}" Grid.Column="0"/>
              <Slider x:Name="Sld_{k}" Grid.Column="1" Minimum="-6000" Maximum="6000"
                      TickFrequency="10" IsSnapToTickEnabled="True" Margin="8,0,0,0" VerticalAlignment="Center"/>
              <TextBox x:Name="Txt_{k}" Grid.Column="2" Margin="6,0,0,0" TextAlignment="Right"/>
              <TextBlock Grid.Column="3" Text="มม." Margin="4,0,0,0" VerticalAlignment="Center"/>
            </Grid>
          </StackPanel>
        </Border>""".format(k=k, r=r, g=g, b=b, label=LABELS[k], extra=extra)

    return u"""
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="View Range 3D" Width="540" SizeToContent="Height"
        Topmost="True" WindowStartupLocation="Manual" Left="60" Top="90"
        ResizeMode="CanMinimize" FontSize="12">
  <DockPanel>
    <StackPanel DockPanel.Dock="Top" Margin="14,10,14,6">
      <TextBlock x:Name="TxtPlan" FontWeight="Bold" FontSize="14" TextTrimming="CharacterEllipsis"/>
      <TextBlock x:Name="TxtLevel" Foreground="#666666" TextTrimming="CharacterEllipsis"/>
      <TextBlock x:Name="TxtWarn" Foreground="#C62828" TextWrapping="Wrap" Margin="0,4,0,0"/>
      <Grid Margin="0,6,0,0">
        <Grid.ColumnDefinitions>
          <ColumnDefinition Width="*"/>
          <ColumnDefinition Width="Auto"/>
          <ColumnDefinition Width="Auto"/>
        </Grid.ColumnDefinitions>
        <TextBlock x:Name="TxtView3D" Grid.Column="0" VerticalAlignment="Center"
                   TextTrimming="CharacterEllipsis"/>
        <Button x:Name="BtnGo3D" Grid.Column="1" Content="ไปที่ 3D view" Padding="8,3" Margin="6,0,0,0"
                ToolTip="สลับไปที่ 3D view ที่เลือกไว้"/>
        <Button x:Name="BtnPick" Grid.Column="2" Content="เลือก / เปลี่ยน..." Padding="8,3" Margin="6,0,0,0"/>
      </Grid>
      <UniformGrid Columns="3" Margin="0,8,0,0">
        <Button x:Name="BtnApply" Content="ใช้ค่ากับแปลน" Margin="0,0,3,0" Padding="6" FontWeight="Bold"/>
        <Button x:Name="BtnReset" Content="โหลดค่าใหม่" Margin="3,0,3,0" Padding="6"/>
        <Button x:Name="BtnClose" Content="ปิด" Margin="3,0,0,0" Padding="6"/>
      </UniformGrid>
      <TextBlock x:Name="TxtStatus" Margin="0,6,0,0" TextWrapping="Wrap"/>
    </StackPanel>
    <ScrollViewer VerticalScrollBarVisibility="Auto">
      <StackPanel Margin="14,0,14,12">
        {rows}
        <UniformGrid Columns="2" Margin="0,10,0,0">
          <Button x:Name="BtnSection" Content="ดึงค่าจาก Section Box" Margin="0,0,3,0" Padding="4,6"
                  ToolTip="Top/Cut = ขอบบนของ Section Box, Bottom/Depth = ขอบล่าง"/>
          <Button x:Name="BtnFit" Content="ปรับ Section Box ตามระนาบ" Margin="3,0,0,0" Padding="4,6"
                  ToolTip="ปรับ Section Box ของ 3D view นี้ให้ครอบช่วงระนาบทั้ง 4"/>
        </UniformGrid>
        <Grid Margin="0,6,0,0">
          <Grid.ColumnDefinitions>
            <ColumnDefinition Width="Auto"/>
            <ColumnDefinition Width="*"/>
          </Grid.ColumnDefinitions>
          <TextBlock Grid.Column="0" Text="จาก element:" VerticalAlignment="Center" Margin="0,0,8,0"
                     ToolTip="ใช้ความสูงของ element ที่เลือก (ถ้ายังไม่ได้เลือก จะให้คลิกเลือกใน view)"/>
          <UniformGrid Grid.Column="1" Columns="3">
            <Button x:Name="BtnElCut" Content="Cut = กลาง" Margin="0,0,3,0" Padding="4,5"
                    ToolTip="Cut Plane = กลางความสูงของ element ที่เลือก"/>
            <Button x:Name="BtnElTop" Content="Top = หัว" Margin="3,0,3,0" Padding="4,5"
                    ToolTip="Top = ขอบบนของ element ที่เลือก"/>
            <Button x:Name="BtnElBot" Content="Bottom = ฐาน" Margin="3,0,0,0" Padding="4,5"
                    ToolTip="Bottom = ขอบล่างของ element ที่เลือก"/>
          </UniformGrid>
        </Grid>
        <Grid Margin="0,10,0,0">
          <Grid.ColumnDefinitions>
            <ColumnDefinition Width="Auto"/>
            <ColumnDefinition Width="*"/>
          </Grid.ColumnDefinitions>
          <TextBlock Grid.Column="0" Text="เมื่อปิดกลับไปที่:" VerticalAlignment="Center" Margin="0,0,8,0"/>
          <ComboBox x:Name="CmbReturn" Grid.Column="1"/>
        </Grid>
        <CheckBox x:Name="ChkDelete" Content="ปิดแล้วกลับไปตามที่เลือก (และลบ 3D view ที่สร้างชั่วคราว)"
                  IsChecked="True" Margin="0,6,0,0"/>
        <Expander x:Name="ExpDisplay" Header="การแสดงผล (ความโปร่งใส / ความหนาขอบ / สี)" IsExpanded="False"
                  Margin="0,10,0,0">
          <StackPanel Margin="0,4,0,0">
            <Grid Margin="0,2,0,0">
              <Grid.ColumnDefinitions>
                <ColumnDefinition Width="Auto"/>
                <ColumnDefinition Width="*"/>
                <ColumnDefinition Width="44"/>
              </Grid.ColumnDefinitions>
              <TextBlock Grid.Column="0" Text="ความโปร่งใสของแผ่น" VerticalAlignment="Center"/>
              <Slider x:Name="SldAlpha" Grid.Column="1" Minimum="0" Maximum="99" Value="85"
                      TickFrequency="1" IsSnapToTickEnabled="True" Margin="8,0,0,0" VerticalAlignment="Center"/>
              <TextBlock x:Name="TxtAlpha" Grid.Column="2" Text="85%" TextAlignment="Right" VerticalAlignment="Center"/>
            </Grid>
            <Grid Margin="0,6,0,0">
              <Grid.ColumnDefinitions>
                <ColumnDefinition Width="Auto"/>
                <ColumnDefinition Width="*"/>
                <ColumnDefinition Width="60"/>
              </Grid.ColumnDefinitions>
              <TextBlock Grid.Column="0" Text="ความหนาขอบ" VerticalAlignment="Center"/>
              <Slider x:Name="SldBorder" Grid.Column="1" Minimum="20" Maximum="600" Value="150"
                      TickFrequency="10" IsSnapToTickEnabled="True" Margin="8,0,0,0" VerticalAlignment="Center"/>
              <TextBlock x:Name="TxtBorder" Grid.Column="2" Text="150 มม." TextAlignment="Right"
                         VerticalAlignment="Center"/>
            </Grid>
            <Grid Margin="0,6,0,0">
              <Grid.ColumnDefinitions>
                <ColumnDefinition Width="Auto"/>
                <ColumnDefinition Width="*"/>
              </Grid.ColumnDefinitions>
              <TextBlock Grid.Column="0" Text="ชุดสี" VerticalAlignment="Center"/>
              <ComboBox x:Name="CmbPalette" Grid.Column="1" Margin="8,0,0,0"/>
            </Grid>
            <CheckBox x:Name="ChkZones" Content="แสดงผนังโซนช่วงระดับและเสามุม" IsChecked="True" Margin="0,6,0,0"/>
          </StackPanel>
        </Expander>
        <Expander x:Name="ExpDiag" Header="วินิจฉัย (เปิดเมื่อระนาบไม่ขึ้น)" IsExpanded="False"
                  Margin="0,6,0,0">
          <StackPanel>
            <TextBlock x:Name="TxtDiag" Margin="0,6,0,0" Foreground="#888888" FontSize="10"
                       TextWrapping="Wrap"/>
            <TextBox x:Name="TxtLog" IsReadOnly="True" FontSize="10" Foreground="#555555"
                     TextWrapping="Wrap" MaxHeight="110" VerticalScrollBarVisibility="Auto"
                     Margin="0,6,0,0"/>
          </StackPanel>
        </Expander>
      </StackPanel>
    </ScrollViewer>
  </DockPanel>
</Window>""".format(rows=rows)


class VRWindow(forms.WPFWindow):
    def __init__(self, tool):
        forms.WPFWindow.__init__(self, build_xaml(), literal_string=True)
        self.tool = tool
        self._busy = True
        self.choices = {}       # key -> [(kind, level_val)]
        self._delete_on_close = True

        for k in KEYS:
            self.ctl("Cmb_" + k).SelectionChanged += self._mk_combo(k)
            self.ctl("Sld_" + k).ValueChanged += self._mk_slider(k)
            tb = self.ctl("Txt_" + k)
            tb.LostFocus += self._mk_text(k)
            tb.KeyDown += self._mk_key(k)
        self.ctl("BtnGo3D").Click += self._safe(lambda: tool.queue_goto3d())
        self.ctl("ChkLinkTop").Checked += self._safe(lambda: self._on_link("top"))
        self.ctl("ChkLinkBot").Checked += self._safe(lambda: self._on_link("bot"))
        self.ctl("BtnElCut").Click += self._safe(lambda: tool.queue_from_element("cut"))
        self.ctl("BtnElTop").Click += self._safe(lambda: tool.queue_from_element("top"))
        self.ctl("BtnElBot").Click += self._safe(lambda: tool.queue_from_element("bot"))
        self.ctl("CmbReturn").SelectionChanged += self._on_return
        for k in KEYS:
            hl = self._safe(lambda k=k: tool.set_highlight(k))
            self.ctl("Row_" + k).MouseEnter += hl
            for pre in ("Cmb_", "Sld_", "Txt_"):
                self.ctl(pre + k).GotKeyboardFocus += hl
            self.ctl("Clr_" + k).MouseLeftButtonUp += self._safe(lambda k=k: tool.pick_color(k))
        self.MouseLeave += self._safe(lambda: tool.set_highlight(None))
        self.ctl("SldBorder").ValueChanged += self._safe(lambda: tool.on_style_change())
        self.ctl("ChkZones").Checked += self._safe(lambda: tool.on_style_change())
        self.ctl("ChkZones").Unchecked += self._safe(lambda: tool.on_style_change())
        self.ctl("CmbPalette").SelectionChanged += self._safe(lambda: tool.on_palette())
        self.ctl("BtnSection").Click += self._safe(lambda: tool.queue_sectionbox())
        self.ctl("SldAlpha").ValueChanged += self._on_alpha
        self.ctl("BtnPick").Click += self._safe(lambda: tool.ui_pick_view())
        self.ctl("BtnApply").Click += self._safe(lambda: tool.queue_apply())
        self.ctl("BtnReset").Click += self._safe(lambda: tool.queue_reset())
        self.ctl("BtnFit").Click += self._safe(lambda: tool.queue_fit())
        self.ctl("BtnClose").Click += self._safe(lambda: self.Close())
        self.Closing += self._on_closing
        self.Closed += self._on_closed

    def ctl(self, name):
        return self.FindName(name)

    # ---- event factories (IronPython closures) ----
    def _safe(self, fn):
        def h(s_, e_):
            _restore()
            try:
                fn()
            except Exception:
                self._report()
        return h

    def _report(self):
        tb = __import__("traceback").format_exc()
        try:
            log("UI handler error:\n" + tb)
        except Exception:
            pass
        try:
            self.ctl("TxtStatus").Text = u"error: " + tb.strip().splitlines()[-1]
        except Exception:
            pass

    def _mk_combo(self, k):
        def h(s, e):
            _restore()
            try:
                if not self._busy:
                    self._mirror(k)
                    self.tool.changed()
            except Exception:
                self._report()
        return h

    def _mk_slider(self, k):
        def h(s, e):
            _restore()
            if self._busy:
                return
            try:
                self._busy = True
                self.ctl("Txt_" + k).Text = str(int(round(self.ctl("Sld_" + k).Value)))
                self._busy = False
                self._mirror(k)
                self.tool.changed()
            except Exception:
                self._busy = False
                self._report()
        return h

    def _mk_text(self, k):
        def h(s, e):
            _restore()
            try:
                self._commit_text(k)
            except Exception:
                self._busy = False
                self._report()
        return h

    def _mk_key(self, k):
        def h(s, e):
            _restore()
            try:
                if str(e.Key) in ("Return", "Enter"):
                    self._commit_text(k)
            except Exception:
                self._busy = False
                self._report()
        return h

    def _commit_text(self, k):
        if self._busy:
            return
        try:
            v = float(self.ctl("Txt_" + k).Text.replace(",", "").strip())
        except Exception:
            v = self.ctl("Sld_" + k).Value
        self._busy = True
        try:
            self._set_offset(k, v)
        finally:
            self._busy = False
        self._mirror(k)
        self.tool.changed()

    # ---- ผูกค่าคู่ Top<->Cut / Bottom<->View Depth ----
    _LINK = {"top": ("cut", "ChkLinkTop"), "cut": ("top", "ChkLinkTop"),
             "bot": ("depth", "ChkLinkBot"), "depth": ("bot", "ChkLinkBot")}

    def _cur_off(self, k):
        try:
            return float(self.ctl("Txt_" + k).Text.replace(",", "").strip())
        except Exception:
            return self.ctl("Sld_" + k).Value

    def _set_offset(self, k, v):
        """ตั้ง slider + ช่องกรอก (ผู้เรียกจัดการ _busy เอง)"""
        sld = self.ctl("Sld_" + k)
        lim = max(6000, int(abs(v)) + 1000)
        sld.Minimum, sld.Maximum = -lim, lim
        sld.Value = v
        self.ctl("Txt_" + k).Text = str(int(round(v)))

    def _mirror(self, k):
        """ถ้าคู่ของ k ถูกผูกไว้ ให้คัดลอก Level + offset ของ k ไปที่คู่"""
        other, chk = self._LINK[k]
        if not self.ctl(chk).IsChecked:
            return
        idx = self.ctl("Cmb_" + k).SelectedIndex
        if idx < 0:
            return
        kind, lval = self.choices[k][idx]
        j = None
        for n, (ik, iv) in enumerate(self.choices[other]):
            if ik == kind and iv == lval:
                j = n
                break
        if j is None:
            return              # อีกระนาบไม่มีตัวเลือกนี้ (เช่น Cut ไม่มี Unlimited)
        was = self._busy
        self._busy = True
        try:
            self.ctl("Cmb_" + other).SelectedIndex = j
            self._set_offset(other, self._cur_off(k))
        finally:
            self._busy = was

    def _on_link(self, primary):
        if self._busy:
            return
        self._mirror(primary)
        self.tool.changed()

    def set_plane(self, k, kind, lval, off_mm):
        """ตั้ง Level อ้างอิง + offset (มม.) ของระนาบ k (แล้วผูกค่าถ้าติ๊กไว้)"""
        self._busy = True
        try:
            for n, (ik, iv) in enumerate(self.choices[k]):
                if ik == kind and iv == lval:
                    self.ctl("Cmb_" + k).SelectedIndex = n
                    break
            self._set_offset(k, off_mm)
        finally:
            self._busy = False
        self._mirror(k)

    def _on_alpha(self, s, e):
        _restore()
        try:
            pct = int(round(self.ctl("SldAlpha").Value))
            self.ctl("TxtAlpha").Text = u"{}%".format(pct)
            self.tool.server.set_alpha(pct * 255 / 100.0)
            self.tool.settings["alpha_pct"] = pct
            self.tool.request_refresh()
        except Exception:
            self._report()

    def _on_closing(self, s, e):
        _restore()
        try:
            self.tool.settings["exp_display"] = bool(self.ctl("ExpDisplay").IsExpanded)
        except Exception:
            pass
        try:
            if str(self.WindowState) == "Normal":
                self.tool.settings["win_left"] = float(self.Left)
                self.tool.settings["win_top"] = float(self.Top)
        except Exception:
            pass
        try:
            save_settings(self.tool.settings)
        except Exception:
            pass
        try:
            self._delete_on_close = bool(self.ctl("ChkDelete").IsChecked)
        except Exception:
            pass

    def _on_closed(self, s, e):
        _restore()
        try:
            self.tool.queue_cleanup(self._delete_on_close)
        except Exception:
            self._report()

    def refresh_swatches(self, colors):
        from System.Windows.Media import SolidColorBrush, Color
        for k in KEYS:
            r, g, b = colors[k]
            self.ctl("Clr_" + k).Background = SolidColorBrush(Color.FromRgb(r, g, b))

    def load_return(self, options, idx):
        self._busy = True
        cmb = self.ctl("CmbReturn")
        cmb.Items.Clear()
        for o in options:
            cmb.Items.Add(o["label"])
        cmb.SelectedIndex = idx
        self._busy = False

    def _on_return(self, s, e):
        _restore()
        if self._busy:
            return
        try:
            idx = self.ctl("CmbReturn").SelectedIndex
            if idx >= 0:
                self.tool.return_index = idx
                self.tool.settings["return_to_sheet"] = bool(idx > 0)
        except Exception:
            self._report()

    # ---- โหลดค่าเข้า UI ----
    def load(self, levels, base_val, rng):
        self._busy = True
        by_val = dict((l["val"], l) for l in levels)
        for k in KEYS:
            items, labels = [], []
            for sp in SPECIALS[k]:
                nm = {"above": u"Level Above (ระดับถัดขึ้นไป)",
                      "below": u"Level Below (ระดับถัดลงมา)",
                      "unlimited": u"Unlimited (ไม่จำกัด)"}[sp]
                items.append((sp, None))
                labels.append(nm)
            for l in levels:
                star = u"★ " if l["val"] == base_val else u""
                items.append(("level", l["val"]))
                labels.append(u"{}{}  ({:+.3f} ม.)".format(
                    star, l["name"], l["pelev"] * 0.3048))
            self.choices[k] = items
            cmb = self.ctl("Cmb_" + k)
            cmb.Items.Clear()
            for lb in labels:
                cmb.Items.Add(lb)
            kind, lval, off = rng[k]
            idx = 0
            for i, (ik, iv) in enumerate(items):
                if ik == kind and iv == lval:
                    idx = i
            cmb.SelectedIndex = idx
            sld = self.ctl("Sld_" + k)
            lim = max(6000, int(abs(off)) + 1000)
            sld.Minimum, sld.Maximum = -lim, lim
            sld.Value = off
            self.ctl("Txt_" + k).Text = str(int(round(off)))

        def _same(a, b):
            return a[0] == b[0] and a[1] == b[1] and abs(a[2] - b[2]) < 0.5
        self.ctl("ChkLinkTop").IsChecked = bool(_same(rng["top"], rng["cut"]))
        self.ctl("ChkLinkBot").IsChecked = bool(_same(rng["bot"], rng["depth"]))
        self._busy = False

    def values(self):
        """-> {k: (kind, level_val, offset_ft)}"""
        out = {}
        for k in KEYS:
            idx = self.ctl("Cmb_" + k).SelectedIndex
            idx = 0 if idx < 0 else idx
            kind, lval = self.choices[k][idx]
            try:
                off = float(self.ctl("Txt_" + k).Text.replace(",", "").strip())
            except Exception:
                off = self.ctl("Sld_" + k).Value
            out[k] = (kind, lval, off / MM)
        return out


# --------------------------------------------------------------------------
# ตัวควบคุมหลัก
# --------------------------------------------------------------------------
class Tool(object):
    def __init__(self, plan):
        self.plan = plan
        self.plan_id = plan.Id
        self.levels = collect_levels()
        self.by_val = dict((l["val"], l) for l in self.levels)
        self.base_val = eid_val(plan.GenLevel.Id)
        self.rect = get_footprint(plan)
        self.view3d = None
        self.is_temp = False        # True = เป็น 3D view ชั่วคราวที่เราสร้างเอง
        self.settings = {}
        self.blocker = view_range_blocker(plan)
        self.handler = ActionHandler()
        self.event = UI.ExternalEvent.Create(self.handler)
        self.server = PlaneServer(SERVER_GUID)
        self.window = None
        self._refresh_pending = False
        self._cleaned = False
        self.active_name = u"?"
        self.activate_err = u""
        self.colors = dict(COLORS)    # สีของแต่ละระนาบ (ผู้ใช้เปลี่ยนได้)
        self._hl = None               # ระนาบที่กำลังไฮไลต์
        self._loading_ui = True       # กัน event ตอนตั้งค่า UI เริ่มต้น
        self.return_options = []      # ตัวเลือก "กลับไปที่" ตอนปิด
        self.return_index = 0
        z_all = [l["elev"] for l in self.levels]
        self.z_hi = max(z_all) + 6000.0 / MM
        self.z_lo = min(z_all) - 6000.0 / MM

    # ---- สไตล์ระนาบ: ไฮไลต์ / สี / ความหนาขอบ / โซน ----
    def set_highlight(self, key):
        if key == self._hl:
            return
        self._hl = key
        self.server.set_highlight(key)
        self.request_refresh()

    def on_style_change(self):
        if self.window is None:
            return
        w = self.window
        mm = int(round(w.ctl("SldBorder").Value))
        w.ctl("TxtBorder").Text = u"{} มม.".format(mm)
        zones = bool(w.ctl("ChkZones").IsChecked)
        self.settings["border_mm"] = mm
        self.settings["show_zones"] = zones
        self.server.set_style(border_ft=mm / MM, show_zones=zones)
        self.request_refresh()

    def _save_colors(self, palette):
        self.settings["colors"] = dict((k, list(v)) for k, v in self.colors.items())
        self.settings["palette"] = palette

    def on_palette(self):
        if self._loading_ui or self.window is None:
            return
        idx = self.window.ctl("CmbPalette").SelectedIndex
        if idx < 0:
            return
        name = PALETTE_NAMES[idx][0]
        if name not in PALETTES:
            return                     # "กำหนดเอง" ไม่ต้องทำอะไร
        self.colors = dict(PALETTES[name])
        self._save_colors(name)
        self.window.refresh_swatches(self.colors)
        self.changed()

    def pick_color(self, key):
        import clr
        clr.AddReference("System.Windows.Forms")
        clr.AddReference("System.Drawing")
        import System.Windows.Forms as WF
        import System.Drawing as SD
        dlg = WF.ColorDialog()
        r, g, b = self.colors[key]
        dlg.Color = SD.Color.FromArgb(r, g, b)
        dlg.FullOpen = True
        if dlg.ShowDialog() == WF.DialogResult.OK:
            c = dlg.Color
            self.colors[key] = (int(c.R), int(c.G), int(c.B))
            self._save_colors("custom")
            self.window.refresh_swatches(self.colors)
            self._loading_ui = True
            try:
                self.window.ctl("CmbPalette").SelectedIndex = len(PALETTE_NAMES) - 1
            finally:
                self._loading_ui = False
            self.changed()

    # ---- queue helper ----
    def post(self, fn):
        self.handler.queue.append(fn)
        self.event.Raise()

    # ---- คำนวณระดับ z ของแต่ละระนาบ (ใช้เฉพาะ snapshot) ----
    def resolve_z(self, k, kind, lval, off_ft):
        base = self.by_val[self.base_val]
        idx = [l["val"] for l in self.levels].index(self.base_val)
        if kind == "unlimited":
            return self.z_hi if k == "top" else self.z_lo
        if kind == "above":
            if idx + 1 < len(self.levels):
                return self.levels[idx + 1]["elev"] + off_ft
            return self.z_hi
        if kind == "below":
            if idx - 1 >= 0:
                return self.levels[idx - 1]["elev"] + off_ft
            return self.z_lo
        lvl = self.by_val.get(lval, base)
        return lvl["elev"] + off_ft

    def compute_planes(self):
        vals = self.window.values()
        zs = {}
        for k in KEYS:
            kind, lval, off = vals[k]
            zs[k] = self.resolve_z(k, kind, lval, off)
        return zs

    # ---- เรียกเมื่อค่าใน UI เปลี่ยน ----
    def changed(self):
        try:
            zs = self.compute_planes()
        except Exception:
            log("changed error:\n" + traceback.format_exc())
            return
        planes = [(zs[k], self.colors[k]) for k in KEYS]
        self.server.set_data(self.rect, planes)

        w = self.window
        base = self.by_val[self.base_val]
        shift = base["elev"] - base["pelev"]    # ส่วนต่างพิกัดภายใน กับ Project Base Point
        for k in KEYS:
            w.ctl("Lbl_" + k).Text = u"z = {:+.3f} ม.".format((zs[k] - shift) * 0.3048)
        msg = u""
        order_ok = zs["top"] >= zs["cut"] >= zs["bot"] >= zs["depth"]
        if not order_ok:
            msg = u"⚠ ลำดับไม่ถูกต้อง: ต้อง Top ≥ Cut ≥ Bottom ≥ View Depth (Revit จะไม่ยอมรับ)"
        w.ctl("TxtStatus").Text = msg
        w.ctl("BtnApply").IsEnabled = bool(order_ok and self.blocker is None)
        self.request_refresh()

    def request_refresh(self):
        if self._refresh_pending:
            return
        self._refresh_pending = True

        def do(uiapp):
            self._refresh_pending = False
            try:
                uidoc.RefreshActiveView()
            except Exception:
                pass
        self.post(do)

    # ---- 3D view ----
    def setup_3d(self, choice="new"):
        """choice = dict ของ 3D view ที่มีอยู่ (ไม่แตะ section box ของ view นั้น)
        หรือ "new" = สร้าง/ใช้ NRK_ViewRange_3D ชั่วคราว"""
        if choice != "new" and choice is not None:
            v3 = doc.GetElement(choice["id"])
            if v3 is None:
                raise Exception(u"ไม่พบ 3D view ที่เลือก")
            self.view3d = v3
            self.is_temp = (v3.Name == VIEW3D_NAME)
            self.server.set_view(v3.Id)
            log("setup_3d: use existing view '{}' id={}".format(v3.Name, eid_val(v3.Id)))
            return
        v3 = None
        for v in FilteredElementCollector(doc).OfClass(View3D).ToElements():
            if (not v.IsTemplate) and v.Name == VIEW3D_NAME:
                v3 = v
                break
        t = Transaction(doc, "NRK View Range 3D: setup")
        t.Start()
        try:
            if v3 is None:
                vft = [x for x in FilteredElementCollector(doc).OfClass(ViewFamilyType)
                       if x.ViewFamily == ViewFamily.ThreeDimensional][0]
                v3 = View3D.CreateIsometric(doc, vft.Id)
                v3.Name = VIEW3D_NAME
            self._apply_section_box(v3, self.initial_zs())
            t.Commit()
        except Exception:
            t.RollBack()
            raise
        self.view3d = v3
        self.is_temp = True
        self.server.set_view(v3.Id)

    def initial_zs(self):
        rng = read_plan_range(self.plan, self.levels)
        zs = {}
        for k in KEYS:
            kind, lval, off = rng[k]
            zs[k] = self.resolve_z(k, kind, lval, off / MM)
        return zs

    def _apply_section_box(self, v3, zs, eps=0.0):
        """Section Box: ความสูงเท่ากับ Top (บน) และ View Depth (ล่าง) เป๊ะๆ
        ส่วน X/Y เผื่อขอบ 1.5 ม. จากขอบแปลน"""
        pad = 1500.0 / MM
        xs = [p[0] for p in self.rect]
        ys = [p[1] for p in self.rect]
        z_a, z_b = zs["top"], zs["depth"]
        zmax = min(max(z_a, z_b), self.z_hi)
        zmin = max(min(z_a, z_b), self.z_lo)
        if zmax - zmin < 0.01:          # กัน box แบนจน Revit ไม่ยอมรับ
            zmax = zmin + 0.01
        bb = BoundingBoxXYZ()
        bb.Transform = Transform.Identity
        bb.Min = XYZ(min(xs) - pad, min(ys) - pad, zmin)
        bb.Max = XYZ(max(xs) + pad, max(ys) + pad, zmax + eps)
        v3.SetSectionBox(bb)
        v3.IsSectionBoxActive = True

    # ---- registration ----
    def register(self):
        svc = ExternalServiceRegistry.GetService(
            ExternalServices.BuiltInExternalServices.DirectContext3DService)
        try:
            svc.RemoveServer(SERVER_GUID)
        except Exception:
            pass
        svc.AddServer(self.server)
        ms = svc  # MultiServerService
        ids = ms.GetActiveServerIds()
        if not any(i == SERVER_GUID for i in ids):
            ids.Add(SERVER_GUID)
        ms.SetActiveServers(ids)
        try:
            active = [str(i) for i in ms.GetActiveServerIds()]
            log("registered. server={} active={}".format(str(SERVER_GUID), active))
        except Exception:
            log("registered (cannot list active ids)")

    def force_regen(self):
        """แก้ section box ของ 3D view เล็กน้อย 2 ครั้ง (2 transaction) เพื่อบังคับให้
        Revit regenerate graphics ของ view แล้วถาม CanExecute/RenderScene ใหม่"""
        if not self.is_temp:
            log("force_regen skipped (user view)")
            return
        zs = self.initial_zs()
        for eps in (0.05, 0.0):
            t = Transaction(doc, "NRK View Range 3D: regen")
            t.Start()
            try:
                self._apply_section_box(doc.GetElement(self.view3d.Id), zs, eps)
                t.Commit()
            except Exception:
                t.RollBack()
                log("force_regen error:\n" + traceback.format_exc())
                return
        log("force_regen done")

    def reactivate(self):
        """ปิด-เปิด server ใน active list เพื่อให้ Revit ถาม CanExecute/bbox ใหม่"""
        try:
            from System.Collections.Generic import List
            svc = ExternalServiceRegistry.GetService(
                ExternalServices.BuiltInExternalServices.DirectContext3DService)
            ids = svc.GetActiveServerIds()
            others = List[Guid]()
            for i in ids:
                if i != SERVER_GUID:
                    others.Add(i)
            svc.SetActiveServers(others)
            both = List[Guid]()
            for i in others:
                both.Add(i)
            both.Add(SERVER_GUID)
            svc.SetActiveServers(both)
            log("servers toggled")
            self.force_regen()
            uidoc.RefreshActiveView()
            log("reactivated")
        except Exception:
            log("reactivate error:\n" + traceback.format_exc())

    def unregister(self):
        try:
            svc = ExternalServiceRegistry.GetService(
                ExternalServices.BuiltInExternalServices.DirectContext3DService)
            ids = svc.GetActiveServerIds()
            keep = [i for i in ids if i != SERVER_GUID]
            from System.Collections.Generic import List
            lst = List[Guid]()
            for i in keep:
                lst.Add(i)
            svc.SetActiveServers(lst)
            svc.RemoveServer(SERVER_GUID)
        except Exception:
            log("unregister error:\n" + traceback.format_exc())

    # ---- actions ที่ต้องรันใน API context ----
    def detect_origin(self):
        """สร้างรายการ 'กลับไปที่' ตอนปิด: แปลนเอง หรือชีทที่มี viewport ของแปลนนี้
        เลือกค่าเริ่มต้นจากสิ่งที่ตรวจได้ (ผู้ใช้เปลี่ยนเองได้ในหน้าต่าง)"""
        self.return_options = [
            {"label": u"แปลนนี้ (แท็บของตัวเอง)", "sheet_id": None, "vp_id": None, "sh_val": None}]
        self.return_index = 0
        try:
            from Autodesk.Revit.DB import ViewSheet, Viewport
            act = uidoc.ActiveView
            try:
                gra = uidoc.ActiveGraphicalView
            except Exception:
                gra = None
            open_ids = set()
            for uv in uidoc.GetOpenUIViews():
                open_ids.add(eid_val(uv.ViewId))
            plan_val = eid_val(self.plan_id)
            act_sheet_val = eid_val(act.Id) if isinstance(act, ViewSheet) else None
            opts = []
            for vp in FilteredElementCollector(doc).OfClass(Viewport):
                if eid_val(vp.ViewId) != plan_val:
                    continue
                sh = doc.GetElement(vp.SheetId)
                if sh is None:
                    continue
                opts.append({
                    "label": u"ชีท {} - {} (activate view นี้บนชีท)".format(sh.SheetNumber, sh.Name),
                    "sheet_id": vp.SheetId, "vp_id": vp.Id, "sh_val": eid_val(vp.SheetId)})
            self.return_options += opts
            pick = 0
            for n, o in enumerate(opts, 1):          # 1) API บอกตรงๆ ว่า active คือชีท
                if o["sh_val"] == act_sheet_val:
                    pick = n
                    break
            if pick == 0:                              # 2) ชีทที่มีแปลนนี้เปิดเป็นแท็บอยู่
                for n, o in enumerate(opts, 1):
                    if o["sh_val"] in open_ids:
                        pick = n
                        break
            if pick == 0 and opts and self.settings.get("return_to_sheet"):
                pick = 1                               # 3) ครั้งก่อนผู้ใช้เลือกกลับชีท
            self.return_index = pick
            log("origin: ActiveView={} ({}), ActiveGraphicalView={}, plan_open_as_tab={}, "
                "open_ids={}, sheets_with_plan={}, default_index={}".format(
                    act.Name, act.ViewType, gra.Name if gra is not None else None,
                    plan_val in open_ids, sorted(open_ids), [o["sh_val"] for o in opts], pick))
        except Exception:
            log("detect_origin error:\n" + traceback.format_exc())

    def go_back(self, uiapp):
        """กลับไปที่ที่เลือกไว้ในหน้าต่าง: ชีท (แล้ว activate viewport เดิมซ้ำ) หรือแปลน"""
        opt = None
        try:
            opt = self.return_options[self.return_index]
        except Exception:
            opt = None
        if opt is not None and opt["sheet_id"] is not None:
            uidoc.ActiveView = doc.GetElement(opt["sheet_id"])
            try:
                from System.Collections.Generic import List
                from Autodesk.Revit.UI import RevitCommandId, PostableCommand
                ids = List[ElementId]()
                ids.Add(opt["vp_id"])
                uidoc.Selection.SetElementIds(ids)
                cmd_enum = getattr(PostableCommand, "ActivateView", None)
                if cmd_enum is None:
                    log("go_back: ไม่พบ PostableCommand.ActivateView -> กลับถึงชีทเท่านั้น")
                else:
                    uiapp.PostCommand(RevitCommandId.LookupPostableCommandId(cmd_enum))
                    log("go_back: กลับชีทและสั่ง Activate View ให้ viewport เดิมแล้ว")
            except Exception:
                log("go_back activate-viewport error:\n" + traceback.format_exc())
        else:
            uidoc.ActiveView = doc.GetElement(self.plan_id)

    def go_to_3d(self):
        """สลับไป 3D view; คืน error text ถ้าล้มเหลว"""
        try:
            uidoc.ActiveView = doc.GetElement(self.view3d.Id)
            return u""
        except Exception as ex1:
            try:
                uidoc.RequestViewChange(doc.GetElement(self.view3d.Id))
                return u"(ใช้ RequestViewChange แทน: {})".format(ex1)
            except Exception as ex2:
                return u"ActiveView: {} | RequestViewChange: {}".format(ex1, ex2)

    # ---- เลือก / เปลี่ยน 3D view ----
    def label_view(self):
        try:
            nm = self.view3d.Name
        except Exception:
            nm = u"?"
        tag = u" (ชั่วคราว)" if self.is_temp else u""
        return u"3D View: {}{}".format(nm, tag)

    def ui_pick_view(self):
        """เรียกจาก UI thread: เปิดหน้าต่างเลือก แล้วค่อยส่งงานเข้า API context"""
        views = collect_3d_views()
        choice, skip = pick_view(views, self.settings, owner=self.window)
        if choice is None:
            return
        self.settings = remember_choice(self.settings, choice, skip)

        def do(uiapp):
            self.switch_view(choice)
        self.post(do)

    def switch_view(self, choice):
        old, old_temp = self.view3d, self.is_temp
        self.setup_3d(choice)
        self.activate_err = self.go_to_3d()
        try:
            for uv in uidoc.GetOpenUIViews():
                if eid_val(uv.ViewId) == eid_val(self.view3d.Id):
                    uv.ZoomToFit()
        except Exception:
            pass
        # ลบ view ชั่วคราวอันเก่าทิ้ง ถ้าเปลี่ยนไปใช้ view อื่น
        try:
            if old_temp and old is not None and eid_val(old.Id) != eid_val(self.view3d.Id):
                t = Transaction(doc, "NRK View Range 3D: delete old temp view")
                t.Start()
                try:
                    doc.Delete(old.Id)
                    t.Commit()
                except Exception:
                    t.RollBack()
        except Exception:
            log("switch_view delete error:\n" + traceback.format_exc())
        try:
            self.window.ctl("TxtView3D").Text = self.label_view()
        except Exception:
            pass
        self.reactivate()
        self.changed()

    def queue_goto3d(self):
        def do(uiapp):
            self.activate_err = self.go_to_3d()
            try:
                uidoc.RefreshActiveView()
            except Exception:
                pass
        self.post(do)

    def poll_active(self):
        def do(uiapp):
            try:
                self.active_name = u"{} ({})".format(
                    uidoc.ActiveView.Name, uidoc.ActiveView.ViewType)
            except Exception as ex:
                self.active_name = u"อ่านไม่ได้: {}".format(ex)
        self.post(do)

    def queue_apply(self):
        vals = self.window.values()

        def do(uiapp):
            if self.blocker:
                forms.alert(self.blocker, title="View Range 3D")
                return
            plan = doc.GetElement(self.plan_id)
            t = Transaction(doc, "NRK Set View Range")
            t.Start()
            try:
                vr = plan.GetViewRange()
                for k in KEYS:
                    kind, lval, off = vals[k]
                    if kind == "level":
                        lid = self.by_val[lval]["id"]
                    else:
                        lid = SP_IDS[kind]
                    vr.SetLevelId(PLANES[k], lid)
                    vr.SetOffset(PLANES[k], 0.0 if kind == "unlimited" else off)
                plan.SetViewRange(vr)
                t.Commit()
                self.window.ctl("TxtStatus").Text = u"✔ เขียนค่ากลับเข้า View Range ของแปลนแล้ว"
            except Exception as ex:
                t.RollBack()
                forms.alert(u"ตั้ง View Range ไม่สำเร็จ:\n{}".format(ex), title="View Range 3D")
        self.post(do)

    def queue_reset(self):
        def do(uiapp):
            plan = doc.GetElement(self.plan_id)
            self.levels = collect_levels()
            self.by_val = dict((l["val"], l) for l in self.levels)
            self.blocker = view_range_blocker(plan)
            self.window.load(self.levels, self.base_val, read_plan_range(plan, self.levels))
            self.window.ctl("TxtWarn").Text = self.blocker or u""
            self.changed()
        self.post(do)

    def queue_from_element(self, mode):
        """ตั้งระนาบจากความสูงของ element ที่เลือก
        mode: cut = กลางความสูง, top = หัว (ขอบบน), bot = ฐาน (ขอบล่าง)"""
        def do(uiapp):
            from Autodesk.Revit.UI.Selection import ObjectType
            from Autodesk.Revit.Exceptions import OperationCanceledException
            els = []
            for eid in uidoc.Selection.GetElementIds():
                e = doc.GetElement(eid)
                if e is not None:
                    els.append(e)
            if not els:
                try:
                    ref = uidoc.Selection.PickObject(
                        ObjectType.Element, u"เลือก element ที่ต้องการใช้ความสูงเป็นอ้างอิง (Esc = ยกเลิก)")
                except OperationCanceledException:
                    return
                e = doc.GetElement(ref.ElementId)
                if e is not None:
                    els.append(e)
            zlo = zhi = None
            for e in els:
                bb = e.get_BoundingBox(None)
                if bb is None:
                    continue
                t = bb.Transform
                z1, z2 = t.OfPoint(bb.Min).Z, t.OfPoint(bb.Max).Z
                lo, hi = min(z1, z2), max(z1, z2)
                zlo = lo if zlo is None else min(zlo, lo)
                zhi = hi if zhi is None else max(zhi, hi)
            if zlo is None:
                forms.alert(u"element ที่เลือกไม่มีขอบเขตความสูงให้อ่านค่า", title="View Range 3D")
                return
            if mode == "cut":
                z, name, how = (zlo + zhi) / 2.0, u"Cut Plane", u"กลางความสูง"
            elif mode == "top":
                z, name, how = zhi, u"Top", u"หัว"
            else:
                z, name, how = zlo, u"Bottom", u"ฐาน"
            base = self.by_val[self.base_val]
            off = int(round((z - base["elev"]) * MM))
            self.window.set_plane(mode, "level", self.base_val, off)
            self.changed()
            shift = base["elev"] - base["pelev"]
            msg = u"ตั้ง {} = {:+.3f} ม. ({}ของ element ที่เลือก {} ชิ้น) ยังไม่ได้เขียนลงแปลน".format(
                name, (z - shift) * 0.3048, how, len(els))
            old = self.window.ctl("TxtStatus").Text
            self.window.ctl("TxtStatus").Text = msg + (u"\n" + old if old else u"")
        self.post(do)

    def queue_sectionbox(self):
        """ตั้งค่า 4 ระนาบตาม Section Box ของ 3D view ที่เลือก:
        Top/Cut = ขอบบนของกล่อง, Bottom/Depth = ขอบล่างของกล่อง
        (ปรับค่าใน UI ให้ดูพรีวิวก่อน ยังไม่เขียนลงแปลนจนกว่าจะกด 'ใช้ค่ากับแปลน')"""
        def do(uiapp):
            v3 = doc.GetElement(self.view3d.Id) if self.view3d is not None else None
            if v3 is None or (not isinstance(v3, View3D)) or (not v3.IsSectionBoxActive):
                forms.alert(u"3D view ที่เลือกยังไม่ได้เปิด Section Box\n"
                            u"เปิด Section Box ใน 3D view นั้นก่อน (Properties > Section Box)",
                            title="View Range 3D")
                return
            sb = v3.GetSectionBox()
            t = sb.Transform
            zs = []
            for x in (sb.Min.X, sb.Max.X):
                for y in (sb.Min.Y, sb.Max.Y):
                    for z in (sb.Min.Z, sb.Max.Z):
                        zs.append(t.OfPoint(XYZ(x, y, z)).Z)
            z_top, z_bot = max(zs), min(zs)
            base = self.by_val[self.base_val]
            off_top = int(round((z_top - base["elev"]) * MM))
            off_bot = int(round((z_bot - base["elev"]) * MM))
            rng = {
                "top": ("level", self.base_val, off_top),
                "cut": ("level", self.base_val, off_top),
                "bot": ("level", self.base_val, off_bot),
                "depth": ("level", self.base_val, off_bot),
            }
            self.window.load(self.levels, self.base_val, rng)
            self.changed()
            shift = base["elev"] - base["pelev"]
            msg = (u"ตั้งตาม Section Box: ขอบบน {:+.3f} ม. / ขอบล่าง {:+.3f} ม. "
                   u"(ยังไม่ได้เขียนลงแปลน กด \"ใช้ค่ากับแปลน\")").format(
                       (z_top - shift) * 0.3048, (z_bot - shift) * 0.3048)
            old = self.window.ctl("TxtStatus").Text
            self.window.ctl("TxtStatus").Text = msg + (u"\n" + old if old else u"")
        self.post(do)

    def queue_fit(self):
        zs = self.compute_planes()

        def do(uiapp):
            t = Transaction(doc, "NRK View Range 3D: section box")
            t.Start()
            try:
                self._apply_section_box(doc.GetElement(self.view3d.Id), zs)
                t.Commit()
            except Exception:
                t.RollBack()
                log("fit error:\n" + traceback.format_exc())
        self.post(do)

    def queue_cleanup(self, delete_view):
        def do(uiapp):
            if self._cleaned:
                return
            self._cleaned = True
            self.unregister()
            if delete_view:
                try:
                    self.go_back(uiapp)
                except Exception:
                    log("go_back error:\n" + traceback.format_exc())
                if self.is_temp and self.view3d is not None:
                    t = Transaction(doc, "NRK View Range 3D: cleanup")
                    t.Start()
                    try:
                        doc.Delete(self.view3d.Id)
                        t.Commit()
                    except Exception:
                        t.RollBack()
                        log("delete 3D view error:\n" + traceback.format_exc())
            try:
                uidoc.RefreshActiveView()
            except Exception:
                pass
            st = sys.modules.get(STATE_KEY)
            if st is not None:
                st.tool = None
        self.post(do)


# --------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------
def main():
    st = sys.modules.get(STATE_KEY)
    if st is None:
        st = types.ModuleType(STATE_KEY)
        st.tool = None
        sys.modules[STATE_KEY] = st
    st.snap = dict(globals())      # เก็บไว้ใส่กลับเมื่อ pyRevit ล้าง global
    if st.tool is not None:
        try:
            st.tool.window.Activate()
            return
        except Exception:
            st.tool = None

    plan = uidoc.ActiveView
    if not isinstance(plan, ViewPlan):
        # view ที่ activate อยู่บนชีท: ActiveView อาจเป็นชีท ต้องใช้ ActiveGraphicalView
        try:
            g = uidoc.ActiveGraphicalView
            if isinstance(g, ViewPlan):
                plan = g
        except Exception:
            pass
    if (not isinstance(plan, ViewPlan)) or plan.IsTemplate or plan.ViewType not in (
            ViewType.FloorPlan, ViewType.CeilingPlan, ViewType.EngineeringPlan):
        forms.alert(u"กรุณาเปิดแปลน (Floor / Ceiling / Structural Plan) ก่อนกดปุ่ม",
                    title="View Range 3D")
        return
    if plan.GenLevel is None:
        forms.alert(u"แปลนนี้ไม่มี Level อ้างอิง", title="View Range 3D")
        return

    # --- เลือก 3D view (จำค่าล่าสุด / ข้ามหน้าต่างได้) ---
    settings = load_settings()
    views = collect_3d_views()
    last = find_last_view(views, settings)
    skip_ok = bool(settings.get("skip_dialog")) and last is not None
    if not views:
        choice = "new"      # โมเดลไม่มี 3D view ให้เลือกเลย -> สร้างชั่วคราวให้อัตโนมัติ
    elif skip_ok:
        choice = last
    else:
        choice, skip = pick_view(views, settings)
        if choice is None:
            return
        settings = remember_choice(settings, choice, skip)

    tool = Tool(plan)
    tool.settings = settings
    try:
        cs = settings.get("colors")
        if isinstance(cs, dict):
            for k in KEYS:
                v = cs.get(k)
                if v and len(v) == 3:
                    tool.colors[k] = (int(v[0]), int(v[1]), int(v[2]))
    except Exception:
        log("load colors error:\n" + traceback.format_exc())
    tool.detect_origin()
    tool.setup_3d(choice)
    zs0 = tool.initial_zs()
    tool.server.set_data(tool.rect, [(zs0[k], tool.colors[k]) for k in KEYS])
    tool.register()

    win = VRWindow(tool)
    tool.window = win
    rng = read_plan_range(plan, tool.levels)
    win.load(tool.levels, tool.base_val, rng)
    win.ctl("TxtPlan").Text = plan.Name
    win.ctl("TxtPlan").ToolTip = plan.Name
    win.ctl("TxtLevel").Text = u"Level: {}".format(plan.GenLevel.Name)
    win.ctl("TxtWarn").Text = tool.blocker or u""
    win.ctl("TxtView3D").Text = tool.label_view()
    win.load_return(tool.return_options, tool.return_index)

    # --- สไตล์ระนาบ: สี / ความหนาขอบ / โซน (จำค่าไว้ใน settings) ---
    tool._loading_ui = True
    win.refresh_swatches(tool.colors)
    cmbp = win.ctl("CmbPalette")
    for _name, _label in PALETTE_NAMES:
        cmbp.Items.Add(_label)
    _names = [n for n, _l in PALETTE_NAMES]
    _pal = settings.get("palette", "default")
    cmbp.SelectedIndex = _names.index(_pal) if _pal in _names else 0
    try:
        win.ctl("SldBorder").Value = max(20, min(600, int(settings.get("border_mm", 150))))
    except Exception:
        pass
    win.ctl("ChkZones").IsChecked = bool(settings.get("show_zones", True))
    tool._loading_ui = False
    tool.on_style_change()
    try:
        pct = int(settings.get("alpha_pct", 85))
    except Exception:
        pct = 85
    pct = max(0, min(99, pct))
    tool.server.set_alpha(pct * 255 / 100.0)
    win.ctl("SldAlpha").Value = pct
    win.ctl("TxtAlpha").Text = u"{}%".format(pct)
    st.tool = tool

    # สลับไปที่ 3D view แล้ว zoom
    tool.activate_err = tool.go_to_3d()
    try:
        for uv in uidoc.GetOpenUIViews():
            if eid_val(uv.ViewId) == eid_val(tool.view3d.Id):
                uv.ZoomToFit()
    except Exception as ex:
        tool.activate_err += u" | zoom: {}".format(ex)

    log("start: plan={} view3d={} rect={}".format(
        plan.Name, eid_val(tool.view3d.Id), tool.rect))
    tool.changed()

    # ตัวนับวินิจฉัย อัปเดตทุก 1 วินาที
    from System import TimeSpan
    from System.Windows.Threading import DispatcherTimer
    timer = DispatcherTimer()
    timer.Interval = TimeSpan.FromSeconds(1)

    def tick_inner():
        _restore()
        sv = tool.server
        parts = []
        try:
            parts.append(u"diag: CanExecute {}/{} (true), RenderScene {}, วาดสำเร็จ {}".format(
                sv.n_can, sv.n_can_true, sv.n_render, sv.n_flush))
            parts.append(u"bbox {} ครั้ง, transparent-pass {} ครั้ง, view เป้าหมาย id {}, "
                         u"ถามถึง 3D view {} ครั้ง".format(
                             sv.n_bbox, sv.n_tp, sv._view_val, sv.n_can_3d))
        except Exception as ex:
            parts.append(u"diag error (counters): {!r}".format(ex))
        try:
            if sv._data is not None:
                rc, pl = sv._data
                parts.append(u"rect(ft): x {:.1f}..{:.1f}, y {:.1f}..{:.1f} | z(ft): {}".format(
                    min(p[0] for p in rc), max(p[0] for p in rc),
                    min(p[1] for p in rc), max(p[1] for p in rc),
                    u", ".join(u"{:.1f}".format(q[0]) for q in pl)))
            else:
                parts.append(u"server ยังไม่มีข้อมูลระนาบ")
        except Exception as ex:
            parts.append(u"diag error (rect): {!r}".format(ex))
        try:
            parts.append(u"Revit ถามถึง: {}".format(sv.last_seen))
        except Exception as ex:
            parts.append(u"diag error (last_seen): {!r}".format(ex))
        try:
            if sv.last_err:
                parts.append(u"error: {}".format(sv.last_err.strip().splitlines()[-1]))
        except Exception as ex:
            parts.append(u"diag error (last_err): {!r}".format(ex))
        try:
            top = sorted(sv.views.items(), key=lambda kv: -kv[1])[:5]
            parts.append(u"CanExecute แยก view: " + u", ".join(
                u"{}={}".format(k, v) for k, v in top))
        except Exception as ex:
            parts.append(u"diag error (views): {!r}".format(ex))
        try:
            nr = getattr(st, "n_restore", 0)
            parts.append(u"globals ถูกล้าง/ใส่กลับ: {} ครั้ง {}".format(
                nr, u", ".join(getattr(st, "restored", [])[:12])))
        except Exception as ex:
            parts.append(u"diag error (restore): {!r}".format(ex))
        parts.append(u"view ที่แสดงอยู่ตอนนี้: {}".format(tool.active_name))
        if tool.activate_err:
            parts.append(u"สลับ view: {}".format(tool.activate_err))
        tool.poll_active()
        win.ctl("TxtDiag").Text = u"\n".join(parts)
        try:
            win.ctl("TxtLog").Text = (
                u"log file: {} {}\n".format(LOG_PATH, LOG_FILE_ERR[0]) +
                u"\n".join(u"{}".format(x) for x in LOG_BUF[-12:]))
        except Exception as ex:
            win.ctl("TxtLog").Text = u"log display error: {!r}".format(ex)
    def tick(s, e):
        try:
            tick_inner()
        except Exception:
            tb = __import__("traceback").format_exc()
            try:
                log("tick error:\n" + tb)
            except Exception:
                pass
            try:
                win.ctl("TxtDiag").Text = u"tick error: " + tb.strip().splitlines()[-1]
            except Exception:
                pass
    timer.Tick += tick

    # timer + การเก็บข้อมูลวินิจฉัยทำงานเฉพาะตอนเปิดแถบ "วินิจฉัย"
    def on_diag_open(s, e):
        tool.server.diag_on = True
        timer.Start()
        tick(None, None)

    def on_diag_close(s, e):
        tool.server.diag_on = False
        timer.Stop()
    win.ctl("ExpDiag").Expanded += on_diag_open
    win.ctl("ExpDiag").Collapsed += on_diag_close
    win._timer = timer
    win.Closed += lambda s, e: timer.Stop()

    # ขนาด/ตำแหน่งหน้าต่าง: ไม่สูงเกินจอ (เลื่อนดูได้) และจำตำแหน่งครั้งก่อน
    try:
        from System.Windows import SystemParameters
        win.MaxHeight = min(SystemParameters.WorkArea.Height - 20, 760)
        win.ctl("ExpDisplay").IsExpanded = bool(settings.get("exp_display", False))
        L = float(settings.get("win_left", 60))
        T = float(settings.get("win_top", 90))
        vl, vt = SystemParameters.VirtualScreenLeft, SystemParameters.VirtualScreenTop
        vw, vh = SystemParameters.VirtualScreenWidth, SystemParameters.VirtualScreenHeight
        if vl - 20 <= L <= vl + vw - 120 and vt <= T <= vt + vh - 80:
            win.Left, win.Top = L, T
    except Exception:
        log("window placement error:\n" + traceback.format_exc())
    win.Show()
    tool.post(lambda uiapp: tool.reactivate())


try:
    main()
except Exception:
    log("main error:\n" + traceback.format_exc())
    forms.alert(u"เกิดข้อผิดพลาด ดู log ที่\n{}".format(LOG_INFO[0]), title="View Range 3D")
