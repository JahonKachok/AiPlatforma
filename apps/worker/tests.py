import base64
import io
import json
import shutil
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import Discipline, User
from apps.core.runtime_config import encrypt
from apps.documents.models import AuditLog, Document, DocumentVersion
from apps.projects.models import Project, Section, SubObject
from worker import textfit
from worker.localarchive import place

from .models import JobKind, JobStatus, WorkerJob
from .services import claim, create_job

TOKEN = "t" * 40
_MEDIA = tempfile.mkdtemp(prefix="worker-test-")
SEND = "apps.telegram_bot.services.send_message"
SEND_DOC = "apps.telegram_bot.services.send_document"


def pdf_with(*lines):
    """Kirill matnli PDF (reportlab + Tinos)."""
    from django.conf import settings
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.pdfgen import canvas

    pdfmetrics.registerFont(TTFont("Tinos", str(settings.BASE_DIR / "static/pult/fonts/Tinos-Regular.ttf")))
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.setFont("Tinos", 12)
    for x, y, text in lines:
        c.drawString(x, y, text)
    c.save()
    return buf.getvalue()


def png(color=(0, 0, 255, 120)):
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGBA", (60, 40), color).save(buf, "PNG")
    return buf.getvalue()


class TextFitTests(SimpleTestCase):
    def test_coordinator_print_merges_paper_layouts_in_tab_order_without_stamping(self):
        from types import SimpleNamespace
        from pypdf import PdfReader
        from worker.handlers.autocad import dwg_print

        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root, True)
        source = root / "plan.dwg"
        source.write_bytes(b"input")
        layouts = [SimpleNamespace(Name=name, TabOrder=i, ModelType=i == 0)
                   for i, name in [(2, "Second"), (0, "Model"), (1, "First")]]
        with mock.patch("worker.handlers.autocad.Drawing") as drawing, \
                mock.patch("worker.handlers.autocad._com", side_effect=lambda fn, *args: fn(*args)), \
                mock.patch("worker.handlers.autocad._fill_stamp") as stamp:
            doc = drawing.return_value.__enter__.return_value
            doc.Layouts.Count = len(layouts)
            doc.Layouts.Item.side_effect = layouts.__getitem__

            def plot(filename):
                Path(filename).write_bytes(pdf_with((100, 300, doc.ActiveLayout.Name)))
                return True

            doc.Plot.PlotToFile.side_effect = plot
            output = dwg_print({"params": {"separate_output": True}}, source, None)
            drawing.assert_called_once_with(source, save=False)
            stamp.assert_not_called()
        self.assertEqual([p.extract_text().strip() for p in PdfReader(output.file).pages], ["First", "Second"])
        self.assertEqual(source.read_bytes(), b"input")

    def test_separate_drawing_uses_copy_and_checks_frame(self):
        from types import SimpleNamespace
        from worker.handlers.gost import format_drawing

        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root, True)
        source, profile = root / "input.dwg", root / "profile.json"
        source.write_bytes(b"original")
        rule = {"frame_block": "border", "stamp_block": "stamp", "page_setup": "A3", "attributes": {}}
        profile.write_text(json.dumps({"fonts": {"Text": "note.shx"}, "media": {"A3": rule}}))
        blocks = [SimpleNamespace(ObjectName="AcDbBlockReference", EffectiveName=name, HasAttributes=False)
                  for name in ("border", "stamp")]
        layout = SimpleNamespace(Name="Sheet", ModelType=False, TabOrder=1, Block=blocks,
                                 CanonicalMediaName="A3", CopyFrom=mock.Mock())
        with mock.patch("worker.handlers.gost.Drawing") as drawing:
            doc = drawing.return_value.__enter__.return_value
            doc.Layouts.Count, doc.Layouts.Item.return_value = 1, layout
            job = {"file_name": source.name, "params": {"separate_output": True}}
            ctx = SimpleNamespace(gost_profile=profile)
            output = format_drawing(job, source, ctx)
            self.assertNotEqual(output.file, source)
            drawing.assert_called_once_with(output.file, save=True)
            blocks.append(blocks[0])
            with self.assertRaisesRegex(ValueError, "multiple blocks named border"):
                format_drawing(job, source, ctx)
        self.assertEqual(source.read_bytes(), b"original")

    def test_vector_outside_frame_is_reported_without_ai(self):
        from reportlab.pdfgen.canvas import Canvas
        from worker.handlers.normcontrol import norm_control

        path = Path(tempfile.mkdtemp()) / "drawing.pdf"
        self.addCleanup(shutil.rmtree, path.parent, True)
        canvas = Canvas(str(path))
        canvas.line(90, 300, 5, 300)
        canvas.rect(100, 300, 50, 50)
        canvas.save()
        ctx = mock.Mock()
        out = norm_control({"file_name": path.name, "params": {"separate_output": True}}, path, ctx)
        self.assertEqual(sum("stroke outside" in row["issue"] for row in out.result["remarks"]), 1)
        ctx.ai.assert_not_called()

    def test_gost_profile_uses_named_setup_and_preserves_completed_stamp(self):
        from types import SimpleNamespace
        from worker.handlers.gost import apply_profile

        project = SimpleNamespace(TagString="PROJECT", TextString="Existing client")
        sheet = SimpleNamespace(TagString="SHEET", TextString="")
        stamp = SimpleNamespace(ObjectName="AcDbBlockReference", EffectiveName="A3 title", HasAttributes=True,
                                GetAttributes=lambda: [project, sheet])
        layout = SimpleNamespace(Name="Лист 1", CanonicalMediaName="A3", ModelType=False, TabOrder=1,
                                 Block=[stamp], CopyFrom=mock.Mock())
        doc = mock.Mock()
        doc.Layouts.Count, doc.Layouts.Item.return_value = 1, layout
        rule = {"page_setup": "A3 approved", "stamp_block": "A3 title", "attributes": {"PROJECT": "project", "SHEET": "sheet"}}
        profile = {"media": {"A3": rule}, "fonts": {"Notes": "test.shx"}}
        self.assertEqual(apply_profile(doc, profile, {"project": "Zavod", "file_name": "План этажа.dwg"}), 1)
        layout.CopyFrom.assert_called_once_with(doc.PlotConfigurations.Item.return_value)
        self.assertEqual(doc.TextStyles.Item.return_value.FontFile, "test.shx")
        self.assertEqual((sheet.TextString, project.TextString), ("Лист 1", "Existing client"))
        layout.CanonicalMediaName = "A0"
        with self.assertRaisesRegex(ValueError, "No approved format"):
            apply_profile(doc, profile, {"file_name": "Файл.dwg"})

    def test_codes_and_numbers_are_not_translated(self):
        for text in ("A-1", "Ø20", "М1:100", "+0.000", "КЖ-01", "2-2", "12", ""):
            self.assertFalse(textfit.needs_translation(text), text)
        for text in ("План 1 этажа", "Фасад в осях 1-5", "平面图", "Section A-A"):
            self.assertTrue(textfit.needs_translation(text), text)

    def test_max_len_keeps_translation_inside_the_frame(self):
        self.assertEqual(textfit.max_len("План этажа", "ru", "en"), 11)
        self.assertLess(textfit.max_len("План этажа", "ru", "zh"), 8)  # ieroglif ikki barobar keng

    def test_mtext_codes_survive(self):
        value = r"{\fArial|b1;План}\PЭтаж 1"
        parts = textfit.split_mtext(value)
        self.assertEqual([t for c, t in parts if not c], ["План", "Этаж 1"])
        swapped = [(c, {"План": "Plan", "Этаж 1": "Floor 1"}.get(t, t) if not c else t) for c, t in parts]
        self.assertEqual(textfit.join_mtext(swapped), r"{\fArial|b1;Plan}\PFloor 1")

    def test_overlaps_and_shrink(self):
        boxes = [("a", 0, 0, 10, 2), ("b", 5, 0.5, 15, 2.5), ("c", 20, 0, 30, 2)]
        self.assertEqual(textfit.overlaps(boxes), [("a", "b")])
        self.assertEqual(textfit.shrink_factor(10, 12.5), 0.8)
        self.assertIsNone(textfit.shrink_factor(10, 20))  # 0.5 — o'qib bo'lmaydi, sig'maydi
        self.assertEqual(textfit.shrink_factor(10, 9), 1.0)

    def test_sheet_formats(self):
        self.assertEqual(textfit.sheet_format(297, 210), "A4")
        self.assertEqual(textfit.sheet_format(891, 420), "A3x3")
        self.assertIsNone(textfit.sheet_format(300, 300))

    def test_local_old_keeps_file_name(self):
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root, True)
        src = root / "plan.dwg"
        src.write_bytes(b"v1")
        place(src, root / "out", ["Zavod", "Bino 1", "AR"], now=datetime(2026, 1, 1))
        src.write_bytes(b"v2")
        target = place(src, root / "out", ["Zavod", "Bino 1", "AR"], now=datetime(2026, 1, 2))
        self.assertEqual(target.read_bytes(), b"v2")
        self.assertEqual((root / "out/Zavod/Bino 1/AR/Old/20260102-000000/plan.dwg").read_bytes(), b"v1")

    def test_norm_control_facts_from_pdf(self):
        from worker.handlers.normcontrol import pdf_facts

        path = Path(tempfile.mkdtemp()) / "a.pdf"
        self.addCleanup(shutil.rmtree, path.parent, True)
        path.write_bytes(pdf_with((100, 500, "Наложенный текст"), (110, 502, "Второй текст"), (5, 300, "За рамкой")))
        facts = pdf_facts(path)[0]
        self.assertEqual(facts["format"], "A4")  # reportlab standart sahifasi
        joined = " ".join(facts["facts"])
        self.assertIn("overlapping text", joined)
        self.assertIn("outside the drawing frame", joined)
        self.assertNotIn("non-standard sheet size", joined)
        from openpyxl import load_workbook
        from worker.handlers.normcontrol import norm_control
        ctx = mock.Mock()
        ctx.ai.return_value = {"remarks": [{"sheet": "1", "severity": "minor", "issue": "За рамкой", "issue_en": "Outside frame"}]}
        out = norm_control({"file_name": path.name}, path, ctx)
        book = load_workbook(out.file, read_only=True)
        self.assertEqual(tuple(book.active.values)[1], (path.name, "1", "minor", "За рамкой", "Outside frame"))
        book.close()


