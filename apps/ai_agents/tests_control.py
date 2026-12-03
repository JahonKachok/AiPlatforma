"""ТЗ bo'yicha qo'shilgan imkoniyatlar: jurnal va otkat, Kaznachey aniqlashtirishlari,
Zavxoz zayavkalari, KPI e'loni, Sekretar tekshiruvi, Telegram boshqaruv ekranlari,
ovoz (STT) va Claude vositalari."""
from datetime import date, timedelta
from types import SimpleNamespace
from unittest import mock

from django.test import TestCase, override_settings
from django.utils import timezone

from apps.accounts.models import User
from apps.finance.models import AdministrativeExpense, FinancialRecord, RecordStatus
from apps.projects.models import Project

from . import control, journal, orchestrator, supply
from .models import AgentAction, KpiPublication, SupplyRequest

ASK = "apps.ai_agents.orchestrator.ask_json"
SEND = "apps.telegram_bot.services.send_message"


def op(**over):
    data = {
        "scope": "project", "direction": "out", "amount": 5000000, "currency": "UZS", "project": "Кислород",
        "counterparty": "Иванову", "project_category": "Оплата исполнителю", "office_category": "other",
        "method": "transfer", "date": "", "period": "once", "note": "",
    }
    data.update(over)
    return data


class Base(TestCase):
    def setUp(self):
        self.boss = User.objects.create_user(email="boss@example.com", password="x", full_name="Boss",
                                             role=User.Role.MANAGER, telegram_chat_id="100")
        self.worker = User.objects.create_user(email="w@example.com", password="x", full_name="Иванов Иван",
                                               role=User.Role.DESIGNER, telegram_chat_id="200")
        self.project = Project.objects.create(name="Кислород", created_by=self.boss)


class TreasurerTests(Base):
    def test_voice_phrase_to_operation_with_person_from_people_list_and_undo(self):
        # «Оплати Иванову 5 млн по Кислороду» -> «Иванову» ~ «Иванов Иван» (kelishik qo'shimchasi)
        with mock.patch(ASK, return_value=op()):
            reply = orchestrator.handle(self.boss, "Оплати Иванову 5 млн по Кислороду", "ru")
        self.assertIn("Иванов Иван", reply.text)
        self.assertIn("−5 000 000", reply.text)
        self.assertFalse(FinancialRecord.objects.exists())
        orchestrator.confirm(self.boss, reply.buttons[0][0][1], "ru")
        record = FinancialRecord.objects.get()
        self.assertEqual((record.type, record.amount, record.pult_info.counterparty), ("expense", 5000000, "Иванов Иван"))
        entry = AgentAction.objects.get(action="project_operation")
        self.assertEqual(entry.user, self.boss)
        # Otkat: faqat rahbar yoki muallif; yozuv bekor qilinadi (o'chirilmaydi — iz qoladi)
        self.assertEqual(journal.undo(self.worker, entry.pk), "jr.denied")
        self.assertEqual(journal.undo(self.boss, entry.pk), "jr.undone")
        record.refresh_from_db()
        self.assertEqual(record.status, RecordStatus.CANCELLED)
        self.assertEqual(journal.undo(self.boss, entry.pk), "pd.expired")

    def test_ambiguous_person_is_asked_not_guessed(self):
        User.objects.create_user(email="w2@example.com", password="x", full_name="Иванов Пётр")
        with mock.patch(ASK, return_value=op()):
            reply = orchestrator.handle(self.boss, "Оплати Иванову 5 млн по Кислороду", "ru")
        names = [row[0][0] for row in reply.buttons]
        self.assertIn("Иванов Иван", names)
        self.assertIn("Иванов Пётр", names)
        pick = next(row[0][1] for row in reply.buttons if row[0][0] == "Иванов Пётр")
        reply = orchestrator.confirm(self.boss, pick, "ru")
        self.assertIn("Иванов Пётр", reply.text)
        orchestrator.confirm(self.boss, reply.buttons[0][0][1], "ru")
        self.assertEqual(FinancialRecord.objects.get().pult_info.counterparty, "Иванов Пётр")

    def test_unknown_person_can_be_saved_as_is(self):
        with mock.patch(ASK, return_value=op(counterparty="ООО Ромашка")):
            reply = orchestrator.handle(self.boss, "Оплати Ромашке 5 млн по Кислороду", "ru")
        self.assertIn("Люди", reply.text)
        as_is = reply.buttons[0][0][1]
        self.assertTrue(as_is.endswith(":x"))
        reply = orchestrator.confirm(self.boss, as_is, "ru")
        orchestrator.confirm(self.boss, reply.buttons[0][0][1], "ru")
        self.assertEqual(FinancialRecord.objects.get().pult_info.counterparty, "ООО Ромашка")

    def test_payment_is_linked_to_open_contract(self):
        from apps.pult.finance import contract_paid
        from apps.pult.models import Contract

        contract = Contract.objects.create(code="Д-1", project=self.project, name="Иванов Иван", currency="UZS",
                                           amount=20000000)
        with mock.patch(ASK, return_value=op()):
            reply = orchestrator.handle(self.boss, "Оплати Иванову 5 млн по Кислороду", "ru")
        self.assertIn("Д-1", reply.text)
        orchestrator.confirm(self.boss, reply.buttons[0][0][1], "ru")
        self.assertEqual(contract_paid(contract), 5000000)

    def test_person_report(self):
        with mock.patch(ASK, return_value=op()):
            reply = orchestrator.handle(self.boss, "Оплати Иванову 5 млн по Кислороду", "ru")
        orchestrator.confirm(self.boss, reply.buttons[0][0][1], "ru")
        report = orchestrator.handle(self.boss, "Отчёт по Иванову", "ru")
        self.assertEqual(report.agent, "treasurer")
        self.assertIn("Иванов Иван", report.text)
        self.assertIn("5 000 000", report.text)
        self.assertIn("Кислород", report.text)
        self.assertIsNone(orchestrator.handle(self.worker, "Отчёт по Иванову", "uz"))  # xodimga — oddiy chat
        self.assertIsNone(orchestrator.handle(self.boss, "Bugungi hisobot: Иванов chizmani tugatdi", "uz"))
        self.assertEqual(orchestrator.handle(self.boss, "Иванов bo'yicha hisobot", "uz").agent, "treasurer")


