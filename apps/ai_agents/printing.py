"""Match PDF requests to the selected source format."""
import re

from apps.worker.models import JobKind


WORD = re.compile(r"\b(?:word|ворд|docx?)(?:\b|ni|dan|ga|lar|ning|ов)", re.I)
DRAWING = re.compile(r"\b(?:dwg|layout|chizma|черт[её]ж|drawing|shtamp|штамп)", re.I)


def word_pdf(text):
    return WORD.search(text) and re.search(r"pdf|пдф", text, re.I)


def printer_kinds(text):
    if WORD.search(text):
        return (JobKind.DOCX_TO_PDF,)
    if DRAWING.search(text):
        return (JobKind.DWG_PRINT,)
    return (JobKind.DWG_PRINT, JobKind.DOCX_TO_PDF)
