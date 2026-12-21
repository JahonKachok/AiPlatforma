"""Word (DOC/DOCX) to PDF for Printer and Secretary, plus Excel translation."""
import shutil
import subprocess
import tempfile
from pathlib import Path

from ..common import Output, RetryableError
from ..textfit import detect_lang, max_len, needs_translation

WD_FORMAT_PDF = 17
BATCH = 150


def _word_export(source, out):
    try:
        import pythoncom
        import win32com.client
    except ImportError:
        return False
    pythoncom.CoInitialize()
    try:
        try:
            word = win32com.client.DispatchEx("Word.Application")
        except pythoncom.com_error:
            return False
        try:
            word.Visible = False
            word.DisplayAlerts = 0
            word.AutomationSecurity = 3  # msoAutomationSecurityForceDisable
            update_links = word.Options.UpdateLinksAtOpen
            try:
                word.Options.UpdateLinksAtOpen = False
                doc = word.Documents.Open(str(source), ReadOnly=True, AddToRecentFiles=False,
                                          ConfirmConversions=False, Visible=False, PasswordDocument="")
                try:
                    doc.ExportAsFixedFormat(str(out), WD_FORMAT_PDF)
                finally:
                    doc.Close(False)
            finally:
                word.Options.UpdateLinksAtOpen = update_links
        finally:
            word.Quit(False)
    finally:
        pythoncom.CoUninitialize()
    return True


def docx_to_pdf(job, source, ctx):
    source = source.resolve()
    if source.suffix.lower() not in (".doc", ".docx"):
        raise ValueError("Expected a DOC or DOCX file")
    out = source.with_suffix(".pdf")
    with tempfile.TemporaryDirectory(dir=source.parent) as tmp:
        folder = Path(tmp)
        generated = folder / out.name
        if not _word_export(source, generated):
            soffice = shutil.which("soffice") or shutil.which("libreoffice")
            if not soffice:
                raise RetryableError("MS Word yoki LibreOffice kerak.")
            profile = (folder / "profile").as_uri()
            subprocess.run([soffice, f"-env:UserInstallation={profile}", "--headless", "--convert-to",
                            "pdf:writer_pdf_Export", "--outdir", str(folder), str(source)],
                           check=True, timeout=300)
        if not generated.is_file():
            raise ValueError("PDF fayli yaratilmadi.")
        with generated.open("rb") as pdf:
            if pdf.read(5) != b"%PDF-":
                raise ValueError("Yaroqsiz PDF fayli.")
        generated.replace(out)
    return Output(file=out, result={"summary": f"Word → PDF · {out.name}"})


def xlsx_translate(job, source, ctx):
    """Kataklar matni tarjima qilinadi; formulalar, raqamlar, varaq va fayl
    nomlari o'zgarmaydi."""
    from openpyxl import load_workbook

    target = job["params"].get("target_lang") or "ru"
    wb = load_workbook(source, keep_vba=source.suffix.lower() == ".xlsm")
    cells, items = {}, []
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for cell in row:
                value = cell.value
                if not isinstance(value, str) or value.startswith("=") or not needs_translation(value):
                    continue
                if detect_lang(value) == target:
                    continue
                key = f"{ws.title}!{cell.coordinate}"
                cells[key] = cell
                items.append({"id": key, "text": value, "max_len": max_len(value, detect_lang(value), target, 1.3)})
    done = 0
    for i in range(0, len(items), BATCH):
        answer = ctx.ai("translator", {"target": target, "items": items[i:i + BATCH]})
        for row in answer.get("items", []):
            cell = cells.get(row["id"])
            if cell is not None and row["text"]:
                cell.value = row["text"]
                done += 1
    wb.save(source)
    return Output(file=source, result={"summary": f"Переведено ячеек: {done}"})