class SupplyTests(Base):
    def test_employee_request_boss_approves_with_amount_and_undo(self):
        data = {"items": "5 стульев", "category": "furniture", "amount": 0, "currency": "UZS", "period": "once"}
        self.assertEqual(orchestrator.route("В офис нужно 5 стульев"), "supply")
        with mock.patch("apps.ai_agents.supply.ask_json", return_value=data),                 mock.patch(SEND, return_value=True) as send:
            reply = orchestrator.handle(self.worker, "В офис нужно 5 стульев", "ru")
        self.assertIn("№1", reply.text)
        self.assertEqual(send.call_args.args[0], "100")  # rahbarga tugmalar bilan
        approve = send.call_args.kwargs["buttons"][0][0][1]
        self.assertEqual(supply.decide(self.worker, approve, "ru").text, orchestrator.t("ag.finance_denied", "ru"))
        reply = supply.decide(self.boss, approve, "ru")
        self.assertEqual(reply.wait, {"a": "zr_amount", "n": 1})  # summa so'raladi
        self.assertFalse(AdministrativeExpense.objects.exists())
        with mock.patch(SEND, return_value=True):
            reply = supply.set_amount(self.boss, 1, "1,5 млн", "ru")
        expense = AdministrativeExpense.objects.get()
        self.assertEqual((expense.amount, expense.category), (1500000, "Мебель"))
        req = SupplyRequest.objects.get()
        self.assertEqual((req.status, req.expense), (SupplyRequest.Status.APPROVED, expense))
        entry = AgentAction.objects.get(action="office_expense")
        self.assertEqual(journal.undo(self.boss, entry.pk), "jr.undone")
        self.assertFalse(AdministrativeExpense.objects.exists())
        self.assertEqual(SupplyRequest.objects.get().status, SupplyRequest.Status.NEW)

    def test_reject_and_parse_amount(self):
        with mock.patch("apps.ai_agents.supply.ask_json", return_value=None), mock.patch(SEND, return_value=True):
            supply.request_from_text(self.worker, "Kanselyar tovarlar kerak", "uz")
            reply = supply.decide(self.boss, "zr:no:1", "uz")
        self.assertIn("rad", reply.text)
        self.assertEqual(SupplyRequest.objects.get().status, SupplyRequest.Status.REJECTED)
        self.assertEqual(supply.decide(self.boss, "zr:ok:1", "uz").text, orchestrator.t("pd.expired", "uz"))
        self.assertEqual(supply.parse_amount("300$"), (300, "USD"))
        self.assertEqual(supply.parse_amount("1 250 000"), (1250000, "UZS"))
        self.assertEqual(supply.parse_amount("yo'q"), (None, None))


