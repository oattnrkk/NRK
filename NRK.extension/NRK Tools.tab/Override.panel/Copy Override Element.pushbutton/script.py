# -*- coding: utf-8 -*-
__title__ = "Copy\nOverride"
__author__ = "Oat"
__doc__ = ("Select ONE element, press this button to store its Override Graphics "
           "in View > By Element. Then use Paste Override in any view of the same project.")

from pyrevit import revit, forms, script
import ogs_clip

doc = revit.doc
uidoc = revit.uidoc
view = doc.ActiveView
TITLE = "Copy Override"

sel_ids = list(uidoc.Selection.GetElementIds())
if len(sel_ids) != 1:
    forms.alert("Select exactly ONE source element first, then run the tool.",
                title=TITLE, exitscript=True)

if not view.AreGraphicsOverridesAllowed():
    forms.alert("This view does not allow graphic overrides.", title=TITLE, exitscript=True)

src = doc.GetElement(sel_ids[0])
data = ogs_clip.to_data(view.GetElementOverrides(src.Id))

if ogs_clip.is_blank(data):
    if not forms.alert("The element has no By Element override in this view.\n"
                       "Copy anyway? (Paste will then CLEAR overrides on the targets.)",
                       title=TITLE, yes=True, no=True):
        script.exit()

cat_name = src.Category.Name if src.Category else "Element"
label = "{} ({}) from view '{}'".format(cat_name, src.Id, view.Name)
ogs_clip.save(doc, data, label)
forms.toast("Copied: {}".format(label), title=TITLE)
