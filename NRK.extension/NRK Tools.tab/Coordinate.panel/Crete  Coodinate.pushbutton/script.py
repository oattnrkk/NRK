# -*- coding: utf-8 -*-
"""Create N / E Shared Parameters - one window.

Creates two Number parameters (values in METERS, no Length input limit) for
Northing / Easting, with names you choose, bound as Instance parameters to the
categories you pick. Uses a Shared Parameter file (existing or new).
Works on IronPython 2.7 and CPython3 (Revit 2024+ API: SpecTypeId / GroupTypeId).
"""
import os
import json
from pyrevit import revit, DB, forms, script
from System.Windows import Visibility, Thickness
from System.Windows.Controls import CheckBox

doc = revit.doc
uidoc = revit.uidoc
app = doc.Application
output = script.get_output()
cfg = script.get_config("NRK_CreateSharedParameter")

DEFAULT_N = "Pile_1_N"
DEFAULT_E = "Pile_2_E"
DEFAULT_CATEGORY = "Structural Foundations"
BAD_CHARS = set('\\:{}[]|;<>?`~')  # not allowed in Revit parameter names

GROUPS = [("Data", "Data"), ("Identity Data", "IdentityData"), ("General", "General"),
          ("Geometry", "Geometry"), ("Constraints", "Constraints"),
          ("Construction", "Construction"), ("Dimensions", "Dimensions"),
          ("Structural", "Structural")]
GROUP_TYPES = [(lbl, getattr(DB.GroupTypeId, attr))
               for lbl, attr in GROUPS if hasattr(DB.GroupTypeId, attr)]


def group_for(label):
    for lbl, gt in GROUP_TYPES:
        if lbl == label:
            return gt


def bindable_categories():
    cats = []
    for c in doc.Settings.Categories:
        if c.AllowsBoundParameters and c.CategoryType in (
                DB.CategoryType.Model, DB.CategoryType.Annotation):
            cats.append(c)
    return sorted(cats, key=lambda c: c.Name)


def load_last():
    try:
        return json.loads(cfg.get_option("last_ne", "{}"))
    except Exception:
        return {}


def save_last(d):
    cfg.set_option("last_ne", json.dumps(d))
    script.save_config()