class TaskJournalTests(Base):
    def test_task_created_by_agent_can_be_undone_until_started(self):
        from .agent_tools import build_telegram_tools
        from .models import PendingAction

        proposals = []
        tools = {f.__name__: f for f in build_telegram_tools(self.boss, proposals=proposals, lang="ru")}
        tools["create_task"]("Кислород", "Чертежи АР", assignee_name="Иванов", deadline="2026-12-25")
        pending = PendingAction.objects.get()
        with mock.patch(SEND, return_value=True):
            orchestrator.confirm(self.boss, f"ag:ok:{pending.pk}", "ru")
        from apps.tasks.models import Task

        task = Task.objects.get()
        entry = AgentAction.objects.get(action="task_create")
        self.assertEqual(journal.undo(self.boss, entry.pk), "jr.undone")
        self.assertFalse(Task.objects.filter(pk=task.pk).exists())


class ReworkTests(Base):
    def test_boss_sends_task_back_with_reason_from_telegram(self):
        from apps.pult import dispatcher
        from apps.pult.models import TaskWorkflow
        from apps.pult.models import WorkflowStatus as WS
        from apps.pult.services import ensure_workflow
        from apps.tasks.models import Task

        task = Task.objects.create(title="АР", project=self.project, assignee=self.worker, creator=self.boss)
        wf = ensure_workflow(task)
        from apps.pult.services import save_workflow

        wf.status, wf.start_date, wf.days = WS.REVIEW, timezone.localdate(), 5
        save_workflow(task, wf)
        wf = TaskWorkflow.objects.get(pk=wf.pk)
        buttons = dispatcher.review_buttons(wf, self.boss)
        rework = buttons[0][1][1]
        self.assertEqual(rework, f"pd:r:{wf.number}")
        self.assertEqual(dispatcher.handle_callback("200", rework).text, orchestrator.t("pd.expired", "uz"))
        reply = dispatcher.handle_callback("100", rework)
        self.assertEqual(reply.wait, {"a": "rework", "n": wf.number})
        with mock.patch(SEND, return_value=True):
            dispatcher.handle_text("100", reply.wait, "Штамп не по ГОСТ")
        wf.refresh_from_db()
        self.assertEqual((wf.status, wf.reworks), (WS.REVISION, 1))
        self.assertEqual(control.review_view(self.boss, "ru")[0].text, orchestrator.t("ctl.review_empty", "ru"))


class KpiPublicationTests(Base):
    def test_boss_approves_and_rating_goes_to_everyone(self):
        month_end = timezone.localdate().replace(day=1) - timedelta(days=1)
        rows = [{"place": 1, "user": str(self.worker.pk), "name": "Иванов Иван", "points": 2.5, "tasks": 3,
                 "cat": "A", "bonus": 0.2}]
        with mock.patch("apps.pult.dispatcher.leaderboard", return_value=rows), \
                mock.patch(SEND, return_value=True) as send:
            self.assertEqual(control.ask_kpi_approval(), 1)
            data = send.call_args.kwargs["buttons"][0][0][1]
            self.assertEqual(data, f"kp:ok:{month_end:%Y-%m}")
            self.assertEqual(control.publish_kpi(self.worker, data, "ru").text, orchestrator.t("ctl.boss_only", "ru"))
            reply = control.publish_kpi(self.boss, data, "ru")
            self.assertIn("2", reply.text)
            self.assertIn("Иванов Иван", send.call_args.args[1])
            self.assertEqual(control.publish_kpi(self.boss, data, "ru").text, orchestrator.t("pd.expired", "ru"))
            self.assertEqual(control.ask_kpi_approval(), 0)  # e'lon qilingan oy qayta so'ralmaydi
        publication = KpiPublication.objects.get()
        self.assertEqual((publication.month, publication.sent), (month_end.replace(day=1), 2))
        # Joriy (tugamagan) oyni e'lon qilib bo'lmaydi
        self.assertEqual(control.publish_kpi(self.boss, f"kp:ok:{timezone.localdate():%Y-%m}", "ru").text,
                         orchestrator.t("pd.expired", "ru"))


