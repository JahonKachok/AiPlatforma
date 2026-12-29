"""Telegram orqali boshqarish (control.py, journal.py, supply.py) va Kaznachey
aniqlashtirishlari matnlari. texts.T ga qo'shiladi (texts.py oxiriga qarang)."""

T_CONTROL = {
    # --- Pastki menyu --------------------------------------------------------
    "menu.tasks": {"uz": "📝 Vazifalarim", "ru": "📝 Мои задачи", "en": "📝 My tasks"},
    "menu.kpi": {"uz": "📈 KPI", "ru": "📈 KPI", "en": "📈 KPI"},
    "menu.load": {"uz": "📋 Yuklama", "ru": "📋 Загрузка", "en": "📋 Workload"},
    "menu.review": {"uz": "✅ Tekshiruvda", "ru": "✅ На проверке", "en": "✅ To review"},
    "menu.finance": {"uz": "💰 Moliya", "ru": "💰 Финансы", "en": "💰 Finance"},
    "menu.journal": {"uz": "🧾 Jurnal", "ru": "🧾 Журнал", "en": "🧾 Log"},
    "menu.zavxoz": {"uz": "🏢 Zavxoz", "ru": "🏢 Завхоз", "en": "🏢 Office"},
    "menu.jobs": {"uz": "🏭 Chizmalar navbati", "ru": "🏭 Очередь чертежей", "en": "🏭 Drawing queue"},

    "help": {
        "uz": "<b>Buyruqlar</b>\n"
              "/tasks — vazifalarim va kunlik foiz\n"
              "/kpi — ballarim va reyting\n"
              "/zavxoz — zayavkalar va ofis to'lovlari\n"
              "/jobs — chizmalar navbati (tarjima, PDF, ГОСТ, normokontrol)\n"
              "/journal — agentlar jurnali va orqaga qaytarish\n"
              "/agents — agentlar qanday ishlaydi, ularni o'rgatish\n"
              "/whoami, /link, /unlink, /cancel\n\n"
              "<b>Rahbar uchun</b>\n"
              "/load — xodimlar yuklamasi va trevogalar\n"
              "/review — tekshiruvdagi vazifalar (✅ qabul / 🔁 qayta ishlash)\n"
              "/finance — pul qoldig'i, oy aylanmasi, shartnomalar\n\n"
              "<b>Matn yoki 🎤 ovoz bilan</b>\n"
              "• «Sardorga Kislorod loyihasida AR chizmalarini ber, muddati 25-dekabr»\n"
              "• «Ivanovga Kislorod bo'yicha 5 mln to'la»\n"
              "• «Ivanov bo'yicha hisobot»\n"
              "• «Ofisga 5 ta stul kerak»\n"
              "• «Kislorod chizmalarini tarjima qil» / «PDF ga chiqar» / «normokontrol»\n"
              "• «Kislorod AR razdellarini Aliga ZIP qilib tashla»\n"
              "• «Zakazchikka KP tayyorla: ...»\n\n"
              "Pul va vazifalar faqat sizning tasdig'ingizdan keyin yoziladi.\n"
              "📎 Fayl yuborsangiz — hujjatlar bo'limiga saqlanadi.",
        "ru": "<b>Команды</b>\n"
              "/tasks — мои задачи и ежедневный %\n"
              "/kpi — мои баллы и рейтинг\n"
              "/zavxoz — заявки и офисные платежи\n"
              "/jobs — очередь чертежей (перевод, PDF, ГОСТ, нормоконтроль)\n"
              "/journal — журнал агентов и откат\n"
              "/agents — как работают агенты, обучение\n"
              "/whoami, /link, /unlink, /cancel\n\n"
              "<b>Для руководителя</b>\n"
              "/load — загрузка сотрудников и тревоги\n"
              "/review — задачи на проверке (✅ принять / 🔁 на доработку)\n"
              "/finance — остаток денег, оборот месяца, договоры\n\n"
              "<b>Текстом или 🎤 голосом</b>\n"
              "• «Поручи Сардору чертежи АР по Кислороду, срок 25 декабря»\n"
              "• «Оплати Иванову 5 млн по Кислороду»\n"
              "• «Отчёт по Иванову»\n"
              "• «В офис нужно 5 стульев»\n"
              "• «Переведи чертежи Кислорода» / «в PDF» / «нормоконтроль»\n"
              "• «Скинь Али разделы АР Кислорода архивом»\n"
              "• «Подготовь КП заказчику: ...»\n\n"
              "Деньги и задачи записываются только после вашего подтверждения.\n"
              "📎 Отправленный файл сохраняется в документы.",
        "en": "<b>Commands</b>\n"
              "/tasks — my tasks and daily %\n"
              "/kpi — my points and ranking\n"
              "/zavxoz — supply requests and office payments\n"
              "/jobs — drawing queue (translation, PDF, GOST, norm control)\n"
              "/journal — agent log and undo\n"
              "/agents — how the agents work, teaching them\n"
              "/whoami, /link, /unlink, /cancel\n\n"
              "<b>For the manager</b>\n"
              "/load — staff workload and alarms\n"
              "/review — tasks to review (✅ accept / 🔁 rework)\n"
              "/finance — cash, month turnover, contracts\n\n"
              "<b>By text or 🎤 voice</b>\n"
              "• \"Give Sardor the AR drawings on Kislorod, due Dec 25\"\n"
              "• \"Pay Ivanov 5 mln for Kislorod\"\n"
              "• \"Report on Ivanov\"\n"
              "• \"The office needs 5 chairs\"\n"
              "• \"Translate the Kislorod drawings\" / \"to PDF\" / \"norm control\"\n"
              "• \"Zip the Kislorod AR sections to Ali\"\n"
              "• \"Prepare a commercial offer for the client: ...\"\n\n"
              "Money and tasks are written only after you confirm.\n"
              "📎 A file you send is saved to documents.",
    },

    # --- Umumiy -----------------------------------------------------------------
    "ctl.boss_only": {"uz": "Bu bo'lim faqat rahbar uchun.", "ru": "Этот раздел только для руководителя.",
                      "en": "This section is for the manager only."},
    "ctl.btn_review": {"uz": "✅ Tekshiruvda", "ru": "✅ На проверке", "en": "✅ To review"},
    "ctl.btn_kpi": {"uz": "📈 Oy KPI", "ru": "📈 KPI месяца", "en": "📈 Month KPI"},
    "ctl.btn_zavxoz": {"uz": "🏢 Zavxoz", "ru": "🏢 Завхоз", "en": "🏢 Office"},
    "ctl.btn_journal": {"uz": "🧾 Jurnal", "ru": "🧾 Журнал", "en": "🧾 Log"},

    # --- Yuklama / tekshiruv / vazifalar ------------------------------------------
    "ctl.load_head": {
        "uz": "📋 <b>Yuklama</b>: {people} xodim, {tasks} faol vazifa. Qaror kutmoqda: {waiting}",
        "ru": "📋 <b>Загрузка</b>: {people} сотр., {tasks} активных задач. Ждут решения: {waiting}",
        "en": "📋 <b>Workload</b>: {people} people, {tasks} active tasks. Awaiting decision: {waiting}",
    },
    "ctl.load_empty": {"uz": "Faol vazifalar yo'q. Qaror kutmoqda: {waiting}",
                       "ru": "Активных задач нет. Ждут решения: {waiting}",
                       "en": "No active tasks. Awaiting decision: {waiting}"},
    "ctl.load_legend": {
        "uz": "\n🔴 — muddatning 70% o'tdi, ish 70% emas · 🟡 — yarmi o'tdi, ish 50% emas",
        "ru": "\n🔴 — прошло 70% срока, сделано меньше 70% · 🟡 — прошла половина, сделано меньше 50%",
        "en": "\n🔴 — 70% of the term passed, under 70% done · 🟡 — half passed, under 50% done",
    },
    "ctl.review_item": {
        "uz": "№{n} «{title}»\nLoyiha: {project}\nIjrochi: {who}\nHolat: {status}",
        "ru": "№{n} «{title}»\nПроект: {project}\nИсполнитель: {who}\nСтатус: {status}",
        "en": "№{n} «{title}»\nProject: {project}\nAssignee: {who}\nStatus: {status}",
    },
    "ctl.terms": {"uz": "\nTaklif: {days} kun, {amount}", "ru": "\nПредложено: {days} дн., {amount}",
                  "en": "\nProposed: {days} days, {amount}"},
    "ctl.review_empty": {"uz": "Qaror kutayotgan vazifa yo'q.", "ru": "Задач, ждущих решения, нет.",
                         "en": "Nothing awaits your decision."},
    "ctl.task_item": {
        "uz": "№{n} «{title}» · {project}\nHolat: {status} · {pct}% · reja: {plan}",
        "ru": "№{n} «{title}» · {project}\nСтатус: {status} · {pct}% · план: {plan}",
        "en": "№{n} «{title}» · {project}\nStatus: {status} · {pct}% · plan: {plan}",
    },
    "pd.rework": {"uz": "🔁 Qayta ishlash", "ru": "🔁 На доработку", "en": "🔁 Rework"},
    "pd.ask_rework": {
        "uz": "№{n}: nima qayta ishlanishi kerak? Sababni yozing (yoki 🎤 ayting). Qayta ishlash −2 ball.",
        "ru": "№{n}: что доработать? Напишите причину (или скажите 🎤). Доработка −2 балла.",
        "en": "№{n}: what needs rework? Type the reason (or say it 🎤). Rework costs −2 points.",
    },

    # --- Moliya -------------------------------------------------------------------
    "ctl.finance": {
        "uz": "💰 Moliya\nHozir: {uzs} · {usd} (jami ≈ {total})\nShu oy: kirim {month_in} · chiqim {month_out}\n"
              "Buyurtmachilardan kutilmoqda: {expected}\nIjrochilarga qarz: {owed}\nKurs: {rate}\n\n"
              "Odam bo'yicha: «Ivanov bo'yicha hisobot»",
        "ru": "💰 Финансы\nСейчас: {uzs} · {usd} (всего ≈ {total})\nЗа месяц: приход {month_in} · расход {month_out}\n"
              "Ожидаем от заказчиков: {expected}\nДолжны исполнителям: {owed}\nКурс: {rate}\n\n"
              "По человеку: «Отчёт по Иванову»",
        "en": "💰 Finance\nNow: {uzs} · {usd} (total ≈ {total})\nThis month: in {month_in} · out {month_out}\n"
              "Expected from clients: {expected}\nOwed to contractors: {owed}\nRate: {rate}\n\n"
              "By person: \"Report on Ivanov\"",
    },
    "ag.which_project": {
        "uz": "💰 Qaysi loyiha? («{name}» aniq topilmadi)", "ru": "💰 Какой проект? («{name}» не найден однозначно)",
        "en": "💰 Which project? («{name}» is ambiguous)",
    },
    "ag.which_person": {
        "uz": "💰 «{name}» — kim? «Люди» ro'yxatida bir nechta mos keldi:",
        "ru": "💰 «{name}» — кто именно? В списке «Люди» несколько совпадений:",
        "en": "💰 «{name}» — who exactly? Several matches in «Люди»:",
    },
    "ag.person_unknown": {
        "uz": "💰 «{name}» «Люди» ro'yxatida yo'q. Shunday yozaymi?",
        "ru": "💰 «{name}» нет в списке «Люди». Записать как есть?",
        "en": "💰 «{name}» is not in «Люди». Save as is?",
    },
    "ag.person_as_is": {"uz": "✍️ «{name}» deb yozish", "ru": "✍️ Записать «{name}»", "en": "✍️ Save «{name}»"},
    "ag.contract_linked": {"uz": "Shartnoma: {code} {name}", "ru": "Договор: {code} {name}",
                           "en": "Contract: {code} {name}"},
    "ag.report_which": {"uz": "Kim bo'yicha? Aniqroq yozing:\n{names}", "ru": "По кому? Уточните:\n{names}",
                        "en": "Which person? Please specify:\n{names}"},
    "ag.report_head": {"uz": "💰 Hisobot: {name} ({n} ta operatsiya)", "ru": "💰 Отчёт: {name} ({n} опер.)",
                       "en": "💰 Report: {name} ({n} operations)"},
    "ag.report_out": {"uz": "To'langan: {money}", "ru": "Выплачено: {money}", "en": "Paid: {money}"},
    "ag.report_in": {"uz": "Olingan: {money}", "ru": "Получено: {money}", "en": "Received: {money}"},
    "ag.report_projects": {"uz": "Loyihalar bo'yicha:", "ru": "По проектам:", "en": "By project:"},
    "ag.report_last": {"uz": "Oxirgi operatsiyalar:", "ru": "Последние операции:", "en": "Latest operations:"},
    "ag.report_contract": {
        "uz": "📄 {code} · {project}: summa {total}, to'langan {paid}, qoldiq {rest} ({status})",
        "ru": "📄 {code} · {project}: сумма {total}, оплачено {paid}, остаток {rest} ({status})",
        "en": "📄 {code} · {project}: total {total}, paid {paid}, left {rest} ({status})",
    },

    # --- Sekretar tekshiruvi --------------------------------------------------------
    "ag.check_sum": {"uz": "Jadval jami (hisoblangan): {total} {cur}", "ru": "Итого по таблице (пересчитано): {total} {cur}",
                     "en": "Table total (recalculated): {total} {cur}"},
    "ag.check_total": {
        "uz": "Matndagi summa {stated}, pozitsiyalar yig'indisi {real} — matnni tekshiring.",
        "ru": "В тексте сумма {stated}, а сумма позиций {real} — проверьте текст.",
        "en": "The text says {stated} but the items add up to {real} — check the text.",
    },
    "ag.check_attach": {
        "uz": "Matnda «Приложение {refs}» gacha havola bor, lekin ilovalar soni {given}.",
        "ru": "В тексте ссылки до «Приложение {refs}», а приложений {given}.",
        "en": "The text refers up to «Приложение {refs}» but there are {given} attachments.",
    },
    "ag.check_attach_gap": {"uz": "Ilova raqamlari tushib qolgan: {nums}.", "ru": "Пропущены номера приложений: {nums}.",
                            "en": "Attachment numbers missing: {nums}."},

    # --- Zavxoz zayavkalari ---------------------------------------------------------
    "ctl.zavxoz_head": {"uz": "🏢 Navbatdagi ofis to'lovlari:", "ru": "🏢 Ближайшие офисные платежи:",
                        "en": "🏢 Upcoming office payments:"},
    "zr.card": {
        "uz": "🏢 Zayavka №{n} · {date}\nKim: {who}\nNima: {text}\nToifa: {cat}\nSumma: {money}",
        "ru": "🏢 Заявка №{n} · {date}\nОт: {who}\nЧто: {text}\nКатегория: {cat}\nСумма: {money}",
        "en": "🏢 Request №{n} · {date}\nFrom: {who}\nWhat: {text}\nCategory: {cat}\nAmount: {money}",
    },
    "zr.approve": {"uz": "✅ Tasdiqlash", "ru": "✅ Одобрить", "en": "✅ Approve"},
    "zr.reject": {"uz": "❌ Rad etish", "ru": "❌ Отклонить", "en": "❌ Reject"},
    "zr.sent": {"uz": "🏢 Zayavka №{n} rahbarga yuborildi. Qaror bo'lgach xabar beraman.",
                "ru": "🏢 Заявка №{n} отправлена руководителю. Сообщу о решении.",
                "en": "🏢 Request №{n} sent to the manager. I will tell you the decision."},
    "zr.digest": {"uz": "№{n} · Ariza soat 10:00 dagi ro‘yxatga kiritildi.",
                  "ru": "Заявка №{n} включена в сводку на 10:00.",
                  "en": "Request #{n} is queued for the 10:00 digest."},
    "zr.sent_nobody": {"uz": "🏢 Zayavka №{n} saqlandi, lekin Telegram'i ulangan rahbar yo'q.",
                       "ru": "🏢 Заявка №{n} сохранена, но нет руководителя с привязанным Telegram.",
                       "en": "🏢 Request №{n} saved, but no manager has Telegram linked."},
    "zr.ask_amount": {"uz": "Zayavka №{n}: summani yozing (masalan, «1 250 000» yoki «300$»).",
                      "ru": "Заявка №{n}: напишите сумму (например, «1 250 000» или «300$»).",
                      "en": "Request №{n}: type the amount (e.g. \"1 250 000\" or \"300$\")."},
    "zr.approved": {"uz": "✅ Zayavka №{n} tasdiqlandi, moliyaga yozildi: −{money}. Qaytarish — /journal",
                    "ru": "✅ Заявка №{n} одобрена, записана в финансы: −{money}. Откат — /journal",
                    "en": "✅ Request №{n} approved and saved to finance: −{money}. Undo — /journal"},
    "zr.approved_owner": {"uz": "✅ Zayavkangiz №{n} tasdiqlandi ({money}).", "ru": "✅ Ваша заявка №{n} одобрена ({money}).",
                          "en": "✅ Your request №{n} was approved ({money})."},
    "zr.rejected": {"uz": "Zayavka №{n} rad etildi.", "ru": "Заявка №{n} отклонена.", "en": "Request №{n} rejected."},
    "zr.rejected_owner": {"uz": "❌ Zayavkangiz №{n} rad etildi.", "ru": "❌ Ваша заявка №{n} отклонена.",
                          "en": "❌ Your request №{n} was rejected."},
    "zr.inventory": {"uz": "📦 Inventar ({n} pozitsiya):", "ru": "📦 Инвентарь ({n} поз.):", "en": "📦 Inventory ({n} items):"},
    "zr.none": {"uz": "Ochiq zayavkalar yo'q.", "ru": "Открытых заявок нет.", "en": "No open requests."},
    "zr.hint": {"uz": "Yangi zayavka: shunchaki yozing, masalan «Ofisga 5 ta stul kerak».",
                "ru": "Новая заявка: просто напишите, например «В офис нужно 5 стульев».",
                "en": "New request: just write, e.g. \"The office needs 5 chairs\"."},

    # --- Ishchi kompyuter navbati ------------------------------------------------------
    "ctl.jobs_head": {
        "uz": "🏭 Ishchi kompyuter {online} · navbatda {queued} · bajarilmoqda {running}",
        "ru": "🏭 Рабочий ПК {online} · в очереди {queued} · выполняется {running}",
        "en": "🏭 Worker PC {online} · queued {queued} · running {running}",
    },

    # --- KPI e'loni ---------------------------------------------------------------
    "ctl.kpi_month": {"uz": "📈 <b>KPI reytingi — {month}</b>", "ru": "📈 <b>Рейтинг KPI — {month}</b>",
                      "en": "📈 <b>KPI ranking — {month}</b>"},
    "ctl.kpi_publish": {"uz": "✅ Tasdiqlash va hammaga e'lon qilish", "ru": "✅ Утвердить и опубликовать всем",
                        "en": "✅ Approve and publish to all"},
    "ctl.kpi_published": {"uz": "E'lon qilingan: {date}", "ru": "Опубликован: {date}", "en": "Published: {date}"},
    "ctl.kpi_done": {"uz": "✅ Reyting tasdiqlandi va {sent} kishiga yuborildi.",
                     "ru": "✅ Рейтинг утверждён и отправлен {sent} сотрудникам.",
                     "en": "✅ Ranking approved and sent to {sent} people."},

    # --- Jurnal ---------------------------------------------------------------------
    "jr.title": {"uz": "🧾 <b>Agentlar jurnali</b> (kim · nima · qachon)", "ru": "🧾 <b>Журнал агентов</b> (кто · что · когда)",
                 "en": "🧾 <b>Agent log</b> (who · what · when)"},
    "jr.empty": {"uz": "Jurnal bo'sh.", "ru": "Журнал пуст.", "en": "The log is empty."},
    "jr.ask": {"uz": "Orqaga qaytaraymi?\n{summary}", "ru": "Откатить?\n{summary}", "en": "Undo this?\n{summary}"},
    "jr.yes": {"uz": "↩️ Ha, qaytarish", "ru": "↩️ Да, откатить", "en": "↩️ Yes, undo"},
    "jr.undone": {"uz": "↩️ Qaytarildi: {summary}", "ru": "↩️ Откачено: {summary}", "en": "↩️ Undone: {summary}"},
    "jr.denied": {"uz": "Buni faqat rahbar yoki amal egasi qaytara oladi.",
                  "ru": "Откатить может только руководитель или автор действия.",
                  "en": "Only the manager or the author can undo this."},
    "jr.not_undoable": {"uz": "Bu amalni qaytarib bo'lmaydi (faqat qayd etilgan).",
                        "ru": "Это действие нельзя откатить (только записано в журнал).",
                        "en": "This action cannot be undone (log only)."},
    "jr.task_started": {"uz": "Vazifa allaqachon ishda — saytda bekor qiling.",
                        "ru": "Задача уже в работе — отмените её на сайте.",
                        "en": "The task is already in progress — cancel it on the website."},

    # --- Ovoz ---------------------------------------------------------------------
    "voice.heard": {"uz": "🎤 «{text}»", "ru": "🎤 «{text}»", "en": "🎤 «{text}»"},
    "voice.not_heard": {"uz": "🎤 Ovozni tushuna olmadim. Qayta ayting yoki yozing.",
                        "ru": "🎤 Не разобрал голос. Повторите или напишите текстом.",
                        "en": "🎤 I could not make out the voice message. Please repeat or type it."},
    "voice.no_stt": {
        "uz": "🎤 Ovozli xabarlar uchun nutqni aniqlash sozlanmagan. Admin panel → Integratsiyalar → AI: "
              "OpenAI kaliti (Whisper) yoki Gemini kaliti. Hozircha matn bilan yozing.",
        "ru": "🎤 Распознавание речи не настроено. Админ-панель → Интеграции → AI: ключ OpenAI (Whisper) "
              "или Gemini. Пока напишите текстом.",
        "en": "🎤 Speech recognition is not configured. Admin panel → Integrations → AI: an OpenAI (Whisper) "
              "or Gemini key. Please type for now.",
    },
}

