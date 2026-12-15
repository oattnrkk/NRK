# -*- coding: utf-8 -*-
"""Tag Cloud Loops
tag Revision Cloud ทีละ "ก้อน" (loop) แม้ทั้งหมดจะเป็น Revision Cloud element เดียว

คลิกปกติ  = ทำเลย (เลือก cloud ไว้ = เฉพาะที่เลือก, ไม่ได้เลือก = ทุก cloud ใน view นี้)
Shift+คลิก = เปลี่ยน Tag type / รูปแบบการวาง (จะจำไว้เป็นค่าเริ่มต้น)
"""
__title__ = u'Tag\nCloud Loops'
__author__ = 'NRK'

from pyrevit import revit, DB, forms, script

doc = revit.doc
uidoc = revit.uidoc
view = doc.ActiveView
output = script.get_output()

MODE_ABOVE = u'เหนือก้อน + leader'
MODE_CENTER = u'กลางก้อน (ไม่มี leader)'
TAG_OFFSET_MM = 6.0          # ระยะ tag เหนือก้อน (mm บนกระดาษ)
KEY_DIGITS = 4               # ปัดทศนิยมของ endpoint (ft) เพื่อจับว่าเส้นต่อกัน


# ---------------------------------------------------------------- helpers
def get_clouds():
    """เลือกไว้ = ใช้ที่เลือก, ไม่ได้เลือก = ทุก Revision Cloud ใน view นี้"""
    sel = []
    for eid in uidoc.Selection.GetElementIds():
        e = doc.GetElement(eid)
        if isinstance(e, DB.RevisionCloud):
            sel.append(e)
    if sel:
        return sel
    return list(DB.FilteredElementCollector(doc, view.Id)
                .OfClass(DB.RevisionCloud))


def elem_name(e):
    """ชื่อ element (กัน error เรื่อง .Name ใน IronPython บางเวอร์ชัน)"""
    try:
        return e.Name
    except Exception:
        pass
    try:
        return DB.Element.Name.__get__(e)
    except Exception:
        return str(e.Id)


def get_tag_types():
    col = (DB.FilteredElementCollector(doc)
           .OfCategory(DB.BuiltInCategory.OST_RevisionCloudTags)
           .WhereElementIsElementType())
    types = {}
    for t in col:
        try:
            fam = t.FamilyName
        except Exception:
            fam = u''
        name = u'{} : {}'.format(fam, elem_name(t))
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
    order = []
    for i, c in enumerate(curves):
        r = find(i)
        if r not in groups:
            groups[r] = []
            order.append(r)
        groups[r].append(c)
    return [groups[r] for r in order]


def loop_geometry(loop):
    """คืน (จุดกลางก้อน, จุดกึ่งกลางขอบบนของก้อน) ในระนาบของ view"""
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

    center = (origin.Add(right.Multiply(uc))
                    .Add(up.Multiply(vc))
                    .Add(vdir.Multiply(depth)))
    # จุดกึ่งกลางแนวนอน ที่ขอบบนสุดของก้อน (tag จะอยู่ตรงกลางเหนือก้อน)
    top_pt = (origin.Add(right.Multiply(uc))
                    .Add(up.Multiply(max(vs)))
                    .Add(vdir.Multiply(depth)))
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
            tag.LeaderEndCondition = DB.LeaderEndCondition.Attached
        except Exception:
            pass
    return tag


# ---------------------------------------------------------------- settings
try:
    SHIFT = bool(__shiftclick__)
except NameError:
    SHIFT = False

MODES = [('above', MODE_ABOVE), ('center', MODE_CENTER)]
KEY2MODE = dict(MODES)
MODE2KEY = dict((v, k) for k, v in MODES)

cfg = script.get_config('tag_cloud_loops')


def cfg_get(name):
    try:
        return getattr(cfg, name, None)
    except Exception:
        return None


def cfg_set(name, value):
    try:
        setattr(cfg, name, value)
        script.save_config()
    except Exception:
        pass


# ---------------------------------------------------------------- main
clouds = get_clouds()
if not clouds:
    forms.alert(u'ไม่พบ Revision Cloud ใน view นี้', exitscript=True)

types = get_tag_types()
if not types:
    forms.alert(u'ไม่พบ Revision Cloud Tag ในโปรเจกต์ (ต้อง Load family ก่อน)',
                exitscript=True)

# tag type: มีชนิดเดียว = ใช้เลย / เคยเลือกไว้ = ใช้ซ้ำ / ไม่งั้นถามครั้งเดียว
if len(types) == 1:
    tag_type = list(types.values())[0]
else:
    saved = cfg_get('tag_type')
    if saved in types and not SHIFT:
        tag_type = types[saved]
    else:
        name = forms.SelectFromList.show(
            sorted(types.keys()), title=u'เลือก Tag type (จะจำไว้)',
            multiselect=False)
        if not name:
            script.exit()
        tag_type = types[name]
        cfg_set('tag_type', name)

# รูปแบบการวาง: ค่าเริ่มต้น = เหนือก้อน + leader
mode = KEY2MODE.get(cfg_get('mode'), MODE_ABOVE)
if SHIFT:
    picked = forms.CommandSwitchWindow.show(
        [MODE_ABOVE, MODE_CENTER],
        message=u'วาง tag แบบไหน? (จะจำไว้เป็นค่าเริ่มต้น)')
    if not picked:
        script.exit()
    mode = picked
    cfg_set('mode', MODE2KEY[mode])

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
            loops = group_loops(cloud.GetSketchCurves())
        except Exception as ex:
            report.append([cid, '-', u'อ่านเส้นของ cloud ไม่ได้: {}'.format(ex)])
            continue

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
                report.append([cid, len(loops), u'วาง tag ไม่ได้: {}'.format(ex)])
        total += done

# เงียบถ้าเรียบร้อย / เปิดตารางเฉพาะตอนมีรายการที่ข้ามหรือวางไม่ได้
if report:
    output.print_md(u'## Tag Cloud Loops: วาง tag {} ตัว (มีรายการให้ตรวจ)'.format(total))
    output.print_table(table_data=report,
                       columns=[u'Cloud Id', u'จำนวนก้อน', u'ผล'])