XAML = u"""<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="Create N / E Parameters" Width="800" Height="600" MinWidth="700" MinHeight="500"
        WindowStartupLocation="CenterScreen" FontFamily="Segoe UI" FontSize="13">
  <Grid Margin="14">
    <Grid.RowDefinitions>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="*"/>
      <RowDefinition Height="Auto"/>
    </Grid.RowDefinitions>

    <Grid Grid.Row="0" Margin="0,0,0,12">
      <Grid.ColumnDefinitions>
        <ColumnDefinition Width="Auto"/><ColumnDefinition Width="*"/>
        <ColumnDefinition Width="Auto"/><ColumnDefinition Width="Auto"/>
      </Grid.ColumnDefinitions>
      <TextBlock Text="ไฟล์ Shared Parameter" VerticalAlignment="Center" Margin="0,0,8,0"/>
      <TextBox x:Name="tb_file" Grid.Column="1" Height="26" VerticalContentAlignment="Center"/>
      <Button x:Name="btn_browse" Grid.Column="2" Content="เลือกไฟล์" Width="80" Margin="6,0,0,0"/>
      <Button x:Name="btn_new" Grid.Column="3" Content="สร้างไฟล์ใหม่" Width="100" Margin="6,0,0,0"/>
    </Grid>

    <Grid Grid.Row="1">
      <Grid.ColumnDefinitions>
        <ColumnDefinition Width="330"/><ColumnDefinition Width="*"/>
      </Grid.ColumnDefinitions>

      <StackPanel Grid.Column="0" Margin="0,0,14,0">
        <TextBlock Text="ชื่อ Parameter" FontWeight="SemiBold" Margin="0,0,0,6"/>
        <Grid Margin="0,0,0,6">
          <Grid.ColumnDefinitions><ColumnDefinition Width="100"/><ColumnDefinition Width="*"/></Grid.ColumnDefinitions>
          <TextBlock Text="N (Northing)" VerticalAlignment="Center"/>
          <TextBox x:Name="tb_name_n" Grid.Column="1" Height="26" VerticalContentAlignment="Center"/>
        </Grid>
        <Grid Margin="0,0,0,14">
          <Grid.ColumnDefinitions><ColumnDefinition Width="100"/><ColumnDefinition Width="*"/></Grid.ColumnDefinitions>
          <TextBlock Text="E (Easting)" VerticalAlignment="Center"/>
          <TextBox x:Name="tb_name_e" Grid.Column="1" Height="26" VerticalContentAlignment="Center"/>
        </Grid>

        <Grid Margin="0,0,0,6">
          <Grid.ColumnDefinitions><ColumnDefinition Width="100"/><ColumnDefinition Width="*"/></Grid.ColumnDefinitions>
          <TextBlock Text="Group ในโมเดล" VerticalAlignment="Center"/>
          <ComboBox x:Name="cb_pgroup" Grid.Column="1" Height="26"/>
        </Grid>
        <Grid Margin="0,0,0,14">
          <Grid.ColumnDefinitions><ColumnDefinition Width="100"/><ColumnDefinition Width="*"/></Grid.ColumnDefinitions>
          <TextBlock Text="Group ในไฟล์" VerticalAlignment="Center"/>
          <ComboBox x:Name="cb_filegroup" Grid.Column="1" Height="26" IsEditable="True"/>
        </Grid>

        <TextBlock TextWrapping="Wrap" Foreground="#FF666666"
                   Text="ชนิดข้อมูล: Number (เก็บเป็นเมตร) ผูกแบบ Instance พิมพ์ค่าพิกัดหลักล้านได้ ไม่ติดลิมิตของ Length"/>
      </StackPanel>

      <DockPanel Grid.Column="1">
        <TextBlock DockPanel.Dock="Top" Text="Category ที่จะผูก" FontWeight="SemiBold"/>
        <TextBox x:Name="tb_search" DockPanel.Dock="Top" Height="26" Margin="0,4,0,6"
                 VerticalContentAlignment="Center" ToolTip="พิมพ์เพื่อค้นหา Category"/>
        <StackPanel DockPanel.Dock="Top" Orientation="Horizontal" Margin="0,0,0,6">
          <Button x:Name="btn_sel_cats" Content="ใช้ Category ของที่เลือกอยู่" Padding="8,2"/>
          <Button x:Name="btn_clear" Content="ล้างที่เลือก" Padding="8,2" Margin="6,0,0,0"/>
        </StackPanel>
        <TextBlock x:Name="tx_count" DockPanel.Dock="Bottom" Margin="0,6,0,0"/>
        <Border BorderBrush="#FFABADB3" BorderThickness="1">
          <ScrollViewer VerticalScrollBarVisibility="Auto">
            <StackPanel x:Name="sp_cats" Margin="6"/>
          </ScrollViewer>
        </Border>
      </DockPanel>
    </Grid>

    <Grid Grid.Row="2" Margin="0,12,0,0">
      <Grid.ColumnDefinitions><ColumnDefinition Width="*"/><ColumnDefinition Width="Auto"/></Grid.ColumnDefinitions>
      <TextBlock x:Name="tx_status" Foreground="#FFC62828" TextWrapping="Wrap" VerticalAlignment="Center"/>
      <StackPanel Grid.Column="1" Orientation="Horizontal">
        <Button x:Name="btn_ok" Content="สร้าง Parameter" Width="130" Height="30"/>
        <Button x:Name="btn_cancel" Content="ยกเลิก" Width="80" Height="30" Margin="8,0,0,0"/>
      </StackPanel>
    </Grid>
  </Grid>
</Window>"""


