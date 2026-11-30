# -*- coding: utf-8 -*-
__title__ = "Paste\nOverride"
__author__ = "Oat"
__doc__ = ("Pick elements in the active view to receive the override stored by "
           "Copy Override (same project only).")

from pyrevit import revit, forms, script
from Autodesk.Revit.DB import RevitLinkInstance
from Autodesk.Revit.UI.Selection import ISelectionFilter, ObjectType
from Autodesk.Revit.Exceptions import OperationCanceledException
import ogs_clip

doc = revit.doc
uidoc = revit.uidoc
view = doc.ActiveView
TITLE = "Paste Override"


class TargetFilter(ISelectionFilter):
    def AllowElement(self, e):
        if isinstance(e, RevitLinkInstance) or e.Category is None:
            return False
        try:
            if view.GetCategoryHidden(e.Category.Id):
                return False
        except Exception:
            pass
        return True

    def AllowReference(self, ref, pt):
        return False


# --- checks -----------------------------------------------------------------
clip = ogs_clip.load()
if clip is None:
    forms.alert("Nothing copied yet. Use Copy Override first.", title=TITLE, exitscript=True)

if clip["doc"] != doc.Title:
    forms.alert("The copied override came from another project:\n{}\n\n"
                "Copy/paste across projects is not supported yet.".format(clip["doc"]),
                title=TITLE, exitscript=True)

if not view.AreGraphicsOverridesAllowed():
    forms.alert("This view does not allow graphic overrides.", title=TITLE, exitscript=True)

if ogs_clip.template_blocks_overrides(doc, view):
    forms.alert("The view template of this view controls V/G overrides.\n"
                "Remove the template or set V/G to non-controlled, then try again.",
                title=TITLE, exitscript=True)

ogs, missing = ogs_clip.from_data(doc, clip["ogs"])

# --- pick targets -----------------------------------------------------------
try:
    refs = uidoc.Selection.PickObjects(
        ObjectType.Element, TargetFilter(),
        "Paste: {} - pick targets, then click Finish".format(clip["label"]))
except OperationCanceledException:
    script.exit()

if not refs:
    script.exit()

# --- apply ------------------------------------------------------------------
done, failed = 0, []
with revit.Transaction(TITLE):
    for r in refs:
        try:
            view.SetElementOverrides(r.ElementId, ogs)
            done += 1
        except Exception as ex:
            failed.append("{} : {}".format(r.ElementId, ex))

notes = []
if missing:
    notes.append("{} pattern(s) no longer exist in the project and were skipped.".format(missing))
if failed:
    notes.append("Failed on {}:\n{}".format(len(failed), "\n".join(failed[:10])))

if notes:
    forms.alert("Applied to {} element(s).\n\n{}".format(done, "\n".join(notes)), title=TITLE)
else:
    forms.toast("Override applied to {} element(s).".format(done), title=TITLE)
