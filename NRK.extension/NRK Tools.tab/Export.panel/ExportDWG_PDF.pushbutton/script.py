# -*- coding: utf-8 -*-
"""Export sheets to DWG and/or PDF with custom naming rules,
sheet set filtering, search, and hide-unchecked toggle."""
__title__ = "Export\nDWG / PDF"
__author__ = "Oat"

import clr
import os
import json
import datetime
import System

clr.AddReference('System.Windows.Forms')
clr.AddReference('System.Drawing')
import System.Windows.Forms as WinForms
import System.Drawing as Drawing
from System.Windows.Forms import *
from System.Drawing import *

clr.AddReference('RevitAPI')
from Autodesk.Revit.DB import *

clr.AddReference('RevitAPIUI')
from Autodesk.Revit.UI import TaskDialog

from pyrevit import revit

doc = revit.doc

# ป้องกันชื่อชนกับ Autodesk.Revit.DB (RevitAPI import ทับชื่อของ WinForms/System.Drawing)
Form = WinForms.Form
Label = WinForms.Label
ComboBox = WinForms.ComboBox
TextBox = WinForms.TextBox
CheckedListBox = WinForms.CheckedListBox
CheckBox = WinForms.CheckBox
DataGridView = WinForms.DataGridView
Button = WinForms.Button
FormStartPosition = WinForms.FormStartPosition
ComboBoxStyle = WinForms.ComboBoxStyle
MessageBox = WinForms.MessageBox
Control = WinForms.Control
Keys = WinForms.Keys
CheckState = WinForms.CheckState
FolderBrowserDialog = WinForms.FolderBrowserDialog
DialogResult = WinForms.DialogResult
ProgressBar = WinForms.ProgressBar
MessageBoxButtons = WinForms.MessageBoxButtons
MessageBoxIcon = WinForms.MessageBoxIcon
WinFormsApp = WinForms.Application
AnchorStyles = WinForms.AnchorStyles
ToolTip = WinForms.ToolTip

Color = Drawing.Color
Point = Drawing.Point
Size = Drawing.Size
Font = Drawing.Font
FontStyle = Drawing.FontStyle

# ---------- helper: ทำความสะอาดชื่อไฟล์ ----------
INVALID_CHARS = '\\/:*?"<>|'
def sanitize(text):
    if text is None:
        return ""
    for c in INVALID_CHARS:
        text = text.replace(c, "_")
    return text

# 1. เตรียมข้อมูลชีททั้งหมดในโมเดล
all_sheets = FilteredElementCollector(doc).OfClass(ViewSheet).ToElements()
all_sheets = sorted(all_sheets, key=lambda s: s.SheetNumber)

setup_names = []
collector = FilteredElementCollector(doc).OfClass(ExportDWGSettings).ToElements()
for s in collector:
    if s.Name and not s.Name.startswith(" "):
        setup_names.append(s.Name)
if not setup_names:
    setup_names = ["Standard_DWG"]

desktop_path = os.path.join(os.path.expanduser('~'), 'Desktop')

# ---------- helper: จำค่า config ล่าสุด (setup, output folder, naming rows, sheet set, formats) ----------
CONFIG_DIR = os.path.join(os.environ.get('APPDATA', desktop_path), 'PyRevitExportDWGPDF')
# ผูก config กับชื่อไฟล์โมเดล ไม่งั้นสลับโปรเจกต์แล้ว naming rule ของโปรเจกต์เก่าจะมาทับ
_doc_key = sanitize(os.path.splitext(os.path.basename(doc.PathName))[0]) if doc.PathName else sanitize(doc.Title)
CONFIG_PATH = os.path.join(CONFIG_DIR, 'last_config_{0}.json'.format(_doc_key or "untitled"))

def load_last_config():
    try:
        if os.path.exists(CONFIG_PATH):
            with open(CONFIG_PATH, 'r') as f:
                return json.load(f)
    except:
        pass
    return None

def save_last_config(cfg):
    try:
        if not os.path.exists(CONFIG_DIR):
            os.makedirs(CONFIG_DIR)
        with open(CONFIG_PATH, 'w') as f:
            json.dump(cfg, f)
    except:
        pass

last_config = load_last_config()

# 2. รวบรวมรายชื่อ parameter ที่มีให้เลือก (จากชีทแรกที่มีในโมเดล)
param_names = []
if all_sheets:
    sample_sheet = all_sheets[0]
    for p in sample_sheet.Parameters:
        try:
            nm = p.Definition.Name
            if nm and nm not in param_names:
                param_names.append(nm)
        except:
            pass
    param_names = sorted(param_names)

if "Sheet Number" not in param_names:
    param_names.insert(0, "Sheet Number")
if "Sheet Name" not in param_names:
    param_names.insert(1, "Sheet Name")

def get_param_value(sheet_obj, name):
    p = sheet_obj.LookupParameter(name)
    if p is None:
        return ""
    try:
        if p.StorageType == StorageType.String:
            return p.AsString() or ""
        else:
            return p.AsValueString() or ""
    except:
        return ""

# ---------- ดึง Sheet Set ที่มีอยู่แล้วในโมเดล (จาก Print Setup / Sheet Issue/Revisions) ----------
sheet_id_to_index = {}
for i, s in enumerate(all_sheets):
    sheet_id_to_index[s.Id] = i

MANUAL_SELECTION_LABEL = "(Manual Selection - เลือกเอง)"
sheet_set_names_all = []
sheet_set_map = {}  # name -> list of index ใน all_sheets