class NEWindow(forms.WPFWindow):
    def __init__(self):
        forms.WPFWindow.__init__(self, XAML, literal_string=True)
        self.result = None

        for lbl, _ in GROUP_TYPES:
            self.cb_pgroup.Items.Add(lbl)

        self.cat_boxes = []
        for c in bindable_categories():
            chk = CheckBox()
            chk.Content = c.Name
            chk.Margin = Thickness(0, 2, 0, 2)
            chk.Checked += self.on_cat_changed
            chk.Unchecked += self.on_cat_changed
            self.sp_cats.Children.Add(chk)
            self.cat_boxes.append(chk)

        self.btn_browse.Click += self.on_browse
        self.btn_new.Click += self.on_new_file
        self.tb_file.LostFocus += self.on_file_changed
        self.tb_search.TextChanged += self.on_search
        self.btn_sel_cats.Click += self.on_use_selection
        self.btn_clear.Click += self.on_clear
        self.btn_ok.Click += self.on_ok
        self.btn_cancel.Click += self.on_cancel

        last = load_last()
        self.tb_file.Text = last.get("file") or app.SharedParametersFilename or ""
        self.tb_name_n.Text = last.get("name_n", DEFAULT_N)
        self.tb_name_e.Text = last.get("name_e", DEFAULT_E)
        self.cb_pgroup.SelectedItem = last.get("pgroup", "Data")
        self.cb_filegroup.Text = last.get("filegroup", "Coordinates")
        wanted = set(last.get("cats", [DEFAULT_CATEGORY]))
        for c in self.cat_boxes:
            c.IsChecked = c.Content in wanted
        self.refresh_groups()
        self.update_count()

    def checked_names(self):
        return [c.Content for c in self.cat_boxes if c.IsChecked]

    def update_count(self):
        self.tx_count.Text = "เลือกแล้ว {} จาก {} Category".format(
            len(self.checked_names()), len(self.cat_boxes))

    def refresh_groups(self):
        path = (self.tb_file.Text or "").strip()
        cur = self.cb_filegroup.Text
        self.cb_filegroup.Items.Clear()
        if path and os.path.exists(path):
            old = app.SharedParametersFilename
            try:
                app.SharedParametersFilename = path
                sp = app.OpenSharedParameterFile()
                if sp is not None:
                    for g in sp.Groups:
                        self.cb_filegroup.Items.Add(g.Name)
            except Exception:
                pass
            finally:
                if old:
                    app.SharedParametersFilename = old
        self.cb_filegroup.Text = cur

    def on_cat_changed(self, sender, args):
        self.update_count()

    def on_search(self, sender, args):
        q = (self.tb_search.Text or "").strip().lower()
        for c in self.cat_boxes:
            c.Visibility = Visibility.Visible if (not q or q in c.Content.lower()) \
                else Visibility.Collapsed

    def on_use_selection(self, sender, args):
        names = set()
        for eid in uidoc.Selection.GetElementIds():
            el = doc.GetElement(eid)
            if el is not None and el.Category is not None:
                names.add(el.Category.Name)
        hit = 0
        for c in self.cat_boxes:
            if c.Content in names:
                c.IsChecked = True
                hit += 1
        self.tx_status.Text = "" if hit else "ไม่มี element ที่เลือกอยู่ หรือ Category ผูก parameter ไม่ได้"

    def on_clear(self, sender, args):
        for c in self.cat_boxes:
            c.IsChecked = False

    def on_browse(self, sender, args):
        path = forms.pick_file(file_ext="txt")
        if path:
            self.tb_file.Text = path
            self.refresh_groups()

    def on_new_file(self, sender, args):
        path = forms.save_file(file_ext="txt", default_name="SharedParameters.txt")
        if path:
            if not os.path.exists(path):
                open(path, "w").close()
            self.tb_file.Text = path
            self.refresh_groups()

    def on_file_changed(self, sender, args):
        self.refresh_groups()

    def on_cancel(self, sender, args):
        self.Close()

    def on_ok(self, sender, args):
        s = {
            "file": (self.tb_file.Text or "").strip(),
            "filegroup": (self.cb_filegroup.Text or "").strip(),
            "name_n": (self.tb_name_n.Text or "").strip(),
            "name_e": (self.tb_name_e.Text or "").strip(),
            "pgroup": self.cb_pgroup.SelectedItem or "",
            "cats": self.checked_names(),
        }
        err = None
        if not s["file"] or not os.path.exists(s["file"]):
            err = "เลือกไฟล์ Shared Parameter ที่มีอยู่ หรือกด 'สร้างไฟล์ใหม่'"
        elif not s["filegroup"]:
            err = "ใส่ชื่อ Group ในไฟล์"
        elif not s["name_n"] or not s["name_e"]:
            err = "ใส่ชื่อ Parameter ให้ครบทั้ง N และ E"
        elif s["name_n"].lower() == s["name_e"].lower():
            err = "ชื่อ N และ E ต้องไม่ซ้ำกัน"
        elif not s["pgroup"]:
            err = "เลือก Group ในโมเดล"
        elif not s["cats"]:
            err = "เลือก Category อย่างน้อย 1 อัน"
        else:
            for n in (s["name_n"], s["name_e"]):
                bad = [ch for ch in n if ch in BAD_CHARS]
                if bad:
                    err = u"ชื่อ '{}' มีตัวอักษรที่ Revit ไม่อนุญาต: {}".format(n, u" ".join(bad))
                    break
        if err:
            self.tx_status.Text = err
            return
        save_last(s)
        self.result = s
        self.Close()


