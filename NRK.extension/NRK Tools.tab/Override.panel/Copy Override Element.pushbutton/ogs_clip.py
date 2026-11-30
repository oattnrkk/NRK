# -*- coding: utf-8 -*-
"""Shared helpers for Copy Override / Paste Override.
Keep an identical copy of this file in both pushbutton folders."""
import os
import json
from System import Enum, Int64
from Autodesk.Revit.DB import (
    BuiltInParameter, Color, ElementId, OverrideGraphicSettings, ViewDetailLevel
)

CLIP_PATH = os.path.join(os.environ.get("TEMP", os.path.expanduser("~")),
                         "pyrevit_override_clipboard.json")

ID_PROPS = ["ProjectionLinePatternId", "CutLinePatternId",
            "SurfaceForegroundPatternId", "SurfaceBackgroundPatternId",
            "CutForegroundPatternId", "CutBackgroundPatternId"]
COLOR_PROPS = ["ProjectionLineColor", "CutLineColor",
               "SurfaceForegroundPatternColor", "SurfaceBackgroundPatternColor",
               "CutForegroundPatternColor", "CutBackgroundPatternColor"]
BOOL_PROPS = ["Halftone", "SurfaceForegroundPatternVisible",
              "SurfaceBackgroundPatternVisible", "CutForegroundPatternVisible",
              "CutBackgroundPatternVisible"]
INT_PROPS = ["ProjectionLineWeight", "CutLineWeight", "Transparency"]
SETTER_NAMES = {"Transparency": "SetSurfaceTransparency"}


def _setter(prop):
    return SETTER_NAMES.get(prop, "Set" + prop)


def id_to_int(eid):
    try:
        return int(eid.Value)
    except AttributeError:
        return eid.IntegerValue


def int_to_id(n):
    """ElementId(int) is ambiguous in IronPython on Revit 2026, so force Int64."""
    try:
        return ElementId(Int64(n))
    except Exception:
        return ElementId(int(n))


def to_data(ogs):
    d = {"ids": {}, "colors": {}, "bools": {}, "ints": {}}
    for p in ID_PROPS:
        d["ids"][p] = id_to_int(getattr(ogs, p))
    for p in COLOR_PROPS:
        c = getattr(ogs, p)
        d["colors"][p] = [int(c.Red), int(c.Green), int(c.Blue)] if c.IsValid else None
    for p in BOOL_PROPS:
        try:
            d["bools"][p] = bool(getattr(ogs, p))
        except Exception:
            pass
    for p in INT_PROPS:
        d["ints"][p] = int(getattr(ogs, p))
    d["detail"] = int(ogs.DetailLevel)
    return d


def is_blank(d):
    if any(v != -1 for v in d["ids"].values()):
        return False
    if any(v is not None for v in d["colors"].values()):
        return False
    if d["ints"]["ProjectionLineWeight"] != -1 or d["ints"]["CutLineWeight"] != -1:
        return False
    if d["ints"]["Transparency"] != 0 or d["bools"].get("Halftone"):
        return False
    return d["detail"] == 0


def from_data(doc, d):
    """Return (OverrideGraphicSettings, number of patterns missing in doc)."""
    ogs = OverrideGraphicSettings()
    missing = 0
    for p, v in d["ids"].items():
        if v == -1:
            continue
        eid = int_to_id(v)
        if doc.GetElement(eid) is None:
            missing += 1
            continue
        getattr(ogs, _setter(p))(eid)
    for p, v in d["colors"].items():
        if v:
            getattr(ogs, _setter(p))(Color(v[0], v[1], v[2]))
    for p, v in d["bools"].items():
        getattr(ogs, _setter(p))(v)
    for p, v in d["ints"].items():
        if p.endswith("Weight") and v == -1:
            continue
        getattr(ogs, _setter(p))(v)
    ogs.SetDetailLevel(Enum.ToObject(ViewDetailLevel, d["detail"]))
    return ogs, missing


def template_blocks_overrides(doc, view):
    """True if a view template controls Model Category V/G overrides."""
    if view.ViewTemplateId == ElementId.InvalidElementId:
        return False
    template = doc.GetElement(view.ViewTemplateId)
    target = ElementId(BuiltInParameter.VIS_GRAPHICS_MODELS)
    for pid in template.GetNonControlledTemplateParameterIds():
        if pid == target:
            return False
    return True


def save(doc, data, label):
    with open(CLIP_PATH, "w") as f:
        json.dump({"doc": doc.Title, "label": label, "ogs": data}, f)


def load():
    if not os.path.exists(CLIP_PATH):
        return None
    with open(CLIP_PATH, "r") as f:
        return json.load(f)
