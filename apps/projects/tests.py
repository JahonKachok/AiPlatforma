import io
import zipfile
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from openpyxl import Workbook

from apps.accounts.models import Discipline, User
from apps.documents.models import Document
from apps.notifications.models import Notification

from .models import Project, ProjectMember, SubObject, SubObjectDiscipline


class ProjectVisibilityTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(email="admin@example.com", password="pw12345!", full_name="Admin", role=User.Role.ADMIN)
        self.designer = User.objects.create_user(email="designer@example.com", password="pw12345!", full_name="Designer", role=User.Role.DESIGNER)
        self.outsider = User.objects.create_user(email="outsider@example.com", password="pw12345!", full_name="Outsider", role=User.Role.DESIGNER)
        self.project = Project.objects.create(name="Visible to member", created_by=self.admin)
        ProjectMember.objects.create(project=self.project, user=self.designer)

    def test_admin_sees_all_projects(self):
        self.client.force_login(self.admin)
        response = self.client.get(reverse("projects:list"))
        self.assertContains(response, "Visible to member")

    def test_member_sees_their_project(self):
        self.client.force_login(self.designer)
        response = self.client.get(reverse("projects:list"))
        self.assertContains(response, "Visible to member")

    def test_non_member_does_not_see_project(self):
        self.client.force_login(self.outsider)
        response = self.client.get(reverse("projects:list"))
        self.assertNotContains(response, "Visible to member")

    def test_non_member_gets_403_on_detail(self):
        self.client.force_login(self.outsider)
        response = self.client.get(reverse("projects:detail", args=[self.project.pk]))
        self.assertEqual(response.status_code, 403)

    def test_designer_cannot_create_project(self):
        self.client.force_login(self.designer)
        response = self.client.get(reverse("projects:create"))
        self.assertEqual(response.status_code, 403)

    def test_admin_can_create_project(self):
        self.client.force_login(self.admin)
        response = self.client.post(reverse("projects:create"), {
            "name": "New project", "stage": "preliminary", "status": "active",
            "budget": 1000, "paid_amount": 0, "currency": "UZS",
            "construction_type": "new", "sector": "Housing", "object_type": "Category II",
            "funding_source": "own_funds", "region": "tashkent_city", "district": "Yunusobod",
            "address": "Test address 1",
        })
        self.assertEqual(response.status_code, 302)
        self.assertTrue(Project.objects.filter(name="New project").exists())

    def test_non_member_without_can_edit_cannot_edit(self):
        ProjectMember.objects.filter(project=self.project, user=self.designer).update(can_edit=False)
        self.client.force_login(self.designer)
        response = self.client.get(reverse("projects:update", args=[self.project.pk]))
        self.assertEqual(response.status_code, 403)

    def test_edit_form_is_prefilled_with_existing_data(self):
        self.client.force_login(self.admin)
        response = self.client.get(reverse("projects:update", args=[self.project.pk]))
        self.assertContains(response, 'value="Visible to member"')

    def test_saving_edit_form_continues_into_the_wizard(self):
        self.client.force_login(self.admin)
        response = self.client.post(reverse("projects:update", args=[self.project.pk]), {
            "name": "Visible to member", "stage": "preliminary", "status": "active",
            "budget": 1000, "paid_amount": 0, "currency": "UZS",
            "construction_type": "new", "sector": "Housing", "object_type": "Category II",
            "funding_source": "own_funds", "region": "tashkent_city", "district": "Yunusobod",
            "address": "Test address 1",
        })
        self.assertRedirects(response, reverse("projects:wizard_documents", args=[self.project.pk]))

    def test_admin_can_delete_project_with_employee_contracts(self):
        from apps.finance.models import EmployeeContract

        EmployeeContract.objects.create(user=self.admin, project=self.project, amount=123123)
        self.client.force_login(self.admin)
        response = self.client.post(reverse("projects:delete", args=[self.project.pk]))
        self.assertEqual(response.status_code, 302)
        self.assertFalse(Project.objects.filter(pk=self.project.pk).exists())


def _png_bytes():
    """Smallest valid PNG Pillow will accept — ImageField runs it through
    Pillow, so raw junk bytes would be rejected as 'not an image'."""
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (4, 4), "#123456").save(buffer, format="PNG")
    return buffer.getvalue()


BASE_PROJECT_POST = {
    "name": "Imaged project", "stage": "preliminary", "status": "active",
    "budget": 1000, "paid_amount": 0, "currency": "UZS",
    "construction_type": "new", "region": "tashkent_city",
    "district": "Yunusobod", "address": "Test address 1",
}


class ProjectImageTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            email="imgadmin@example.com", password="pw12345!", full_name="Admin", role=User.Role.ADMIN,
        )
        self.client.force_login(self.admin)

    def tearDown(self):
        for project in Project.objects.exclude(image=""):
            if project.image:
                project.image.delete(save=False)

    def _upload(self, name="render.png", content=None, content_type="image/png"):
        return SimpleUploadedFile(name, content if content is not None else _png_bytes(), content_type)

    def test_create_stores_the_uploaded_image(self):
        response = self.client.post(
            reverse("projects:create"), dict(BASE_PROJECT_POST, image=self._upload()),
        )
        self.assertEqual(response.status_code, 302)
        project = Project.objects.get(name="Imaged project")
        self.assertTrue(project.image)
        self.assertIn("projects/", project.image.name)

    def test_create_without_an_image_is_still_valid(self):
        response = self.client.post(reverse("projects:create"), BASE_PROJECT_POST)
        self.assertEqual(response.status_code, 302)
        self.assertFalse(Project.objects.get(name="Imaged project").image)

    def test_disallowed_extension_is_rejected(self):
        response = self.client.post(
            reverse("projects:create"),
            dict(BASE_PROJECT_POST, image=self._upload("payload.svg", b"<svg onload=alert(1)>", "image/svg+xml")),
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Project.objects.filter(name="Imaged project").exists())

    def test_edit_replaces_the_existing_image(self):
        project = Project.objects.create(name="Imaged project", created_by=self.admin)
        project.image.save("first.png", SimpleUploadedFile("first.png", _png_bytes()), save=True)
        first_name = project.image.name

        response = self.client.post(
            reverse("projects:update", args=[project.pk]),
            dict(BASE_PROJECT_POST, image=self._upload("second.png")),
        )
        self.assertEqual(response.status_code, 302)
        project.refresh_from_db()
        self.assertTrue(project.image)
        self.assertNotEqual(project.image.name, first_name)

    def test_remove_image_flag_clears_the_field(self):
        project = Project.objects.create(name="Imaged project", created_by=self.admin)
        project.image.save("first.png", SimpleUploadedFile("first.png", _png_bytes()), save=True)

        response = self.client.post(
            reverse("projects:update", args=[project.pk]),
            dict(BASE_PROJECT_POST, remove_image="1"),
        )
        self.assertEqual(response.status_code, 302)
        project.refresh_from_db()
        self.assertFalse(project.image)

    def test_a_new_file_wins_over_the_remove_flag(self):
        project = Project.objects.create(name="Imaged project", created_by=self.admin)
        project.image.save("first.png", SimpleUploadedFile("first.png", _png_bytes()), save=True)

        self.client.post(
            reverse("projects:update", args=[project.pk]),
            dict(BASE_PROJECT_POST, remove_image="1", image=self._upload("second.png")),
        )
        project.refresh_from_db()
        self.assertTrue(project.image)

    def test_uploaded_image_is_not_public(self):
        """Project photos live under MEDIA_ROOT, which protected_media guards."""
        project = Project.objects.create(name="Imaged project", created_by=self.admin)
        project.image.save("first.png", SimpleUploadedFile("first.png", _png_bytes()), save=True)
        self.client.logout()
        response = self.client.get(project.image.url)
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("accounts:login"), response.url)


class ProjectListPageTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            email="listadmin@example.com", password="pw12345!", full_name="List Admin", role=User.Role.ADMIN,
        )
        self.active = Project.objects.create(
            name="Active tower", created_by=self.admin, status=Project.Status.ACTIVE,
            stage=Project.Stage.PRELIMINARY, client_name="Alpha LLC",
        )
        self.done = Project.objects.create(
            name="Finished school", created_by=self.admin, status=Project.Status.COMPLETED,
            stage=Project.Stage.CONSTRUCTION, client_name="Beta LLC",
        )
        self.client.force_login(self.admin)

    def test_kpi_values_are_computed_from_real_projects(self):
        response = self.client.get(reverse("projects:list"))
        kpis = {card["key"]: card["value"] for card in response.context["kpi_cards"]}
        self.assertEqual(kpis["total"], 2)
        self.assertEqual(kpis["active"], 1)
        self.assertEqual(kpis["completed"], 1)
        self.assertEqual(kpis["overdue"], 0)
        # «Все статусы»dagi har bir holat qatorda (16.12.2026)
        self.assertEqual(kpis["on_hold"], 0)
        self.assertEqual(kpis["cancelled"], 0)

    def test_statuses_are_in_filter_without_stats_row(self):
        response = self.client.get(reverse("projects:list"))
        for value, _label in Project.Status.choices:
            self.assertContains(response, f'value="{value}"')
        self.assertNotContains(response, 'class="prj-stats"')
        self.assertNotContains(response, reverse("reports:export", args=["projects"]))

    def test_location_can_be_pinned_from_the_project_page(self):
        url = reverse("projects:set_location", args=[self.active.pk])
        self.assertContains(self.client.get(reverse("projects:detail", args=[self.active.pk])), url)
        self.client.post(url, {"latitude": "41.311081", "longitude": "69.240562"})
        self.active.refresh_from_db()
        self.assertAlmostEqual(self.active.latitude, 41.311081)
        self.assertAlmostEqual(self.active.longitude, 69.240562)
        self.client.post(url, {"latitude": "abc", "longitude": ""})
        self.active.refresh_from_db()
        self.assertAlmostEqual(self.active.latitude, 41.311081)

    def test_status_filter_narrows_the_list(self):
        response = self.client.get(reverse("projects:list"), {"status": "completed"})
        names = [p.name for p in response.context["page_obj"]]
        self.assertEqual(names, ["Finished school"])

    def test_stage_filter_narrows_the_list(self):
        response = self.client.get(reverse("projects:list"), {"stage": "construction"})
        names = [p.name for p in response.context["page_obj"]]
        self.assertEqual(names, ["Finished school"])

    def test_search_matches_client_name_too(self):
        response = self.client.get(reverse("projects:list"), {"search": "Alpha"})
        names = [p.name for p in response.context["page_obj"]]
        self.assertEqual(names, ["Active tower"])

    def test_grid_is_the_default_view(self):
        response = self.client.get(reverse("projects:list"))
        self.assertEqual(response.context["view_mode"], "grid")
        self.assertContains(response, "prj-card-wrap")

    def test_list_view_renders_rows(self):
        response = self.client.get(reverse("projects:list"), {"view": "list"})
        self.assertEqual(response.context["view_mode"], "list")
        self.assertContains(response, "prj-row")
        self.assertNotContains(response, "prj-card-wrap")

    def test_project_without_an_image_gets_the_placeholder(self):
        response = self.client.get(reverse("projects:list"))
        self.assertContains(response, "prj-media-placeholder")

    def test_progress_is_none_when_there_are_no_sub_objects(self):
        response = self.client.get(reverse("projects:list"))
        for project in response.context["page_obj"]:
            self.assertIsNone(project.progress_value)

    def test_member_avatars_come_from_real_members(self):
        for index in range(5):
            user = User.objects.create_user(
                email=f"m{index}@example.com", password="pw12345!", full_name=f"Member {index}",
            )
            ProjectMember.objects.create(project=self.active, user=user)
        response = self.client.get(reverse("projects:list"))
        card = next(p for p in response.context["page_obj"] if p.pk == self.active.pk)
        self.assertEqual(len(card.member_avatars), 3)
        self.assertEqual(card.member_overflow, 2)


class SubObjectProgressTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            email="admin2@example.com", password="pw12345!", full_name="Admin", role=User.Role.ADMIN,
        )
        self.designer = User.objects.create_user(
            email="designer2@example.com", password="pw12345!", full_name="Designer", role=User.Role.DESIGNER,
        )
        self.project = Project.objects.create(name="Housing complex", created_by=self.admin)
        ProjectMember.objects.create(project=self.project, user=self.designer, can_edit=False)

        self.ar, _ = Discipline.objects.get_or_create(code="AR", defaults={"name": "Architecture"})
        self.kr, _ = Discipline.objects.get_or_create(code="KR", defaults={"name": "Structural"})
        self.kj, _ = Discipline.objects.get_or_create(code="KJ", defaults={"name": "Steel structures"})

    def _sub_object(self, name, parent=None):
        return SubObject.objects.create(project=self.project, name=name, parent=parent)

    def _discipline(self, sub_object, discipline, weight, progress):
        return SubObjectDiscipline.objects.create(
            sub_object=sub_object, discipline=discipline, weight=weight, progress=progress,
        )

    def test_weighted_progress_of_leaf_sub_object(self):
        sub = self._sub_object("Sub-object 1")
        self._discipline(sub, self.ar, weight=40, progress=100)
        self._discipline(sub, self.kr, weight=30, progress=50)
        self._discipline(sub, self.kj, weight=30, progress=0)
        self.assertEqual(sub.progress, 55)

    def test_full_completion_is_100(self):
        sub = self._sub_object("Sub-object 1")
        self._discipline(sub, self.ar, weight=40, progress=100)
        self._discipline(sub, self.kr, weight=30, progress=100)
        self._discipline(sub, self.kj, weight=30, progress=100)
        self.assertEqual(sub.progress, 100)

    def test_invalid_weight_sum_returns_none(self):
        sub = self._sub_object("Sub-object 1")
        self._discipline(sub, self.ar, weight=40, progress=100)
        self._discipline(sub, self.kr, weight=30, progress=50)
        self._discipline(sub, self.kj, weight=20, progress=0)
        self.assertIsNone(sub.progress)

    def test_no_disciplines_returns_none(self):
        sub = self._sub_object("Sub-object 1")
        self.assertIsNone(sub.progress)

    def test_object_progress_averages_pod_objects(self):
        obj = self._sub_object("Building 1")
        pod1 = self._sub_object("Sub-object 1", parent=obj)
        pod2 = self._sub_object("Sub-object 2", parent=obj)
        self._discipline(pod1, self.ar, weight=100, progress=100)
        self._discipline(pod2, self.ar, weight=100, progress=50)
        self.assertEqual(obj.progress, 75)

    def test_object_progress_skips_unresolved_pod_objects(self):
        obj = self._sub_object("Building 1")
        pod1 = self._sub_object("Sub-object 1", parent=obj)
        pod2 = self._sub_object("Sub-object 2", parent=obj)
        self._discipline(pod1, self.ar, weight=100, progress=100)
        self._discipline(pod2, self.ar, weight=40, progress=50)  # invalid sum -> None, skipped
        self.assertEqual(obj.progress, 100)

    def test_project_progress_averages_top_level_objects_only(self):
        obj1 = self._sub_object("Building 1")
        obj2 = self._sub_object("Building 2")
        self._discipline(obj1, self.ar, weight=100, progress=100)
        self._discipline(obj2, self.ar, weight=100, progress=50)
        self.assertEqual(self.project.progress, 75)

    def test_project_progress_none_when_no_objects(self):
        self.assertIsNone(self.project.progress)


class DisciplineWeightsSaveViewTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            email="admin3@example.com", password="pw12345!", full_name="Admin", role=User.Role.ADMIN,
        )
        self.outsider = User.objects.create_user(
            email="outsider3@example.com", password="pw12345!", full_name="Outsider", role=User.Role.DESIGNER,
        )
        self.project = Project.objects.create(name="Office tower", created_by=self.admin)
        self.discipline, _ = Discipline.objects.get_or_create(code="AR", defaults={"name": "Architecture"})
        self.sub_object = SubObject.objects.create(project=self.project, name="Sub-object 1")
        self.assignment = SubObjectDiscipline.objects.create(
            sub_object=self.sub_object, discipline=self.discipline, weight=10, progress=10,
        )
        self.url = reverse(
            "projects:wizard_discipline_weights_save", args=[self.project.pk, self.sub_object.pk],
        )

    def test_out_of_range_value_is_rejected_and_not_persisted(self):
        self.client.force_login(self.admin)
        response = self.client.post(self.url, {
            f"weight_{self.assignment.pk}": "150", f"progress_{self.assignment.pk}": "10",
        })
        self.assertEqual(response.status_code, 302)
        self.assignment.refresh_from_db()
        self.assertEqual(self.assignment.weight, 10)
        self.assertEqual(self.assignment.progress, 10)

    def test_weights_not_summing_to_100_still_saves(self):
        self.client.force_login(self.admin)
        response = self.client.post(self.url, {
            f"weight_{self.assignment.pk}": "40", f"progress_{self.assignment.pk}": "20",
        })
        self.assertEqual(response.status_code, 302)
        self.assignment.refresh_from_db()
        self.assertEqual(self.assignment.weight, 40)
        self.assertEqual(self.assignment.progress, 20)
        self.assertIsNone(self.sub_object.progress)  # sum != 100, still unresolved

    def test_valid_full_weight_saves_and_resolves_progress(self):
        self.client.force_login(self.admin)
        response = self.client.post(self.url, {
            f"weight_{self.assignment.pk}": "100", f"progress_{self.assignment.pk}": "42",
        })
        self.assertEqual(response.status_code, 302)
        self.assignment.refresh_from_db()
        self.assertEqual(self.sub_object.progress, 42)

    def test_weight_only_submission_leaves_progress_untouched(self):
        # The wizard step no longer collects progress at all — only a weight_<pk> field is
        # posted. Progress must be left exactly as it was, not reset to 0.
        self.client.force_login(self.admin)
        response = self.client.post(self.url, {f"weight_{self.assignment.pk}": "55"})
        self.assertEqual(response.status_code, 302)
        self.assignment.refresh_from_db()
        self.assertEqual(self.assignment.weight, 55)
        self.assertEqual(self.assignment.progress, 10)  # unchanged from setUp

    def test_non_editor_gets_403(self):
        self.client.force_login(self.outsider)
        response = self.client.post(self.url, {
            f"weight_{self.assignment.pk}": "100", f"progress_{self.assignment.pk}": "42",
        })
        self.assertEqual(response.status_code, 403)

    def test_save_and_continue_also_persists_pending_weight_edits(self):
        # Regression test: clicking "Save and continue" at the bottom of the wizard used to
        # submit a form with no weight_/progress_ fields at all, silently discarding whatever
        # the user had just typed into the weights table above.
        self.client.force_login(self.admin)
        wizard_url = reverse("projects:wizard_disciplines", args=[self.project.pk])
        response = self.client.post(wizard_url, {
            "target_id": str(self.sub_object.pk),
            f"weight_{self.assignment.pk}": "100", f"progress_{self.assignment.pk}": "77",
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse("projects:wizard_documents", args=[self.project.pk]))
        self.assignment.refresh_from_db()
        self.assertEqual(self.assignment.weight, 100)
        self.assertEqual(self.assignment.progress, 77)

    def test_save_and_continue_without_weight_fields_still_advances(self):
        # No sub-object selected on the page (or no edits made): should just advance as before.
        self.client.force_login(self.admin)
        wizard_url = reverse("projects:wizard_disciplines", args=[self.project.pk])
        response = self.client.post(wizard_url, {})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse("projects:wizard_documents", args=[self.project.pk]))
        self.assignment.refresh_from_db()
        self.assertEqual(self.assignment.weight, 10)  # unchanged


class WizardDocumentUploadTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            email="admin4@example.com", password="pw12345!", full_name="Admin", role=User.Role.ADMIN,
        )
        self.project = Project.objects.create(name="Docs project", created_by=self.admin)
        self.url = reverse("projects:wizard_document_upload", args=[self.project.pk])

    def test_uploading_several_files_at_once_keeps_all_of_them(self):
        self.client.force_login(self.admin)
        files = [
            SimpleUploadedFile("photo1.pdf", b"a", content_type="application/pdf"),
            SimpleUploadedFile("photo2.pdf", b"b", content_type="application/pdf"),
        ]
        response = self.client.post(self.url, {"doc_type": "photo_video", "file": files})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()["documents"]), 2)
        self.assertEqual(
            Document.objects.filter(project=self.project, doc_type="photo_video").count(), 2,
        )

    def test_uploading_again_does_not_delete_previous_files(self):
        self.client.force_login(self.admin)
        self.client.post(self.url, {
            "doc_type": "photo_video",
            "file": [SimpleUploadedFile("photo1.pdf", b"a", content_type="application/pdf")],
        })
        self.client.post(self.url, {
            "doc_type": "photo_video",
            "file": [SimpleUploadedFile("photo2.pdf", b"b", content_type="application/pdf")],
        })
        self.assertEqual(
            Document.objects.filter(project=self.project, doc_type="photo_video").count(), 2,
        )

    def test_invalid_extension_rejects_whole_batch(self):
        self.client.force_login(self.admin)
        files = [
            SimpleUploadedFile("ok.pdf", b"a", content_type="application/pdf"),
            SimpleUploadedFile("bad.exe", b"b", content_type="application/octet-stream"),
        ]
        response = self.client.post(self.url, {"doc_type": "photo_video", "file": files})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(Document.objects.filter(project=self.project).count(), 0)


class SimplifiedProjectFormTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            email="simple@example.com", password="pw12345!", full_name="Admin", role=User.Role.ADMIN,
        )
        self.client.force_login(self.admin)

    def test_only_name_is_needed_from_the_user(self):
        response = self.client.post(reverse("projects:create"), {
            "name": "Bare", "stage": "adaptation", "status": "active", "budget": "", "currency": "UZS",
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Project.objects.get(name="Bare").budget, 0)

    def test_removed_fields_are_gone_and_keep_saved_values(self):
        project = Project.objects.create(
            name="Old", created_by=self.admin, district="Yunusobod", paid_amount=5, construction_type="new",
        )
        self.client.post(reverse("projects:update", args=[project.pk]), {
            "name": "Old 2", "stage": "preliminary", "status": "active", "budget": "10", "currency": "UZS",
        })
        project.refresh_from_db()
        self.assertEqual((project.name, project.district, project.paid_amount, project.construction_type),
                         ("Old 2", "Yunusobod", 5, "new"))

    def test_pending_is_not_in_the_status_filter(self):
        response = self.client.get(reverse("projects:list"))
        self.assertEqual(list(response.context["statuses"]), Project.Status.choices)

    def test_history_panel_is_a_fragment(self):
        from apps.documents.models import AuditLog

        project = Project.objects.create(name="H", created_by=self.admin)
        AuditLog.log(obj=project, action="updated", user=self.admin, details={"budget": ["1", "2"]})
        response = self.client.get(reverse("projects:history", args=[project.pk]) + "?panel=1")
        self.assertContains(response, "1 → 2")
        self.assertNotContains(response, "<html")


class ProjectTeamMembershipTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            email="admin5@example.com", password="pw12345!", full_name="Admin", role=User.Role.ADMIN,
        )
        self.designer = User.objects.create_user(
            email="designer5@example.com", password="pw12345!", full_name="Designer", role=User.Role.DESIGNER,
        )
        self.project = Project.objects.create(name="Team project", created_by=self.admin)
        self.member = ProjectMember.objects.create(project=self.project, user=self.designer)

    def test_editor_can_remove_a_team_member(self):
        self.client.force_login(self.admin)
        url = reverse("projects:remove_member", args=[self.project.pk, self.designer.pk])
        response = self.client.post(url)
        self.assertEqual(response.status_code, 302)
        self.assertFalse(
            ProjectMember.objects.filter(project=self.project, user=self.designer).exists(),
        )

    def test_non_editor_cannot_remove_a_team_member(self):
        outsider = User.objects.create_user(
            email="outsider5@example.com", password="pw12345!", full_name="Outsider", role=User.Role.DESIGNER,
        )
        self.client.force_login(outsider)
        url = reverse("projects:remove_member", args=[self.project.pk, self.designer.pk])
        response = self.client.post(url)
        self.assertEqual(response.status_code, 403)
        self.assertTrue(
            ProjectMember.objects.filter(project=self.project, user=self.designer).exists(),
        )