# ------------------------------------------------------------------ creation
def find_binding(name):
    it = doc.ParameterBindings.ForwardIterator()
    while it.MoveNext():
        if it.Key.Name == name:
            return it.Key, it.Current
    return None, None


def find_in_file(sp, name):
    for g in sp.Groups:
        if g.Definitions.get_Item(name) is not None:
            return g.Name
    return None


def process(name, sp, group, pgroup, cats):
    spec = DB.SpecTypeId.Number
    definition = group.Definitions.get_Item(name)
    created = False
    if definition is None:
        other = find_in_file(sp, name)
        if other is not None:
            return [name, u"ข้าม: ชื่อนี้อยู่ใน Group '{}' ของไฟล์แล้ว".format(other)]
        opts = DB.ExternalDefinitionCreationOptions(name, spec)
        opts.Visible = True
        opts.UserModifiable = True
        definition = group.Definitions.Create(opts)
        created = True
    elif definition.GetDataType().TypeId != spec.TypeId:
        return [name, u"ข้าม: ในไฟล์มี parameter ชื่อนี้แต่ไม่ใช่ชนิด Number"]

    key, bind = find_binding(name)
    if key is not None:
        if not (isinstance(key, DB.ExternalDefinition) and key.GUID == definition.GUID):
            return [name, u"ข้าม: ในโปรเจกต์มี parameter ชื่อนี้แล้ว แต่คนละ GUID / ไม่ใช่ Shared"]
        have = list(bind.Categories)
        add = [c for c in cats if not any(c.Id == h.Id for h in have)]
        if not add:
            return [name, u"ข้าม: ผูกครบทุก Category แล้ว"]
        cs = app.Create.NewCategorySet()
        for c in have + add:
            cs.Insert(c)
        nb = app.Create.NewInstanceBinding(cs) if isinstance(bind, DB.InstanceBinding) \
            else app.Create.NewTypeBinding(cs)
        doc.ParameterBindings.ReInsert(key, nb, pgroup)
        return [name, u"เพิ่ม {} Category เข้า parameter เดิม".format(len(add))]

    cs = app.Create.NewCategorySet()
    for c in cats:
        cs.Insert(c)
    if not doc.ParameterBindings.Insert(definition, app.Create.NewInstanceBinding(cs), pgroup):
        return [name, u"ผิดพลาด: ผูก parameter ไม่สำเร็จ"]
    return [name, u"สร้างใหม่และผูกแล้ว" if created else u"ผูกจาก definition เดิมในไฟล์"]


win = NEWindow()
win.ShowDialog()
s = win.result
if not s:
    script.exit()

cat_by_name = dict((c.Name, c) for c in bindable_categories())
cats = [cat_by_name[n] for n in s["cats"] if n in cat_by_name]
pgroup = group_for(s["pgroup"])

old_path = app.SharedParametersFilename
rows = []
try:
    app.SharedParametersFilename = s["file"]
    sp = app.OpenSharedParameterFile()
    if sp is None:
        forms.alert(u"เปิดไฟล์ Shared Parameter ไม่ได้:\n" + s["file"], exitscript=True)
    group = sp.Groups.get_Item(s["filegroup"]) or sp.Groups.Create(s["filegroup"])
    with revit.Transaction("Create N/E Shared Parameters"):
        for name in (s["name_n"], s["name_e"]):  # N first, then E
            try:
                rows.append(process(name, sp, group, pgroup, cats))
            except Exception as ex:
                rows.append([name, u"ผิดพลาด: {}".format(ex)])
finally:
    if old_path:
        app.SharedParametersFilename = old_path

output.print_md(u"## Create N / E Parameters")
output.print_md(u"ไฟล์: `{}`  |  Group: **{}**  |  Number (เมตร), Instance  |  Category: **{}**".format(
    s["file"], s["filegroup"], u", ".join(s["cats"])))
output.print_table(table_data=rows, columns=["Parameter", "ผลลัพธ์"])
