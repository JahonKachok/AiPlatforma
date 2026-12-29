import json
import re
from unittest import mock

from asgiref.sync import async_to_sync
from django.core.management import call_command
from django.test import TestCase, override_settings
from telegram import Update
from telegram.ext import Application
from telegram.request import BaseRequest

from apps.accounts.models import User
from apps.projects.models import Project

from .models import TelegramLinkToken
from .texts import LANGS, T

CHAT = 777001


def html_ok(text):
    """Telegram'ning HTML parse_mode qoidalarining soddalashtirilgani:
    ruxsat etilmagan teg yoki yalang'och "&" bo'lsa xabar rad etiladi."""
    if any(m.group(1) not in ("b", "i", "a", "code", "pre")
           for m in re.finditer(r"</?([^>\s]*)", text)):
        return False
    return not re.search(r"&(?!(lt|gt|amp|quot);)", text)


class FakeTelegram(BaseRequest):
    """Tarmoqsiz Telegram API: yuborilgan xabarlarni yozib boradi va HTML
    xato bo'lsa haqiqiy API kabi 400 qaytaradi."""

    def __init__(self):
        super().__init__()
        self.sent = []

    async def initialize(self):
        pass

    async def shutdown(self):
        pass

    async def do_request(self, url, method, request_data=None, **kwargs):
        if "/file/bot" in url:
            return 200, b"%PDF-1.4 test"
        endpoint = url.rsplit("/", 1)[-1]
        params = request_data.parameters if request_data else {}
        if endpoint == "getMe":
            result = {"id": 1, "is_bot": True, "first_name": "Bot", "username": "bot"}
        elif endpoint == "getFile":
            result = {"file_id": "F", "file_unique_id": "U", "file_path": "documents/f.pdf"}
        elif endpoint in ("answerCallbackQuery", "sendChatAction", "setMyCommands", "editMessageReplyMarkup"):
            result = True
        elif params.get("parse_mode") == "HTML" and not html_ok(params.get("text", "")):
            return 400, json.dumps({"ok": False, "error_code": 400,
                                    "description": "Bad Request: can't parse entities"}).encode()
        else:
            self.sent.append(params.get("text", ""))
            result = {"message_id": len(self.sent), "date": 0,
                      "chat": {"id": CHAT, "type": "private"}}
        return 200, json.dumps({"ok": True, "result": result}).encode()