def _xlsx_upload(rows, filename="import.xlsx"):
    wb = Workbook()
    ws = wb.active
    ws.append(["Object", "Pod object"])
    for row in rows:
        ws.append(row)
    buffer = io.BytesIO()
    wb.save(buffer)
    buffer.seek(0)
    return SimpleUploadedFile(
        filename, buffer.read(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


class SubObjectsExcelImportTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            email="admin6@example.com", password="pw12345!", full_name="Admin", role=User.Role.ADMIN,
        )
        self.project = Project.objects.create(name="Import project", created_by=self.admin)
        self.url = reverse("projects:wizard_subobjects_import", args=[self.project.pk])

    def test_template_download_works(self):
        self.client.force_login(self.admin)
        response = self.client.get(reverse("projects:wizard_subobjects_import_template", args=[self.project.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response["Content-Type"],
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

    def test_import_creates_objects_and_pod_objects(self):
        self.client.force_login(self.admin)
        upload = _xlsx_upload([
            ["Bino 1", ""],
            ["", "KPP"],
            ["", "Garaj"],
            ["Bino 2", ""],
        ])
        response = self.client.post(self.url, {"file": upload})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(SubObject.objects.filter(project=self.project, parent__isnull=True).count(), 2)
        bino1 = SubObject.objects.get(project=self.project, name="Bino 1")
        self.assertEqual(set(bino1.pod_objects.values_list("name", flat=True)), {"KPP", "Garaj"})

    def test_reimporting_does_not_duplicate(self):
        self.client.force_login(self.admin)
        upload1 = _xlsx_upload([["Bino 1", ""], ["", "KPP"]])
        self.client.post(self.url, {"file": upload1})
        upload2 = _xlsx_upload([["Bino 1", ""], ["", "KPP"]])
        self.client.post(self.url, {"file": upload2})
        self.assertEqual(SubObject.objects.filter(project=self.project, parent__isnull=True).count(), 1)
        self.assertEqual(SubObject.objects.filter(project=self.project, name="KPP").count(), 1)

    def test_pod_row_without_preceding_object_is_rejected(self):
        self.client.force_login(self.admin)
        upload = _xlsx_upload([["", "KPP"]])
        response = self.client.post(self.url, {"file": upload})
        self.assertEqual(response.status_code, 302)
        self.assertFalse(SubObject.objects.filter(project=self.project).exists())

    def test_non_editor_cannot_import(self):
        outsider = User.objects.create_user(
            email="outsider6@example.com", password="pw12345!", full_name="Outsider", role=User.Role.DESIGNER,
        )
        self.client.force_login(outsider)
        upload = _xlsx_upload([["Bino 1", ""]])
        response = self.client.post(self.url, {"file": upload})
        self.assertEqual(response.status_code, 403)


class DocumentsDownloadZipTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            email="admin7@example.com", password="pw12345!", full_name="Admin", role=User.Role.ADMIN,
        )
        self.project = Project.objects.create(name="Zip project", created_by=self.admin)
        self.url = reverse("projects:documents_download_zip", args=[self.project.pk])

    def test_downloads_a_zip_containing_uploaded_documents(self):
        self.client.force_login(self.admin)
        upload_url = reverse("projects:wizard_document_upload", args=[self.project.pk])
        self.client.post(upload_url, {
            "doc_type": "tz",
            "file": [SimpleUploadedFile("tz.pdf", b"hello", content_type="application/pdf")],
        })
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/zip")
        archive = zipfile.ZipFile(io.BytesIO(response.content))
        # Papka nomi joriy til bo'yicha tarjima qilinadi (uz: 10_Texnik-iqtisodiy asoslash).
        from apps.projects.views import get_wizard_doc_types
        expected_path = f"{dict(get_wizard_doc_types())['tz']}/tz.pdf"
        self.assertEqual(archive.namelist(), [expected_path])
        self.assertEqual(archive.read(expected_path), b"hello")

    def test_no_documents_redirects_with_message(self):
        self.client.force_login(self.admin)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 302)

    def test_user_without_visibility_gets_403(self):
        outsider = User.objects.create_user(
            email="outsider7@example.com", password="pw12345!", full_name="Outsider", role=User.Role.DESIGNER,
        )
        self.client.force_login(outsider)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 403)


class BudgetVisibilityTests(TestCase):
    """Byudjet va to'langan summa faqat moliya rollariga (admin, menejer, moliyachi) ko'rinadi."""

    def setUp(self):
        self.admin = User.objects.create_user(
            email="budgetadmin@example.com", password="pw12345!", full_name="Budget Admin", role=User.Role.ADMIN,
        )
        self.gip = User.objects.create_user(
            email="budgetgip@example.com", password="pw12345!", full_name="Budget Gip", role=User.Role.GIP,
        )
        self.project = Project.objects.create(
            name="Secret tower", created_by=self.admin, budget=7_654_000_000, paid_amount=1_234_000_000,
        )
        ProjectMember.objects.create(project=self.project, user=self.gip, can_edit=True)

    def test_list_hides_budget_from_non_finance_roles(self):
        self.client.force_login(self.gip)
        for view in ("grid", "list"):
            response = self.client.get(reverse("projects:list"), {"view": view})
            self.assertContains(response, "Secret tower")
            self.assertNotContains(response, "7654.0")

    def test_list_shows_budget_to_admin(self):
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse("projects:list")), "7654.0")

    def test_dashboard_hides_budget_from_non_finance_roles(self):
        self.client.force_login(self.gip)
        self.assertNotContains(self.client.get(reverse("core:dashboard")), "7654.0")

    def test_edit_form_has_no_budget_fields_and_keeps_values(self):
        self.client.force_login(self.gip)
        url = reverse("projects:update", args=[self.project.pk])
        form = self.client.get(url).context["form"]
        for name in ("budget", "currency"):
            self.assertNotIn(name, form.fields)
        data = {k: v for k, v in form.initial.items() if v is not None and k in form.fields and k != "image"}
        data.update({"name": "Secret tower 2", "construction_type": "new", "region": "tashkent_city",
                     "district": "Yunusobod", "address": "Street 1", "budget": "1", "paid_amount": "1"})
        self.client.post(url, data)
        self.project.refresh_from_db()
        self.assertEqual(self.project.name, "Secret tower 2")
        self.assertEqual(self.project.budget, 7_654_000_000)
        self.assertEqual(self.project.paid_amount, 1_234_000_000)

    def test_projects_export_has_no_budget_columns_for_non_finance_roles(self):
        from openpyxl import load_workbook

        self.client.force_login(self.gip)
        response = self.client.get(reverse("reports:export", args=["projects"]))
        headers = [c.value for c in next(load_workbook(io.BytesIO(response.content)).active.iter_rows(max_row=1))]
        self.assertNotIn("Budget", headers)
        self.assertNotIn("Paid", headers)