try:
    all_view_sheet_sets = FilteredElementCollector(doc).OfClass(ViewSheetSet).ToElements()
    for vss in all_view_sheet_sets:
        indices = []
        try:
            for v in vss.Views:
                if isinstance(v, ViewSheet) and v.Id in sheet_id_to_index:
                    indices.append(sheet_id_to_index[v.Id])
        except:
            pass
        if indices:
            sheet_set_names_all.append(vss.Name)
            sheet_set_map[vss.Name] = indices
except:
    pass

# ---------- ประวัติชุดชีทที่ export ล่าสุด (เก็บอัตโนมัติ ไม่ต้องกด Save ไม่แตะโมเดล) ----------
MAX_RECENT = 10
RECENT_PATH = os.path.join(CONFIG_DIR, 'recent_selections_{0}.json'.format(_doc_key or "untitled"))

uid_to_index = {}
num_to_index = {}
for i, s in enumerate(all_sheets):
    try:
        uid_to_index[s.UniqueId] = i
    except:
        pass
    num_to_index[s.SheetNumber] = i

def load_recent_selections():
    try:
        if os.path.exists(RECENT_PATH):
            with open(RECENT_PATH, 'r') as f:
                data = json.load(f)
            if isinstance(data, list):
                return data[:MAX_RECENT]
    except:
        pass
    return []

def write_recent_selections(data):
    try:
        if not os.path.exists(CONFIG_DIR):
            os.makedirs(CONFIG_DIR)
        with open(RECENT_PATH, 'w') as f:
            json.dump(data, f, indent=1)
    except:
        pass

recent_entries = load_recent_selections()  # ใหม่สุดอยู่หน้า

RECENT_PLACEHOLDER = "(Recent - ชุดที่ export ล่าสุด)"

def recent_label(entry):
    nums = [str(x.get("num", "?")) for x in entry.get("sheets", [])]
    shown = ", ".join(nums[:2]) + (" ..." if len(nums) > 2 else "")
    return "{0}  |  {1} sheets  |  {2}".format(entry.get("time", ""), len(nums), shown)

def build_recent_options():
    return [RECENT_PLACEHOLDER] + [recent_label(e) for e in recent_entries]

def add_recent_selection(indices):
    # เรียกตอนกด Export: จำชุดชีทที่ export จริง ชุดซ้ำกันจะถูกยกขึ้นบนสุดแทนการเพิ่มซ้ำ เก็บแค่ MAX_RECENT ชุด
    key = set(all_sheets[i].UniqueId for i in indices)
    entry = {
        "time": datetime.datetime.now().strftime("%d/%m %H:%M"),
        "sheets": [{"uid": all_sheets[i].UniqueId, "num": all_sheets[i].SheetNumber} for i in indices]
    }
    kept = [e for e in recent_entries if set(x.get("uid") for x in e.get("sheets", [])) != key]
    new_list = ([entry] + kept)[:MAX_RECENT]
    recent_entries[:] = new_list
    write_recent_selections(new_list)

sheetset_options = [MANUAL_SELECTION_LABEL] + sheet_set_names_all

# ---------- helper: สร้าง control แบบปลอดภัยสำหรับ .NET 8 hosting ----------
def new_ctrl(ctrl_type, **kwargs):
    obj = System.Activator.CreateInstance[ctrl_type]()
    for k, v in kwargs.items():
        setattr(obj, k, v)
    return obj

# ---------- Form ----------
win = new_ctrl(Form)
win.Text = "Export DWG / PDF - Setup Naming Rules"
win.Size = Size(1350, 660)
win.MinimumSize = Size(1350, 660)
win.StartPosition = FormStartPosition.CenterScreen
win.BackColor = Color.FromArgb(240, 240, 240)
win.Font = Font("Segoe UI", 9)
win.TopMost = True

# 1. ส่วนเลือก Export Setup & Folder
lbl_setup = new_ctrl(Label, Text="Export Setup:", Location=Point(20, 20), Size=Size(100, 23))
cb_setup = new_ctrl(ComboBox, Location=Point(120, 17), Size=Size(200, 23), DropDownStyle=ComboBoxStyle.DropDownList)
cb_setup.Items.AddRange(System.Array[System.Object](setup_names))
if last_config and last_config.get("setup") in setup_names:
    cb_setup.SelectedIndex = setup_names.index(last_config["setup"])
else:
    cb_setup.SelectedIndex = 0

lbl_folder = new_ctrl(Label, Text="Output Folder:", Location=Point(350, 20), Size=Size(90, 23))
initial_folder = desktop_path
if last_config and last_config.get("output_folder"):
    initial_folder = last_config["output_folder"]
txt_folder = new_ctrl(TextBox, Location=Point(440, 17), Size=Size(320, 23), Text=initial_folder, ReadOnly=True)
btn_browse = new_ctrl(Button, Text="Browse...", Location=Point(770, 16), Size=Size(90, 25))

def browse_clicked(sender, event):
    dlg = new_ctrl(FolderBrowserDialog)
    dlg.Description = "เลือกโฟลเดอร์ปลายทางสำหรับ Export"
    dlg.SelectedPath = txt_folder.Text
    if dlg.ShowDialog() == DialogResult.OK:
        txt_folder.Text = dlg.SelectedPath
btn_browse.Click += browse_clicked