class SecretaryCheckTests(TestCase):
    def test_arithmetic_and_attachments_are_checked(self):
        from .secretary import build_docx, check, items_total

        data = {"kind": "offer", "title": "КП", "addressee": "АО", "signature_label": "Директор",
                "body": "Стоимость 1 300 000. См. Приложение 1 и Приложение 3.", "currency": "UZS",
                "items": [{"name": "АР", "unit": "компл", "qty": 2, "price": 500000},
                          {"name": "КЖ", "unit": "компл", "qty": 1, "price": 200000}],
                "total": 1300000, "attachments": ["Смета"]}
        self.assertEqual(items_total(data["items"]), 1200000)
        keys = [k for k, _ in check(data)]
        self.assertEqual(keys, ["ag.check_total", "ag.check_attach", "ag.check_attach_gap"])
        self.assertTrue(build_docx(data).startswith(b"PK"))
        data.update(total=1200000, body="Стоимость 1 200 000.", attachments=[])
        self.assertEqual(check(data), [])


class ControlScreenTests(Base):
    def test_screens_and_permissions(self):
        for screen in ("load", "review", "tasks", "finance", "zavxoz", "jobs", "journal", "kpi"):
            replies = control.handle_callback(self.boss, f"ct:{screen}", "ru")
            self.assertTrue(replies and replies[0].text, screen)
        self.assertEqual(control.handle_callback(self.worker, "ct:load", "ru")[0].text,
                         orchestrator.t("ctl.boss_only", "ru"))
        self.assertEqual(control.handle_callback(self.worker, "ct:finance", "ru")[0].text,
                         orchestrator.t("ag.finance_denied", "ru"))

    def test_journal_view_and_callback(self):
        entry = journal.record(self.worker, "memory", "remember", "🧠 test", {"kind": "memory", "memory": 999})
        journal.record(self.boss, "archivist", "send_files", "🗄 Кислород: 3 → Иванов")
        text, buttons = journal.journal_view(self.worker, "ru")
        self.assertIn("🧠 test", text)
        self.assertNotIn("Кислород", text)  # xodim faqat o'zinikini ko'radi
        self.assertEqual(buttons, [[("↩️ 1", f"jr:u:{entry.pk}")]])
        text, buttons = journal.handle_callback(self.worker, f"jr:u:{entry.pk}", "ru")
        self.assertEqual(buttons[0][0][1], f"jr:y:{entry.pk}")
        text, _ = journal.handle_callback(self.worker, f"jr:y:{entry.pk}", "ru")
        self.assertIn("🧠 test", text)
        self.assertEqual(journal.handle_callback(self.worker, "jr:n", "ru")[0], orchestrator.t("ag.cancelled", "ru"))
        text, _ = journal.journal_view(self.boss, "ru")
        self.assertIn("Кислород", text)


