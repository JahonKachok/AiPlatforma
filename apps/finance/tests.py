from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import User
from apps.projects.models import Project, ProjectMember

from .models import Account, EmployeeContract, FinanceSettings, FinancialRecord


class FinanceRecordPermissionTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(email="admin@example.com", password="pw12345!", full_name="Admin", role=User.Role.ADMIN)
        self.designer = User.objects.create_user(email="designer@example.com", password="pw12345!", full_name="Designer", role=User.Role.DESIGNER)
        self.project = Project.objects.create(name="P1", created_by=self.admin)
        ProjectMember.objects.create(project=self.project, user=self.designer, can_edit=False)

    def test_non_editing_member_cannot_add_record(self):
        self.client.force_login(self.designer)
        response = self.client.post(reverse("finance:add_record", args=[self.project.pk]), {
            "type": "income", "amount": 100, "date": "2026-01-01", "status": "pending",
        })
        self.assertEqual(response.status_code, 403)
        self.assertEqual(FinancialRecord.objects.count(), 0)

    def test_admin_can_add_record(self):
        self.client.force_login(self.admin)
        response = self.client.post(reverse("finance:add_record", args=[self.project.pk]), {
            "type": "income", "amount": 100, "currency": "UZS", "date": "2026-01-01", "status": "pending",
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(FinancialRecord.objects.count(), 1)

    def test_add_income_button_creates_an_income_record(self):
        # The project finance tab's "+ Добавить доход" button submits the shared
        # record form with a button-supplied type=income instead of a visible dropdown.
        self.client.force_login(self.admin)
        response = self.client.post(reverse("finance:add_record", args=[self.project.pk]), {
            "type": "income", "amount": 250, "currency": "UZS", "date": "2026-01-01", "status": "confirmed",
        })
        self.assertEqual(response.status_code, 302)
        record = FinancialRecord.objects.get()
        self.assertEqual(record.type, "income")

    def test_add_expense_button_creates_an_expense_record(self):
        self.client.force_login(self.admin)
        response = self.client.post(reverse("finance:add_record", args=[self.project.pk]), {
            "type": "expense", "amount": 150, "currency": "UZS", "date": "2026-01-01", "status": "confirmed",
        })
        self.assertEqual(response.status_code, 302)
        record = FinancialRecord.objects.get()
        self.assertEqual(record.type, "expense")


class FinanceVisibilityTests(TestCase):
    """Moliya ma'lumotlari faqat moliya rollariga; qolganlar o'z maoshini ko'radi."""

    def setUp(self):
        self.admin = User.objects.create_user(email="fvadmin@example.com", password="pw12345!", full_name="Admin", role=User.Role.ADMIN)
        self.designer = User.objects.create_user(email="fvdesigner@example.com", password="pw12345!", full_name="Designer", role=User.Role.DESIGNER)
        self.colleague = User.objects.create_user(email="fvcolleague@example.com", password="pw12345!", full_name="Colleague", role=User.Role.DESIGNER)
        self.project = Project.objects.create(name="FV", created_by=self.admin)
        ProjectMember.objects.create(project=self.project, user=self.designer, can_edit=True)
        self.own = EmployeeContract.objects.create(user=self.designer, project=self.project, amount=1000)
        self.theirs = EmployeeContract.objects.create(user=self.colleague, project=self.project, amount=9999)

    def test_member_sees_only_their_own_salary(self):
        self.client.force_login(self.designer)
        response = self.client.get(reverse("finance:home") + "?tab=cash_flow")
        self.assertTemplateUsed(response, "finance/my_salary.html")
        self.assertEqual(list(response.context["contracts"]), [self.own])

    def test_member_cannot_export_finance(self):
        self.client.force_login(self.designer)
        self.assertEqual(self.client.get(reverse("finance:cash_flow_export")).status_code, 403)
        self.assertEqual(self.client.get(reverse("reports:export", args=["employees"])).status_code, 403)
        self.assertEqual(self.client.get(reverse("reports:export", args=["finance"])).status_code, 403)

    def test_editing_member_without_finance_role_cannot_pay(self):
        self.client.force_login(self.designer)
        response = self.client.post(reverse("finance:pay_employee_contract"), {
            "employee_contract": self.own.pk, "amount": 400, "account": Account.UZS_BANK,
        })
        self.assertEqual(response.status_code, 403)

    def test_admin_still_sees_the_dashboard(self):
        self.client.force_login(self.admin)
        response = self.client.get(reverse("finance:home"))
        self.assertTemplateUsed(response, "finance/finance_home.html")


class EmployeeContractPayTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(email="admin2@example.com", password="pw12345!", full_name="Admin", role=User.Role.ADMIN)
        self.employee = User.objects.create_user(email="employee@example.com", password="pw12345!", full_name="Employee", role=User.Role.DESIGNER)
        self.project = Project.objects.create(name="P2", created_by=self.admin)
        self.contract = EmployeeContract.objects.create(user=self.employee, project=self.project, amount=1000)

    def test_selected_payroll_is_atomic_and_cannot_be_replayed(self):
        self.client.force_login(self.admin)
        other = EmployeeContract.objects.create(user=self.admin, project=self.project, amount=200)
        url = reverse("finance:payroll_batch")
        data = {"contract": [self.contract.pk, other.pk], "action": "pay", "account": Account.UZS_BANK,
                str(self.contract.pk): "1000.0", str(other.pk): "100.0"}
        self.client.post(url, data)
        self.assertFalse(FinancialRecord.objects.exists())
        data[str(other.pk)] = "200.0"
        self.client.post(url, data)
        self.client.post(url, data)
        self.assertEqual(FinancialRecord.objects.count(), 2)
        self.contract.refresh_from_db()
        self.assertEqual(self.contract.balance, 0)

    def test_salary_edit_respects_paid_amount(self):
        self.client.force_login(self.admin)
        self.contract.paid = 300
        self.contract.save()
        for amount, expected in [(200, 1000), (800, 800)]:
            self.client.post(reverse("finance:payroll_batch"), {
                "contract": self.contract.pk, "action": "edit", "amount": amount})
            self.contract.refresh_from_db()
            self.assertEqual(self.contract.amount, expected)

    def test_paying_salary_reduces_balance_and_logs_a_transaction(self):
        self.client.force_login(self.admin)
        response = self.client.post(reverse("finance:pay_employee_contract"), {
            "employee_contract": self.contract.pk, "amount": 400, "account": Account.UZS_BANK,
        })
        self.assertEqual(response.status_code, 302)
        self.contract.refresh_from_db()
        self.assertEqual(self.contract.paid, 400)
        self.assertEqual(self.contract.balance, 600)
        self.assertEqual(FinancialRecord.objects.filter(project=self.project).count(), 1)

    def test_cannot_pay_more_than_the_remaining_balance(self):
        self.client.force_login(self.admin)
        response = self.client.post(reverse("finance:pay_employee_contract"), {
            "employee_contract": self.contract.pk, "amount": 5000, "account": Account.UZS_BANK,
        })
        self.assertEqual(response.status_code, 302)
        self.contract.refresh_from_db()
        self.assertEqual(self.contract.paid, 0)
        self.assertEqual(FinancialRecord.objects.filter(project=self.project).count(), 0)

    def test_usd_payment_is_converted_into_the_contract_currency(self):
        """A USD payout must move a UZS balance by the converted amount, not by
        the raw figure typed in."""
        settings_obj = FinanceSettings.get_solo()
        settings_obj.usd_rate = 12700
        settings_obj.save()
        contract = EmployeeContract.objects.create(
            user=self.employee, project=self.project, amount=25_000_000, currency="UZS",
        )
        self.client.force_login(self.admin)
        self.client.post(reverse("finance:pay_employee_contract"), {
            "employee_contract": contract.pk, "amount": 1000,
            "payment_currency": "USD", "account": Account.USD_CASH,
        })
        contract.refresh_from_db()
        self.assertEqual(contract.paid, 12_700_000)
        self.assertEqual(contract.balance, 12_300_000)

        record = FinancialRecord.objects.filter(project=self.project).latest("created_at")
        self.assertEqual(record.amount, 1000)          # stored as entered
        self.assertEqual(record.currency, "USD")
        self.assertEqual(record.exchange_rate, 12700)  # rate kept for audit

    def test_usd_overpayment_is_refused_after_conversion(self):
        settings_obj = FinanceSettings.get_solo()
        settings_obj.usd_rate = 12700
        settings_obj.save()
        contract = EmployeeContract.objects.create(
            user=self.employee, project=self.project, amount=25_000_000, currency="UZS",
        )
        self.client.force_login(self.admin)
        # 3000 USD = 38 100 000 UZS, over the 25 000 000 balance.
        self.client.post(reverse("finance:pay_employee_contract"), {
            "employee_contract": contract.pk, "amount": 3000,
            "payment_currency": "USD", "account": Account.USD_CASH,
        })
        contract.refresh_from_db()
        self.assertEqual(contract.paid, 0)

    def test_currency_must_match_the_account(self):
        contract = EmployeeContract.objects.create(
            user=self.employee, project=self.project, amount=25_000_000, currency="UZS",
        )
        self.client.force_login(self.admin)
        self.client.post(reverse("finance:pay_employee_contract"), {
            "employee_contract": contract.pk, "amount": 100,
            "payment_currency": "USD", "account": Account.UZS_BANK,
        })
        contract.refresh_from_db()
        self.assertEqual(contract.paid, 0)

    def test_uzs_payment_stores_no_exchange_rate(self):
        """Same-currency payouts stay exactly as they were before the picker."""
        self.client.force_login(self.admin)
        self.client.post(reverse("finance:pay_employee_contract"), {
            "employee_contract": self.contract.pk, "amount": 400,
            "payment_currency": "UZS", "account": Account.UZS_BANK,
        })
        self.contract.refresh_from_db()
        self.assertEqual(self.contract.paid, 400)
        record = FinancialRecord.objects.filter(project=self.project).latest("created_at")
        self.assertIsNone(record.exchange_rate)


class ExchangeRateTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(email="admin3@example.com", password="pw12345!", full_name="Admin", role=User.Role.ADMIN)
        self.designer = User.objects.create_user(email="designer3@example.com", password="pw12345!", full_name="Designer", role=User.Role.DESIGNER)

    @patch("apps.finance.views.fetch_usd_rate", return_value=12345.67)
    def test_admin_can_refresh_rate_from_cbu(self, mock_fetch):
        self.client.force_login(self.admin)
        response = self.client.post(reverse("finance:update_rate"))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(FinanceSettings.get_solo().usd_rate, 12345.67)

    @patch("apps.finance.views.fetch_usd_rate", return_value=None)
    def test_rate_unchanged_when_cbu_is_unreachable(self, mock_fetch):
        FinanceSettings.objects.create(pk=1, usd_rate=11111)
        self.client.force_login(self.admin)
        response = self.client.post(reverse("finance:update_rate"))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(FinanceSettings.get_solo().usd_rate, 11111)

    def test_non_finance_role_cannot_refresh_rate(self):
        self.client.force_login(self.designer)
        response = self.client.post(reverse("finance:update_rate"))
        self.assertEqual(response.status_code, 403)

    @patch("apps.finance.views.fetch_usd_rate_poytaxtbank", return_value=12345.67)
    def test_admin_can_refresh_rate_from_poytaxtbank(self, mock_fetch):
        self.client.force_login(self.admin)
        response = self.client.post(reverse("finance:update_rate_poytaxtbank"))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(FinanceSettings.get_solo().usd_rate, 12345.67)

    @patch("apps.finance.views.fetch_usd_rate_poytaxtbank", return_value=None)
    def test_rate_unchanged_when_poytaxtbank_is_unreachable(self, mock_fetch):
        FinanceSettings.objects.create(pk=1, usd_rate=11111)
        self.client.force_login(self.admin)
        response = self.client.post(reverse("finance:update_rate_poytaxtbank"))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(FinanceSettings.get_solo().usd_rate, 11111)

    def test_non_finance_role_cannot_refresh_rate_from_poytaxtbank(self):
        self.client.force_login(self.designer)
        response = self.client.post(reverse("finance:update_rate_poytaxtbank"))
        self.assertEqual(response.status_code, 403)


class SalaryByDisciplineTests(TestCase):
    """16.12.2026: «Зарплаты» — shtatdagi xodimga faqat oylik va fan(lar); ГПХ договорлари bu yerda emas."""

    def setUp(self):
        from apps.accounts.models import Discipline

        self.admin = User.objects.create_user(email="sal-admin@example.com", password="pw12345!", full_name="Admin S", role=User.Role.ADMIN)
        self.employee = User.objects.create_user(email="sal-emp@example.com", password="pw12345!", full_name="Staff Emp", role=User.Role.DESIGNER)
        self.ar = Discipline.objects.create(code="АР", name="Архитектура")
        self.gp = Discipline.objects.create(code="ГП", name="Генплан")
        self.project = Project.objects.create(name="P-sal", created_by=self.admin)

    def test_assign_salary_with_two_disciplines_goes_to_internal_project(self):
        from apps.pult.models import PultSettings

        self.client.force_login(self.admin)
        response = self.client.post(reverse("finance:add_employee_contract"), {
            "user": self.employee.pk, "disciplines": [self.ar.pk, self.gp.pk], "amount": "5000000", "currency": "UZS",
        })
        self.assertEqual(response.status_code, 302)
        contract = EmployeeContract.objects.get(user=self.employee)
        self.assertEqual(contract.project_id, PultSettings.load().internal_project_id)
        self.assertEqual(sorted(d.code for d in contract.disciplines.all()), ["АР", "ГП"])

        page = self.client.get(reverse("finance:home"), {"tab": "payroll"})
        self.assertContains(page, 'title="Архитектура">АР</span>')
        self.assertContains(page, 'name="discipline"')
        filtered = self.client.get(reverse("finance:home"), {"tab": "payroll", "discipline": self.gp.pk})
        self.assertEqual(len(filtered.context["payroll_rows"]), 1)

    def test_pult_gph_contracts_are_not_in_payroll(self):
        from apps.pult.finance import create_contract

        create_contract(self.project, "Д-901", {"name": self.employee.full_name, "amount": 300, "cur": "USD", "section": "АР"})
        own = EmployeeContract.objects.create(user=self.employee, project=self.project, amount=1000)
        self.client.force_login(self.admin)
        page = self.client.get(reverse("finance:home"), {"tab": "payroll"})
        self.assertEqual([r["contract"].pk for r in page.context["payroll_rows"]], [own.pk])
        self.assertEqual(list(page.context["pay_contracts"]), [str(own.pk)])

    def test_dashboard_labels_and_project_link_to_contracts(self):
        self.client.force_login(self.admin)
        page = self.client.get(reverse("finance:home"))
        self.assertContains(page, f'{reverse("pult:section_contracts")}?project=P-sal')