# 1b. ส่วนเลือก Sheet Set ที่มีอยู่แล้ว + เลือกฟอร์แมตที่จะ export
lbl_sheetset = new_ctrl(Label, Text="Sheet Set:", Location=Point(20, 50), Size=Size(90, 23))
cb_sheetset = new_ctrl(ComboBox, Location=Point(115, 47), Size=Size(230, 23), DropDownStyle=ComboBoxStyle.DropDownList)
cb_sheetset.Items.AddRange(System.Array[System.Object](sheetset_options))
# เริ่มที่ Manual Selection เสมอ (ไม่จำ Sheet Set จากครั้งก่อน กันติ๊กชีทผิดชุดโดยไม่ตั้งใจ)
cb_sheetset.SelectedIndex = sheetset_options.index(MANUAL_SELECTION_LABEL)

default_export_dwg = True
default_export_pdf = True
if last_config:
    default_export_dwg = last_config.get("export_dwg", True)
    default_export_pdf = last_config.get("export_pdf", True)

chk_export_dwg = new_ctrl(CheckBox, Text="Export DWG", Location=Point(360, 49), Size=Size(100, 23), Checked=default_export_dwg)
chk_export_pdf = new_ctrl(CheckBox, Text="Export PDF", Location=Point(460, 49), Size=Size(100, 23), Checked=default_export_pdf)
lbl_recent = new_ctrl(Label, Text="Recent:", Location=Point(575, 50), Size=Size(50, 23))
cb_recent = new_ctrl(ComboBox, Location=Point(625, 47), Size=Size(330, 23), DropDownStyle=ComboBoxStyle.DropDownList)
cb_recent.Items.AddRange(System.Array[System.Object](build_recent_options()))
cb_recent.SelectedIndex = 0
lbl_sheetset_hint = new_ctrl(Label, Text="(เลือกแล้วระบบจะติ๊กชีทให้ ปรับเพิ่ม/ลดต่อได้)", Location=Point(965, 50), Size=Size(360, 23), ForeColor=Color.DimGray, Font=Font("Segoe UI", 8))

# 2. โซนเลือก Sheets (ซ้ายมือ)
lbl_sheets = new_ctrl(Label, Text="Select Sheets to Export:", Location=Point(20, 90), Size=Size(150, 23))
btn_check_all = new_ctrl(Button, Text="Check All", Location=Point(175, 88), Size=Size(75, 23))
btn_uncheck_all = new_ctrl(Button, Text="Uncheck All", Location=Point(255, 88), Size=Size(80, 23))
lbl_selected_count = new_ctrl(Label, Text="Selected: 0 / 0", Location=Point(340, 90), Size=Size(110, 23), ForeColor=Color.DimGray)
chk_hide_unchecked = new_ctrl(CheckBox, Text="Hide un-checked sheets", Location=Point(460, 91), Size=Size(150, 23))
btn_current_sheet = new_ctrl(Button, Text="Current Sheet", Location=Point(615, 88), Size=Size(95, 23))

txt_search = new_ctrl(TextBox, Location=Point(20, 115), Size=Size(590, 23))
btn_search = new_ctrl(Button, Text="Search", Location=Point(620, 114), Size=Size(80, 25))

chk_list_sheets = new_ctrl(CheckedListBox, Location=Point(20, 145), Size=Size(690, 380), CheckOnClick=True, HorizontalScrollbar=True,
                            Anchor=AnchorStyles.Top | AnchorStyles.Left | AnchorStyles.Right | AnchorStyles.Bottom)

sheet_tooltip = new_ctrl(ToolTip, AutoPopDelay=8000, InitialDelay=300, ReshowDelay=100)
_last_tooltip_index = [-1]
def sheet_list_mouse_move(sender, e):
    idx = chk_list_sheets.IndexFromPoint(e.Location)
    if idx != _last_tooltip_index[0]:
        _last_tooltip_index[0] = idx
        if idx >= 0 and idx < chk_list_sheets.Items.Count:
            sheet_tooltip.SetToolTip(chk_list_sheets, str(chk_list_sheets.Items[idx]))
        else:
            sheet_tooltip.SetToolTip(chk_list_sheets, "")
chk_list_sheets.MouseMove += sheet_list_mouse_move

lbl_progress = new_ctrl(Label, Text="", Location=Point(20, 530), Size=Size(690, 20), ForeColor=Color.DarkBlue, Visible=False,
                         Anchor=AnchorStyles.Bottom | AnchorStyles.Left | AnchorStyles.Right)
progress_bar = new_ctrl(ProgressBar, Location=Point(20, 552), Size=Size(690, 20), Minimum=0, Maximum=100, Value=0, Visible=False,
                         Anchor=AnchorStyles.Bottom | AnchorStyles.Left | AnchorStyles.Right)

def sheet_label(s):
    return "{0} - {1}".format(s.SheetNumber, s.Name)

sheet_checked_state = {}
for i in range(len(all_sheets)):
    sheet_checked_state[i] = False

displayed_indices = []
last_checked_display_index = [-1]
is_range_updating = [False]
is_rebuilding = [False]
pending_hide_refresh = [False]

def update_selected_count():
    checked_count = sum(1 for v in sheet_checked_state.values() if v)
    lbl_selected_count.Text = "Selected: {0} / {1}".format(checked_count, len(all_sheets))

def sync_checked_state():
    for display_i in range(chk_list_sheets.Items.Count):
        if display_i < len(displayed_indices):
            orig_idx = displayed_indices[display_i]
            sheet_checked_state[orig_idx] = chk_list_sheets.GetItemChecked(display_i)

