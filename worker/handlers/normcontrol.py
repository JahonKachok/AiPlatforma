"""Normokontrol: PDF'dan mashina faktlarini yig'adi (format, ustma-ust matnlar,
ramkadan chiqqan matn), AI esa ulardan qisqa zamechaniyalar ro'yxatini tuzadi.
DWG bo'lsa avval AutoCAD orqali PDF qilinadi."""
from pypdf import PdfReader

from ..common import Output
from ..textfit import overlaps, sheet_format

PT_TO_MM = 25.4 / 72
FRAME_LEFT_MM, FRAME_OTHER_MM = 20, 5  # ГОСТ 2.104 ramka chetlari
MAX_FACTS = 25


def pdf_facts(path, check_graphics=False):
    sheets = []
    reader = PdfReader(str(path))
    for index, page in enumerate(reader.pages, start=1):
        box = page.mediabox
        w_mm, h_mm = float(box.width) * PT_TO_MM, float(box.height) * PT_TO_MM
        facts = []
        fmt = sheet_format(w_mm, h_mm)
        if fmt is None:
            facts.append(f"non-standard sheet size {w_mm:.0f}x{h_mm:.0f} mm")
        boxes, outside = [], 0

        def visit(text, cm, tm, font_dict, font_size, _boxes=boxes):
            text = (text or "").strip()
            if not text:
                return
            size = (font_size or 2.5) * abs(tm[0] or 1) * abs(cm[0] or 1)
            x = tm[4] * cm[0] + tm[5] * cm[2] + cm[4]
            y = tm[4] * cm[1] + tm[5] * cm[3] + cm[5]
            _boxes.append((f"{text[:30]}#{len(_boxes)}", x, y, x + len(text) * size * 0.55, y + size))

        def outside_frame(x, y):
            return ((x - float(box.left)) * PT_TO_MM < FRAME_LEFT_MM - 1 or
                    min(float(box.right) - x, y - float(box.bottom), float(box.top) - y)
                    * PT_TO_MM < FRAME_OTHER_MM - 1)

        # Collect painted strokes only. A clipping path alone isn't a printed element.
        strokes = []
        overrun = None

        def visit_path(op, args, cm, tm):
            nonlocal overrun
            if op in (b"S", b"s", b"B", b"B*", b"b", b"b*", b"n", b"f", b"f*", b"F"):
                if overrun and op in (b"S", b"s", b"B", b"B*", b"b", b"b*") and len(strokes) < MAX_FACTS:
                    strokes.append(overrun)
                overrun = None
            elif op in (b"m", b"l", b"re", b"c", b"v", b"y") and overrun is None:
                if op == b"re":
                    x, y, w, h = map(float, args)
                    points = [(x, y), (x+w, y), (x, y+h), (x+w, y+h)]
                else:
                    points = [(float(args[-2]), float(args[-1]))]
                for x, y in points:
                    px, py = x*cm[0] + y*cm[2] + cm[4], x*cm[1] + y*cm[3] + cm[5]
                    if outside_frame(px, py):
                        overrun = (px, py)
                        break

        page.extract_text(visitor_text=visit, visitor_operand_before=visit_path if check_graphics else None)
        for x, y in strokes:
            facts.append("Possible stroke outside the drawing frame at "
                         f"({(x-float(box.left))*PT_TO_MM:.1f}, {(y-float(box.bottom))*PT_TO_MM:.1f}) mm")
        for _id, x1, y1, x2, y2 in boxes:
            if outside_frame(x1, y1) or outside_frame(x2, y2):
                outside += 1
        if outside:
            facts.append(f"{outside} text item(s) outside the drawing frame")
        for a, b in overlaps(boxes)[:MAX_FACTS]:
            facts.append(f"overlapping text: '{a.split('#')[0]}' / '{b.split('#')[0]}'")
        if not boxes:
            facts.append("no text layer (scan?) — title block cannot be checked")
        sheets.append({"sheet": str(index), "format": fmt or "", "facts": facts})
    return sheets


def norm_control(job, source, ctx):
    pdf = source
    if source.suffix.lower() == ".dwg":
        from .autocad import Drawing, plot_pdf

        pdf = source.with_suffix(".pdf")
        with Drawing(source) as doc:
            plot_pdf(doc, pdf)
    separate = job.get("params", {}).get("separate_output")
    sheets = pdf_facts(pdf, check_graphics=separate)
    flagged = [s for s in sheets if s["facts"]]
    if separate:
        remarks = [{"sheet": s["sheet"], "severity": "warning", "issue": fact, "issue_en": fact}
                   for s in flagged for fact in s["facts"]]
    else:
        remarks = ctx.ai("norm_control", {"file": job["file_name"], "sheets": flagged})["remarks"] if flagged else []
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "Замечания"
    ws.append(["Файл / File", "Лист / Sheet", "Категория / Severity", "Замечание", "Remark"])
    for row in remarks:
        ws.append([job["file_name"], row["sheet"], row["severity"], row["issue"], row["issue_en"]])
        for cell in ws[ws.max_row]:
            cell.data_type = "s"
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    for column, width in zip("ABCDE", (38, 14, 20, 70, 70)):
        ws.column_dimensions[column].width = width
    report = source.with_suffix(".remarks.xlsx")
    wb.save(report)
    return Output(file=report, result={"remarks": remarks})