class SigningTests(SimpleTestCase):
    def test_signature_goes_next_to_director(self):
        from pypdf import PdfReader

        from apps.documents.signing import find_label, sign_pdf

        pdf = pdf_with((72, 700, "Письмо"), (72, 150, "Директор ООО «GASTEC PROJECT»"))
        self.assertEqual(len(find_label(PdfReader(io.BytesIO(pdf)))), 1)
        signed = PdfReader(io.BytesIO(sign_pdf(pdf, png(), png((200, 0, 0, 90)))))
        self.assertEqual(len(signed.pages[0]["/Resources"]["/XObject"]), 2)

    def test_no_label(self):
        from apps.documents.signing import LabelNotFound, sign_pdf

        with self.assertRaises(LabelNotFound):
            sign_pdf(pdf_with((72, 700, "Без подписи")), png())


@override_settings(MEDIA_ROOT=_MEDIA, WORKER_TOKEN=TOKEN)
class WorkerApiTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(_MEDIA, ignore_errors=True)

    def setUp(self):
        self.user = User.objects.create_user(email="u@example.com", password="x", full_name="Ali", role=User.Role.MANAGER,
                                             telegram_chat_id="500")
        self.project = Project.objects.create(name="Zavod", created_by=self.user)
        ar, _ = Discipline.objects.get_or_create(code="AR", defaults={"name": "Arxitektura"})
        self.section = Section.objects.create(project=self.project, discipline=ar, name="AR",
                                              sub_object=SubObject.objects.create(project=self.project, name="Bino 1"))
        self.doc = Document.objects.create(name="Plan", project=self.project, section=self.section, uploaded_by=self.user,
                                           file=SimpleUploadedFile("plan 1.dwg", b"DWG"), file_size=3)
        DocumentVersion.objects.create(document=self.doc, version_number="1.0", file=self.doc.file.name, file_size=3,
                                       uploaded_by=self.user)
        self.auth = {"HTTP_AUTHORIZATION": f"Bearer {TOKEN}"}
        for target in (SEND, SEND_DOC):
            patcher = mock.patch(target, return_value=True)
            setattr(self, "send" if target == SEND else "send_doc", patcher.start())
            self.addCleanup(patcher.stop)

    def post(self, name, body=None, **kw):
        return self.client.post(reverse(f"worker:{name}", kwargs=kw), json.dumps(body or {}),
                                content_type="application/json", **self.auth)

    def test_token_is_required(self):
        self.assertEqual(self.client.post(reverse("worker:claim")).status_code, 401)
        self.assertEqual(self.client.post(reverse("worker:claim"), HTTP_AUTHORIZATION="Bearer wrong").status_code, 401)

    def test_full_cycle_pdf_and_stamped_source(self):
        job = create_job(JobKind.DWG_PRINT, self.doc, self.user)
        data = self.post("claim", {"worker": "pc1", "kinds": ["dwg_print"]}).json()["job"]
        self.assertEqual((data["id"], data["file_name"], data["discipline"], data["object"]),
                         (str(job.pk), "plan 1.dwg", "AR", "Bino 1"))
        self.assertIsNone(self.post("claim", {"worker": "pc1"}).json()["job"])  # ikkinchi marta berilmaydi
        response = self.client.get(reverse("worker:input", args=[job.pk]), **self.auth)
        self.assertEqual(b"".join(response.streaming_content), b"DWG")
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("worker:result", args=[job.pk]), {
                "ok": "1", "result": json.dumps({"summary": "Штамп: 3"}),
                "file": SimpleUploadedFile("plan 1.pdf", b"%PDF"), "source": SimpleUploadedFile("plan 1.dwg", b"DWG2"),
            }, **self.auth)
        job.refresh_from_db()
        self.assertEqual(job.status, JobStatus.DONE)
        pdf = job.result_document
        self.assertEqual((pdf.original_name, pdf.section_id, pdf.name), ("plan 1.pdf", self.section.pk, "Plan (PDF)"))
        self.doc.refresh_from_db()
        self.assertEqual(self.doc.versions.count(), 2)  # shtamp to'ldirilgan DWG — yangi reviziya
        self.assertEqual(self.send_doc.call_args.args[2], "plan 1.pdf")

    def test_coordinator_always_keeps_source_and_creates_separate_documents(self):
        from .services import finish

        for kind in (JobKind.GOST_FORMAT, JobKind.DWG_PRINT, JobKind.NORM_CONTROL):
            task = create_job(kind, self.doc, self.user, params={"separate_output": True})
            task = claim("test-worker", [kind])
            job = finish(task, True, result={"remarks": []}, data=b"copy", source_data=b"stamp")
            self.assertEqual(job.status, JobStatus.DONE)
            self.assertNotEqual(job.result_document_id, self.doc.pk)
        self.assertEqual(self.doc.versions.count(), 1)
        self.send.assert_not_called()
        self.send_doc.assert_not_called()

    def test_translation_keeps_file_name_as_revision(self):
        job = create_job(JobKind.DWG_TRANSLATE, self.doc, self.user, params={"target_lang": "zh"})
        claim("pc1")
        self.client.post(reverse("worker:result", args=[job.pk]), {
            "ok": "1", "result": "{}", "file": SimpleUploadedFile("plan 1.dwg", b"ZH")}, **self.auth)
        self.assertEqual(Document.objects.count(), 1)
        self.doc.refresh_from_db()
        self.assertEqual((self.doc.original_name, self.doc.versions.count()), ("plan 1.dwg", 2))

    def test_retryable_error_requeues_and_final_error_notifies(self):
        job = create_job(JobKind.DWG_PRINT, self.doc, self.user)
        claim("pc1")
        self.client.post(reverse("worker:result", args=[job.pk]), {"ok": "0", "error": "AutoCAD busy",
                                                                   "result": json.dumps({"retry": True})}, **self.auth)
        job.refresh_from_db()
        self.assertEqual(job.status, JobStatus.QUEUED)
        claim("pc1")
        self.client.post(reverse("worker:result", args=[job.pk]), {"ok": "0", "error": "bad file"}, **self.auth)
        job.refresh_from_db()
        self.assertEqual(job.status, JobStatus.ERROR)
        self.assertIn("bad file", self.send.call_args.args[1])

    def test_stale_running_job_is_given_again(self):
        job = create_job(JobKind.DWG_PRINT, self.doc, self.user)
        claim("pc1")
        WorkerJob.objects.filter(pk=job.pk).update(started_at=timezone.now() - timedelta(hours=1))
        self.assertEqual(claim("pc2").pk, job.pk)

    def test_ai_proxy_adds_user_rules(self):
        from apps.ai_agents.models import AgentMemory

        AgentMemory.objects.create(user=self.user, agent="translator", text="matn ustma-ust tushmasin")
        job = create_job(JobKind.DWG_TRANSLATE, self.doc, self.user, params={"target_lang": "en"})
        claim("pc1")
        with mock.patch("apps.ai_agents.services.ask_json", return_value={"items": []}) as ask:
            response = self.post("ai", {"job": str(job.pk), "agent": "translator", "input": {"target": "en", "items": []}})
        self.assertEqual(response.json(), {"ok": True, "data": {"items": []}})
        self.assertIn("ustma-ust", ask.call_args.args[0])
        self.assertEqual(self.post("ai", {"job": str(job.pk), "agent": "treasurer", "input": {}}).status_code, 400)

    def test_norm_control_remarks_are_sent(self):
        pdf_doc = Document.objects.create(name="Set", project=self.project, uploaded_by=self.user,
                                          file=SimpleUploadedFile("set.pdf", b"%PDF"), file_size=4)
        DocumentVersion.objects.create(document=pdf_doc, version_number="1.0", file=pdf_doc.file.name, uploaded_by=self.user)
        job = create_job(JobKind.NORM_CONTROL, pdf_doc, self.user)
        claim("pc1")
        remarks = [{"sheet": "3", "issue": "Наложение текста в штампе", "severity": "critical"}]
        self.client.post(reverse("worker:result", args=[job.pk]), {"ok": "1", "result": json.dumps({"remarks": remarks})},
                         **self.auth)
        self.assertIn("Наложение текста", self.send.call_args.args[1])

    def test_orchestrator_queues_jobs_for_matching_files(self):
        from apps.ai_agents import orchestrator

        data = {"project": "Zavod", "object": "", "discipline": "AR", "file": "", "target_lang": ""}
        with mock.patch("apps.ai_agents.orchestrator.ask_json", return_value=data):
            reply = orchestrator.handle(self.user, "Zavod AR chizmalarini PDF qil", "uz")
        self.assertIn("1", reply.text)
        self.assertEqual(WorkerJob.objects.get().kind, JobKind.DWG_PRINT)

    def test_word_pdf_and_secretary_jobs_have_separate_queues(self):
        from apps.ai_agents import monitoring, orchestrator

        doc = Document.objects.create(project=self.project, section=self.section, name="Report",
                                      uploaded_by=self.user, file=SimpleUploadedFile("Report.docx", b"source"))
        DocumentVersion.objects.create(document=doc, file=doc.file.name, version_number="1", uploaded_by=self.user)
        data = {"project": "Zavod", "object": "", "discipline": "AR", "file": "", "target_lang": ""}
        with mock.patch("apps.ai_agents.orchestrator.ask_json", return_value=data):
            orchestrator.handle(self.user, "Zavod AR Word fayllarini PDFga o‘tkaz", "uz")
        job = WorkerJob.objects.get()
        self.assertEqual((job.kind, job.document_id, job.then), (JobKind.DOCX_TO_PDF, doc.pk, ""))
        self.assertEqual(orchestrator.route("Переведи отчёт.docx в PDF"), "printer")
        review = create_job(JobKind.DOCX_TO_PDF, doc, self.user, then="secretary_review")
        stations = {s["key"]: s for s in monitoring.office_stations()["stations"]}
        for key, expected in [("printer", job), ("secretary", review)]:
            self.assertEqual(stations[key]["queued"], 1)
            events = monitoring.monitor_context({"feed": "jobs", "agent": key})["events"]
            self.assertEqual(list(events), [expected])
        self.post("claim", {"worker": "word", "kinds": ["docx_to_pdf"]})
        with mock.patch("apps.ai_agents.secretary.request_approval") as approve:
            self.client.post(reverse("worker:result", args=[job.pk]), {
                "ok": "1", "file": SimpleUploadedFile("Report.pdf", pdf_with((100, 100, "Result")))}, **self.auth)
            approve.assert_not_called()
        job.refresh_from_db()
        self.assertEqual(job.status, JobStatus.DONE)
        self.assertTrue(job.result_document.original_name.endswith(".pdf"))
        self.assertEqual(doc.versions.count(), 1)
        self.send_doc.assert_not_called()

    def test_drawing_pipeline_chains_revisions_and_skips_duplicate_result(self):
        from apps.ai_agents import orchestrator
        from .services import finish

        selection = {"project": "Zavod", "object": "", "discipline": "AR", "file": "", "target_lang": ""}
        with mock.patch("apps.ai_agents.orchestrator.ask_json", return_value=selection):
            orchestrator.handle(self.user, "Zavod chizmalar konveyeri", "uz")
        first = claim("cad")
        self.assertEqual((first.kind, first.params["preserve_english"]), (JobKind.DWG_TRANSLATE, True))
        original = first.version
        finish(first, True, {}, "plan 1.dwg", b"translated")
        finish(first, True, {}, "plan 1.dwg", b"duplicate")
        self.assertEqual(WorkerJob.objects.count(), 2)
        gost = claim("cad")
        self.assertEqual(gost.kind, JobKind.GOST_FORMAT)
        finish(gost, True, {}, "plan 1.dwg", b"formatted")
        check = claim("cad")
        self.assertEqual(check.kind, JobKind.NORM_CONTROL)
        finish(check, True, {"remarks": []}, "plan 1.remarks.xlsx", b"report")
        printer = claim("cad")
        self.assertEqual((printer.kind, printer.version_id), (JobKind.DWG_PRINT, check.version_id))
        output = finish(printer, True, {}, "plan 1.pdf", b"%PDF-test")
        self.assertEqual(output.result_document.original_name, "plan 1.pdf")
        self.assertEqual(output.result_document.versions.get().mdr_state, "pending")
        with original.file.open("rb") as source:
            self.assertEqual(source.read(), b"DWG")

    @override_settings(GASTEC_MDR_SPREADSHEET_ID="test", GASTEC_MDR_TAB="MDR",
                       GASTEC_MDR_COLUMNS={"filename": "Файл", "link": "Ссылка"})
    def test_mdr_appends_only_mapped_fields_and_recovers_after_lost_response(self):
        from apps.documents.mdr import sync_revision
        from requests import Timeout

        version = self.doc.versions.get()
        version.drive_file_id, version.mdr_state = "drive-file", "pending"
        version.save(update_fields=["drive_file_id", "mdr_state"])
        sheet = {"properties": {"title": "MDR", "sheetId": 125}}
        def response(data):
            result = mock.Mock()
            result.json.return_value = data
            return result
        with mock.patch("apps.documents.mdr.drive._session") as session:
            http = session.return_value
            http.get.side_effect = [response({"sheets": [sheet]}), response({"values": [["Файл", "Формула", "Ссылка"]]}),
                                    response({"sheets": [sheet], "namedRanges": [
                                        {"name": f"GASTEC_MDR_{version.pk.hex}", "range": {"sheetId": 125}}]})]
            http.post.side_effect = Timeout("lost response")
            sync_revision(version)
            self.assertEqual(http.post.call_args.kwargs["json"]["requests"][1]["appendCells"]["rows"][0]["values"][1], {})
            version.refresh_from_db()
            self.assertEqual(version.mdr_state, "pending")
            sync_revision(version)
            version.refresh_from_db()
            self.assertEqual(version.mdr_state, "synced")
            self.assertEqual(http.post.call_count, 1)