def rebuild_sheet_list(filter_text=""):
    # is_rebuilding กันไม่ให้ ItemCheck ที่ถูกยิงจาก Items.Add(label, checked) ไปสั่ง rebuild ซ้อนตัวเอง
    is_rebuilding[0] = True
    try:
        displayed_indices[:] = []
        chk_list_sheets.Items.Clear()
        last_checked_display_index[0] = -1
        ft = (filter_text or "").lower().strip()
        hide_unchecked = chk_hide_unchecked.Checked
        for i, s in enumerate(all_sheets):
            label = sheet_label(s)
            is_checked = sheet_checked_state.get(i, False)
            if hide_unchecked and not is_checked:
                continue
            if ft == "" or ft in label.lower():
                chk_list_sheets.Items.Add(label, is_checked)
                displayed_indices.append(i)
        update_selected_count()
    finally:
        is_rebuilding[0] = False

def refresh_sheet_list(filter_text=""):
    sync_checked_state()
    rebuild_sheet_list(filter_text)

def on_item_check(sender, e):
    if is_range_updating[0] or is_rebuilding[0]:
        return
    shift_held = (Control.ModifierKeys & Keys.Shift) == Keys.Shift
    idx = e.Index
    new_val = (e.NewValue == CheckState.Checked)
    if shift_held and last_checked_display_index[0] != -1:
        start = min(last_checked_display_index[0], idx)
        end = max(last_checked_display_index[0], idx)
        is_range_updating[0] = True
        for i in range(start, end + 1):
            chk_list_sheets.SetItemChecked(i, new_val)
            if i < len(displayed_indices):
                sheet_checked_state[displayed_indices[i]] = new_val
        is_range_updating[0] = False
    else:
        if idx < len(displayed_indices):
            sheet_checked_state[displayed_indices[idx]] = new_val
    last_checked_display_index[0] = idx
    update_selected_count()
    refresh_dgv_samples()
    # เลื่อนไป refresh หลังจาก event ปัจจุบันจบ และรวมหลายๆ ครั้งให้เหลือ 1 คิวเดียว กัน infinite loop / ค้าง
    if chk_hide_unchecked.Checked and not pending_hide_refresh[0]:
        pending_hide_refresh[0] = True
        def do_hide_refresh():
            pending_hide_refresh[0] = False
            rebuild_sheet_list(txt_search.Text)
        chk_list_sheets.BeginInvoke(System.Action(do_hide_refresh))

chk_list_sheets.ItemCheck += on_item_check

def hide_unchecked_toggled(sender, event):
    rebuild_sheet_list(txt_search.Text)
chk_hide_unchecked.CheckedChanged += hide_unchecked_toggled

refresh_sheet_list("")

txt_search.TextChanged += lambda s, e: refresh_sheet_list(txt_search.Text)
btn_search.Click += lambda s, e: refresh_sheet_list(txt_search.Text)

def check_all_clicked(sender, event):
    for i in range(len(all_sheets)):
        sheet_checked_state[i] = True
    rebuild_sheet_list(txt_search.Text)
    refresh_dgv_samples()
btn_check_all.Click += check_all_clicked

def uncheck_all_clicked(sender, event):
    for i in range(len(all_sheets)):
        sheet_checked_state[i] = False
    rebuild_sheet_list(txt_search.Text)
    refresh_dgv_samples()
btn_uncheck_all.Click += uncheck_all_clicked

# ---------- เลือก Sheet Set / Recent -> ติ๊กชีทให้อัตโนมัติ ----------
is_combo_updating = [False]

def set_combo_index(combo, index):
    # เปลี่ยน dropdown ด้วยโค้ดโดยไม่ให้ไปสั่ง apply ซ้ำ
    is_combo_updating[0] = True
    try:
        combo.SelectedIndex = index
    finally:
        is_combo_updating[0] = False

def apply_target_indices(target_indices):
    for i in range(len(all_sheets)):
        sheet_checked_state[i] = (i in target_indices)
    rebuild_sheet_list(txt_search.Text)
    refresh_dgv_samples()

def resolve_recent_entry(entry):
    # จับคู่ด้วย UniqueId ก่อน (เปลี่ยนเลขชีทแล้วยังหาเจอ) ไม่เจอค่อยลองจับด้วยเลขชีท
    indices = []
    missing = []
    for e in entry.get("sheets", []):
        idx = uid_to_index.get(e.get("uid"))
        if idx is None:
            idx = num_to_index.get(e.get("num"))
        if idx is None:
            missing.append(e.get("num") or "?")
        else:
            indices.append(idx)
    return indices, missing

def apply_sheet_set_selection(sender, event):
    if is_combo_updating[0]:
        return
    if cb_recent.SelectedIndex != 0:
        set_combo_index(cb_recent, 0)
    selected_name = cb_sheetset.SelectedItem
    if selected_name is None or str(selected_name) == MANUAL_SELECTION_LABEL:
        return
    apply_target_indices(set(sheet_set_map.get(str(selected_name), [])))

cb_sheetset.SelectedIndexChanged += apply_sheet_set_selection

