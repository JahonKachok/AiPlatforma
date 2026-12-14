from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import User
from apps.projects.models import Project, ProjectMember


class WebsiteTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(email="ws-admin@example.com", password="pw12345!", full_name="Admin", role=User.Role.ADMIN)
        self.client_user = User.objects.create_user(email="ws-client@example.com", password="pw12345!", full_name="Mijoz", role=User.Role.CLIENT)
        self.public = Project.objects.create(name="Ochiq loyiha", created_by=self.admin, show_on_site=True)
        self.hidden = Project.objects.create(name="Yopiq loyiha", created_by=self.admin)

    def test_anonymous_root_goes_to_site(self):
        response = self.client.get("/")
        self.assertRedirects(response, reverse("website:home"))

    def test_site_lists_only_public_projects_without_status(self):
        response = self.client.get(reverse("website:home"))
        self.assertContains(response, "Ochiq loyiha")
        self.assertNotContains(response, "Yopiq loyiha")
        page = self.client.get(reverse("website:project", args=[self.public.pk]))
        self.assertIsNone(page.context["status"])
        self.assertEqual(self.client.get(reverse("website:project", args=[self.hidden.pk])).status_code, 404)

    def test_client_member_sees_status(self):
        ProjectMember.objects.create(project=self.public, user=self.client_user)
        self.client.force_login(self.client_user)
        page = self.client.get(reverse("website:project", args=[self.public.pk]))
        self.assertIsNotNone(page.context["status"])
        self.assertContains(page, self.public.get_stage_display())

    def test_image_of_hidden_project_is_not_public(self):
        self.hidden.image = SimpleUploadedFile("a.png", b"x", content_type="image/png")
        self.hidden.save()
        self.assertEqual(self.client.get(reverse("website:project_image", args=[self.hidden.pk])).status_code, 404)