@override_settings(MEDIA_ROOT=_MEDIA)
class SecretaryTests(TestCase):
    def setUp(self):
        from apps.pult.models import SealImage

        self.director = User.objects.create_user(email="d@example.com", password="x", full_name="Direktor",
                                                 role=User.Role.ADMIN, telegram_chat_id="700")
        self.clerk = User.objects.create_user(email="c@example.com", password="x", full_name="Kotiba",
                                              role=User.Role.MANAGER, telegram_chat_id="701")
        for kind in ("seal", "sign"):
            SealImage.objects.create(kind=kind, encrypted=encrypt(base64.b64encode(png()).decode()))
        for target in (SEND, SEND_DOC):
            patcher = mock.patch(target, return_value=True)
            setattr(self, "send" if target == SEND else "send_doc", patcher.start())
            self.addCleanup(patcher.stop)

    def test_letter_draft_pdf_approval_and_seal(self):
        from apps.ai_agents import secretary

        from .services import finish

        letter = {"title": "Письмо о сроках", "addressee": "Директору ООО «Заказчик»", "body": "Сообщаем...",
                  "signature_label": "Директор"}
        with mock.patch("apps.ai_agents.secretary.ask_json", return_value=letter):
            reply = secretary.draft(self.clerk, "Zakazchikka muddatlar haqida xat tayyorla", "uz")
        self.assertIn("Письмо о сроках", reply.text)
        job = WorkerJob.objects.get()
        self.assertEqual((job.kind, job.then), (JobKind.DOCX_TO_PDF, "secretary_review"))
        self.assertTrue(job.document.original_name.endswith(".docx"))

        claim("pc1")
        pdf = pdf_with((72, 700, "Письмо о сроках"), (72, 150, "Директор ООО «GASTEC PROJECT»"))
        finish(WorkerJob.objects.get(), True, {}, "Письмо_о_сроках.pdf", pdf)
        doc = WorkerJob.objects.get().result_document
        buttons = self.send.call_args.kwargs["buttons"]
        self.assertEqual(self.send.call_args.args[0], "700")  # faqat imzo huquqi bor direktorga
        self.assertEqual(buttons[0][0][1], f"sg:ok:{doc.pk}")

        self.assertIn("faqat", secretary.decide(self.clerk, f"sg:ok:{doc.pk}", "uz").text)  # kotiba imzolay olmaydi
        done = secretary.decide(self.director, f"sg:ok:{doc.pk}", "uz")
        self.assertIn("imzolandi", done.text)
        doc.refresh_from_db()
        self.assertTrue(AuditLog.objects.filter(object_id=str(doc.pk), action="signed").exists())
        self.assertEqual({c.args[0] for c in self.send_doc.call_args_list[-2:]}, {"700", "701"})
        self.assertNotIn("imzolandi", secretary.decide(self.director, f"sg:ok:{doc.pk}", "uz").text)  # ikki marta emas

    def test_pdf_from_telegram_goes_to_director(self):
        from apps.ai_agents import secretary

        reply = secretary.submit_pdf(self.clerk, "akt.pdf", pdf_with((72, 150, "Директор")), "uz")
        self.assertIn("direktorga", reply.text)
        self.assertEqual(self.send.call_args.args[0], "700")
        self.assertIn("PDF", secretary.submit_pdf(self.clerk, "akt.docx", b"x", "uz").text)