def apply_recent_selection(sender, event):
    if is_combo_updating[0]:
        return
    pos = cb_recent.SelectedIndex - 1
    if pos < 0 or pos >= len(recent_entries):
        return
    if cb_sheetset.SelectedIndex != 0:
        set_combo_index(cb_sheetset, 0)  # กลับไป Manual เพราะชุดที่ติ๊กไม่ใช่ Sheet Set แล้ว
    indices, missing = resolve_recent_entry(recent_entries[pos])
    apply_target_indices(set(indices))
    if missing:
        shown = ", ".join([str(m) for m in missing[:10]])
        if len(missing) > 10:
            shown += " ... (+{0})".format(len(missing) - 10)
        MessageBox.Show("ไม่พบ {0} ชีทจากชุดนี้ในโมเดล (อาจถูกลบไปแล้ว):\n{1}\n\nติ๊กส่วนที่เหลือให้แล้ว".format(len(missing), shown),
                        "ชีทบางแผ่นหายไป", MessageBoxButtons.OK, MessageBoxIcon.Warning)

cb_recent.SelectedIndexChanged += apply_recent_selection

# ---------- ปุ่ม Current Sheet: ติ๊กชีทที่เปิดอยู่ใน Revit แล้วเลื่อนไปหาให้ ----------
def get_current_sheet_index():
    try:
        v = doc.ActiveView
    except:
        return None
    if v is None:
        return None
    if isinstance(v, ViewSheet):
        idx = uid_to_index.get(v.UniqueId)
        return idx if idx is not None else num_to_index.get(v.SheetNumber)
    # ถ้าเปิด view ที่วางอยู่บนชีท ให้ใช้ชีทที่ view นั้นอยู่
    try:
        prm = v.get_Parameter(BuiltInParameter.VIEWPORT_SHEET_NUMBER)
        if prm is not None and prm.HasValue:
            return num_to_index.get(prm.AsString())
    except:
        pass
    return None

def current_sheet_clicked(sender, event):
    idx = get_current_sheet_index()
    if idx is None:
        MessageBox.Show("view ที่เปิดอยู่ตอนนี้ไม่ใช่ชีท และไม่ได้วางอยู่บนชีทใดๆ ครับ", "ไม่พบชีทปัจจุบัน")
        return
    sheet_checked_state[idx] = True
    rebuild_sheet_list(txt_search.Text)
    if idx not in displayed_indices and txt_search.Text:
        txt_search.Text = ""  # ถูกตัวกรอง search บังอยู่ -> ล้างให้เห็น (TextChanged จะ rebuild เอง)
        rebuild_sheet_list("")
    if idx in displayed_indices:
        chk_list_sheets.TopIndex = max(0, displayed_indices.index(idx) - 3)
    refresh_dgv_samples()

btn_current_sheet.Click += current_sheet_clicked

# 3. โซนจัดสเต็ปการตั้งชื่อ (ขวามือ)
lbl_naming = new_ctrl(Label, Text="Name Parameters (In Order):", Location=Point(730, 90), Size=Size(250, 23), Anchor=AnchorStyles.Top | AnchorStyles.Right)
dgv = new_ctrl(DataGridView, Location=Point(730, 115), Size=Size(580, 220), AllowUserToAddRows=False, RowHeadersVisible=False, Anchor=AnchorStyles.Top | AnchorStyles.Right)
dgv.ColumnCount = 5
dgv.Columns[0].Name = "Name"
dgv.Columns[0].ReadOnly = True
dgv.Columns[0].Width = 140
dgv.Columns[1].Name = "Prefix"
dgv.Columns[1].Width = 100
dgv.Columns[2].Name = "Sample Value"
dgv.Columns[2].ReadOnly = True
dgv.Columns[2].Width = 120
dgv.Columns[3].Name = "Suffix"
dgv.Columns[3].Width = 100
dgv.Columns[4].Name = "Separator"
dgv.Columns[4].Width = 100

def get_sample_sheet():
    # ใช้ sheet แรกที่ถูกติ๊กเลือกเป็นตัวอย่าง preview ถ้ายังไม่ติ๊กอะไรเลยค่อย fallback ไป sheet แรกสุดในโมเดล
    for i in range(len(all_sheets)):
        if sheet_checked_state.get(i, False):
            return all_sheets[i]
    return all_sheets[0] if all_sheets else None

def sample_value_for(name):
    sheet_obj = get_sample_sheet()
    if sheet_obj is not None:
        return get_param_value(sheet_obj, name)
    return name

def refresh_dgv_samples():
    # เรียกทุกครั้งที่การติ๊กเลือก sheet เปลี่ยน เพื่อให้ Sample Value / Preview ตรงกับ sheet ที่จะ export จริง
    try:
        dgv
    except NameError:
        return
    for i in range(dgv.Rows.Count):
        name = dgv.Rows[i].Cells[0].Value
        dgv.Rows[i].Cells[2].Value = sample_value_for(name)
    update_preview(None, None)

def build_filename(sheet_obj, rows):
    parts = []
    row_count = len(rows)
    for i, row in enumerate(rows):
        value = sanitize(get_param_value(sheet_obj, row["name"]))
        content = "{0}{1}{2}".format(row["prefix"], value, row["suffix"])
        if i < row_count - 1:
            parts.append(content + row["separator"])
        else:
            parts.append(content)
    result = "".join(parts).strip()
    if not result:
        # parameter ทุกตัวว่าง -> fallback เป็น Sheet Number กันไม่ให้ export ชื่อไฟล์ว่าง
        result = sanitize(sheet_obj.SheetNumber) or "Sheet_{0}".format(sheet_obj.Id.IntegerValue)
    return result

def add_row(name, prefix="", suffix="", separator="_"):
    i = dgv.Rows.Add()
    row = dgv.Rows[i]
    row.Cells[0].Value = name
    row.Cells[1].Value = prefix
    row.Cells[2].Value = sample_value_for(name)
    row.Cells[3].Value = suffix
    row.Cells[4].Value = separator