CONTROL_MENU_KEYS = ["menu.tasks", "menu.kpi", "menu.load", "menu.review", "menu.finance", "menu.journal",
                     "menu.zavxoz", "menu.jobs"]

# /agents kartalariga ТЗ bo'yicha qo'shilgan imkoniyatlar (texts.py dagi matn oxiriga qo'shiladi).
AGENT_HOW_EXTRA = {
    "agent.treasurer.how": {
        "uz": "\n<i>Yangi:</i> loyiha yoki odam noaniq bo'lsa — tugmalar bilan so'raydi («Люди» ro'yxati), ochiq "
              "shartnomaga bog'laydi; «Ivanov bo'yicha hisobot»; har yozuv /journal da, ↩️ bilan qaytariladi.",
        "ru": "\n<i>Новое:</i> если проект или человек неоднозначны — спрашивает кнопками (список «Люди»), "
              "привязывает оплату к открытому договору; «Отчёт по Иванову»; каждая запись в /journal, откат ↩️.",
        "en": "\n<i>New:</i> asks with buttons when the project or person is ambiguous («Люди» list), links the "
              "payment to an open contract; \"Report on Ivanov\"; every record is in /journal, undo with ↩️.",
    },
    "agent.quartermaster.how": {
        "uz": "\n<i>Yangi:</i> xodim «Ofisga 5 ta stul kerak» deb yozsa — zayavka rahbarga boradi, tasdiqlansa "
              "moliyaga qator yoziladi. Ro'yxat — /zavxoz.",
        "ru": "\n<i>Новое:</i> сотрудник пишет «В офис нужно 5 стульев» — заявка уходит руководителю, после "
              "одобрения появляется строка в финансах. Список — /zavxoz.",
        "en": "\n<i>New:</i> an employee writes \"The office needs 5 chairs\" — the request goes to the manager "
              "and, once approved, becomes a finance row. List — /zavxoz.",
    },
    "agent.kpi.how": {
        "uz": "\n<i>Yangi:</i> har oyning 1-kuni rahbar o'tgan oy reytingini tasdiqlaydi va u hammaga yuboriladi.",
        "ru": "\n<i>Новое:</i> 1-го числа руководитель утверждает рейтинг прошлого месяца, и он рассылается всем.",
        "en": "\n<i>New:</i> on the 1st the manager approves last month's ranking and it is sent to everyone.",
    },
    "agent.secretary.how": {
        "uz": "\n<i>Yangi:</i> КП va shartnomalar narx jadvali bilan; jami Python'da qayta hisoblanadi, "
              "matndagi summa va «Приложение» raqamlari tekshiriladi.",
        "ru": "\n<i>Новое:</i> КП и договоры с таблицей цен; итог пересчитывается программно, сверяются сумма "
              "в тексте и номера «Приложений».",
        "en": "\n<i>New:</i> commercial offers and contracts with a price table; the total is recalculated in code, "
              "the sum in the text and the «Приложение» numbers are checked.",
    },
}