class WizardConfirmTests(TestCase):
    """«Подтверждение» — faqat rahbar (Manager/Admin) tasdiqlaydi, boshqalar so'rov yuboradi."""

    def setUp(self):
        patcher = mock.patch("apps.notifications.tasks.send_notification_email.delay")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.manager = User.objects.create_user(email="mgr@example.com", password="pw12345!", full_name="Mgr", role=User.Role.MANAGER)
        self.gip = User.objects.create_user(email="gip9@example.com", password="pw12345!", full_name="Gip", role=User.Role.GIP)
        self.project = Project.objects.create(name="Confirm me", created_by=self.gip)
        ProjectMember.objects.create(project=self.project, user=self.gip, can_edit=True)
        self.url = reverse("projects:wizard_confirm", args=[self.project.pk])

    def test_new_project_awaits_confirmation(self):
        self.assertTrue(self.project.awaiting_confirmation)
        self.client.force_login(self.manager)
        response = self.client.get(reverse("projects:list") + "?status=pending")
        self.assertContains(response, "Confirm me")

    def test_gip_requests_and_manager_is_notified(self):
        self.client.force_login(self.gip)
        response = self.client.get(self.url)
        self.assertFalse(response.context["can_confirm"])
        self.client.post(self.url)
        self.project.refresh_from_db()
        self.assertIsNotNone(self.project.confirm_requested_at)
        self.assertTrue(self.project.awaiting_confirmation)
        note = Notification.objects.get(user=self.manager)
        self.assertEqual(note.link, self.url)
        self.assertFalse(Notification.objects.filter(user=self.gip).exists())

    def test_manager_confirms_and_author_is_notified(self):
        self.client.force_login(self.manager)
        self.assertTrue(self.client.get(self.url).context["can_confirm"])
        response = self.client.post(self.url)
        self.assertRedirects(response, reverse("projects:detail", args=[self.project.pk]), fetch_redirect_response=False)
        self.project.refresh_from_db()
        self.assertFalse(self.project.awaiting_confirmation)
        self.assertEqual(self.project.confirmed_by, self.manager)
        self.assertTrue(Notification.objects.filter(user=self.gip).exists())


class ProjectPageNotesTests(TestCase):
    """12.12.2026 izohlari: tarixda fayllar, «Обзор»da grafik, kartochkada bajarilish."""

    def setUp(self):
        self.admin = User.objects.create_user(
            email="notes@example.com", password="pw12345!", full_name="Admin", role=User.Role.ADMIN,
        )
        self.project = Project.objects.create(name="Notes project", created_by=self.admin)
        self.client.force_login(self.admin)

    def test_file_upload_and_delete_show_in_history(self):
        upload = reverse("projects:wizard_document_upload", args=[self.project.pk])
        self.client.post(upload, {"doc_type": "geology", "file": [SimpleUploadedFile("geo.pdf", b"a", content_type="application/pdf")]})
        doc = Document.objects.get(project=self.project)
        self.client.post(reverse("projects:wizard_document_delete", args=[self.project.pk, doc.pk]))
        response = self.client.get(reverse("projects:history", args=[self.project.pk]) + "?panel=1")
        actions = [e.action for e in response.context["entries"]]
        self.assertIn("file_deleted", actions)
        self.assertContains(response, "geo.pdf")

    def test_overview_shows_schedule_and_tabs(self):
        from datetime import date, timedelta

        from apps.pult.models import PlanRow

        start = date.today() - timedelta(days=10)
        PlanRow.objects.create(id=901, project=self.project, wbs="1", name="Bino", kind="Объект")
        PlanRow.objects.create(
            id=902, project=self.project, wbs="1.1", code="AR", name="AR", kind="Раздел", dur=10, pct=0.5,
            calc_start=start, calc_finish=start + timedelta(days=5), base_finish=start + timedelta(days=3),
        )
        response = self.client.get(reverse("projects:detail", args=[self.project.pk]))
        schedule = response.context["schedule"]
        self.assertEqual(schedule["done_pct"], 50)
        self.assertEqual(schedule["sections"], 1)
        self.assertEqual(schedule["overdue"], 1)
        self.assertGreater(schedule["deviation"], 0)
        self.assertContains(response, 'data-tab="comp"')
        self.assertNotContains(response, 'data-tab="finance"')

        page = self.client.get(reverse("projects:list"))
        card = next(p for p in page.context["page_obj"] if p.pk == self.project.pk)
        self.assertEqual(card.done_pct, 50)
