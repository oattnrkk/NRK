# -*- coding: utf-8 -*-
"""Tag Cloud Loops
tag Revision Cloud ทีละ "ก้อน" (loop) แม้ทั้งหมดจะเป็น Revision Cloud element เดียว
1) เลือก Revision Cloud (เลือกไว้ก่อน หรือ pick หลังกดปุ่ม)
2) เลือก Tag type + รูปแบบการวาง
3) เครื่องมือจะแยกก้อนของแต่ละ cloud แล้ววาง tag ให้ทีละก้อน
"""
__title__ = u'Tag\nCloud Loops'
__author__ = 'NRK'

from pyrevit import revit, DB, forms, script
from Autodesk.Revit.UI.Selection import ISelectionFilter, ObjectType

doc = revit.doc
uidoc = revit.uidoc
view = doc.ActiveView
output = script.get_output()

MODE_ABOVE = u'เหนือก้อน + leader'
MODE_CENTER = u'กลางก้อน (ไม่มี leader)'
TAG_OFFSET_MM = 6.0          # ระยะ tag เหนือก้อน (mm บนกระดาษ)
KEY_DIGITS = 4               # ปัดทศนิยมของ endpoint (ft) เพื่อจับว่าเส้นต่อกัน


class CloudFilter(ISelectionFilter):
    def AllowElement(self, e):
        return isinstance(e, DB.RevisionCloud)

    def AllowReference(self, r, p):
        return False


def get_clouds():
    clouds = []
    for eid in uidoc.Selection.GetElementIds():
        e = doc.GetElement(eid)
        if isinstance(e, DB.RevisionCloud):
            clouds.append(e)
    if clouds:
        return clouds
    try:
        refs = uidoc.Selection.PickObjects(
            ObjectType.Element, CloudFilter(),
            u'เลือก Revision Cloud (กด Finish เมื่อเสร็จ)')
    except Exception:
        return []
    return [doc.GetElement(r.ElementId) for r in refs]


def get_tag_types():
    col = (DB.FilteredElementCollector(doc)
           .OfCategory(DB.BuiltInCategory.OST_RevisionCloudTags)
           .WhereElementIsElementType())
    types = {}
    for t in col:
        name = u'{} : {}'.format(t.FamilyName, DB.Element.Name.GetValue(t))
        types[name] = t
    return types


def key_of(p):
    return (round(p.X, KEY_DIGITS), round(p.Y, KEY_DIGITS), round(p.Z, KEY_DIGITS))


def group_loops(curves):
    """รวมเส้นที่ปลายต่อกันให้เป็นก้อน (union-find จาก endpoint)"""
    curves = list(curves)
    parent = list(range(len(curves)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    seen = {}
    for i, c in enumerate(curves):
        for p in (c.GetEndPoint(0), c.GetEndPoint(1)):
            k = key_of(p)
            if k in seen:
                a, b = find(i), find(seen[k])
                if a != b:
                    parent[a] = b
            else:
                seen[k] = i

    groups = {}
    for i, c in enumerate(curves):
        groups.setdefault(find(i), []).append(c)
    return list(groups.values())


def loop_geometry(loop):
    """คืน (center, top_point) ของก้อน ในระนาบของ view"""
    origin = view.Origin
    right = view.RightDirection
    up = view.UpDirection
    vdir = view.ViewDirection

    pts = []
    for c in loop:
        pts.extend(list(c.Tessellate()))

    us, vs = [], []
    for p in pts:
        d = p.Subtract(origin)
        us.append(d.DotProduct(right))
        vs.append(d.DotProduct(up))

    depth = pts[0].Subtract(origin).DotProduct(vdir)
    uc = (min(us) + max(us)) / 2.0
    vc = (min(vs) + max(vs)) / 2.0

    def to_xyz(u, v):
        return (origin.Add(right.Multiply(u))
                      .Add(up.Multiply(v))
                      .Add(vdir.Multiply(depth)))

    center = to_xyz(uc, vc)
    top_i = vs.index(max(vs))
    top_pt = pts[top_i]
    return center, top_pt


def existing_tag_count(cloud):
    n = 0
    for t in (DB.FilteredElementCollector(doc, view.Id)
              .OfClass(DB.IndependentTag)):
        try:
            ids = list(t.GetTaggedLocalElementIds())
        except Exception:
            ids = []
        if any(i == cloud.Id for i in ids):
            n += 1
    return n


def make_tag(cloud, type_id, head, leader_pt):
    ref = DB.Reference(cloud)
    use_leader = leader_pt is not None
    tag = DB.IndependentTag.Create(
        doc, type_id, view.Id, ref, use_leader,
        DB.TagOrientation.Horizontal, head)
    try:
        tag.TagHeadPosition = head
    except Exception:
        pass
    if use_leader:
        try:
            tag.LeaderEndCondition = DB.LeaderEndCondition.Free
            tref = list(tag.GetTaggedReferences())[0]
            tag.SetLeaderEnd(tref, leader_pt)
        except Exception:
            pass
    return tag


# ---------------------------------------------------------------- main
clouds = get_clouds()
if not clouds:
    script.exit()

types = get_tag_types()
if not types:
    forms.alert(u'ไม่พบ Revision Cloud Tag ในโปรเจกต์ (ต้อง Load family ก่อน)',
                exitscript=True)

if len(types) == 1:
    tag_type = list(types.values())[0]
else:
    name = forms.SelectFromList.show(
        sorted(types.keys()), title=u'เลือก Tag type', multiselect=False)
    if not name:
        script.exit()
    tag_type = types[name]

mode = forms.CommandSwitchWindow.show(
    [MODE_ABOVE, MODE_CENTER], message=u'วาง tag แบบไหน?')
if not mode:
    script.exit()

scale = view.Scale if view.Scale else 100
offset_ft = (TAG_OFFSET_MM / 304.8) * scale
up_vec = view.UpDirection

report = []
total = 0
with revit.Transaction(u'Tag Revision Cloud Loops'):
    for cloud in clouds:
        cid = str(cloud.Id)
        if cloud.OwnerViewId != view.Id:
            report.append([cid, '-', u'ข้าม: cloud ไม่ได้อยู่ใน view ปัจจุบัน'])
            continue
        try:
            curves = list(cloud.GetSketchCurves())
        except Exception as ex:
            report.append([cid, '-', u'อ่านเส้นของ cloud ไม่ได้: {}'.format(ex)])
            continue

        loops = group_loops(curves)
        already = existing_tag_count(cloud)
        if already >= len(loops):
            report.append([cid, len(loops),
                           u'ข้าม: มี tag อยู่แล้ว {} ตัว'.format(already)])
            continue

        done = 0
        for loop in loops:
            try:
                center, top_pt = loop_geometry(loop)
                if mode == MODE_ABOVE:
                    head = top_pt.Add(up_vec.Multiply(offset_ft))
                    make_tag(cloud, tag_type.Id, head, top_pt)
                else:
                    make_tag(cloud, tag_type.Id, center, None)
                done += 1
            except Exception as ex:
                report.append([cid, '-', u'วาง tag ไม่ได้: {}'.format(ex)])
        total += done
        report.append([cid, len(loops), u'วาง tag {} ตัว'.format(done)])

output.print_md(u'## Tag Cloud Loops')
output.print_table(table_data=report,
                   columns=[u'Cloud Id', u'จำนวนก้อน', u'ผล'])
output.print_md(u'**รวมวาง tag ทั้งหมด {} ตัว**'.format(total))
