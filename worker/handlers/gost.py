"""Apply the office's approved named page setups, title blocks and fonts to a DWG revision."""
import json
import shutil
from pathlib import Path

from ..common import Output
from .autocad import Drawing, _paper_layouts


def _approved_block(layout, name, origin):
    blocks = [entity for entity in layout.Block if entity.ObjectName == "AcDbBlockReference"
              and entity.EffectiveName.casefold() == name.casefold()]
    if len(blocks) > 1:
        raise ValueError(f"{layout.Name}: multiple blocks named {name}")
    if blocks:
        return blocks[0]
    import pythoncom
    from win32com.client import VARIANT

    point = VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_R8, origin)
    return layout.Block.InsertBlock(point, name, 1.0, 1.0, 1.0, 0.0)


def _stamp(layout, rule, fields):
    stamp = _approved_block(layout, rule["stamp_block"], rule.get("origin", [0, 0, 0]))
    attrs = {a.TagString.casefold(): a for a in stamp.GetAttributes()} if stamp.HasAttributes else {}
    for tag, field in rule["attributes"].items():
        att = attrs[tag.casefold()]
        if not att.TextString.strip():
            att.TextString = fields[field]


def apply_profile(doc, profile, job, warnings=None):
    sheets = [layout for layout in _paper_layouts(doc) if not layout.ModelType]
    if not sheets or not profile["fonts"]:
        raise ValueError("A paper layout and an approved font map are required")
    for style, font in profile["fonts"].items():
        if not font:
            raise ValueError(f"Missing font for {style}")
        doc.TextStyles.Item(style).FontFile = font
    for sheet in sheets:
        rule = profile.get("layouts", {}).get(sheet.Name) or profile.get("media", {}).get(sheet.CanonicalMediaName)
        if not rule:
            raise ValueError(f"No approved format for {sheet.Name} ({sheet.CanonicalMediaName})")
        sheet.CopyFrom(doc.PlotConfigurations.Item(rule["page_setup"]))
        if rule.get("frame_block"):
            _approved_block(sheet, rule["frame_block"], rule.get("frame_origin", [0, 0, 0]))
        elif warnings is not None:
            warnings.append(f"{sheet.Name} · frame_block sozlanmagan, ramkani qo‘lda tekshiring.")
        fields = {key: job.get(key, "") for key in ("project", "object", "discipline", "executor")}
        _stamp(sheet, rule, {**fields, "sheet": sheet.Name, "drawing": Path(job["file_name"]).stem})
    return len(sheets)


def format_drawing(job, source, ctx):
    with ctx.gost_profile.open(encoding="utf-8-sig") as handle:
        profile = json.load(handle)
    warnings = []
    target = source
    if job.get("params", {}).get("separate_output"):
        target = source.with_name(source.stem + "-GOST.dwg")
        shutil.copyfile(source, target)
    with Drawing(target, save=True) as doc:
        count = apply_profile(doc, profile, job, warnings)
    summary = "\n".join([f"Оформлено листов: {count}", *warnings])
    return Output(file=target, result={"summary": summary, "sheets": count})