if last_config and last_config.get("rows"):
    for r in last_config["rows"]:
        add_row(r.get("name", ""), prefix=r.get("prefix", ""), suffix=r.get("suffix", ""), separator=r.get("separator", "_"))
else:
    add_row("Sheet Number", separator="_")
    add_row("Sheet Name", separator="")

# 3b. แถบเพิ่ม/ลบ/ย้ายลำดับ parameter
lbl_add = new_ctrl(Label, Text="Add Parameter:", Location=Point(730, 345), Size=Size(100, 23), Anchor=AnchorStyles.Top | AnchorStyles.Right)
cb_add_param = new_ctrl(ComboBox, Location=Point(730, 368), Size=Size(200, 23), DropDownStyle=ComboBoxStyle.DropDownList, Anchor=AnchorStyles.Top | AnchorStyles.Right)
cb_add_param.Items.AddRange(System.Array[System.Object](param_names))
if param_names:
    cb_add_param.SelectedIndex = 0

def add_param_clicked(sender, event):
    if cb_add_param.SelectedItem:
        add_row(str(cb_add_param.SelectedItem))
        update_preview(None, None)
btn_add_param = new_ctrl(Button, Text="Add >>", Location=Point(940, 367), Size=Size(80, 25), Anchor=AnchorStyles.Top | AnchorStyles.Right)
btn_add_param.Click += add_param_clicked

def remove_row_clicked(sender, event):
    if dgv.CurrentRow is not None and dgv.Rows.Count > 1:
        dgv.Rows.RemoveAt(dgv.CurrentRow.Index)
        update_preview(None, None)
btn_remove_row = new_ctrl(Button, Text="Remove Row", Location=Point(1030, 367), Size=Size(100, 25), Anchor=AnchorStyles.Top | AnchorStyles.Right)
btn_remove_row.Click += remove_row_clicked

def move_row(direction):
    if dgv.CurrentRow is None:
        return
    i = dgv.CurrentRow.Index
    j = i + direction
    if j < 0 or j >= dgv.Rows.Count:
        return
    vals_i = [dgv.Rows[i].Cells[k].Value for k in range(5)]
    vals_j = [dgv.Rows[j].Cells[k].Value for k in range(5)]
    for k in range(5):
        dgv.Rows[i].Cells[k].Value = vals_j[k]
        dgv.Rows[j].Cells[k].Value = vals_i[k]
    dgv.CurrentCell = dgv.Rows[j].Cells[0]
    update_preview(None, None)

btn_up = new_ctrl(Button, Text="Move Up", Location=Point(730, 400), Size=Size(100, 25), Anchor=AnchorStyles.Top | AnchorStyles.Right)
btn_up.Click += lambda s, e: move_row(-1)
btn_down = new_ctrl(Button, Text="Move Down", Location=Point(840, 400), Size=Size(100, 25), Anchor=AnchorStyles.Top | AnchorStyles.Right)
btn_down.Click += lambda s, e: move_row(1)

# 4. ส่วน Preview หน้าตาชื่อไฟล์
lbl_preview_title = new_ctrl(Label, Text="Preview of value:", Location=Point(730, 440), Size=Size(110, 23), Font=Font("Segoe UI", 9, FontStyle.Bold), Anchor=AnchorStyles.Top | AnchorStyles.Right)
lbl_preview = new_ctrl(Label, Text="", Location=Point(730, 465), Size=Size(580, 40), ForeColor=Color.DarkBlue, Anchor=AnchorStyles.Top | AnchorStyles.Right)

def update_preview(sender, event):
    try:
        parts = []
        row_count = dgv.Rows.Count
        for i in range(row_count):
            prefix = dgv.Rows[i].Cells[1].Value or ""
            # sanitize sample เหมือนที่ build_filename() ทำจริงตอน export ไม่งั้น preview กับไฟล์จริงไม่ตรงกัน
            sample = sanitize(dgv.Rows[i].Cells[2].Value or "")
            suffix = dgv.Rows[i].Cells[3].Value or ""
            sep = dgv.Rows[i].Cells[4].Value or ""
            content = "{0}{1}{2}".format(prefix, sample, suffix)
            if i < row_count - 1:
                parts.append(content + sep)
            else:
                parts.append(content)
        preview_text = "".join(parts).strip()
        if not preview_text:
            preview_text = "(ว่างเปล่า - จะใช้ Sheet Number แทนอัตโนมัติตอน export)"
        lbl_preview.Text = preview_text
    except:
        pass

dgv.CellValueChanged += update_preview
dgv.CellEndEdit += update_preview
update_preview(None, None)

# 5. ฟังก์ชันปุ่มสั่งการ
final_message = [None]  # (title, text) ที่จะโชว์หลังฟอร์มปิดแล้ว

def check_folder_writable(folder):
    if not os.path.isdir(folder):
        try:
            os.makedirs(folder)
        except:
            return False
    test_path = os.path.join(folder, ".write_test_{0}".format(os.getpid()))
    try:
        with open(test_path, 'w') as f:
            f.write("test")
        os.remove(test_path)
        return True
    except:
        return False