@override_settings(TELEGRAM_BOT_TOKEN="1:TEST")
class BotHandlerTests(TestCase):
    def setUp(self):
        self.update_id = 0
        self.user = User.objects.create_user(email="u@example.com", password="x",
                                             full_name="Ali <Vali> & Co",
                                             role=User.Role.ADMIN)
        self._start_bot()

    def _start_bot(self):
        self.api = FakeTelegram()
        original_builder = Application.builder
        captured = {}

        def builder():
            return original_builder().request(self.api).get_updates_request(FakeTelegram())

        with mock.patch.object(Application, "builder", staticmethod(builder)), \
             mock.patch.object(Application, "run_polling",
                               lambda app, *a, **k: captured.setdefault("app", app)):
            call_command("run_telegram_bot", stdout=mock.MagicMock())
        self.app = captured["app"]
        self.errors = []

        async def on_error(update, context):
            self.errors.append(context.error)

        self.app.add_error_handler(on_error)
        async_to_sync(self.app.initialize)()

    def send(self, text=None, **extra):
        self.update_id += 1
        message = {"message_id": self.update_id, "date": 0,
                   "chat": {"id": CHAT, "type": "private"},
                   "from": {"id": CHAT, "is_bot": False, "first_name": "T"}, **extra}
        if text is not None:
            message["text"] = text
            if text.startswith("/"):
                message["entities"] = [{"type": "bot_command", "offset": 0,
                                        "length": len(text.split()[0])}]
        update = Update.de_json({"update_id": self.update_id, "message": message}, self.app.bot)
        async_to_sync(self.app.process_update)(update)

    def press(self, data):
        self.update_id += 1
        update = Update.de_json({"update_id": self.update_id, "callback_query": {
            "id": "q", "chat_instance": "c", "data": data,
            "from": {"id": CHAT, "is_bot": False, "first_name": "T"},
            "message": {"message_id": 1, "date": 0, "chat": {"id": CHAT, "type": "private"}},
        }}, self.app.bot)
        async_to_sync(self.app.process_update)(update)

    def link(self, user):
        self.send(f"/start link_{TelegramLinkToken.issue(user).token}")

    def test_link_escapes_name_and_token_is_single_use(self):
        token = TelegramLinkToken.issue(self.user).token
        self.send(f"/start link_{token}")
        self.user.refresh_from_db()
        self.assertEqual(self.user.telegram_chat_id, str(CHAT))
        self.assertIn("Ali &lt;Vali&gt; &amp; Co", self.api.sent[-2])
        self.assertIn("KPI", self.api.sent[-1])  # jarima qoidalari boshidanoq eslatiladi
        self.send(f"/link {token}")
        self.assertIn("yaroqsiz", self.api.sent[-1])
        self.assertEqual(self.errors, [])

    def _pult_task(self, **wf_fields):
        from apps.pult.services import save_workflow
        from apps.tasks.models import Task

        project = Project.objects.create(name="Bot P", created_by=self.user)
        task = Task.objects.create(title="AR", project=project, assignee=self.user, creator=self.user)
        wf = task.workflow
        for k, v in wf_fields.items():
            setattr(wf, k, v)
        save_workflow(task, wf)
        return wf

    def test_review_and_approve_task_from_telegram(self):
        self.link(self.user)
        wf = self._pult_task(status="Согласование", approval_subject="Check facade")
        executor = User.objects.create_user(email="executor@example.com", password="x",
                                            full_name="Worker", role=User.Role.DESIGNER)
        wf.task.assignee = executor
        wf.task.save()
        self.send("/review")
        self.assertIn("Check facade", self.api.sent[-1])
        self.press(f"pd:yes:{wf.number}:{wf.approval_token.hex}")
        self.assertFalse(self.errors)
        wf.refresh_from_db()
        self.assertEqual(wf.stage, "Смета")
        self.assertIn("Смета", self.api.sent[-1])

    def test_dispatcher_days_wait_and_reply_to_specific_offer(self):
        from datetime import timedelta
        from django.utils import timezone

        self.link(self.user)
        first = self._pult_task(status="Новая", telegram_prompted_at=timezone.now())
        second = self._pult_task(status="Новая", telegram_prompted_at=timezone.now())
        self.send("4 kun")
        self.assertIn("№12", self.api.sent[-1])
        self.send("4 kun", reply_to_message={
            "message_id": 100, "date": 0, "chat": {"id": CHAT, "type": "private"},
            "from": {"id": self.app.bot.id, "is_bot": True, "first_name": "Bot"},
            "text": f"📋 Yangi vazifa №{second.number}\nAR",
        })
        first.refresh_from_db()
        second.refresh_from_db()
        self.assertIsNone(first.task.deadline)
        self.assertEqual(second.task.deadline, timezone.localdate()+timedelta(days=4))
        self.press(f"pd:k:{first.number}")
        self.send("0")
        self.assertIn(f"№{first.number}", self.api.sent[-1])
        self.send("2 дня")
        first.refresh_from_db()
        self.assertEqual(first.task.deadline, timezone.localdate()+timedelta(days=2))
        self.assertEqual(self.errors, [])

    def test_decline_button_then_reason_text(self):
        wf = self._pult_task(status="Новая", days=5)
        self.link(self.user)
        self.press(f"pd:d:{wf.number}")
        self.assertIn(f"№{wf.number}", self.api.sent[-1])
        with mock.patch("apps.ai_agents.services.answer_telegram") as ai:
            self.send("Исходных данных нет")
        ai.assert_not_called()  # matn AI'ga emas, rad etish sababiga ketdi
        wf.refresh_from_db()
        self.assertEqual(wf.status, "Черновик")
        self.assertEqual(self.errors, [])

    def test_percent_button_and_kpi_command(self):
        from datetime import timedelta

        from apps.pult.services import today

        wf = self._pult_task(status="В работе", start_date=today() - timedelta(days=1), days=10)
        self.link(self.user)
        self.press(f"pd:p:{wf.number}:30")
        wf.refresh_from_db()
        self.assertAlmostEqual(wf.done, 0.3)
        self.assertIn("30%", self.api.sent[-1])
        self.send("/kpi")
        self.assertIn("KPI", self.api.sent[-1])
        self.send("/report")
        self.assertIn(f"№{wf.number}", self.api.sent[-1])
        self.assertEqual(self.errors, [])

    def test_money_message_goes_to_treasurer_not_chat(self):
        from apps.ai_agents.models import PendingAction
        from apps.finance.models import FinancialRecord

        Project.objects.create(name="Zavod KPI", created_by=self.user)
        self.link(self.user)
        data = {"scope": "project", "direction": "out", "amount": 50, "currency": "USD", "project": "",
                "counterparty": "Usta", "project_category": "Оплата исполнителю", "office_category": "other",
                "method": "transfer", "date": "", "period": "once", "note": ""}
        with mock.patch("apps.ai_agents.orchestrator.ask_json", return_value=data), \
             mock.patch("apps.ai_agents.services.answer_telegram") as chat:
            self.send("Ustaga 50 dollar o'tkazdim")
            self.send("Zavod KPI")
        chat.assert_not_called()
        self.assertIn("«Usta»", self.api.sent[-1])  # «Люди»da yo'q — jimgina yozmaydi, so'raydi
        pending = PendingAction.objects.get()
        self.press(f"ag:pp:{pending.pk}:x")
        self.assertIn("Kaznachey", self.api.sent[-1])
        self.assertFalse(FinancialRecord.objects.exists())
        self.press(f"ag:ok:{pending.pk}")
        self.assertEqual(FinancialRecord.objects.get().amount, 50)
        self.assertIn("Zavod KPI", self.api.sent[-1])
        self.assertEqual(self.errors, [])

    def test_conversation_survives_restart_and_is_shared_with_file_agent(self):
        from apps.documents.models import Document, DocumentVersion
        from apps.worker.models import WorkerJob

        project = Project.objects.create(name="Zavod", created_by=self.user)
        document = Document.objects.create(name="Planka", project=project, file="test.dwg", uploaded_by=self.user)
        DocumentVersion.objects.create(document=document, version_number=document.version, file=document.file.name,
                                       uploaded_by=self.user)
        self.link(self.user)
        with mock.patch("apps.ai_agents.services.is_configured", return_value=True), \
             mock.patch("apps.ai_agents.services.ask_ai", return_value="Zavod loyihasida Planka nomli chizma bor."):
            self.send("Zavod loyihasida qaysi chizmalar bor?")
        self.assertEqual(self.errors, [])
        async_to_sync(self.app.shutdown)()
        self._start_bot()

        extracted = {"project": "Zavod", "object": "", "discipline": "", "file": "Planka", "target_lang": ""}
        with mock.patch("apps.ai_agents.orchestrator.ask_json", return_value=extracted) as parse, \
             mock.patch("apps.ai_agents.services.answer_telegram") as chat:
            self.send("O‘sha chizmani tarjima qil")
            self.assertIn("Qaysi tilga", self.api.sent[-1])
            self.send("Rus tiliga")
        self.assertEqual(parse.call_count, 1)
        self.assertIn("assistant: Zavod loyihasida Planka nomli chizma bor.", parse.call_args.args[1])
        chat.assert_not_called()
        self.assertEqual(self.errors, [])
        self.assertEqual(WorkerJob.objects.get().params["target_lang"], "ru")

        with mock.patch("apps.ai_agents.services.is_configured", return_value=True), \
             mock.patch("apps.ai_agents.services.ask_ai", return_value="Navbatda.") as model:
            self.send("U navbatdami?")
        self.assertIn("user: Rus tiliga", model.call_args.args[1])
        self.assertIn("Zavod loyihasida qaysi chizmalar bor?", model.call_args.args[1])
        self.assertEqual(self.errors, [])

    def test_relink_does_not_share_previous_accounts_conversation(self):
        other = User.objects.create_user(email="o@example.com", password="x", full_name="Other")
        self.link(self.user)
        with mock.patch("apps.ai_agents.services.is_configured", return_value=True), \
             mock.patch("apps.ai_agents.services.ask_ai", return_value="Javob") as model:
            self.send("Maxsus matn 782")
            self.link(other)
            self.send("Oxirgi gap nima edi?")
        self.assertNotIn("Maxsus matn 782", model.call_args.args[1])
        self.assertEqual(self.errors, [])

    def test_control_screens_and_commands(self):
        self.link(self.user)
        before = len(self.api.sent)
        for command in ("/tasks", "/load", "/review", "/finance", "/zavxoz", "/jobs", "/journal", "/kpi"):
            self.send(command)
        self.assertGreaterEqual(len(self.api.sent) - before, 8)
        self.send(T["menu.load"]["ru"])
        self.assertIn("Qaror kutmoqda", self.api.sent[-1] + self.api.sent[-2])
        self.press("ct:review")
        self.assertEqual(self.errors, [])

    def test_coordinator_web_bot_voice_and_execution(self):
        import uuid
        from apps.ai_agents.models import AgentAssignment
        from django.urls import reverse

        self.link(self.user)
        self.send("/coordinator KPI\nXodimlar yuklamasi")
        self.assertFalse(self.errors)
        self.assertEqual(AgentAssignment.objects.count(), 2)
        self.client.force_login(self.user)
        self.client.post(reverse("ai_agents:coordinator"), {"batch": uuid.uuid4(), "mode": "assign",
                                                            "brief": "kpi!\nXODIMLAR  yuklamasi."})
        self.assertEqual(AgentAssignment.objects.count(), 2)
        self.send("/coordinator")
        self.assertIn("Xodimlar yuklamasi", self.api.sent[-1])
        item = AgentAssignment.objects.get(agent="kpi")
        self.press(f"co:run:{item.pk}:kpi")
        item.refresh_from_db()
        self.assertTrue(item.finished_at)
        self.press(f"co:run:{item.pk}:kpi")
        self.assertIn("yangilang", self.api.sent[-1])
        with mock.patch("apps.ai_agents.services.stt_provider", return_value="openai"), \
                mock.patch("apps.ai_agents.services.transcribe", return_value="Koordinator, KPI va ofis xarajatlari"):
            self.send(voice={"file_id": "V", "file_unique_id": "U", "duration": 3, "mime_type": "audio/ogg"})
        self.assertFalse(self.errors)
        self.assertEqual(AgentAssignment.objects.count(), 4)

    def test_coordinator_file_selection_rechecks_version_and_avoids_replay(self):
        from apps.ai_agents.models import AgentAssignment
        from apps.documents.models import Document, DocumentVersion
        from apps.worker.models import WorkerJob

        self.link(self.user)
        project = Project.objects.create(name="Demo", created_by=self.user)
        doc = Document.objects.create(project=project, uploaded_by=self.user, name="Plan", file="plan.docx")
        old = DocumentVersion.objects.create(document=doc, file="plan.docx", uploaded_by=self.user,
                                              version_number="1", revision=1)
        self.send("/coordinator Word faylini PDFga o‘tkaz")
        self.assertFalse(self.errors)
        self.assertIn("faylni tanlang", self.api.sent[-1])
        card = AgentAssignment.objects.get()
        new = DocumentVersion.objects.create(document=doc, file="plan.docx", uploaded_by=self.user,
                                              version_number="2", revision=2)
        self.press(f"co:p:{card.pk}:{old.pk.hex}")
        self.assertFalse(WorkerJob.objects.exists())
        self.press(f"co:p:{card.pk}:{new.pk.hex}")
        self.press(f"co:p:{card.pk}:{new.pk.hex}")
        self.send("/coordinator Word faylini PDFga o‘tkaz")
        self.assertFalse(self.errors)
        self.assertEqual(WorkerJob.objects.get().version_id, new.pk)
        self.assertEqual(AgentAssignment.objects.count(), 1)

    def test_coordinator_automatic_mixed_request_read_only(self):
        from pathlib import Path
        from apps.ai_agents.models import AgentAssignment
        from apps.worker.models import WorkerJob

        self.link(self.user)
        self.send((Path(__file__).parents[1] / "ai_agents" / "example_uz.txt").read_text(encoding="utf-8"))
        self.assertFalse(self.errors)
        output = "\n".join(self.api.sent)
        self.assertIn("7 300 000", output)
        self.assertIn("1 340 000", output)
        self.assertIn("Tasdiq kutilmoqda", output)
        self.assertFalse(AgentAssignment.objects.exists())
        self.assertFalse(WorkerJob.objects.exists())

    def test_coordinator_clarification_and_permissions(self):
        from apps.ai_agents.models import AgentAssignment

        self.send("/coordinator KPI")
        self.assertFalse(AgentAssignment.objects.exists())
        self.link(self.user)
        self.send("/coordinator Aniqlab ber")
        item = AgentAssignment.objects.get()
        self.press(f"co:set:{item.pk}:dispatcher")
        self.press(f"co:set:{item.pk}:kpi")
        item.refresh_from_db()
        self.assertEqual(item.agent, "dispatcher")
        other = User.objects.create_user(email="other-boss@test.org", role="manager")
        self.link(other)
        self.press(f"co:run:{item.pk}:dispatcher")
        item.refresh_from_db()
        self.assertIsNone(item.finished_at)
        self.assertFalse(self.errors)

    def test_voice_goes_through_the_same_agents(self):
        from apps.ai_agents.models import SupplyRequest

        self.link(self.user)
        data = {"items": "5 stul", "category": "furniture", "amount": 0, "currency": "UZS", "period": "once"}
        voice = {"voice": {"file_id": "V", "file_unique_id": "U", "duration": 3, "mime_type": "audio/ogg"}}
        with mock.patch("apps.ai_agents.services.stt_provider", return_value=None):
            self.send(**voice)
        self.assertIn("🎤", self.api.sent[-1])
        with mock.patch("apps.ai_agents.services.stt_provider", return_value="openai"),              mock.patch("apps.ai_agents.services.transcribe", return_value="Ofisga 5 ta stul kerak"),              mock.patch("apps.ai_agents.supply.ask_json", return_value=data):
            self.send(**voice)
        self.assertIn("Ofisga 5 ta stul kerak", self.api.sent[-2])  # nima eshitilgani ko'rsatiladi
        req = SupplyRequest.objects.get()
        # Rahbarning o'zi so'radi — darhol qaror tugmalari; summa so'raladi, keyin moliyaga yoziladi
        self.press(f"zr:ok:{req.number}")
        self.send("1 200 000")
        req.refresh_from_db()
        self.assertEqual((req.status, req.amount), ("approved", 1200000))
        self.send("/journal")
        self.assertIn("Заявка", self.api.sent[-1])
        self.assertEqual(self.errors, [])

    def test_task_tool_requires_telegram_confirmation(self):
        from apps.ai_agents.models import PendingAction
        from apps.tasks.models import Task

        Project.objects.create(name="Zavod", created_by=self.user)
        self.link(self.user)

        def model(system, prompt, **kwargs):
            create = next(tool for tool in kwargs["tools"] if tool.__name__ == "create_task")
            create("Zavod", "AR 1", self.user.full_name)
            return "model output"

        with mock.patch("apps.ai_agents.services.is_configured", return_value=True), \
                mock.patch("apps.ai_agents.services.ask_ai", side_effect=model):
            self.send("Zavod loyihasi uchun AR vazifasini och")
        self.assertIn("Vazifa yaratilsinmi?", self.api.sent[-1])
        self.assertFalse(Task.objects.exists())
        button = f"ag:ok:{PendingAction.objects.get().pk}"
        self.press(button)
        self.press(button)
        self.assertEqual(Task.objects.get().assignee, self.user)
        self.assertEqual(self.errors, [])

    def test_linking_second_account_unlinks_the_first(self):
        other = User.objects.create_user(email="o@example.com", password="x", full_name="Other")
        self.link(self.user)
        self.link(other)
        self.assertEqual(
            list(User.objects.filter(telegram_chat_id=str(CHAT)).values_list("email", flat=True)),
            ["o@example.com"],
        )

    def _upload_target(self):
        from apps.accounts.models import Discipline
        from apps.projects.models import SubObject, SubObjectDiscipline

        project = Project.objects.create(name="Bino <A>", created_by=self.user)
        obj = SubObject.objects.create(project=project, name="Blok <1>")
        ar, _ = Discipline.objects.get_or_create(code="AR", defaults={"name": "Arxitektura"})
        SubObjectDiscipline.objects.create(sub_object=obj, discipline=ar, weight=100)
        return project, obj, ar

    def _send_file(self, name="smeta.pdf", caption="Smeta <v2> & B"):
        self.send(document={"file_id": "F", "file_unique_id": "U", "file_name": name}, caption=caption)
        return self.update_id  # message_id — tugmalardagi fayl belgisi

    def test_upload_requires_project_object_and_discipline(self):
        from apps.pult.models import CipherRule

        project, obj, ar = self._upload_target()
        CipherRule.objects.create(project=project, prefix="GTP", client="MIM", code="D125")
        self.link(self.user)
        n = self._send_file()
        self.press(f"tgdoc:{n}:d:{ar.pk}")  # qadamni o'tkazib yuborib bo'lmaydi
        self.press(f"tgdoc:{n}:p:{project.pk}")
        self.assertIn("Qaysi obyektga", self.api.sent[-1])
        self.press(f"tgdoc:{n}:o:{obj.pk}")
        self.assertIn("Qaysi intizom", self.api.sent[-1])
        self.assertFalse(project.documents.exists())
        self.press(f"tgdoc:{n}:d:{ar.pk}")
        self.assertEqual(self.errors, [])
        saved, returned = self.api.sent[-2:]
        self.assertIn("Smeta &lt;v2&gt; &amp; B", saved)
        self.assertIn("Reviziya 1", saved)
        self.assertEqual(returned, "")  # sendDocument: tayyor fayl qaytdi
        document = project.documents.get()
        self.assertEqual((document.name, document.section.sub_object, document.section.discipline),
                         ("Smeta <v2> & B", obj, ar))
        self.assertEqual(document.original_name, f"GTP_MIM_D125_ZZ01_AR_001 AR {ar.name}.pdf")
        self.press(f"tgdoc:{n}:d:{ar.pk}")  # ikkinchi bosish dublikat yaratmaydi
        self.assertEqual(project.documents.count(), 1)

        n = self._send_file(caption="Tuzatilgan")
        for step, value in (("p", project.pk), ("o", obj.pk), ("d", ar.pk)):
            self.press(f"tgdoc:{n}:{step}:{value}")
        self.assertIn("yangi reviziyasimi", self.api.sent[-1])
        self.press(f"tgdoc:{n}:r:{document.pk}")
        self.assertIn("Reviziya 2", self.api.sent[-2])
        self.assertEqual(project.documents.get().versions.count(), 2)
        self.assertEqual(self.errors, [])

    def test_buttons_of_two_files_do_not_mix(self):
        project, obj, ar = self._upload_target()
        self.link(self.user)
        first, second = self._send_file("a.pdf", "A"), self._send_file("b.pdf", "B")
        for n in (first, second):
            self.press(f"tgdoc:{n}:p:{project.pk}")
            self.press(f"tgdoc:{n}:o:{obj.pk}")
        self.press(f"tgdoc:{first}:d:{ar.pk}")
        self.assertEqual(project.documents.get().original_name, "a.pdf")  # shifr qoidasi yo'q — nom o'zgarmaydi
        self.assertIn("shifr qoidasi", self.api.sent[-2])
        self.assertEqual(self.errors, [])

    def test_project_without_objects_does_not_accept_files(self):
        project = Project.objects.create(name="Bo'sh", created_by=self.user)
        self.link(self.user)
        n = self._send_file()
        self.press(f"tgdoc:{n}:p:{project.pk}")
        self.assertIn("obyekt yo'q", self.api.sent[-1])
        self.assertFalse(project.documents.exists())
        self.assertEqual(self.errors, [])

    def test_disallowed_file_type_is_rejected_before_choosing_project(self):
        Project.objects.create(name="P", created_by=self.user)
        self.link(self.user)
        self.send(document={"file_id": "F", "file_unique_id": "U", "file_name": "x.html"},
                  caption="x")
        self.assertIn("pdf", self.api.sent[-1])
        self.assertNotIn("Qaysi loyihaga", self.api.sent[-1])


class NotificationTextTests(TestCase):
    def test_telegram_notification_is_html_escaped(self):
        from apps.notifications.tasks import send_notification_telegram

        user = User.objects.create_user(email="n@example.com", password="x", full_name="N",
                                        telegram_chat_id="1")
        with mock.patch("apps.telegram_bot.services.send_message") as send:
            send_notification_telegram(str(user.pk), "Vazifa <1>", "A & B")
        self.assertEqual(send.call_args.args[1], "<b>Vazifa &lt;1&gt;</b>\nA &amp; B")

    def test_every_bot_text_has_all_languages_with_same_placeholders(self):
        for key, entry in T.items():
            fields = {lang: set(re.findall(r"{(\w+)}", entry[lang])) for lang in LANGS}
            self.assertEqual(len(set(map(frozenset, fields.values()))), 1, key)
