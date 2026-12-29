"""Telegram bot xabarlarining uz/ru/en tarjimalari.

Django i18n ishlatilmadi: bot alohida long-polling jarayonda ishlaydi va til
so'rov (request) emas, chat sozlamasidan (TelegramChat.language) olinadi.
"""

LANGS = ["uz", "ru", "en"]

T = {
    # --- Pastki menyu tugmalari -------------------------------------------
    "menu.profile": {"uz": "👤 Profil", "ru": "👤 Профиль", "en": "👤 Profile"},
    "menu.upload": {"uz": "📎 Hujjat yuklash", "ru": "📎 Загрузить документ", "en": "📎 Upload document"},
    "menu.settings": {"uz": "⚙️ Sozlamalar", "ru": "⚙️ Настройки", "en": "⚙️ Settings"},
    "menu.help": {"uz": "ℹ️ Yordam", "ru": "ℹ️ Помощь", "en": "ℹ️ Help"},
    "menu.report": {"uz": "📊 AI hisobot", "ru": "📊 AI-отчёт", "en": "📊 AI report"},

    # --- Asosiy buyruqlar ---------------------------------------------------
    "start": {
        "uz": "\U0001F44B Salom! Men <b>GASTEC</b> botiman — qurilishni "
              "avtomatlashtirish platformasining rasmiy yordamchisi.\n\n"
              "Nimalar qila olaman:\n"
              "🔔 Vazifalar, muddatlar va tasdiqlashlar haqida bildirishnoma yuboraman\n"
              "🤖 Loyihalar va vazifalar bo'yicha AI yordamida javob beraman — "
              "oddiy xabar yozing (🎤 ovozli xabar ham bo'ladi)\n"
              "📎 Hujjatlarni to'g'ridan-to'g'ri platformaga yuklayman\n"
              "📊 Rahbarlar uchun AI muddat-hisobotini tayyorlayman\n\n"
              "Boshlash uchun hisobingizni ulang: saytdagi profil sahifasida "
              "<b>Telegram → Ulash</b> tugmasini bosing yoki /link &lt;token&gt; "
              "yuboring. To'liq yordam — /help\n\n"
              "🌐 Interfeys tilini tanlang:",
        "ru": "\U0001F44B Здравствуйте! Я бот <b>GASTEC</b> — официальный "
              "помощник платформы автоматизации строительства.\n\n"
              "Что я умею:\n"
              "🔔 Присылаю уведомления о задачах, сроках и согласованиях\n"
              "🤖 Отвечаю на вопросы по проектам и задачам с помощью AI — "
              "просто напишите сообщение (🎤 можно и голосом)\n"
              "📎 Загружаю документы прямо на платформу\n"
              "📊 Готовлю AI-отчёт по срокам для руководителей\n\n"
              "Чтобы начать, привяжите аккаунт: в профиле на сайте нажмите "
              "<b>Telegram → Привязать</b> или отправьте /link &lt;token&gt;. "
              "Полная справка — /help\n\n"
              "🌐 Выберите язык интерфейса:",
        "en": "\U0001F44B Hello! I'm the <b>GASTEC</b> bot — the official "
              "assistant of the Construction Automation Platform.\n\n"
              "What I can do:\n"
              "🔔 Send notifications about tasks, deadlines and approvals\n"
              "🤖 Answer questions about projects and tasks with AI — "
              "just type a message (🎤 voice messages work too)\n"
              "📎 Upload documents straight to the platform\n"
              "📊 Prepare an AI deadline report for managers\n\n"
              "To get started, link your account: on your profile page press "
              "<b>Telegram → Link</b>, or send /link &lt;token&gt;. "
              "Full help — /help\n\n"
              "🌐 Choose your interface language:",
    },
    "help": {
        "uz": "/start — botni ishga tushirish\n"
              "/link &lt;token&gt; — hisobni ulash\n"
              "/unlink — hisobni uzish\n"
              "/whoami — profil ma'lumotlari\n"
              "/agents — AI agentlar qanday ishlaydi va ularni o'rgatish\n\n"
              "📎 Fayl yuborib, izohida mazmunini yozsangiz, "
              "u platformadagi hujjatlar bo'limiga saqlanadi.\n\n"
              "🤖 AI yordamchi: oddiy xabar yozing — loyihalar va vazifalar "
              "bo'yicha javob beradi. Admin/menejerlar buyruq ham bera oladi:\n"
              "• «Ofis binosi loyihasini yarat, muddati 2026-12-31»\n"
              "• «Sardorga chizmalarni tekshirish vazifasini ber»\n"
              "• «Chizmalar vazifasini yakunlanganga o'tkaz»\n"
              "• «Shartnoma degan hujjatni top»\n"
              "🎤 Ovozli xabar ham yuborsangiz bo'ladi (3 daqiqagacha).",
        "ru": "/start — запустить бота\n"
              "/link &lt;token&gt; — привязать аккаунт\n"
              "/unlink — отвязать аккаунт\n"
              "/whoami — данные профиля\n"
              "/agents — как работают AI-агенты и их обучение\n\n"
              "📎 Если вы отправите файл с описанием в подписи, "
              "он сохранится в разделе документов платформы.\n\n"
              "🤖 AI-помощник: напишите обычное сообщение — ответит по проектам "
              "и задачам. Админы/менеджеры могут давать команды:\n"
              "• «Создай проект Офисное здание со сроком 2026-12-31»\n"
              "• «Поручи Сардору проверку чертежей»\n"
              "• «Переведи задачу по чертежам в завершённые»\n"
              "• «Найди документ со словом договор»\n"
              "🎤 Можно отправлять и голосовые сообщения (до 3 минут).",
        "en": "/start — start the bot\n"
              "/link &lt;token&gt; — link account\n"
              "/unlink — unlink account\n"
              "/whoami — profile info\n"
              "/agents — how the AI agents work and how to teach them\n\n"
              "📎 When you send a file with a caption describing it, "
              "it is saved to the platform's documents section.\n\n"
              "🤖 AI assistant: just type a message — it answers about projects "
              "and tasks. Admins/managers can also give commands:\n"
              "• \"Create the Office Building project due 2026-12-31\"\n"
              "• \"Assign drawing review to Sardor\"\n"
              "• \"Mark the drawings task as completed\"\n"
              "• \"Find the contract document\"\n"
              "🎤 You can also send voice messages (up to 3 minutes).",
    },
    "not_linked": {
        "uz": "Hisobingiz hali ulanmagan. /link <token> dan foydalaning.",
        "ru": "Ваш аккаунт ещё не привязан. Используйте /link <token>.",
        "en": "Your account is not linked yet. Use /link <token>.",
    },
    "link.usage": {
        "uz": "Foydalanish: /link <token>",
        "ru": "Использование: /link <token>",
        "en": "Usage: /link <token>",
    },
    "link.success": {
        "uz": "✅ Hisobingiz muvaffaqiyatli ulandi!\n\n"
              "👤 <b>{name}</b>\n🎖 Rol: <b>{role}</b>\n📧 {email}\n\n"
              "Endi platforma bildirishnomalari (vazifalar, muddatlar, "
              "tasdiqlashlar) shu yerga keladi.",
        "ru": "✅ Аккаунт успешно привязан!\n\n"
              "👤 <b>{name}</b>\n🎖 Роль: <b>{role}</b>\n📧 {email}\n\n"
              "Теперь уведомления платформы (задачи, сроки, согласования) "
              "будут приходить сюда.",
        "en": "✅ Account linked successfully!\n\n"
              "👤 <b>{name}</b>\n🎖 Role: <b>{role}</b>\n📧 {email}\n\n"
              "Platform notifications (tasks, deadlines, approvals) "
              "will now arrive here.",
    },
    "link.invalid": {
        "uz": "Token yaroqsiz yoki muddati o'tgan.",
        "ru": "Токен недействителен или просрочен.",
        "en": "The token is invalid or expired.",
    },
    "unlinked": {
        "uz": "Hisobingiz uzildi.",
        "ru": "Аккаунт отвязан.",
        "en": "Your account has been unlinked.",
    },

    # --- Fayl yuklash -------------------------------------------------------
    "upload.hint": {
        "uz": "📎 Faylni shu chatga yuboring va izohida (caption) hujjat "
              "mazmunini yozing — u hujjat nomi sifatida saqlanadi.\n"
              "Keyin loyiha, obyekt va intizomni tanlaysiz (uchalasi majburiy).\n\n"
              "Eslatma: fayl hajmi 20 MB gacha bo'lishi kerak.",
        "ru": "📎 Отправьте файл в этот чат и в подписи (caption) опишите "
              "содержание документа — это станет его названием.\n"
              "Затем выберите проект, объект и дисциплину (все три обязательны).\n\n"
              "Примечание: размер файла — до 20 МБ.",
        "en": "📎 Send a file to this chat with a caption describing the "
              "document — the caption becomes its name.\n"
              "Then choose the project, object and discipline (all three are required).\n\n"
              "Note: file size must be under 20 MB.",
    },
    "upload.no_projects": {
        "uz": "Platformada hali loyihalar yo'q — avval loyiha yarating.",
        "ru": "На платформе пока нет проектов — сначала создайте проект.",
        "en": "There are no projects on the platform yet — create one first.",
    },
    "upload.caption_required": {
        "uz": "Fayl bilan birga izohda (caption) hujjat mazmunini yozing — "
              "u hujjat nomi sifatida saqlanadi. Faylni izoh bilan qayta yuboring.",
        "ru": "Вместе с файлом в подписи (caption) опишите содержание документа — "
              "это станет его названием. Отправьте файл ещё раз с подписью.",
        "en": "Add a caption describing the document — it becomes the document "
              "name. Please resend the file with a caption.",
    },
    "upload.too_big": {
        "uz": "Fayl 20 MB dan katta — Telegram bot orqali yuklab bo'lmaydi. "
              "Katta fayllarni sayt orqali yuklang.",
        "ru": "Файл больше 20 МБ — через Telegram-бота загрузить нельзя. "
              "Большие файлы загружайте через сайт.",
        "en": "The file is over 20 MB — it can't be uploaded via the Telegram "
              "bot. Upload large files through the website.",
    },
    "upload.bad_type": {
        "uz": "Bu turdagi faylni yuklab bo'lmaydi. Ruxsat etilgan turlar: {allowed}.",
        "ru": "Файлы такого типа загружать нельзя. Разрешённые типы: {allowed}.",
        "en": "Files of this type can't be uploaded. Allowed types: {allowed}.",
    },
    "upload.choose_project": {
        "uz": "📄 <b>{caption}</b>\nQaysi loyihaga saqlansin?",
        "ru": "📄 <b>{caption}</b>\nВ какой проект сохранить?",
        "en": "📄 <b>{caption}</b>\nWhich project should it be saved to?",
    },
    "upload.cancel": {
        "uz": "❌ Bekor qilish",
        "ru": "❌ Отмена",
        "en": "❌ Cancel",
    },
    "upload.cancelled": {
        "uz": "Bekor qilindi.",
        "ru": "Отменено.",
        "en": "Cancelled.",
    },
    "upload.expired": {
        "uz": "Bu so'rov eskirgan — faylni izoh bilan qayta yuboring.",
        "ru": "Этот запрос устарел — отправьте файл с подписью заново.",
        "en": "This request has expired — resend the file with a caption.",
    },
    "upload.downloading": {
        "uz": "⏳ Fayl yuklanmoqda...",
        "ru": "⏳ Файл загружается...",
        "en": "⏳ Downloading the file...",
    },
    "upload.download_error": {
        "uz": "Faylni Telegramdan yuklab olishda xatolik. Qayta urinib ko'ring.",
        "ru": "Ошибка при получении файла из Telegram. Попробуйте ещё раз.",
        "en": "Failed to download the file from Telegram. Please try again.",
    },
    "upload.save_error": {
        "uz": "Saqlanmadi: loyiha, obyekt, intizom yoki hisob topilmadi. Faylni qayta yuboring.",
        "ru": "Не сохранено: проект, объект, дисциплина или аккаунт не найдены. Отправьте файл ещё раз.",
        "en": "Not saved: project, object, discipline or account not found. Please resend the file.",
    },
    "upload.saved": {
        "uz": "✅ Hujjat saqlandi: <b>{name}</b>\n📁 {place}\n📄 {file}\n🔢 Reviziya {rev}\n🔗 {url}",
        "ru": "✅ Документ сохранён: <b>{name}</b>\n📁 {place}\n📄 {file}\n🔢 Ревизия {rev}\n🔗 {url}",
        "en": "✅ Document saved: <b>{name}</b>\n📁 {place}\n📄 {file}\n🔢 Revision {rev}\n🔗 {url}",
    },
    "upload.choose_object": {
        "uz": "📄 <b>{caption}</b>\n📁 {place}\nQaysi obyektga tegishli?",
        "ru": "📄 <b>{caption}</b>\n📁 {place}\nК какому объекту относится?",
        "en": "📄 <b>{caption}</b>\n📁 {place}\nWhich object does it belong to?",
    },
    "upload.choose_discipline": {
        "uz": "📄 <b>{caption}</b>\n📁 {place}\nQaysi intizom?",
        "ru": "📄 <b>{caption}</b>\n📁 {place}\nКакая дисциплина?",
        "en": "📄 <b>{caption}</b>\n📁 {place}\nWhich discipline?",
    },
    "upload.choose_revision": {
        "uz": "📄 <b>{caption}</b>\n📁 {place}\nBu yangi hujjatmi yoki mavjud hujjatning yangi reviziyasimi?",
        "ru": "📄 <b>{caption}</b>\n📁 {place}\nЭто новый документ или новая ревизия существующего?",
        "en": "📄 <b>{caption}</b>\n📁 {place}\nIs this a new document or a new revision of an existing one?",
    },
    "upload.new_document": {"uz": "➕ Yangi hujjat", "ru": "➕ Новый документ", "en": "➕ New document"},
    "upload.no_objects": {
        "uz": "«{project}» loyihasida intizom biriktirilgan obyekt yo'q. Obyekt va intizomsiz hujjat "
              "qabul qilinmaydi — avval ularni saytda loyihaga qo'shing.",
        "ru": "В проекте «{project}» нет объектов с дисциплинами. Без объекта и дисциплины документ "
              "не принимается — сначала добавьте их в проект на сайте.",
        "en": "Project «{project}» has no objects with disciplines. A document is not accepted without an "
              "object and a discipline — add them to the project on the website first.",
    },
    "upload.no_cipher": {
        "uz": "⚠️ Loyihada shifr qoidasi berilmagan, shuning uchun fayl nomi standartga keltirilmadi. "
              "GIP yoki rahbar uni Pult → «Состав проекта» bo'limida kiritsin.",
        "ru": "⚠️ Для проекта не заданы правила шифра, поэтому имя файла не приведено к стандарту. "
              "ГИП или руководитель может задать их в Пульте → «Состав проекта».",
        "en": "⚠️ The project has no cipher rule, so the file was not renamed to the standard. "
              "The GIP or a manager can set it in Pult → «Состав проекта».",
    },
    "upload.stamping": {
        "uz": "🖨 Shtampchi navbatida. Shtamp qo'yilgach, Reviziyachi tayyor faylni shu yerga qaytaradi.",
        "ru": "🖨 В очереди у Штамповщика. После штампа Ревизор вернёт готовый файл сюда.",
        "en": "🖨 Queued for the Stamper. Once stamped, the Revision agent will return the file here.",
    },
    "upload.stamping_offline": {
        "uz": "🖨 Shtampchi navbatida, lekin ishchi kompyuter hozir o'chiq — yoqilgach bajariladi.",
        "ru": "🖨 В очереди у Штамповщика, но рабочий компьютер сейчас выключен — выполнится, когда включится.",
        "en": "🖨 Queued for the Stamper, but the worker PC is offline — it runs once it is back.",
    },
    "rv.ready": {
        "uz": "🔢 Reviziyachi: «{name}» — Reviziya {rev}\n{stamp}\n📄 {file}\n🔗 {url}",
        "ru": "🔢 Ревизор: «{name}» — Ревизия {rev}\n{stamp}\n📄 {file}\n🔗 {url}",
        "en": "🔢 Revision agent: «{name}» — Revision {rev}\n{stamp}\n📄 {file}\n🔗 {url}",
    },
    "rv.stamped": {"uz": "🖨 Shtamp to'ldirildi.", "ru": "🖨 Штамп заполнен.", "en": "🖨 The title block is filled in."},
    "rv.stamp_empty": {
        "uz": "⚠️ Bo'sh shtamp maydoni topilmadi (shtamp yo'q yoki avval to'ldirilgan) — qo'lda tekshiring.",
        "ru": "⚠️ Пустых полей штампа не найдено (штампа нет или он уже заполнен) — проверьте вручную.",
        "en": "⚠️ No empty title block fields were found (no title block, or already filled in) — check it manually.",
    },
    "rv.stamp_failed": {
        "uz": "⚠️ Shtamp qo'yilmadi, fayl shtampsiz saqlandi: {error}",
        "ru": "⚠️ Штамп не поставлен, файл сохранён без штампа: {error}",
        "en": "⚠️ Stamping failed, the file is saved without a stamp: {error}",
    },

    # --- AI chat --------------------------------------------------------------
    "ai.error": {
        "uz": "Kechirasiz, javob tayyorlashda xatolik yuz berdi. "
              "Birozdan keyin qayta urinib ko'ring.",
        "ru": "Извините, при подготовке ответа произошла ошибка. "
              "Попробуйте немного позже.",
        "en": "Sorry, something went wrong while preparing a reply. "
              "Please try again shortly.",
    },
    "ai.not_linked": {
        "uz": "Hisobingiz hali ulanmagan. Saytdagi profil sahifasida "
              "Telegram → Ulash tugmasini bosing yoki /link <token> yuboring.",
        "ru": "Ваш аккаунт ещё не привязан. На странице профиля сайта нажмите "
              "Telegram → Привязать или отправьте /link <token>.",
        "en": "Your account is not linked yet. On your profile page press "
              "Telegram → Link, or send /link <token>.",
    },
    "ai.not_configured": {
        "uz": "AI yordamchi hozircha sozlanmagan.",
        "ru": "AI-помощник пока не настроен.",
        "en": "The AI assistant is not configured yet.",
    },
    "report.generating": {
        "uz": "⏳ Hisobot tayyorlanmoqda...",
        "ru": "⏳ Отчёт готовится...",
        "en": "⏳ Preparing the report...",
    },
    "report.empty": {
        "uz": "✅ Muddati o'tgan yoki yaqin muddatli ochiq vazifalar yo'q — hammasi nazoratda.",
        "ru": "✅ Просроченных или срочных открытых задач нет — всё под контролем.",
        "en": "✅ No overdue or due-soon open tasks — everything is under control.",
    },
    "report.admins_only": {
        "uz": "AI hisobot faqat admin va menejerlar uchun.",
        "ru": "AI-отчёт доступен только админам и менеджерам.",
        "en": "The AI report is for admins and managers only.",
    },
    "voice.too_long": {
        "uz": "Ovozli xabar 3 daqiqadan oshmasligi kerak. Qisqaroq qilib "
              "qayta yuboring.",
        "ru": "Голосовое сообщение не должно быть длиннее 3 минут. "
              "Отправьте покороче.",
        "en": "Voice messages must be under 3 minutes. Please send a "
              "shorter one.",
    },
    "ai.rate_limited": {
        "uz": "So'rovlar juda tez-tez yuborilmoqda. Bir necha daqiqadan "
              "keyin qayta urinib ko'ring.",
        "ru": "Слишком много запросов подряд. Попробуйте снова через "
              "несколько минут.",
        "en": "Too many requests in a short time. Please try again in a "
              "few minutes.",
    },

    # --- Sozlamalar -------------------------------------------------------------
    "settings.title": {
        "uz": "⚙️ Sozlamalar",
        "ru": "⚙️ Настройки",
        "en": "⚙️ Settings",
    },
    "settings.language_btn": {
        "uz": "🌐 Til tanlash",
        "ru": "🌐 Выбрать язык",
        "en": "🌐 Choose language",
    },
    "settings.choose_language": {
        "uz": "Tilni tanlang:",
        "ru": "Выберите язык:",
        "en": "Choose a language:",
    },
    "settings.language_saved": {
        "uz": "✅ Til o'zgartirildi: Oʻzbekcha",
        "ru": "✅ Язык изменён: Русский",
        "en": "✅ Language changed: English",
    },

    # --- Pult dispetcheri (apps/pult/dispatcher.py) -------------------------
    "pd.accept": {"uz": "✅ Qabul qilaman", "ru": "✅ Принять", "en": "✅ Accept"},
    "pd.agreed": {"uz": "✅ Soglasovano", "ru": "✅ Согласовано", "en": "✅ Approved"},
    "pd.not_agreed": {"uz": "❌ Ne soglasovano", "ru": "❌ Не согласовано", "en": "❌ Not approved"},
    "pd.at_client": {"uz": "Buyurtmachida", "ru": "У заказчика", "en": "With customer"},
    "pd.at_gip": {"uz": "GIPda", "ru": "У ГИПа", "en": "With chief project engineer"},
    "pd.approval_info": {
        "uz": "📋 Kelishuv so‘rovi №{n} · {kind}\n{title}\n\n"
              "Loyiha — {project}\nBuyurtmachi — {customer}\nObyekt — {obj}\nBo‘lim — {section}\n"
              "{flow} · {stage} · {category} · {dept}\n"
              "Vazifa beruvchi — {creator}\nIjrochi — {executor}\nTekshiruvchi — {reviewer}\n"
              "Ustuvorlik — {priority}\nYaratilgan — {created}\nBoshlanish — {start}\nMuddat — {due} ({days} kun)\n"
              "Kelishuvga yuborilgan — {since}\nBajarildi — {done}% · {hours} soat · {amount} UZS\n"
              "Qayta ishlash — {reworks} · O‘tkazib yuborilgan hisobotlar — {missed}\n"
              "Asl fayllar {source} · Oraliq fayl {intermediate}\n\n"
              "Kelishiladigan masala\n{subject}\n\nTavsif\n{description}\n\nTexnik topshiriq\n{tz}",
        "ru": "📋 Запрос на согласование №{n} · {kind}\n{title}\n\n"
              "Проект — {project}\nЗаказчик — {customer}\nОбъект — {obj}\nРаздел — {section}\n"
              "{flow} · {stage} · {category} · {dept}\n"
              "Постановщик — {creator}\nИсполнитель — {executor}\nПроверяющий — {reviewer}\n"
              "Приоритет — {priority}\nСоздана — {created}\nНачало — {start}\nСрок — {due} ({days} дн.)\n"
              "На согласовании с {since}\nВыполнено — {done}% · {hours} ч · {amount} UZS\n"
              "Доработки — {reworks} · Пропущено отчётов — {missed}\n"
              "Исходники {source} · Промежуточный файл {intermediate}\n\n"
              "Предмет согласования\n{subject}\n\nОписание\n{description}\n\nТехническое задание\n{tz}",
        "en": "📋 Approval request #{n} · {kind}\n{title}\n\n"
              "Project — {project}\nCustomer — {customer}\nObject — {obj}\nSection — {section}\n"
              "{flow} · {stage} · {category} · {dept}\n"
              "Creator — {creator}\nAssignee — {executor}\nReviewer — {reviewer}\n"
              "Priority — {priority}\nCreated — {created}\nStart — {start}\nDue — {due} ({days} days)\n"
              "Pending since {since}\nProgress — {done}% · {hours} h · {amount} UZS\n"
              "Reworks — {reworks} · Missed reports — {missed}\n"
              "Source files {source} · Intermediate file {intermediate}\n\n"
              "Requested decision\n{subject}\n\nDescription\n{description}\n\nBrief\n{tz}",
    },
    "pd.assignment": {"uz": "📋 Yangi vazifa", "ru": "📋 Вам назначена задача", "en": "📋 Task assigned"},
    "pd.morning": {"uz": "☀️ Vazifa eslatmasi", "ru": "☀️ Напоминание о задаче", "en": "☀️ Task reminder"},
    "pd.due": {"uz": "Muddat — {date}", "ru": "Срок — {date}", "en": "Due — {date}"},
    "pd.duration": {"uz": "Qabul qilgandan boshlab {days} kun", "ru": "Срок с момента принятия — {days} дн.",
                    "en": "{days} days from acceptance"},
    "pd.custom_days": {"uz": "Boshqa muddat", "ru": "Другое число дней", "en": "Other duration"},
    "pd.ask_days": {"uz": "№{n} vazifani necha kunda bajara olasiz? Tugmani tanlang yoki shu xabarga «4 kun» kabi javob yozing.",
                    "ru": "За сколько дней выполните задачу №{n}? Нажмите кнопку или ответьте на это сообщение, например «4 дня».",
                    "en": "How many days do you need for task #{n}? Choose a button or reply to this message, e.g. “4 days”."},
    "pd.enter_days": {"uz": "№{n} uchun kunlar sonini yozing. Masalan, 4 kun.",
                      "ru": "Укажите срок задачи №{n} в днях. Например, 4 дня.",
                      "en": "Enter the number of days for task #{n}, e.g. 4 days."},
    "pd.pick_task": {"uz": "Qaysi vazifa uchun? Kerakli vazifa xabariga javob bering yoki «№12 4 kun» shaklida yozing.",
                     "ru": "Для какой задачи? Ответьте на сообщение с задачей или напишите «№12 4 дня».",
                     "en": "Which task? Reply to its message or type “#12 4 days”."},
    "pd.accept_days": {"uz": "✅ Qabul ({days} kun)", "ru": "✅ Принять ({days} дн.)", "en": "✅ Accept ({days} d)"},
    "pd.own_days": {"uz": "{days} kun", "ru": "{days} дн.", "en": "{days} d"},
    "pd.decline": {"uz": "❌ Rad etish", "ru": "❌ Отказ", "en": "❌ Decline"},
    "pd.submit": {"uz": "📤 Tekshiruvga topshirish", "ru": "📤 Сдать на проверку", "en": "📤 Submit for review"},
    "pd.later": {"uz": "Keyinroq", "ru": "Позже", "en": "Later"},
    # --- Orchestrator agentlari (apps/ai_agents/orchestrator.py) ----------
    "ag.confirm": {"uz": "✅ Yozish", "ru": "✅ Записать", "en": "✅ Save"},
    "ag.cancel": {"uz": "❌ Bekor", "ru": "❌ Отмена", "en": "❌ Cancel"},
    "ag.cancelled": {"uz": "Bekor qilindi.", "ru": "Отменено.", "en": "Cancelled."},
    "ag.note_line": {"uz": "Izoh: {note}", "ru": "Примечание: {note}", "en": "Note: {note}"},
    "ag.project_summary": {
        "uz": "💰 Kaznachey: {sign}{money}\nLoyiha: {project}\nKim: {who}\nToifa: {cat}\nSana: {date}\nYozaymi?",
        "ru": "💰 Казначей: {sign}{money}\nПроект: {project}\nКто: {who}\nКатегория: {cat}\nДата: {date}\nЗаписать?",
        "en": "💰 Treasurer: {sign}{money}\nProject: {project}\nWho: {who}\nCategory: {cat}\nDate: {date}\nSave it?",
    },
    "ag.office_summary": {
        "uz": "🏢 Zavxoz: ofis xarajati {money}\nToifa: {cat}\nKim: {who}\nSana: {date}\nIzoh: {note}\nYozaymi?",
        "ru": "🏢 Завхоз: офисный расход {money}\nКатегория: {cat}\nКому: {who}\nДата: {date}\nПримечание: {note}\nЗаписать?",
        "en": "🏢 Quartermaster: office cost {money}\nCategory: {cat}\nTo: {who}\nDate: {date}\nNote: {note}\nSave it?",
    },
    "ag.project_saved": {
        "uz": "✅ Operatsiya №{n} yozildi. «{project}» balansi: {balance}",
        "ru": "✅ Операция №{n} записана. Баланс «{project}»: {balance}",
        "en": "✅ Operation #{n} saved. «{project}» balance: {balance}",
    },
    "ag.office_saved": {
        "uz": "✅ Ofis xarajati yozildi: {money} ({cat}).",
        "ru": "✅ Офисный расход записан: {money} ({cat}).",
        "en": "✅ Office cost saved: {money} ({cat}).",
    },
    "ag.project_unknown": {
        "uz": "Loyiha aniqlanmadi («{name}»). Loyiha nomini aniqroq yozing.",
        "ru": "Не понял проект («{name}»). Напишите название проекта точнее.",
        "en": "Could not find the project («{name}»). Please name it more exactly.",
    },
    "ag.finance_denied": {
        "uz": "Bu amalni faqat administrator tasdiqlashi mumkin.",
        "ru": "Это действие может подтвердить только администратор.",
        "en": "Only an administrator can confirm this action.",
    },
    "ag.not_understood": {
        "uz": "Tushuna olmadim — summani, valyutani va loyihani aniq yozing.",
        "ru": "Не понял — напишите сумму, валюту и проект точнее.",
        "en": "I did not get it — please state the amount, currency and project.",
    },
    "ag.remembered": {
        "uz": "🧠 Eslab qoldim — keyingi vazifalarda shunday qilaman.",
        "ru": "🧠 Запомнил — буду так делать в следующих задачах.",
        "en": "🧠 Noted — I will apply this from now on.",
    },
    "ag.no_files": {"uz": "Mos fayl topilmadi.", "ru": "Подходящих файлов нет.", "en": "No matching files."},
    "ag.recipient_unknown": {
        "uz": "Qabul qiluvchi aniq emas: «{name}». To‘liq ismini yozing.",
        "ru": "Не понял получателя: «{name}». Напишите полное имя.",
        "en": "Recipient is unclear: «{name}». Please enter their full name.",
    },
    "ag.recipient_no_tg": {
        "uz": "{name} Telegram'ni platformaga ulamagan.",
        "ru": "{name} не привязал Telegram к платформе.",
        "en": "{name} has not linked Telegram.",
    },
    "ag.files_sending": {
        "uz": "📦 Arxivarius: {count} ta fayl {name} ga yuborilmoqda.",
        "ru": "📦 Архивариус: {count} файл(ов) отправляются — {name}.",
        "en": "📦 Archivist: sending {count} file(s) to {name}.",
    },
    "ag.jobs_queued": {
        "uz": "🖥 {count} ta fayl ishchi kompyuter navbatiga qo'yildi — tayyor bo'lgach shu yerga yuboraman.",
        "ru": "🖥 Файлов в очереди рабочего компьютера: {count} — пришлю сюда, когда будет готово.",
        "en": "🖥 {count} file(s) queued on the worker PC — I will send them here when ready.",
    },
    "ag.jobs_queued_offline": {
        "uz": "🖥 {count} ta fayl navbatga qo'yildi, lekin ishchi kompyuter hozir o'chiq — yoqilgach bajariladi.",
        "ru": "🖥 Файлов в очереди: {count}, но рабочий компьютер сейчас выключен — выполнится, когда включится.",
        "en": "🖥 {count} file(s) queued, but the worker PC is offline — they run once it is back.",
    },
    "ag.which_lang": {
        "uz": "Qaysi tilga tarjima qilay: xitoy, rus yoki ingliz?",
        "ru": "На какой язык перевести: китайский, русский или английский?",
        "en": "Translate into which language: Chinese, Russian or English?",
    },
    "ag.letter_queued": {
        "uz": "✍️ «{title}» tayyorlandi, PDF qilinmoqda — keyin direktorga imzoga yuboraman.",
        "ru": "✍️ «{title}» подготовлено, делаю PDF — затем отправлю директору на подпись.",
        "en": "✍️ «{title}» is drafted, making the PDF — then it goes to the director for signature.",
    },
    "ag.letter_queued_offline": {
        "uz": "✍️ «{title}» tayyorlandi. PDF ishchi kompyuter yoqilgach qilinadi va direktorga imzoga ketadi.",
        "ru": "✍️ «{title}» подготовлено. PDF сделает рабочий компьютер, когда включится, и отправит директору.",
        "en": "✍️ «{title}» is drafted. The worker PC will make the PDF when it is back and send it for signature.",
    },
    "ag.sign_ok": {"uz": "✅ Imzo va muhr", "ru": "✅ Подписать и печать", "en": "✅ Sign and seal"},
    "ag.sign_no": {"uz": "❌ Rad etish", "ru": "❌ Отклонить", "en": "❌ Reject"},
    "ag.sign_ask": {"uz": "Imzoga: {name} ({who})", "ru": "На подпись: {name} ({who})", "en": "For signature: {name} ({who})"},
    "ag.sign_question": {
        "uz": "«{name}» ga imzo va muhr qo'yaymi?",
        "ru": "Поставить подпись и печать на «{name}»?",
        "en": "Put the signature and seal on «{name}»?",
    },
    "ag.sign_sent": {
        "uz": "📨 Hujjat direktorga imzoga yuborildi.",
        "ru": "📨 Документ отправлен директору на подпись.",
        "en": "📨 Sent to the director for signature.",
    },
    "ag.sign_pdf_only": {
        "uz": "Imzoga faqat PDF yuboring.",
        "ru": "На подпись отправляйте PDF.",
        "en": "Send a PDF for signature.",
    },
    "ag.no_signers": {
        "uz": "Imzo huquqi bor va Telegram'i ulangan rahbar topilmadi.",
        "ru": "Нет руководителя с правом подписи и привязанным Telegram.",
        "en": "No signer with a linked Telegram was found.",
    },
    "ag.sign_denied": {
        "uz": "Imzo va muhrni faqat administrator qo‘yadi.",
        "ru": "Подпись и печать ставит только администратор.",
        "en": "Only an administrator can sign and seal.",
    },
    "ag.sign_rejected": {"uz": "Rad etildi, muallifga xabar berildi.", "ru": "Отклонено, автору сообщено.", "en": "Rejected, the author was told."},
    "ag.no_seal": {
        "uz": "Imzo va muhr rasmlari yuklanmagan (Pult → Запросы → Подпись и печать).",
        "ru": "Не загружены подпись и печать (Пульт → Запросы → Подпись и печать).",
        "en": "Signature and seal images are not uploaded (Pult → Requests).",
    },
    "ag.no_label": {
        "uz": "PDF'da «Директор» yozuvi topilmadi (skan bo'lsa matn qatlami yo'q). Saytdagi Pult orqali qo'lda qo'ying.",
        "ru": "В PDF не найдено слово «Директор» (у скана нет текста). Поставьте вручную через Пульт на сайте.",
        "en": "No «Директор» label found in the PDF (scans have no text layer). Place it manually in the Pult.",
    },
    "ag.signed": {"uz": "✅ «{name}» imzolandi va muhrlandi.", "ru": "✅ «{name}» подписан и заверен печатью.", "en": "✅ «{name}» signed and sealed."},
    "ag.voice_needs_gemini": {
        "uz": "Ovozli xabarni tushunish uchun admin panelda Gemini kaliti kerak. Hozircha matn bilan yozing.",
        "ru": "Для голосовых сообщений нужен ключ Gemini в админ-панели. Пока напишите текстом.",
        "en": "Voice messages need a Gemini key in the admin panel. Please type for now.",
    },
    "pd.no_active": {
        "uz": "Hozir ishdagi vazifangiz yo'q.",
        "ru": "Сейчас у вас нет задач в работе.",
        "en": "You have no tasks in progress.",
    },
    "pd.choose_days": {
        "uz": "Muddat belgilanmagan — necha kunda bajarasiz? ГИП tasdiqlaydi.",
        "ru": "Срок не назван — за сколько дней сделаете? ГИП утвердит.",
        "en": "No term set — how many days do you need? The GIP will approve.",
    },
    "pd.ask_decline": {
        "uz": "№{n}: rad etish sababini yozing (ТЗ'dagi kamchilik):",
        "ru": "№{n}: напишите причину отказа (что не так в ТЗ):",
        "en": "#{n}: write why you decline (what is wrong in the brief):",
    },
    "pd.done": {"uz": "✅ №{n}: {status}", "ru": "✅ №{n}: {status}", "en": "✅ #{n}: {status}"},
    "pd.report_saved": {
        "uz": "✅ №{n}: bugungi hisobot — {pct}%",
        "ru": "✅ №{n}: отчёт за сегодня — {pct}%",
        "en": "✅ #{n}: today's report — {pct}%",
    },
    "pd.ask_mid_file": {
        "uz": "№{n} 50% ga yetdi. Oraliq faylni (isxodnik) shu chatga yuboring — u platformaga va Google Drive'ga yuklanadi.",
        "ru": "№{n} достигла 50%. Пришлите сюда промежуточный файл (исходник) — он попадёт на платформу и в Google Drive.",
        "en": "#{n} reached 50%. Send the intermediate (source) file here — it goes to the platform and Google Drive.",
    },
    "pd.attach": {"uz": "Oraliq faylni yuborish", "ru": "Приложить исходник", "en": "Attach source"},
    "pd.send_source": {"uz": "№{n} uchun oraliq faylni shu chatga yuboring.",
                       "ru": "Пришлите в этот чат исходник по задаче №{n}.",
                       "en": "Send the source file for task #{n} in this chat."},
    "pd.source_due": {"uz": "№{n} «{title}» muddatining {elapsed}% o‘tdi. Oraliq faylni biriktiring.",
                      "ru": "По задаче №{n} «{title}» прошло {elapsed}% срока. Приложите исходник.",
                      "en": "#{n} “{title}” has used {elapsed}% of its term. Please attach the source."},
    "ag.task_preview": {"uz": "Vazifa yaratilsinmi?\n{project} · {title}\nMas’ul: {person}\nMuddat: {deadline}\nUstuvorlik: {priority}\n{description}",
                        "ru": "Создать задачу?\n{project} · {title}\nИсполнитель: {person}\nСрок: {deadline}\nПриоритет: {priority}\n{description}",
                        "en": "Create task?\n{project} · {title}\nAssignee: {person}\nDue: {deadline}\nPriority: {priority}\n{description}"},
    "ag.need_reason": {"uz": "Nimani tuzatish kerakligini yozing.", "ru": "Укажите причину доработки.", "en": "Specify the reason for the revision."},
    "ag.status_preview": {"uz": "Holat o‘zgartirilsinmi?\n{project} · {title}\n{old} → {new}",
                          "ru": "Изменить статус?\n{project} · {title}\n{old} → {new}",
                          "en": "Change status?\n{project} · {title}\n{old} → {new}"},
    "ag.one_proposal": {"uz": "Avval joriy so‘rovni tasdiqlang.", "ru": "Сначала подтвердите текущий запрос.", "en": "Confirm the current request first."},
    "ag.created_task": {"uz": "№{n} vazifa yaratildi.", "ru": "Создана задача №{n}.", "en": "Created task #{n}."},
    "ag.task_too_long": {"uz": "Sarlavha yoki tavsifni qisqartiring.", "ru": "Сократите заголовок или описание.", "en": "Shorten the title or description."},
    "pd.offer_terms": {"uz": "Muddat va narxni taklif qilish", "ru": "Предложить срок и цену", "en": "Propose term and price"},
    "pd.confirm_terms": {"uz": "Taklifni tasdiqlash", "ru": "Утвердить предложение", "en": "Approve proposal"},
    "pd.accept_work": {"uz": "Ishni qabul qilish", "ru": "Принять работу", "en": "Accept work"},
    "pd.enter_terms": {"uz": "№{n} uchun kun va summani vergul bilan yozing. Masalan, 5, 1 500 000.",
                       "ru": "Для №{n} укажите дни и сумму в сумах через запятую. Например, 5, 1 500 000.",
                       "en": "For #{n} enter days and price in UZS separated by a comma. For example, 5, 1 500 000."},
    "pd.preview_terms": {"uz": "№{n} uchun {days} kun va {amount} so‘m taklif qilinsinmi?",
                         "ru": "Предложить по №{n} срок {days} дн. и цену {amount} сум?",
                         "en": "Propose {days} days and {amount} UZS for #{n}?"},
    "pd.mid_saved": {
        "uz": "📎 №{n}: oraliq fayl qabul qilindi — {name}",
        "ru": "📎 №{n}: промежуточный файл принят — {name}",
        "en": "📎 #{n}: intermediate file received — {name}",
    },
    "pd.mid_later": {
        "uz": "Mayli. Faylni keyin ham yuborishingiz mumkin — 50% dan oshgan vazifa bo'yicha bot yana so'raydi.",
        "ru": "Хорошо. Файл можно прислать позже — бот напомнит по задаче выше 50%.",
        "en": "OK. You can send the file later — the bot will remind you.",
    },
    "pd.report_ask": {
        "uz": "📊 №{n} «{title}» — bugun necha foiz bajarildi? (hozir {pct}%)",
        "ru": "📊 №{n} «{title}» — сколько процентов сделано сегодня? (сейчас {pct}%)",
        "en": "📊 #{n} «{title}» — how much is done today? (now {pct}%)",
    },
    "pd.alarm_50": {
        "uz": "🚨 TREVOGA №{n} «{title}»: muddatning {elapsed}% o'tdi, bajarilgani {pct}% (50% ga yetmagan). Muddat: {plan}.",
        "ru": "🚨 ТРЕВОГА №{n} «{title}»: прошло {elapsed}% срока, сделано {pct}% (меньше 50%). Срок: {plan}.",
        "en": "🚨 ALARM #{n} «{title}»: {elapsed}% of the term passed, {pct}% done (below 50%). Due: {plan}.",
    },
    "pd.alarm_70": {
        "uz": "🚨 TREVOGA №{n} «{title}»: muddatning {elapsed}% o'tdi, bajarilgani {pct}% (70% ga yetmagan). Muddat: {plan}.",
        "ru": "🚨 ТРЕВОГА №{n} «{title}»: прошло {elapsed}% срока, сделано {pct}% (меньше 70%). Срок: {plan}.",
        "en": "🚨 ALARM #{n} «{title}»: {elapsed}% of the term passed, {pct}% done (below 70%). Due: {plan}.",
    },
    "pd.not_linked": {
        "uz": "Telegram hisobingiz platformaga ulanmagan.",
        "ru": "Ваш Telegram не привязан к платформе.",
        "en": "Your Telegram is not linked to the platform.",
    },
    "pd.expired": {
        "uz": "Bu tugma eskirgan. Vazifani platformada oching.",
        "ru": "Кнопка устарела. Откройте задачу на платформе.",
        "en": "This button is outdated. Open the task on the platform.",
    },
    "pd.file_bad": {
        "uz": "Bu fayl turi qabul qilinmaydi yoki fayl juda katta (20 MB gacha).",
        "ru": "Такой тип файла не принимается или файл слишком большой (до 20 МБ).",
        "en": "This file type is not accepted or the file is too large (up to 20 MB).",
    },
    "pd.kpi": {
        "uz": "📈 <b>KPI — {month}</b>\nBallaringiz: <b>{points}</b> (qabul qilingan vazifalar: {tasks})\nReytingdagi o'rin: {rank} / {total}",
        "ru": "📈 <b>KPI — {month}</b>\nВаши баллы: <b>{points}</b> (принято задач: {tasks})\nМесто в рейтинге: {rank} / {total}",
        "en": "📈 <b>KPI — {month}</b>\nYour points: <b>{points}</b> (accepted tasks: {tasks})\nRank: {rank} / {total}",
    },
    "pd.kpi_rules": {
        "uz": "⚖️ <b>KPI qoidalari</b> — ballar avtomatik yoziladi va iltimos bilan o'zgartirilmaydi:\n"
              "• muddatdan oldin topshirish: {early}\n• o'z vaqtida: {ontime}\n• kechikish ({late_days} kundan ko'p): {late}\n"
              "• qayta ishlashsiz qabul: {clean}; har bir qayta ishlash: −{rework}\n"
              "• o'tkazib yuborilgan kunlik hisobot: −{missed} (vazifa uchun ko'pi bilan −{missed_max})",
        "ru": "⚖️ <b>Правила KPI</b> — баллы начисляются автоматически и по просьбам не меняются:\n"
              "• сдача раньше срока: {early}\n• вовремя: {ontime}\n• опоздание (больше {late_days} дн.): {late}\n"
              "• принято без доработок: {clean}; каждая доработка: −{rework}\n"
              "• пропуск ежедневного отчёта: −{missed} (не больше −{missed_max} за задачу)",
        "en": "⚖️ <b>KPI rules</b> — points are applied automatically and are not changed on request:\n"
              "• submitted early: {early}\n• on time: {ontime}\n• late (more than {late_days} d): {late}\n"
              "• accepted without reworks: {clean}; each rework: −{rework}\n"
              "• missed daily report: −{missed} (at most −{missed_max} per task)",
    },
    # --- Agentlar qo'llanmasi va o'z-o'zini o'rgatish (ai_agents/learning.py) -
    "menu.agents": {"uz": "🤖 Agentlar", "ru": "🤖 Агенты", "en": "🤖 Agents"},
    "ag.cancelled_teach": {
        "uz": "Bekor qilindi. Agent noto'g'ri tushungan bo'lsa — «✏️ O'rgatish»ni bosing, keyingi safar xato qilmaydi.",
        "ru": "Отменено. Если агент понял неверно — нажмите «✏️ Обучить», в следующий раз он не ошибётся.",
        "en": "Cancelled. If the agent got it wrong, press «✏️ Teach» and it will not repeat the mistake.",
    },
    "agent.overview": {
        "uz": "🤖 <b>AI agentlar qanday ishlaydi</b>\n\n"
              "1️⃣ Siz oddiy xabar yoki 🎤 ovoz yuborasiz.\n"
              "2️⃣ <b>Orchestrator</b> kalit so'zlar bo'yicha (tokensiz) kerakli agentni tanlaydi: "
              "pul → Kaznachey/Zavxoz, «zip» → Arxivarius, «tarjima qil» → Tarjimon...\n"
              "3️⃣ Agent xabardan kerakli ma'lumotni ajratadi (loyiha, summa, fayllar) va "
              "sizning qoidalaringizni hisobga oladi.\n"
              "4️⃣ Pul yozuvlari va vazifalar faqat siz <b>✅ tasdiqlaganingizdan</b> keyin bajariladi.\n"
              "5️⃣ Hech bir agentga tegishli bo'lmasa — AI yordamchi javob beradi.\n\n"
              "🧠 <b>Agentlar o'z-o'zini o'rgatadi:</b> javob ostidagi «✏️ O'rgatish»ni bosib, nima "
              "noto'g'ri bo'lganini yozing — agent undan qisqa qoida chiqarib eslab qoladi. "
              "Qoidalar ko'payib ketsa, o'zi jamlab ixchamlaydi. «Eslab qol: ...» deb yozish ham mumkin.\n"
              "Siz o'rgatgan qoidalar: <b>{learned}</b>\n\n"
              "Batafsil bilish uchun agentni tanlang 👇",
        "ru": "🤖 <b>Как работают AI-агенты</b>\n\n"
              "1️⃣ Вы отправляете обычное сообщение или 🎤 голос.\n"
              "2️⃣ <b>Оркестратор</b> по ключевым словам (без токенов) выбирает агента: "
              "деньги → Казначей/Завхоз, «zip» → Архивариус, «переведи» → Переводчик...\n"
              "3️⃣ Агент извлекает нужные данные (проект, сумму, файлы) с учётом ваших правил.\n"
              "4️⃣ Денежные записи и задачи выполняются только после вашего <b>✅ подтверждения</b>.\n"
              "5️⃣ Если сообщение не для агента — отвечает AI-помощник.\n\n"
              "🧠 <b>Агенты обучаются сами:</b> нажмите «✏️ Обучить» под ответом и напишите, что было "
              "не так — агент сделает из этого короткое правило и запомнит. Когда правил становится "
              "много, он сам их объединяет. Можно и написать «Запомни: ...».\n"
              "Ваших правил: <b>{learned}</b>\n\n"
              "Выберите агента, чтобы узнать подробнее 👇",
        "en": "🤖 <b>How the AI agents work</b>\n\n"
              "1️⃣ You send a plain message or a 🎤 voice note.\n"
              "2️⃣ The <b>Orchestrator</b> picks an agent by keywords (no tokens spent): "
              "money → Treasurer/Quartermaster, «zip» → Archivist, «translate» → Translator...\n"
              "3️⃣ The agent extracts what it needs (project, amount, files), applying your rules.\n"
              "4️⃣ Money records and tasks are executed only after you <b>✅ confirm</b>.\n"
              "5️⃣ If no agent fits, the AI assistant answers.\n\n"
              "🧠 <b>Agents teach themselves:</b> press «✏️ Teach» under a reply and say what was "
              "wrong — the agent turns it into a short rule and remembers it. When rules pile up, it "
              "merges them by itself. You can also write «Remember: ...».\n"
              "Rules you have taught: <b>{learned}</b>\n\n"
              "Pick an agent to learn more 👇",
    },
    "agent.all": {"uz": "🌐 Barcha agentlar", "ru": "🌐 Все агенты", "en": "🌐 All agents"},
    "agent.chat": {"uz": "AI yordamchi", "ru": "AI-помощник", "en": "AI assistant"},
    "agent.chat.how": {
        "uz": "Loyihalar, vazifalar, muddatlar va hujjatlar haqidagi savollarga javob beradi; menejerlar uchun "
              "loyiha/vazifa yaratadi va holatini o'zgartiradi (tasdiq bilan).\n"
              "<i>Misol:</i> «Qaysi vazifalar kechikyapti?», «Sardorga chizmalarni tekshirishni ber».\n"
              "<i>Qanday:</i> platformadagi ma'lumotlarni vositalar (qidiruv, ro'yxatlar) orqali o'qiydi, "
              "oxirgi 4 ta xabarni eslab turadi.",
        "ru": "Отвечает на вопросы о проектах, задачах, сроках и документах; менеджерам создаёт проекты/задачи "
              "и меняет статусы (с подтверждением).\n"
              "<i>Пример:</i> «Какие задачи просрочены?», «Поручи Сардору проверку чертежей».\n"
              "<i>Как:</i> читает данные платформы через инструменты (поиск, списки), помнит последние 4 сообщения.",
        "en": "Answers questions about projects, tasks, deadlines and documents; for managers it creates "
              "projects/tasks and changes statuses (with confirmation).\n"
              "<i>Example:</i> «Which tasks are overdue?», «Assign drawing review to Sardor».\n"
              "<i>How:</i> reads platform data through tools (search, lists) and remembers the last 4 messages.",
    },
    "agent.dispatcher": {"uz": "Dispetcher", "ru": "Диспетчер", "en": "Dispatcher"},
    "agent.dispatcher.how": {
        "uz": "Vazifalarni tarqatadi, kunlik foiz hisobotini so'raydi va muddat xavfli bo'lsa trevoga beradi.\n"
              "<i>Misol:</i> /report — faol vazifalar bo'yicha foiz tugmalari.\n"
              "<i>Qanday:</i> AI'siz, qat'iy qoidalar bilan: muddatning 50% / 70% o'tib, ish orqada qolsa — "
              "sizga va rahbarga xabar.",
        "ru": "Раздаёт задачи, запрашивает ежедневный процент выполнения и бьёт тревогу при угрозе срока.\n"
              "<i>Пример:</i> /report — кнопки процента по активным задачам.\n"
              "<i>Как:</i> без AI, по жёстким правилам: прошло 50% / 70% срока, а работа отстаёт — "
              "сообщение вам и руководителю.",
        "en": "Hands out tasks, asks for a daily completion percentage and raises an alarm when a deadline is at risk.\n"
              "<i>Example:</i> /report — percentage buttons for active tasks.\n"
              "<i>How:</i> no AI, fixed rules: when 50% / 70% of the term has passed and work lags — "
              "you and your manager are notified.",
    },
    "agent.kpi": {"uz": "KPI", "ru": "KPI", "en": "KPI"},
    "agent.kpi.how": {
        "uz": "Oylik ballaringiz va reytingdagi o'rningizni ko'rsatadi.\n"
              "<i>Misol:</i> «KPI ballarim», /kpi.\n"
              "<i>Qanday:</i> ballar kodda yozilgan qoidalar bo'yicha avtomatik hisoblanadi (muddat, qayta ishlash, "
              "hisobotlar) — iltimos bilan o'zgarmaydi.",
        "ru": "Показывает ваши баллы за месяц и место в рейтинге.\n"
              "<i>Пример:</i> «мои баллы KPI», /kpi.\n"
              "<i>Как:</i> баллы считаются автоматически по правилам в коде (сроки, доработки, отчёты) — "
              "по просьбам не меняются.",
        "en": "Shows your monthly points and rank.\n"
              "<i>Example:</i> «my KPI points», /kpi.\n"
              "<i>How:</i> points are computed automatically by rules in code (deadlines, reworks, reports) — "
              "they do not change on request.",
    },
    "agent.treasurer": {"uz": "Kaznachey", "ru": "Казначей", "en": "Treasurer"},
    "agent.treasurer.how": {
        "uz": "Loyiha bo'yicha kirim/chiqimni yozadi (faqat rahbar).\n"
              "<i>Misol:</i> «Bugun Zavod bo'yicha o'tkazgichga 50 dollar naqd berdim».\n"
              "<i>Qanday:</i> summa + pul so'zi bo'lsa ishga tushadi, AI summa, valyuta, loyiha, kim va toifani "
              "ajratadi, siz ✅ bosgandan keyingina yoziladi va loyiha balansi ko'rsatiladi.",
        "ru": "Записывает приход/расход по проекту (только руководитель).\n"
              "<i>Пример:</i> «Сегодня отдал подрядчику 50 долларов наличными по проекту Завод».\n"
              "<i>Как:</i> срабатывает на сумму + денежное слово, AI извлекает сумму, валюту, проект, контрагента "
              "и категорию; запись — только после ✅, затем показывается баланс проекта.",
        "en": "Records project income/expenses (management only).\n"
              "<i>Example:</i> «Paid the contractor 50 dollars cash today for Zavod».\n"
              "<i>How:</i> triggered by an amount + money word; AI extracts amount, currency, project, counterparty "
              "and category; saved only after ✅, then the project balance is shown.",
    },
    "agent.quartermaster": {"uz": "Zavxoz", "ru": "Завхоз", "en": "Quartermaster"},
    "agent.quartermaster.how": {
        "uz": "Ofis xarajatlarini yozadi: ijara, maosh, mebel, kanselyariya, kommunal, soliq (faqat rahbar).\n"
              "<i>Misol:</i> «Ofis ijarasi uchun 5 mln so'm to'ladim».\n"
              "<i>Qanday:</i> Kaznachey bilan bir xil, lekin ofis so'zlari bo'lsa ishlaydi; oylik to'lovlar "
              "muddatidan 3 kun oldin eslatadi.",
        "ru": "Записывает офисные расходы: аренда, зарплата, мебель, канцелярия, коммуналка, налоги (только руководитель).\n"
              "<i>Пример:</i> «Заплатил 5 млн сум за аренду офиса».\n"
              "<i>Как:</i> как Казначей, но срабатывает на офисные слова; за 3 дня напоминает о ежемесячных платежах.",
        "en": "Records office costs: rent, salary, furniture, stationery, utilities, tax (management only).\n"
              "<i>Example:</i> «Paid 5 mln so'm for office rent».\n"
              "<i>How:</i> like the Treasurer but triggered by office words; reminds of monthly payments 3 days ahead.",
    },
    "agent.archivist": {"uz": "Arxivarius", "ru": "Архивариус", "en": "Archivist"},
    "agent.archivist.how": {
        "uz": "Loyiha fayllarini topib, sizga yoki hamkasbga ZIP qilib Telegram'da yuboradi.\n"
              "<i>Misol:</i> «Aliga Zavodning AR razdellarini zip qilib tashla».\n"
              "<i>Qanday:</i> AI loyiha, obyekt, bo'lim (AR, KJ, OV...) va qabul qiluvchini ajratadi, fayllar "
              "fon rejimida yuboriladi.",
        "ru": "Находит файлы проекта и отправляет их вам или коллеге архивом ZIP в Telegram.\n"
              "<i>Пример:</i> «Скинь Али разделы АР по Заводу в zip».\n"
              "<i>Как:</i> AI извлекает проект, объект, раздел (АР, КЖ, ОВ...) и получателя, файлы уходят в фоне.",
        "en": "Finds project files and sends them to you or a colleague as a ZIP in Telegram.\n"
              "<i>Example:</i> «Zip the AR sections of Zavod and send them to Ali».\n"
              "<i>How:</i> AI extracts project, object, discipline (AR, KJ, OV...) and recipient; files go out in the background.",
    },
    "agent.translator": {"uz": "Tarjimon", "ru": "Переводчик", "en": "Translator"},
    "agent.translator.how": {
        "uz": "DWG chizmalar va Excel fayllarni zh/ru/en tillariga tarjima qiladi.\n"
              "<i>Misol:</i> «Zavod AR chizmalarini ruschaga tarjima qil».\n"
              "<i>Qanday:</i> ishlar ishchi kompyuter (AutoCAD/Excel) navbatiga qo'yiladi; raqamlar, o'lchamlar va "
              "kodlar o'zgarmaydi, matn ramkadan chiqib ketmasligi uchun qisqartiriladi.",
        "ru": "Переводит чертежи DWG и файлы Excel на zh/ru/en.\n"
              "<i>Пример:</i> «Переведи чертежи АР по Заводу на русский».\n"
              "<i>Как:</i> задания ставятся в очередь рабочего компьютера (AutoCAD/Excel); числа, размеры и коды "
              "не меняются, текст сокращается, чтобы не вылезал из рамки.",
        "en": "Translates DWG drawings and Excel files into zh/ru/en.\n"
              "<i>Example:</i> «Translate the Zavod AR drawings to Russian».\n"
              "<i>How:</i> jobs are queued on the worker PC (AutoCAD/Excel); numbers, dimensions and codes stay, "
              "text is shortened so it never overflows the frame.",
    },
    "agent.printer": {"uz": "Pechatnik-Shtampovshik", "ru": "Печатник-штамповщик", "en": "Printer-Stamper"},
    "agent.printer.how": {
        "uz": "Word (DOC, DOCX) fayllarini PDFga o‘tkazadi. DWG chizmalarini chop etadi va shtampni to‘ldiradi.\n"
              "«Zavod loyihasidagi hisobot.docx faylini PDFga o‘tkaz» yoki «Zavod KJ chizmalarini PDF qil».",
        "ru": "Преобразует документы Word (DOC, DOCX) в PDF. Печатает чертежи DWG и заполняет штамп.\n"
              "«Переведи отчёт.docx по Заводу в PDF» или «Сделай в PDF чертежи КЖ по Заводу».",
        "en": "Converts Word files (DOC, DOCX) to PDF. Plots DWG drawings and fills in title blocks.\n"
              "“Convert report.docx in Zavod to PDF” or “Make PDFs of the Zavod KJ drawings”.",
    },
    "agent.revisor": {"uz": "Reviziyachi", "ru": "Ревизор", "en": "Revision agent"},
    "agent.revisor.how": {
        "uz": "Telegram orqali yuborilgan hujjatning reviziyasini saqlaydi va tayyor faylni ijrochiga qaytaradi.\n"
              "<i>Qanday:</i> faylni izoh bilan yuboring, loyiha, obyekt va intizomni tanlang. Nom standartga keltiriladi, "
              "DWG bo'lsa Shtampchi shtampni to'ldiradi, so'ng fayl reviziya raqami bilan qaytadi.",
        "ru": "Сохраняет ревизию документа, отправленного в Telegram, и возвращает готовый файл исполнителю.\n"
              "<i>Как:</i> отправьте файл с подписью, выберите проект, объект и дисциплину. Имя приводится к стандарту, "
              "в DWG Штамповщик заполняет штамп, затем файл возвращается с номером ревизии.",
        "en": "Saves the revision of a document sent via Telegram and returns the finished file.\n"
              "<i>How:</i> send a file with a caption, choose the project, object and discipline. The name is standardised, "
              "for DWG the Stamper fills in the title block, then the file comes back with its revision number.",
    },
    "agent.gost": {"uz": "GOST rasmiylashtirish", "ru": "Оформление по ГОСТ", "en": "GOST formatting"},
    "agent.gost.how": {
        "uz": "Chizmaga GOST shablonini (ramka, shtamp, shriftlar) qo'llaydi.\n"
              "<i>Misol:</i> «Zavod AR chizmalarini GOST bo'yicha rasmiylashtir».\n"
              "<i>Qanday:</i> ishchi kompyuter navbatida AutoCAD orqali bajariladi.",
        "ru": "Применяет к чертежу шаблон ГОСТ (рамка, штамп, шрифты).\n"
              "<i>Пример:</i> «Оформи чертежи АР по Заводу по ГОСТ».\n"
              "<i>Как:</i> выполняется в очереди рабочего компьютера через AutoCAD.",
        "en": "Applies the GOST drafting template (frame, title block, fonts) to a drawing.\n"
              "<i>Example:</i> «Format the Zavod AR drawings to GOST».\n"
              "<i>How:</i> runs in the worker PC queue via AutoCAD.",
    },
    "agent.norm_control": {"uz": "Normokontrol", "ru": "Нормоконтроль", "en": "Norm control"},
    "agent.norm_control.how": {
        "uz": "Chizmalarni standartlarga tekshiradi: ustma-ust matn, ramka o'lchami, bo'sh shtamp maydonlari.\n"
              "<i>Misol:</i> «Zavod OV chizmalarini normokontroldan o'tkaz».\n"
              "<i>Qanday:</i> faktlarni kod ajratadi, AI faqat haqiqiy muammolarni «kritik/kichik» deb yozadi.",
        "ru": "Проверяет чертежи на соответствие стандартам: наложение текста, формат рамки, пустые поля штампа.\n"
              "<i>Пример:</i> «Проведи нормоконтроль чертежей ОВ по Заводу».\n"
              "<i>Как:</i> факты извлекает код, AI записывает только реальные замечания «критичное/мелкое».",
        "en": "Checks drawings against standards: overlapping text, frame size, empty title-block fields.\n"
              "<i>Example:</i> «Run norm control on the Zavod OV drawings».\n"
              "<i>How:</i> code extracts the facts, AI reports only real issues as critical/minor.",
    },
    "agent.drawing_pipeline": {"uz": "Chizmalar konveyeri", "ru": "Конвейер чертежей", "en": "Drawing pipeline"},
    "agent.drawing_pipeline.how": {
        "uz": "Bir buyruq bilan to'liq zanjir: tarjima (inglizchasi saqlanadi) → GOST → PDF.\n"
              "<i>Misol:</i> «Zavod uchun chizmalar konveyerini ishga tushir».\n"
              "<i>Qanday:</i> har bosqich tugagach keyingisi ishchi kompyuter navbatiga avtomatik qo'yiladi.",
        "ru": "Полная цепочка одной командой: перевод (английский сохраняется) → ГОСТ → PDF.\n"
              "<i>Пример:</i> «Запусти конвейер чертежей по Заводу».\n"
              "<i>Как:</i> после каждого этапа следующий автоматически ставится в очередь рабочего компьютера.",
        "en": "The full chain in one command: translate (English kept) → GOST → PDF.\n"
              "<i>Example:</i> «Run the drawing pipeline for Zavod».\n"
              "<i>How:</i> each step queues the next one on the worker PC automatically.",
    },
    "agent.tkp": {"uz": "TKP-agent", "ru": "ТКП-агент", "en": "Proposal agent"},
    "agent.tkp.how": {
        "uz": "Koordinatorda TKP R001 deb yozing. Agent so‘rovdagi ishlar narxini hisoblaydi.",
        "ru": "В Координаторе напишите ТКП R001 для расчёта предложения по запросу.",
        "en": "Enter TKP R001 in Coordinator to estimate the requested work.",
    },
    "agent.composition": {"uz": "Tuzuvchi", "ru": "Составитель", "en": "Scope planner"},
    "agent.composition.how": {
        "uz": "Koordinatorda «Loyiha tarkibi R001» yutilgan taklifdagi ishlarni ko‘rsatadi.",
        "ru": "Запрос «Состав проекта R001» в Координаторе покажет работы по выигранному ТКП.",
        "en": "In Coordinator, use «Loyiha tarkibi R001» to list the work in a winning proposal.",
    },
    "agent.secretary": {"uz": "Sekretar", "ru": "Секретарь", "en": "Secretary"},
    "agent.secretary.how": {
        "uz": "Rasmiy xat va shartnoma qoralamasini blankada tayyorlaydi; «imzola» izohli PDF'ni direktor "
              "imzosi va muhriga yuboradi.\n"
              "<i>Misol:</i> «Buyurtmachiga muddat uzaytirish haqida xat tayyorla».\n"
              "<i>Qanday:</i> AI matnni yozadi, Word fayl ishchi kompyuterda yig'iladi; imzo faqat direktor "
              "tasdig'idan keyin qo'yiladi.",
        "ru": "Готовит официальные письма и договоры на бланке; PDF с подписью «подпиши» отправляет директору "
              "на подпись и печать.\n"
              "<i>Пример:</i> «Подготовь письмо заказчику о продлении срока».\n"
              "<i>Как:</i> AI пишет текст, Word собирается на рабочем компьютере; подпись ставится только после "
              "одобрения директора.",
        "en": "Drafts official letters and contracts on the letterhead; a PDF captioned «sign» goes to the "
              "director for signature and seal.\n"
              "<i>Example:</i> «Draft a letter to the client about extending the deadline».\n"
              "<i>How:</i> AI writes the text, the Word file is built on the worker PC; signing happens only "
              "after the director approves.",
    },
    "agent.stats": {
        "uz": "📊 Oxirgi {days} kunda: {total} ta AI so'rov, {pct}% muvaffaqiyatli.",
        "ru": "📊 За {days} дней: {total} AI-запросов, {pct}% успешно.",
        "en": "📊 Last {days} days: {total} AI calls, {pct}% successful.",
    },
    "agent.fixed_rules": {
        "uz": "⚙️ Bu agent qat'iy qoidalar bilan ishlaydi — o'rgatilmaydi.",
        "ru": "⚙️ Этот агент работает по жёстким правилам — не обучается.",
        "en": "⚙️ This agent runs on fixed rules — it cannot be taught.",
    },
    "agent.rules_title": {
        "uz": "🧠 <b>Nimalarni o'rgangan</b> (🌐 — hammaga umumiy):",
        "ru": "🧠 <b>Чему научился</b> (🌐 — общее для всех):",
        "en": "🧠 <b>What it has learned</b> (🌐 — shared by everyone):",
    },
    "agent.no_rules": {
        "uz": "🧠 Hali hech narsa o'rgatilmagan.",
        "ru": "🧠 Пока ничему не обучен.",
        "en": "🧠 Nothing taught yet.",
    },
    "agent.teach_hint": {
        "uz": "\n«✏️ O'rgatish»ni bosing va qoida yoki tuzatishni yozing.",
        "ru": "\nНажмите «✏️ Обучить» и напишите правило или исправление.",
        "en": "\nPress «✏️ Teach» and write a rule or correction.",
    },
    "agent.learned_title": {
        "uz": "🧠 <b>Agentlarga o'rgatganlaringiz</b> (🧠 — tuzatishdan o'rgangan, 📝 — «eslab qol»):",
        "ru": "🧠 <b>Чему вы научили агентов</b> (🧠 — выучено из исправлений, 📝 — «запомни»):",
        "en": "🧠 <b>What you taught the agents</b> (🧠 — learned from corrections, 📝 — «remember»):",
    },
    "agent.btn_teach": {"uz": "✏️ O'rgatish", "ru": "✏️ Обучить", "en": "✏️ Teach"},
    "agent.btn_info": {"uz": "ℹ️ {name}", "ru": "ℹ️ {name}", "en": "ℹ️ {name}"},
    "agent.btn_forget": {"uz": "🗑 Unutsin", "ru": "🗑 Забыть", "en": "🗑 Forget"},
    "agent.btn_back": {"uz": "⬅️ Agentlar", "ru": "⬅️ Агенты", "en": "⬅️ Agents"},
    "agent.btn_learned": {"uz": "🧠 O'rgatganlarim", "ru": "🧠 Мои правила", "en": "🧠 My rules"},
    "agent.teach_ask": {
        "uz": "✏️ {name}: nima noto'g'ri bo'ldi yoki qanday qilish kerak? Bitta xabarda yozing (yoki 🎤). "
              "Bekor qilish — /cancel",
        "ru": "✏️ {name}: что было не так или как нужно делать? Напишите одним сообщением (или 🎤). "
              "Отмена — /cancel",
        "en": "✏️ {name}: what went wrong, or how should it be done? Write it in one message (or 🎤). "
              "Cancel — /cancel",
    },
    "agent.learned_ok": {
        "uz": "🧠 O'rgandim ({name}):\n«{rule}»\nKeyingi safar shunday qilaman. Ko'rish/o'chirish — /agents",
        "ru": "🧠 Усвоил ({name}):\n«{rule}»\nВ следующий раз сделаю так. Посмотреть/удалить — /agents",
        "en": "🧠 Learned ({name}):\n«{rule}»\nI will do it this way next time. View/delete — /agents",
    },
    "agent.teach_cancelled": {"uz": "O'rgatish bekor qilindi.", "ru": "Обучение отменено.", "en": "Teaching cancelled."},
}

from .texts_control import AGENT_HOW_EXTRA, CONTROL_MENU_KEYS, T_CONTROL  # noqa: E402

T.update(T_CONTROL)
for _key, _extra in AGENT_HOW_EXTRA.items():
    T[_key] = {lang: T[_key].get(lang, "") + _extra[lang] for lang in _extra}

MENU_KEYS = ["menu.profile", "menu.upload", "menu.settings", "menu.help", "menu.report", "menu.agents",
             *CONTROL_MENU_KEYS]

LANGUAGE_LABELS = {"uz": "🇺🇿 Oʻzbekcha", "ru": "🇷🇺 Русский", "en": "🇬🇧 English"}


def t(key, lang="uz", **fmt):
    entry = T[key]
    text = entry.get(lang) or entry["uz"]
    return text.format(**fmt) if fmt else text


def menu_key_for(text):
    """Tugma matnidan (istalgan tilda) menyu kalitini topadi."""
    for key in MENU_KEYS:
        if text in T[key].values():
            return key
    return None


def all_menu_labels():
    """Barcha tillardagi menyu tugmalari matnlari (MessageHandler filtri uchun)."""
    return [T[key][lang] for key in MENU_KEYS for lang in LANGS]