def export_clicked(sender, event):
    sync_checked_state()
    checked_indices = [i for i in range(len(all_sheets)) if sheet_checked_state.get(i, False)]

    export_dwg = chk_export_dwg.Checked
    export_pdf = chk_export_pdf.Checked

    if not export_dwg and not export_pdf:
        MessageBox.Show("กรุณาเลือกฟอร์แมตที่จะ Export อย่างน้อย 1 แบบ (DWG หรือ PDF) ครับ", "แจ้งเตือน")
        return
    if len(checked_indices) == 0:
        MessageBox.Show("กรุณาเลือก Sheet อย่างน้อย 1 แผ่นครับ", "แจ้งเตือน")
        return
    if dgv.Rows.Count == 0:
        MessageBox.Show("กรุณาเพิ่ม parameter อย่างน้อย 1 รายการครับ", "แจ้งเตือน")
        return

    output_folder = txt_folder.Text
    if not check_folder_writable(output_folder):
        MessageBox.Show(
            "ไม่สามารถเขียนไฟล์ลงโฟลเดอร์นี้ได้ (สร้างไม่ได้ หรือไม่มีสิทธิ์เขียน):\n{0}".format(output_folder),
            "แจ้งเตือน", MessageBoxButtons.OK, MessageBoxIcon.Error)
        return

    rows = []
    for i in range(dgv.Rows.Count):
        rows.append({
            "name": dgv.Rows[i].Cells[0].Value,
            "prefix": dgv.Rows[i].Cells[1].Value or "",
            "suffix": dgv.Rows[i].Cells[3].Value or "",
            "separator": dgv.Rows[i].Cells[4].Value or ""
        })

    # --- เช็คชื่อไฟล์ซ้ำก่อน export จริง (ใช้ชื่อ base เดียวกันทั้ง DWG/PDF) ---
    filename_map = {}
    for idx in checked_indices:
        sheet_obj = all_sheets[idx]
        fname = build_filename(sheet_obj, rows)
        filename_map.setdefault(fname, []).append(sheet_obj.SheetNumber)

    dup_names = dict((k, v) for k, v in filename_map.items() if len(v) > 1)
    if dup_names:
        msg_lines = ["พบชื่อไฟล์ซ้ำกัน {0} กลุ่ม (ไฟล์จะถูกเขียนทับกันถ้า export ต่อ):".format(len(dup_names)), ""]
        shown = 0
        for fname, sheet_numbers in dup_names.items():
            msg_lines.append('"{0}" <- {1}'.format(fname, ", ".join(sheet_numbers)))
            shown += 1
            if shown >= 10:
                break
        if len(dup_names) > 10:
            msg_lines.append("... และอีก {0} กลุ่ม".format(len(dup_names) - 10))
        msg_lines.append("")
        msg_lines.append("ต้องการ export ต่อหรือไม่?")
        result = MessageBox.Show("\n".join(msg_lines), "ชื่อไฟล์ซ้ำกัน", MessageBoxButtons.YesNo, MessageBoxIcon.Warning)
        if result != DialogResult.Yes:
            return

    # --- เช็คไฟล์ชื่อเดียวกันที่มีอยู่แล้วในโฟลเดอร์ปลายทาง (เช่นจาก run ก่อนหน้า) ---
    existing_files = []
    for fname in filename_map.keys():
        if export_dwg and os.path.exists(os.path.join(output_folder, fname + ".dwg")):
            existing_files.append(fname + ".dwg")
        if export_pdf and os.path.exists(os.path.join(output_folder, fname + ".pdf")):
            existing_files.append(fname + ".pdf")
    if existing_files:
        msg_lines = ["พบไฟล์ชื่อเดียวกันอยู่แล้วในโฟลเดอร์ {0} ไฟล์ (จะถูกเขียนทับ):".format(len(existing_files)), ""]
        msg_lines.extend(existing_files[:10])
        if len(existing_files) > 10:
            msg_lines.append("... และอีก {0} ไฟล์".format(len(existing_files) - 10))
        msg_lines.append("")
        msg_lines.append("ต้องการ export ทับหรือไม่?")
        result = MessageBox.Show("\n".join(msg_lines), "ไฟล์ซ้ำกับที่มีอยู่", MessageBoxButtons.YesNo, MessageBoxIcon.Warning)
        if result != DialogResult.Yes:
            return

    setup_name = cb_setup.SelectedItem

    add_recent_selection(checked_indices)
    save_last_config({
        "setup": setup_name,
        "output_folder": output_folder,
        "rows": rows,
        "export_dwg": export_dwg,
        "export_pdf": export_pdf
    })

    # --- เตรียม export options ---
    dwg_options = None
    if export_dwg:
        dwg_options = DWGExportOptions()
        for s in FilteredElementCollector(doc).OfClass(ExportDWGSettings):
            if s.Name == setup_name:
                dwg_options = s.GetDWGExportOptions()
                break

    pdf_options = None
    if export_pdf:
        pdf_options = PDFExportOptions()
        pdf_options.Combine = True  # export ทีละชีทโดยกำหนดชื่อไฟล์เองผ่าน FileName
        try:
            pdf_options.PaperFormat = ExportPaperFormat.Default  # ใช้ขนาดกระดาษตาม title block ของแต่ละชีท
        except:
            pass

    btn_export.Enabled = False
    btn_cancel.Enabled = False
    lbl_progress.Visible = True
    progress_bar.Visible = True

    num_formats = (1 if export_dwg else 0) + (1 if export_pdf else 0)
    total = len(checked_indices)
    total_ops = total * num_formats
    progress_bar.Minimum = 0
    progress_bar.Maximum = max(total_ops, 1)
    progress_bar.Value = 0

    # หมายเหตุ: ไม่ใช้ Transaction ห่อ - doc.Export() ไม่แก้ไข model จึงไม่จำเป็นต้องมี
    # (ของเดิมเปิด Transaction ทิ้งไว้ตลอด export ซึ่งไม่มีประโยชน์ และถ้า export
    #  ล่ม/error กลางทางจะ commit ไม่ได้ ทำให้ปุ่ม/progress bar ค้าง)
    success_count = 0
    op_count = 0
    failed_sheets = []  # [(sheet_number, error_message), ...]

    try:
        for n, idx in enumerate(checked_indices):
            sheet_obj = all_sheets[idx]
            custom_filename = build_filename(sheet_obj, rows)
            sheet_ok = True

            if export_dwg:
                try:
                    lbl_progress.Text = "Exporting DWG {0}/{1}: {2}".format(n + 1, total, custom_filename)
                    WinFormsApp.DoEvents()
                    view_ids = System.Collections.Generic.List[ElementId]()
                    view_ids.Add(sheet_obj.Id)
                    doc.Export(output_folder, custom_filename, view_ids, dwg_options)
                except Exception as ex:
                    sheet_ok = False
                    failed_sheets.append((sheet_obj.SheetNumber, "DWG: {0}".format(ex)))
                op_count += 1
                progress_bar.Value = op_count
                WinFormsApp.DoEvents()

            if export_pdf:
                try:
                    lbl_progress.Text = "Exporting PDF {0}/{1}: {2}".format(n + 1, total, custom_filename)
                    WinFormsApp.DoEvents()
                    pdf_options.FileName = custom_filename
                    pdf_view_ids = System.Collections.Generic.List[ElementId]()
                    pdf_view_ids.Add(sheet_obj.Id)
                    doc.Export(output_folder, pdf_view_ids, pdf_options)
                except Exception as ex:
                    sheet_ok = False
                    failed_sheets.append((sheet_obj.SheetNumber, "PDF: {0}".format(ex)))
                op_count += 1
                progress_bar.Value = op_count
                WinFormsApp.DoEvents()

            if sheet_ok:
                success_count += 1
    finally:
        # คืนสถานะปุ่ม/progress bar เสมอ ไม่ว่าจะสำเร็จ, fail บางส่วน, หรือพังกลางทาง
        btn_export.Enabled = True
        btn_cancel.Enabled = True

    lbl_progress.Text = "Done: {0}/{1} sheets exported".format(success_count, total)
    WinFormsApp.DoEvents()

    formats_label = ", ".join([f for f, enabled in [("DWG", export_dwg), ("PDF", export_pdf)] if enabled])

    if failed_sheets:
        msg_lines = ["Export {0} เสร็จ {1}/{2} ชีท มี {3} ชีทที่ export ไม่สำเร็จ:".format(
            formats_label, success_count, total, len(failed_sheets)), ""]
        for sheet_num, err in failed_sheets[:10]:
            msg_lines.append("- {0}: {1}".format(sheet_num, err))
        if len(failed_sheets) > 10:
            msg_lines.append("... และอีก {0} ชีท".format(len(failed_sheets) - 10))
        msg_lines.append("")
        msg_lines.append("ไฟล์ที่สำเร็จแล้วถูกบันทึกไว้ที่ {0} ครับ".format(output_folder))
        final_message[0] = ("เสร็จบางส่วน", "\n".join(msg_lines))
    else:
        final_message[0] = ("สำเร็จ", "Export {0} สำเร็จเรียบร้อยแล้วทั้งหมด {1} ชีท ลงที่ {2} ครับคุณชาย!".format(
            formats_label, success_count, output_folder))
    # ปิดฟอร์มก่อน แล้วค่อยโชว์ผลลัพธ์หลัง ShowDialog() จบ (ฟอร์มเป็น TopMost จะบัง TaskDialog ถ้าโชว์ตอนฟอร์มยังเปิดอยู่)
    win.Close()