class SpeechAndToolsTests(TestCase):
    @override_settings(OPENAI_API_KEY="", GEMINI_API_KEY="", STT_PROVIDER="")
    def test_stt_provider_selection(self):
        from apps.core import runtime_config

        from . import services

        runtime_config.invalidate()
        with mock.patch.object(services, "_local_whisper_installed", return_value=False):
            self.assertIsNone(services.stt_provider())
            self.assertIsNone(services.transcribe((b"x", "audio/ogg")))
            with override_settings(OPENAI_API_KEY="k"):
                runtime_config.invalidate()
                self.assertEqual(services.stt_provider(), "openai")
                with mock.patch.object(services, "_transcribe_openai", return_value="Оплати Иванову"):
                    self.assertEqual(services.transcribe((b"x", "audio/ogg")), "Оплати Иванову")
        runtime_config.invalidate()

    def test_claude_runs_tool_loop(self):
        from . import services

        calls = []

        def find_tasks(query: str) -> str:
            """Vazifalarni qidiradi.

            query: sarlavha qismi.
            """
            calls.append(query)
            return "- АР чертежи"

        schema = services._tool_schema(find_tasks)
        self.assertEqual(schema["input_schema"]["required"], ["query"])
        self.assertEqual(schema["input_schema"]["properties"]["query"]["description"], "sarlavha qismi.")
        first = SimpleNamespace(stop_reason="tool_use", content=[
            SimpleNamespace(type="tool_use", id="t1", name="find_tasks", input={"query": "АР"})])
        second = SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text="Topildi: АР")])
        with mock.patch.object(services, "_claude_create", side_effect=[first, second]) as create:
            self.assertEqual(services.ask_claude("sys", "АР?", tools=[find_tasks]), "Topildi: АР")
        self.assertEqual(calls, ["АР"])
        result = create.call_args_list[1].kwargs["messages"][-1]["content"][0]
        self.assertEqual((result["tool_use_id"], result["content"]), ("t1", "- АР чертежи"))
        self.assertEqual(create.call_args_list[0].kwargs["tools"][0]["name"], "find_tasks")


class RouteTests(TestCase):
    def test_new_routes(self):
        cases = {
            "В офис нужно 5 стульев": "supply",
            "Ofisga kanselyar tovarlar kerak": "supply",
            "Купил 5 стульев за 2 млн": "quartermaster",
            "Подготовь КП заказчику на проектирование": "secretary",
            "Shartnoma tayyorla Aliga": "secretary",
        }
        for text, agent in cases.items():
            self.assertEqual(orchestrator.route(text), agent, text)

    def test_month_bounds(self):
        self.assertEqual(control._prev_month_end(date(2026, 12, 3)), date(2026, 11, 30))


class FakeSheets:
    """Tarmoqsiz Google Sheets: «Операции» varag'i va named range belgilari."""

    def __init__(self, headers, people=()):
        self.headers, self.rows, self.ranges = headers, [], set()
        self.people = [["ФИО"], *[[p] for p in people]]

    def get(self, url, params=None, timeout=None):
        from urllib.parse import unquote

        url = unquote(url)
        if "/values/" not in url:
            body = {"sheets": [{"properties": {"sheetId": 7, "title": "Операции"}}],
                    "namedRanges": [{"name": n} for n in self.ranges]}
        elif "'Люди'" in url:
            body = {"values": self.people}
        elif url.endswith("1:1"):
            body = {"values": [self.headers]}
        else:  # № ustuni
            col = url.rsplit("!", 1)[1].split(":")[0]
            idx = ord(col) - 65
            body = {"values": [[self.headers[idx]]] + [[r[idx]] for r in self.rows]}
        return SimpleNamespace(json=lambda: body, raise_for_status=lambda: None)

    def post(self, url, json=None, timeout=None):
        if url.endswith(":batchUpdate") and not url.endswith("values:batchUpdate"):
            for req in json["requests"]:
                if "addNamedRange" in req:
                    self.ranges.add(req["addNamedRange"]["namedRange"]["name"])
                else:
                    for row in req["appendCells"]["rows"]:
                        self.rows.append([next(iter(c["userEnteredValue"].values())) if c else ""
                                          for c in row["values"]])
        else:  # values:batchUpdate — otkat belgisi
            for item in json["data"]:
                cell = item["range"].rsplit("!", 1)[1]
                self.rows[int(cell[1:]) - 2][ord(cell[0]) - 65] = item["values"][0][0]
        return SimpleNamespace(raise_for_status=lambda: None)


