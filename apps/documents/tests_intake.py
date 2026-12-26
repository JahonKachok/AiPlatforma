"""Telegram zanjiri: standart nom -> Shtampchi -> Reviziyachi."""
import json
import shutil
import tempfile
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.accounts.models import Discipline, User
from apps.projects.models import Project, SubObject, SubObjectDiscipline
from apps.pult.models import CipherRule, PlanRow
from apps.worker.models import JobStatus, WorkerJob
from apps.worker.services import awaiting_stamp

from . import intake
from .archivist import find_same_file
from .models import Document

TOKEN = "t" * 40
_MEDIA = tempfile.mkdtemp(prefix="intake-test-")


@override_settings(MEDIA_ROOT=_MEDIA, WORKER_TOKEN=TOKEN)
class IntakeTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(_MEDIA, ignore_errors=True)

    def setUp(self):
        self.user = User.objects.create_user(email="u@example.com", password="x", full_name="Ali",
                                             role=User.Role.MANAGER, telegram_chat_id="500")
        self.project = Project.objects.create(name="Zavod", created_by=self.user)
        self.obj = SubObject.objects.create(project=self.project, name="Bino 1")
        self.ar, _ = Discipline.objects.get_or_create(code="AR", defaults={"name": "Arxitektura"})
        self.label = f"AR {self.ar.name}"
        SubObjectDiscipline.objects.create(sub_object=self.obj, discipline=self.ar, weight=100)
        CipherRule.objects.create(project=self.project, prefix="GTP", client="MIM", code="D125")
        PlanRow.objects.create(id=1, project=self.project, wbs="1", code="1", name="Bino 1", kind="Объект",
                               source_key=f"so:{self.obj.pk}")
        self.row = PlanRow.objects.create(id=2, project=self.project, wbs="1.1", code="AR", name="AR", kind="Раздел")
        for name in ("send_message", "send_document"):
            patcher = mock.patch(f"apps.telegram_bot.services.{name}", return_value=True)
            setattr(self, name, patcher.start())
            self.addCleanup(patcher.stop)

    def save(self, filename="plan.pdf", **kw):
        args = {"caption": "Plan", "data": b"DATA", **kw}
        return intake.save(self.user, self.project.pk, self.obj.pk, self.ar.pk, filename=filename, **args)

    def test_name_is_cipher_space_discipline(self):
        self.assertEqual(self.save().version.original_name, f"GTP_MIM_D125_BL01_AR_001 {self.label}.pdf")
        # Boshqa hujjat — keyingi raqam; reviziya — o'sha shifr.
        second = self.save("fasad.pdf").document
        self.assertEqual(second.original_name, f"GTP_MIM_D125_BL01_AR_002 {self.label}.pdf")
        again = self.save("x.pdf", revise=str(second.pk))
        self.assertEqual((again.version.revision, again.version.original_name), (2, second.original_name))

    def test_cipher_assigned_in_plan_is_used_first(self):
        PlanRow.objects.filter(pk=2).update(doc="GTP_MIM_D125_BL01_AR_007")
        self.assertTrue(self.save().version.original_name.startswith("GTP_MIM_D125_BL01_AR_007 AR"))
        self.assertTrue(self.save("b.pdf").version.original_name.startswith("GTP_MIM_D125_BL01_AR_008 AR"))

    def test_unassigned_discipline_and_foreign_project_are_rejected(self):
        kj, _ = Discipline.objects.get_or_create(code="KJ", defaults={"name": "Konstruktiv"})
        with self.assertRaises(intake.IntakeError):
            intake.save(self.user, self.project.pk, self.obj.pk, kj.pk, filename="a.pdf", caption="A", data=b"1")
        stranger = User.objects.create_user(email="s@example.com", password="x", full_name="S", role=User.Role.DESIGNER)
        for args in ((stranger, self.project.pk), (self.user, "not-a-uuid")):
            with self.assertRaises(intake.IntakeError):
                intake.object_choices(*args)

    def finish(self, job, **data):
        auth = {"HTTP_AUTHORIZATION": f"Bearer {TOKEN}"}
        claimed = self.client.post(reverse("worker:claim"), json.dumps({"worker": "pc"}),
                                   content_type="application/json", **auth).json()["job"]
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(reverse("worker:result", args=[job.pk]), data, **auth)
        self.assertEqual(response.status_code, 200)
        job.refresh_from_db()
        return claimed

    def test_dwg_goes_through_stamper_and_comes_back_as_revision_one(self):
        saved = self.save("plan.dwg")
        self.assertTrue(saved.stamping)
        self.assertTrue(awaiting_stamp(saved.version))  # shtampsiz nusxa Drive'ga chiqmaydi
        job, name = WorkerJob.objects.get(), saved.version.original_name
        with mock.patch("apps.documents.archivist.queue_sync") as sync:
            claimed = self.finish(job, ok="1", result="{}", file=SimpleUploadedFile("p.pdf", b"%PDF-"),
                                  source=SimpleUploadedFile("p.dwg", b"STAMPED"))
        self.assertEqual((claimed["cipher"], claimed["title"]), ("GTP_MIM_D125_BL01_AR_001", "Plan"))
        document = Document.objects.get(pk=saved.document.pk)
        self.assertEqual([v.revision for v in document.versions.all()], [1])  # shtamp yangi reviziya ochmaydi
        with document.file.open("rb") as fh:
            self.assertEqual(fh.read(), b"STAMPED")
        self.assertEqual((document.original_name, document.versions.get().file.name), (name, document.file.name))
        self.assertFalse(awaiting_stamp(saved.version))
        self.assertIn(saved.version, [c.args[0] for c in sync.call_args_list])
        self.assertIn("Reviziya 1", self.send_message.call_args.args[1])
        self.assertEqual([c.args[2] for c in self.send_document.call_args_list], [name, name.replace(".dwg", ".pdf")])

    def test_stamp_failure_is_reported_and_file_is_kept(self):
        saved = self.save("plan.dwg")
        job = WorkerJob.objects.get()
        self.finish(job, ok="0", error="bad file")
        self.assertEqual(job.status, JobStatus.ERROR)
        self.assertIn("bad file", self.send_message.call_args.args[1])
        self.assertIn("shtampsiz", self.send_message.call_args.args[1])
        self.assertEqual(Document.objects.get(pk=saved.document.pk).versions.count(), 1)
        self.assertFalse(awaiting_stamp(saved.version))

    def test_empty_stamp_is_not_reported_as_filled(self):
        self.save("plan.dwg")
        self.finish(WorkerJob.objects.get(), ok="1", result="{}", file=SimpleUploadedFile("p.pdf", b"%PDF-"))
        self.assertIn("topilmadi", self.send_message.call_args.args[1])

    def test_newer_revision_is_not_overwritten_by_late_stamp(self):
        first = self.save("plan.dwg")
        self.save("plan2.dwg", data=b"NEW", revise=str(first.document.pk))
        self.finish(WorkerJob.objects.order_by("created_at").first(), ok="1", result="{}",
                    source=SimpleUploadedFile("p.dwg", b"STAMPED"))
        with Document.objects.get(pk=first.document.pk).file.open("rb") as fh:
            self.assertEqual(fh.read(), b"NEW")

    def test_website_upload_is_renamed_and_same_file_is_a_revision(self):
        self.client.force_login(self.user)
        for _i in range(2):
            self.client.post(reverse("documents:upload"), {
                "name": "Plan", "project": self.project.pk, "sub_object": self.obj.pk, "assignment": self.ar.pk,
                "version": "1.0", "file": SimpleUploadedFile("my plan.pdf", b"%PDF-")})
        document = Document.objects.get()
        self.assertEqual(document.original_name, f"GTP_MIM_D125_BL01_AR_001 {self.label}.pdf")
        self.assertEqual(document.versions.count(), 2)
        self.assertEqual(find_same_file(self.project, document.section, "my plan.pdf"), document)