btn_export = new_ctrl(Button, Text="Export", Location=Point(1090, 535), Size=Size(100, 35), BackColor=Color.LightBlue, Anchor=AnchorStyles.Bottom | AnchorStyles.Right)
btn_export.Click += export_clicked

btn_cancel = new_ctrl(Button, Text="Cancel", Location=Point(1210, 535), Size=Size(100, 35), Anchor=AnchorStyles.Bottom | AnchorStyles.Right)
btn_cancel.Click += lambda s, e: win.Close()

# ประกอบชิ้นส่วนลง Form หลัก
win.Controls.AddRange(System.Array[Control]([
    lbl_setup, cb_setup, lbl_folder, txt_folder, btn_browse,
    lbl_sheetset, cb_sheetset, chk_export_dwg, chk_export_pdf, lbl_recent, cb_recent, lbl_sheetset_hint,
    lbl_sheets, btn_check_all, btn_uncheck_all, lbl_selected_count, chk_hide_unchecked, btn_current_sheet,
    txt_search, btn_search, chk_list_sheets, lbl_progress, progress_bar,
    lbl_naming, dgv,
    lbl_add, cb_add_param, btn_add_param, btn_remove_row,
    btn_up, btn_down,
    lbl_preview_title, lbl_preview, btn_export, btn_cancel
]))

win.ShowDialog()

# โชว์ผลลัพธ์หลังฟอร์มปิด -> TaskDialog ผูกกับหน้าต่าง Revit จึงอยู่ด้านหน้าเสมอ
if final_message[0]:
    TaskDialog.Show(final_message[0][0], final_message[0][1])