@override_settings(CELERY_TASK_ALWAYS_EAGER=True)
class FinanceSheetTests(Base):
    HEADERS = ["№", "Дата", "Проект", "Кто", "Категория", "Способ", "Сумма, сум", "Сумма, $", "Примечание", "Остаток"]

    def config(self, key):
        return {"FINANCE_SHEET_ID": "book"}.get(key, "")

    def test_operation_goes_to_sheet_once_and_undo_marks_it(self):
        fake = FakeSheets(self.HEADERS, people=["Петров Пётр"])
        with mock.patch("apps.pult.sheets.get_config", side_effect=self.config), \
                mock.patch("apps.documents.drive.is_configured", return_value=True), \
                mock.patch("apps.pult.sheets._session", return_value=fake), \
                mock.patch("apps.pult.sheets._people_cache", (0.0, "", [])):
            # «Люди» varag'idagi odam ham tanilyapti
            self.assertIn("Петров Пётр", orchestrator.people_list())
            with mock.patch(ASK, return_value=op()), self.captureOnCommitCallbacks(execute=True):
                reply = orchestrator.handle(self.boss, "Оплати Иванову 5 млн по Кислороду", "ru")
                orchestrator.confirm(self.boss, reply.buttons[0][0][1], "ru")
            self.assertEqual(len(fake.rows), 1)
            row = fake.rows[0]
            self.assertEqual((row[2], row[3], row[6]), ("Кислород", "Иванов Иван", -5000000))
            self.assertEqual(row[9], "")  # formulali ustunga yozilmaydi
            from apps.pult import sheets

            number = row[0]
            self.assertEqual(sheets.append_operations([number]), 0)  # takror yozilmaydi
            entry = AgentAction.objects.get(action="project_operation")
            with self.captureOnCommitCallbacks(execute=True):
                journal.undo(self.boss, entry.pk)
            self.assertEqual(fake.rows[0][8], "ОТМЕНЕНО")

    def test_sheet_not_configured_is_noop(self):
        from apps.pult import sheets

        with mock.patch("apps.pult.sheets.get_config", return_value=""):
            self.assertFalse(sheets.is_configured())
            self.assertEqual(sheets.append_operations([1]), 0)
            self.assertEqual(sheets.people(), [])


class InventoryAndReworkRightsTests(Base):
    def test_approved_furniture_request_lands_in_inventory(self):
        from .models import InventoryItem

        data = {"items": "5 стульев", "category": "furniture", "amount": 900000, "currency": "UZS", "period": "once"}
        with mock.patch("apps.ai_agents.supply.ask_json", return_value=data), mock.patch(SEND, return_value=True):
            supply.request_from_text(self.worker, "В офис нужно 5 стульев", "ru")
            supply.decide(self.boss, "zr:ok:1", "ru")
        item = InventoryItem.objects.get()
        self.assertEqual((item.quantity, item.responsible), (5, self.worker))
        self.assertTrue(any("📦" in r.text for r in control.zavxoz_view(self.boss, "ru")))
        journal.undo(self.boss, AgentAction.objects.get(action="office_expense").pk)
        self.assertFalse(InventoryItem.objects.exists())

    def test_only_boss_sends_back_for_rework(self):
        from apps.pult.dispatcher import review_buttons
        from apps.pult.models import WorkflowStatus as WS
        from apps.pult.services import PultError, ensure_workflow, run_action, save_workflow
        from apps.tasks.models import Task

        gip = User.objects.create_user(email="gip@example.com", password="x", full_name="ГИП", role=User.Role.GIP)
        task = Task.objects.create(title="КЖ", project=self.project, assignee=self.worker, creator=gip)
        wf = ensure_workflow(task)
        wf.status, wf.start_date, wf.days = WS.REVIEW, timezone.localdate(), 5
        save_workflow(task, wf)
        self.assertEqual(len(review_buttons(wf, gip)[0]), 1)  # GIP faqat qabul qiladi
        with self.assertRaises(PultError):
            run_action(gip, wf.number, "review_back", {"why": "x"})
        with mock.patch(SEND, return_value=True):
            run_action(self.boss, wf.number, "review_back", {"why": "x"})
