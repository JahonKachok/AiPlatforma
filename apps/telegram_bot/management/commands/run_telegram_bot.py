import asyncio
import time
from datetime import timedelta
from html import escape, unescape

from asgiref.sync import sync_to_async
from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone
from django.utils.html import strip_tags

from apps.core.validators import AllowedExtensionsValidator
from apps.telegram_bot.models import TelegramConversation
from apps.telegram_bot.texts import LANGUAGE_LABELS, all_menu_labels, menu_key_for, t


class Command(BaseCommand):
    help = "Runs the Telegram bot in long-polling mode (separate long-running process)."

    # Token admin paneldan (core:integration_settings) yoki .env dan olinadi.
    # Bot shu oraliqda tokenni tekshiradi: o'zgarsa — yangi token bilan qayta
    # ishga tushadi, jarayonni qo'lda qayta yoqish shart emas.
    TOKEN_POLL_SECONDS = 30

    def handle(self, *args, **options):
        import time

        from telegram.error import InvalidToken

        from apps.core.runtime_config import get_config

        reported = None
        while True:
            token = get_config("TELEGRAM_BOT_TOKEN")
            if not token or token == reported:
                if reported is None:
                    self.stderr.write(self.style.WARNING(
                        "TELEGRAM_BOT_TOKEN is not configured — waiting for it "
                        "(admin panel → Integrations, or .env)."
                    ))
                    reported = token
                time.sleep(self.TOKEN_POLL_SECONDS)
                continue
            reported = None
            try:
                restart = self._run_bot(token)
            except InvalidToken:
                self.stderr.write(self.style.ERROR(
                    "Telegram rejected the bot token — waiting for a new one."
                ))
                reported = token
                continue
            if not restart:
                return
            self.stdout.write(self.style.WARNING("Bot token changed — restarting..."))

    def _run_bot(self, token):
        """Botni ishga tushiradi. True — token o'zgargani uchun to'xtatildi
        (qayta ishga tushirish kerak), False — oddiy to'xtatish (Ctrl+C)."""
        from apps.core.runtime_config import get_config

        restart = {"requested": False}

        from django.core.exceptions import ValidationError
        from django.core.files.base import ContentFile
        from telegram import (
            BotCommand,
            InlineKeyboardButton,
            InlineKeyboardMarkup,
            InputFile,
            ReplyKeyboardMarkup,
            Update,
        )
        from telegram.ext import (
            Application,
            CallbackQueryHandler,
            CommandHandler,
            ContextTypes,
            MessageHandler,
            TypeHandler,
            filters,
        )

        # --- Til ------------------------------------------------------------

        @sync_to_async
        def _get_chat_lang(chat_id):
            from apps.telegram_bot.models import TelegramChat

            chat = TelegramChat.objects.filter(chat_id=str(chat_id)).first()
            return chat.language if chat else "uz"

        @sync_to_async
        def _set_chat_lang(chat_id, lang):
            from apps.telegram_bot.models import TelegramChat

            TelegramChat.objects.update_or_create(
                chat_id=str(chat_id), defaults={"language": lang}
            )

        async def get_lang(update: Update, context: ContextTypes.DEFAULT_TYPE):
            """Chat tilini qaytaradi (user_data'da keshlanadi)."""
            lang = context.user_data.get("lang")
            if not lang:
                lang = await _get_chat_lang(update.effective_chat.id)
                context.user_data["lang"] = lang
            return lang

        # --- Doimiy pastki menyu tugmalari -----------------------------------

        def _is_manager(user) -> bool:
            from apps.accounts.models import User
            return user is not None and (
                user.is_superuser or user.role in (User.Role.ADMIN, User.Role.MANAGER)
            )

        def main_keyboard(lang, is_manager=False):
            rows = [
                [t("menu.tasks", lang), t("menu.kpi", lang)],
                [t("menu.zavxoz", lang), t("menu.jobs", lang)],
                [t("menu.agents", lang), t("menu.profile", lang), t("menu.upload", lang)],
                [t("menu.help", lang), t("menu.settings", lang)],
            ]
            if is_manager:
                rows[0:0] = [[t("menu.load", lang), t("menu.review", lang)],
                             [t("menu.finance", lang), t("menu.journal", lang), t("menu.report", lang)]]
            return ReplyKeyboardMarkup(rows, resize_keyboard=True, is_persistent=True)

        def language_keyboard(prefix="setlang"):
            return InlineKeyboardMarkup([
                [InlineKeyboardButton(label, callback_data=f"{prefix}:{code}")]
                for code, label in LANGUAGE_LABELS.items()
            ])

        async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
            args = context.args
            if args and args[0].startswith("link_"):
                await link(update, context, token=args[0][len("link_"):])
                return
            lang = await get_lang(update, context)
            await update.message.reply_html(
                t("start", lang), reply_markup=language_keyboard("startlang")
            )

        async def start_language(update: Update, context: ContextTypes.DEFAULT_TYPE):
            """/start ostidagi til tugmasi: tilni saqlab, xabarni shu tilda
            qayta chizadi va pastki menyuni yangi tilda o'rnatadi."""
            query = update.callback_query
            await query.answer()
            lang = query.data.split(":", 1)[1]
            if lang not in LANGUAGE_LABELS:
                return
            current = await get_lang(update, context)
            await _set_chat_lang(update.effective_chat.id, lang)
            context.user_data["lang"] = lang
            if lang != current:  # bir xil matnni edit qilish Telegram'da xato beradi
                await query.edit_message_text(
                    t("start", lang), parse_mode="HTML",
                    reply_markup=language_keyboard("startlang"),
                )
            user = await _get_user_by_chat_id(update.effective_chat.id)
            await context.bot.send_message(
                chat_id=update.effective_chat.id,
                text=t("settings.language_saved", lang),
                reply_markup=main_keyboard(lang, _is_manager(user)),
            )

        async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
            lang = await get_lang(update, context)
            await update.message.reply_html(t("help", lang))

        @sync_to_async
        def _get_user_by_chat_id(chat_id):
            from apps.accounts.models import User
            return User.objects.filter(telegram_chat_id=str(chat_id), is_active=True).first()

        async def whoami(update: Update, context: ContextTypes.DEFAULT_TYPE):
            user = await _get_user_by_chat_id(update.effective_chat.id)
            if user:
                await update.message.reply_html(
                    f"<b>{escape(user.full_name)}</b>\n{escape(user.email)}\n{user.get_role_display()}"
                )
            else:
                lang = await get_lang(update, context)
                await update.message.reply_text(t("not_linked", lang))

        @sync_to_async
        def _do_link(token, chat_id):
            from apps.accounts.models import User
            from apps.telegram_bot.models import TelegramLinkToken

            link_token = TelegramLinkToken.objects.filter(token=token).first()
            if not link_token or not link_token.is_valid() or not link_token.user.is_active:
                return None
            user = link_token.user
            # Bitta chat — bitta hisob: aks holda bot qaysi foydalanuvchi
            # nomidan ishlashi (va kimning bildirishnomalari kelishi) noaniq.
            User.objects.filter(telegram_chat_id=str(chat_id)).exclude(pk=user.pk).update(
                telegram_chat_id=None
            )
            user.telegram_chat_id = str(chat_id)
            user.save(update_fields=["telegram_chat_id"])
            link_token.used_at = timezone.now()
            link_token.save(update_fields=["used_at"])
            return user

        async def link(update: Update, context: ContextTypes.DEFAULT_TYPE, token=None):
            lang = await get_lang(update, context)
            token = token or (context.args[0] if context.args else None)
            if not token:
                await update.message.reply_text(t("link.usage", lang))
                return
            user = await _do_link(token, update.effective_chat.id)
            if user:
                await update.message.reply_html(
                    t("link.success", lang,
                      name=escape(user.full_name), role=user.get_role_display(),
                      email=escape(user.email)),
                    reply_markup=main_keyboard(lang, _is_manager(user)),
                )
                from apps.pult.dispatcher import kpi_rules

                await update.message.reply_html(await sync_to_async(kpi_rules)(lang))
            else:
                await update.message.reply_text(t("link.invalid", lang))

        @sync_to_async
        def _unlink(chat_id):
            from apps.accounts.models import User
            User.objects.filter(telegram_chat_id=str(chat_id)).update(telegram_chat_id=None)

        async def unlink(update: Update, context: ContextTypes.DEFAULT_TYPE):
            lang = await get_lang(update, context)
            await _unlink(update.effective_chat.id)
            await update.message.reply_text(t("unlinked", lang))

        @sync_to_async
        def _record_event(chat_id, text):
            from apps.accounts.models import User
            from apps.telegram_bot.models import TelegramEvent

            text = text or ""
            user = User.objects.filter(telegram_chat_id=str(chat_id), is_active=True).first()
            kind = TelegramEvent.Kind.COMMAND if text.startswith("/") else TelegramEvent.Kind.MESSAGE
            TelegramEvent.objects.create(user=user, chat_id=str(chat_id), kind=kind, text=text)

        async def record_update(update: Update, context: ContextTypes.DEFAULT_TYPE):
            if update.effective_chat and update.effective_message:
                message = update.effective_message
                text = message.text or message.caption
                if not text and message.voice:
                    text = f"[ovozli xabar, {message.voice.duration}s]"
                await _record_event(update.effective_chat.id, text)

        # --- Sozlamalar -------------------------------------------------------

        async def settings_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
            lang = await get_lang(update, context)
            keyboard = InlineKeyboardMarkup([[
                InlineKeyboardButton(t("settings.language_btn", lang), callback_data="settings:lang")
            ]])
            await update.message.reply_text(t("settings.title", lang), reply_markup=keyboard)

        async def settings_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
            query = update.callback_query
            await query.answer()
            lang = await get_lang(update, context)
            if query.data == "settings:lang":
                await query.edit_message_text(
                    t("settings.choose_language", lang),
                    reply_markup=language_keyboard("setlang"),
                )

        async def set_language(update: Update, context: ContextTypes.DEFAULT_TYPE):
            query = update.callback_query
            await query.answer()
            lang = query.data.split(":", 1)[1]
            if lang not in LANGUAGE_LABELS:
                return
            await _set_chat_lang(update.effective_chat.id, lang)
            context.user_data["lang"] = lang
            await query.edit_message_text(t("settings.language_saved", lang))
            user = await _get_user_by_chat_id(update.effective_chat.id)
            # Pastki menyu tugmalari yangi tilda qayta chiziladi.
            await context.bot.send_message(
                chat_id=update.effective_chat.id,
                text=t("settings.title", lang),
                reply_markup=main_keyboard(lang, _is_manager(user)),
            )

        @sync_to_async
        def _run_deadline_report():
            from apps.ai_agents import services
            return services.run_deadline_agent()

        async def ai_report(update: Update, context: ContextTypes.DEFAULT_TYPE):
            """Admin/menejer uchun bir tugmalik AI muddat-hisoboti."""
            lang = await get_lang(update, context)
            user = await _get_user_by_chat_id(update.effective_chat.id)
            if user is None:
                await update.message.reply_text(t("not_linked", lang))
                return
            if not _is_manager(user):
                await update.message.reply_text(t("report.admins_only", lang))
                return
            await update.message.reply_text(t("report.generating", lang))
            await update.effective_chat.send_action("typing")
            try:
                report = await _run_deadline_report()
            except Exception:
                await update.message.reply_text(t("ai.error", lang))
                raise
            await update.message.reply_text(report or t("report.empty", lang))

        async def menu_router(update: Update, context: ContextTypes.DEFAULT_TYPE):
            """Pastki menyu tugmalarini tegishli buyruqlarga yo'naltiradi."""
            key = menu_key_for(update.message.text)
            if key == "menu.profile":
                await whoami(update, context)
            elif key == "menu.help":
                await help_cmd(update, context)
            elif key == "menu.settings":
                await settings_menu(update, context)
            elif key == "menu.report":
                await ai_report(update, context)
            elif key == "menu.agents":
                await agents_cmd(update, context)
            elif key == "menu.kpi":
                await pd_kpi(update, context)
            elif key in CONTROL_SCREENS:
                await control_screen(update, context, CONTROL_SCREENS[key])
            elif key == "menu.upload":
                lang = await get_lang(update, context)
                await update.message.reply_text(t("upload.hint", lang))

        # --- Fayl/hujjat qabul qilish (barcha ulangan foydalanuvchilar
        #     uchun — saytdagi hujjat yuklash bilan bir xil: ko'rinadigan
        #     loyihalardan biriga yuklash mumkin, rol cheklovi yo'q) --------

        @sync_to_async
        def _get_uploader(chat_id):
            """Fayl yuklay oladigan foydalanuvchi va uning ko'rinadigan
            loyihalarini qaytaradi. (None, None) — hisob ulanmagan."""
            from apps.accounts.models import User
            from apps.projects.permissions import visible_projects_for

            user = User.objects.filter(telegram_chat_id=str(chat_id), is_active=True).first()
            if user is None:
                return None, None
            projects = list(visible_projects_for(user).order_by("-created_at").values_list("id", "name")[:20])
            return user, projects

        @sync_to_async
        def _intake(chat_id, func, *args, **kwargs):
            """apps/documents/intake.py funksiyasi; None — tanlov yaroqsiz yoki
            hisob uzilgan. callback_data soxtalashtirilishi mumkin, shuning uchun
            ruxsatlar har qadamda qayta tekshiriladi."""
            from apps.accounts.models import User
            from apps.documents import intake

            user = User.objects.filter(telegram_chat_id=str(chat_id), is_active=True).first()
            if user is None:
                return None
            try:
                return getattr(intake, func)(user, *args, **kwargs)
            except intake.IntakeError:
                return None

        MAX_PENDING_DOCS = 20

        def _upload_keyboard(token, step, choices, lang):
            """Tugma: tgdoc:<fayl>:<qadam>:<qiymat>. <fayl> — xabar raqami: bir nechta
            fayl ketma-ket yuborilsa, tugmalar bir-biriga aralashmaydi."""
            rows = [[InlineKeyboardButton(label[:60], callback_data=f"tgdoc:{token}:{step}:{value}")]
                    for value, label in choices]
            rows.append([InlineKeyboardButton(t("upload.cancel", lang), callback_data=f"tgdoc:{token}:x:")])
            return InlineKeyboardMarkup(rows)

        async def receive_file(update: Update, context: ContextTypes.DEFAULT_TYPE):
            """Yuborilgan fayl/rasmni qabul qilib, loyiha tanlashni so'raydi."""
            message = update.message
            lang = await get_lang(update, context)
            from apps.ai_agents.secretary import SIGN_CAPTION

            if message.document and SIGN_CAPTION.search(message.caption or ""):
                # «imzola» izohli PDF — direktor tasdig'iga (Sekretar).
                from apps.ai_agents import secretary

                user = await _get_user_by_chat_id(update.effective_chat.id)
                if user is None:
                    await message.reply_text(t("not_linked", lang))
                    return
                tg_file = await context.bot.get_file(message.document.file_id)
                data = await tg_file.download_as_bytearray()
                reply = await sync_to_async(secretary.submit_pdf)(
                    user, message.document.file_name or "document.pdf", data, lang)
                await message.reply_text(reply.text)
                return
            wait = _take_wait(context, "mid") if message.document else None
            if wait:
                from apps.pult import dispatcher

                attachment = message.document
                if attachment.file_size and attachment.file_size > dispatcher.FILE_LIMIT:
                    await message.reply_text(t("pd.file_bad", lang))
                    return
                tg_file = await context.bot.get_file(attachment.file_id)
                data = await tg_file.download_as_bytearray()
                reply = await sync_to_async(dispatcher.handle_file)(
                    update.effective_chat.id, wait, attachment.file_name or "file.bin", data, attachment.mime_type or "")
                await _send_reply(update.effective_chat, reply, context)
                return
            user, projects = await _get_uploader(update.effective_chat.id)
            if user is None:
                await message.reply_text(t("not_linked", lang))
                return
            if not projects:
                await message.reply_text(t("upload.no_projects", lang))
                return

            caption = (message.caption or "").strip()
            if not caption:
                await message.reply_text(t("upload.caption_required", lang))
                return

            if message.document:
                attachment = message.document
                file_name = attachment.file_name or f"{caption[:50]}.bin"
                mime_type = attachment.mime_type or ""
            else:  # photo — eng katta o'lchamini olamiz
                attachment = message.photo[-1]
                file_name = f"{caption[:50]}.jpg"
                mime_type = "image/jpeg"

            if attachment.file_size and attachment.file_size > 20 * 1024 * 1024:
                await message.reply_text(t("upload.too_big", lang))
                return

            # Ruxsat etilmagan turni loyiha so'ralmasdan oldin rad etamiz
            # (intake.save'dagi tekshiruv — callback soxtalashtirilsa ham).
            validator = AllowedExtensionsValidator()
            try:
                validator(ContentFile(b"", name=file_name))
            except ValidationError:
                await message.reply_text(
                    t("upload.bad_type", lang, allowed=", ".join(validator.allowed))
                )
                return

            pending = context.user_data.setdefault("pending_docs", {})
            token = str(message.message_id)
            pending[token] = {
                "file_id": attachment.file_id,
                "file_name": file_name,
                "mime_type": mime_type,
                "caption": caption,
            }
            while len(pending) > MAX_PENDING_DOCS:
                pending.pop(next(iter(pending)))
            await message.reply_text(
                t("upload.choose_project", lang, caption=escape(caption)),
                parse_mode="HTML",
                reply_markup=_upload_keyboard(token, "p", [(str(pid), name) for pid, name in projects], lang),
            )

        async def upload_step(update: Update, context: ContextTypes.DEFAULT_TYPE):
            """Qat'iy tartib: loyiha (p) -> obyekt (o) -> intizom (d) -> [reviziya (r)] -> saqlash."""
            query = update.callback_query
            await query.answer()
            lang = await get_lang(update, context)
            chat_id = update.effective_chat.id
            _prefix, token, step, value = (query.data.split(":", 3) + ["", "", ""])[:4]
            waiting = context.user_data.get("pending_docs", {})
            pending = waiting.get(token)
            if not pending:
                await query.edit_message_text(t("upload.expired", lang))
                return
            if step == "x":
                waiting.pop(token)
                await query.edit_message_text(t("upload.cancelled", lang))
                return
            # Har qadam faqat o'z navbatida qabul qilinadi — obyekt yoki intizomni o'tkazib yuborib bo'lmaydi.
            if step != pending.get("step", "p"):
                return

            async def ask(key, next_step, choices):
                pending["step"], pending["labels"] = next_step, dict(choices)
                await query.edit_message_text(
                    t(key, lang, caption=escape(pending["caption"]), place=escape(" / ".join(pending["place"]))),
                    parse_mode="HTML", reply_markup=_upload_keyboard(token, next_step, choices, lang),
                )

            async def fail():
                waiting.pop(token, None)
                await query.edit_message_text(t("upload.save_error", lang))

            revise = None
            if step == "p":
                project = await _intake(chat_id, "get_project", value)
                if project is None:
                    return await fail()
                objects = await _intake(chat_id, "object_choices", value)
                if not objects:
                    waiting.pop(token)
                    await query.edit_message_text(t("upload.no_objects", lang, project=project.name))
                    return
                pending.update(target=[value], place=[project.name])
                return await ask("upload.choose_object", "o", objects)
            label = pending["labels"].get(value)
            if label is None:
                return await fail()
            if step == "o":
                disciplines = await _intake(chat_id, "discipline_choices", *pending["target"], value)
                if not disciplines:
                    return await fail()
                pending["target"].append(value)
                pending["place"].append(label)
                return await ask("upload.choose_discipline", "d", disciplines)
            if step == "d":
                pending["target"].append(value)
                pending["place"].append(label)
                existing = await _intake(chat_id, "revision_choices", *pending["target"], pending["file_name"])
                if existing is None:
                    return await fail()
                if existing:
                    return await ask("upload.choose_revision", "r",
                                     [("new", t("upload.new_document", lang)), *((pk, f"🔢 {name}") for pk, name in existing)])
            elif value != "new":
                revise = value

            await query.edit_message_text(t("upload.downloading", lang))
            waiting.pop(token, None)
            try:
                tg_file = await context.bot.get_file(pending["file_id"])
                data = await tg_file.download_as_bytearray()
            except Exception:
                await query.edit_message_text(t("upload.download_error", lang))
                raise
            saved = await _intake(chat_id, "save", *pending["target"], filename=pending["file_name"],
                                  caption=pending["caption"], data=data, mime_type=pending["mime_type"], revise=revise)
            if saved is None:
                return await fail()
            file_name = saved.version.original_name
            text = t("upload.saved", lang, name=escape(saved.document.name), place=escape(" / ".join(pending["place"])),
                     file=escape(file_name), rev=saved.version.revision,
                     url=f"{settings.FRONTEND_URL}/documents/{saved.document.pk}/")
            if not saved.named:
                text += "\n" + t("upload.no_cipher", lang)
            if saved.stamping:
                text += "\n" + t("upload.stamping" if saved.online else "upload.stamping_offline", lang)
            await query.edit_message_text(text, parse_mode="HTML")
            if not saved.stamping:
                # Shtamp bosqichi yo'q — Reviziyachi standart nomli faylni darhol qaytaradi.
                await update.effective_chat.send_document(document=InputFile(bytes(data), filename=file_name))

        # ai_chat holatlari uchun ichki belgilar (sentinel qiymatlar)
        AI_NOT_LINKED, AI_NOT_CONFIGURED, AI_RATE_LIMITED = "not_linked", "not_configured", "rate_limited"

        @sync_to_async
        def _ai_answer(user, text, lang, history, audio=None):
            from apps.ai_agents import services

            if user is None:
                return AI_NOT_LINKED, "", [], []
            if not services.is_configured():
                return AI_NOT_CONFIGURED, "", [], []
            if services.rate_limited(user):
                return AI_RATE_LIMITED, "", [], []
            proposals = []
            answer, documents = services.answer_telegram(user, text, lang=lang, history=history,
                                                         audio=audio, proposals=proposals)
            if proposals:
                return "ok", proposals[0].text, documents, proposals[0].buttons
            return "ok", answer, documents, []

        @sync_to_async
        def _load_conversation(user, chat_id):
            if user is None:
                return [], None
            conversation = TelegramConversation.objects.filter(user=user, chat_id=str(chat_id)).first()
            if conversation is None or not conversation.turns:
                return [], None
            history = [(role, turn[role]) for turn in conversation.turns
                       for role in ("user", "assistant") if turn[role]]
            followup = None
            if conversation.updated_at >= timezone.now() - timedelta(minutes=30):
                followup = conversation.turns[-1].get("followup")
            return history, followup

        @sync_to_async
        def _save_turn(user, chat_id, text, answer, *, followup=None, html=False):
            answer = unescape(strip_tags(answer)) if html else answer
            turn = {"user": text[:800], "assistant": answer[:800]}
            if followup:
                turn["followup"] = followup
            with transaction.atomic():
                conversation, _ = TelegramConversation.objects.select_for_update().get_or_create(
                    user=user, chat_id=str(chat_id),
                )
                conversation.turns = [*conversation.turns, turn][-TelegramConversation.TURN_LIMIT:]
                conversation.save(update_fields=["turns", "updated_at"])

        # AI qidiruvida topilgan hujjatlardan chatga avtomatik yuboriladigan
        # eng ko'p soni — Telegram'ni fayllar bilan to'ldirib yubormaslik uchun.
        MAX_AUTO_SENT_DOCUMENTS = 5

        @sync_to_async
        def _read_document_file(doc_id):
            from apps.documents.models import Document

            doc = Document.objects.filter(pk=doc_id).first()
            if doc is None or not doc.file:
                return None
            from apps.documents.archivist import open_file
            from apps.documents.services import file_basename

            try:
                with open_file(doc) as f:
                    data = f.read()
            except FileNotFoundError:
                return None
            file_name = file_basename(doc)
            return data, file_name, doc.name

        async def _send_found_documents(update: Update, documents):
            """AI find_documents orqali topgan hujjat fayllarini haqiqiy
            Telegram-fayl sifatida yuboradi (matnli javobdan keyin)."""
            for item in documents[:MAX_AUTO_SENT_DOCUMENTS]:
                result = await _read_document_file(item["id"])
                if not result:
                    continue
                data, file_name, doc_name = result
                await update.effective_chat.send_document(
                    document=InputFile(bytes(data), filename=file_name),
                    caption=doc_name[:1024],
                )

        # --- Pult dispetcheri (apps/pult/dispatcher.py) ----------------------

        def _markup(buttons):
            if not buttons:
                return None
            return InlineKeyboardMarkup([[InlineKeyboardButton(label, callback_data=data) for label, data in row]
                                         for row in buttons])

        PD_WAIT_SECONDS = 30 * 60

        def _take_wait(context, kind):
            """Bot kutayotgan javob (rad etish sababi / oraliq fayl), 30 daqiqagacha."""
            wait = context.user_data.get("pd_wait")
            if not wait or wait.get("a") != kind:
                return None
            context.user_data.pop("pd_wait", None)
            return wait if time.monotonic() - wait.get("at", 0) < PD_WAIT_SECONDS else None

        async def _send_reply(chat, reply, context):
            if getattr(reply, "wait", None):
                context.user_data["pd_wait"] = {**reply.wait, "at": time.monotonic()}
            await chat.send_message(reply.text, parse_mode="HTML" if getattr(reply, "html", False) else None,
                                    reply_markup=_markup(reply.buttons))

        async def pd_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
            """Pult tugmalari: qabul/rad, foiz, topshirish, oraliq fayl."""
            from apps.pult import dispatcher

            query = update.callback_query
            await query.answer()
            if query.data.startswith(("pd:yes:", "pd:no:")) and (
                    update.effective_chat.type != "private" or query.from_user.id != update.effective_chat.id):
                return
            reply = await sync_to_async(dispatcher.handle_callback)(update.effective_chat.id, query.data)
            try:
                await query.edit_message_reply_markup(reply_markup=None)  # bir marta bosiladi
            except Exception:
                pass
            if query.data.startswith(("pd:m:", "pd:a:", "pd:o:")):
                context.user_data.pop("pd_wait", None)
            await _send_reply(update.effective_chat, reply, context)

        async def pd_report(update: Update, context: ContextTypes.DEFAULT_TYPE):
            """/report — faol vazifalar bo'yicha foiz tugmalari."""
            from apps.pult import dispatcher

            lang = await get_lang(update, context)
            user = await _get_user_by_chat_id(update.effective_chat.id)
            if user is None:
                await update.message.reply_text(t("not_linked", lang))
                return
            workflows = await sync_to_async(dispatcher.active_for)(user)
            if not workflows:
                await update.message.reply_text(t("pd.no_active", lang))
                return
            for wf in workflows[:10]:
                await update.message.reply_text(
                    t("pd.report_ask", lang, n=wf.number, title=wf.task.title, pct=round(wf.done * 100)),
                    reply_markup=_markup(dispatcher.percent_buttons(wf)),
                )

        async def pd_kpi(update: Update, context: ContextTypes.DEFAULT_TYPE):
            """/kpi — oylik ball, reytingdagi o'rin va qoidalar."""
            from apps.pult import dispatcher

            lang = await get_lang(update, context)
            user = await _get_user_by_chat_id(update.effective_chat.id)
            if user is None:
                await update.message.reply_text(t("not_linked", lang))
                return
            await update.message.reply_html(await sync_to_async(dispatcher.kpi_summary)(user, lang))
            if _is_manager(user):
                from apps.ai_agents import control

                reply = await sync_to_async(control.kpi_approval)(user, lang)
                if reply.buttons:
                    await _send_reply(update.effective_chat, reply, context)

        # --- Orchestrator (apps/ai_agents/orchestrator.py) -------------------

        def _user_by_chat_sync(chat_id):
            from apps.accounts.models import User
            return User.objects.filter(telegram_chat_id=str(chat_id), is_active=True).first()

        async def _orchestrate(chat, context, user, text, lang, history, followup):
            """True — xabarni agent bajardi (chat'ga berilmaydi)."""
            from apps.ai_agents import orchestrator

            reply = await sync_to_async(orchestrator.handle)(user, text, lang, history=history, followup=followup)
            if reply is None:
                return False
            if reply.wait:
                context.user_data["pd_wait"] = {**reply.wait, "at": time.monotonic()}
            buttons = reply.buttons
            if reply.agent:
                _remember_last(context, reply.agent, text, reply.text)
                if not buttons:
                    buttons = _agent_buttons(reply.agent, lang)
            await _save_turn(user, chat.id, text, reply.text, followup=reply.followup, html=reply.html)
            await chat.send_message(
                reply.text, parse_mode="HTML" if reply.html else None, reply_markup=_markup(buttons))
            return True

        # --- Agentlar qo'llanmasi va o'z-o'zini o'rgatish (ai_agents/learning.py)

        TEACH_WAIT_SECONDS = 10 * 60

        def _remember_last(context, agent, text, result):
            """Oxirgi agent javobi — «✏️ O'rgatish» bosilsa, saboqqa kontekst bo'ladi."""
            context.user_data["ag_last"] = {"agent": agent, "text": text[:600], "result": (result or "")[:600]}

        def _agent_buttons(agent, lang):
            from apps.ai_agents import learning

            if agent not in learning.CATALOG or agent in learning.NOT_TRAINABLE:
                return []
            return [[(t("agent.btn_info", lang, name=t(f"agent.{agent}", lang)), f"ai:i:{agent}"),
                     (t("agent.btn_teach", lang), f"ai:t:{agent}")]]

        def _teach_only(lang):
            return [[(t("agent.btn_teach", lang), "ai:t:chat")]]

        def _take_teach(context):
            wait = context.user_data.pop("ag_teach", None)
            if wait and time.monotonic() - wait["at"] < TEACH_WAIT_SECONDS:
                return wait
            return None

        @sync_to_async
        def _learn(chat_id, wait, correction):
            from apps.ai_agents import learning

            user = _user_by_chat_sync(chat_id)
            if user is None:
                return None
            return learning.learn(user, wait["agent"], correction, wait.get("text", ""), wait.get("result", ""))

        async def _apply_teach(update, context, wait, correction, lang):
            await update.effective_chat.send_action("typing")
            rule = await _learn(update.effective_chat.id, wait, correction)
            if rule is None:
                await update.effective_chat.send_message(t("not_linked", lang))
            elif rule:
                from apps.ai_agents import learning

                await update.effective_chat.send_message(
                    t("agent.learned_ok", lang, name=learning.label(wait["agent"], lang), rule=rule))

        @sync_to_async
        def _guide(chat_id, action, arg, lang):
            from apps.ai_agents import learning

            user = _user_by_chat_sync(chat_id)
            if action == "f" and user and arg in learning.CATALOG:
                learning.forget(user, agent=arg)
            if action == "d" and user and arg.isdigit():
                learning.forget(user, pk=int(arg))
            if action in ("i", "f") and arg in learning.CATALOG:
                return learning.card(user, arg, lang)
            if action in ("l", "d") and user:
                return learning.learned_list(user, lang)
            return learning.overview(user, lang)

        async def agents_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
            """/agents — agentlar qanday ishlashi, nimalarni o'rgangani."""
            lang = await get_lang(update, context)
            text, buttons = await _guide(update.effective_chat.id, "o", "", lang)
            await update.message.reply_html(text, reply_markup=_markup(buttons))

        async def cancel_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
            lang = await get_lang(update, context)
            context.user_data.pop("ag_teach", None)
            await update.message.reply_text(t("agent.teach_cancelled", lang))

        async def ai_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
            """ai:o — umumiy; ai:i:<agent> — karta; ai:l — qoidalarim; ai:t:<agent> — o'rgatish;
            ai:f:<agent> — agent qoidalarini o'chirish; ai:d:<id> — bitta qoidani o'chirish."""
            from apps.ai_agents import learning

            query = update.callback_query
            await query.answer()
            lang = await get_lang(update, context)
            parts = query.data.split(":", 2)
            action, arg = parts[1] if len(parts) > 1 else "o", parts[2] if len(parts) > 2 else ""
            if action == "t":
                if await sync_to_async(_user_by_chat_sync)(update.effective_chat.id) is None:
                    await update.effective_chat.send_message(t("not_linked", lang))
                    return
                agent = arg if arg in learning.CATALOG else "chat"
                last = context.user_data.get("ag_last") or {}
                same = last.get("agent") == agent
                context.user_data["ag_teach"] = {
                    "agent": agent, "at": time.monotonic(),
                    "text": last.get("text", "") if same else "", "result": last.get("result", "") if same else "",
                }
                await update.effective_chat.send_message(
                    t("agent.teach_ask", lang, name=learning.label(agent, lang)))
                return
            text, buttons = await _guide(update.effective_chat.id, action, arg, lang)
            try:
                await query.edit_message_text(text, parse_mode="HTML", reply_markup=_markup(buttons))
            except Exception:  # xabar o'zgarmagan yoki juda eski — yangisini yuboramiz
                await update.effective_chat.send_message(text, parse_mode="HTML", reply_markup=_markup(buttons))

        async def ag_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
            """Agent amalini tasdiqlash/bekor qilish (moliya yozuvi)."""
            from apps.ai_agents import orchestrator

            query = update.callback_query
            await query.answer()
            lang = await get_lang(update, context)
            user = await sync_to_async(_user_by_chat_sync)(update.effective_chat.id)
            reply = await sync_to_async(orchestrator.confirm)(user, query.data, lang)
            if user is not None:
                await _save_turn(user, update.effective_chat.id, "", reply.text,
                                 followup=reply.followup, html=reply.html)
            try:
                await query.edit_message_reply_markup(reply_markup=None)
            except Exception:
                pass
            await _send_reply(update.effective_chat, reply, context)

        async def sg_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
            """Direktor: hujjatga imzo va muhr qo'yish yoki rad etish."""
            from apps.ai_agents import secretary

            query = update.callback_query
            await query.answer()
            lang = await get_lang(update, context)
            user = await sync_to_async(_user_by_chat_sync)(update.effective_chat.id)
            try:
                await query.edit_message_reply_markup(reply_markup=None)
            except Exception:
                pass
            reply = await sync_to_async(secretary.decide)(user, query.data, lang)
            await update.effective_chat.send_message(reply.text)

        async def ai_chat(update: Update, context: ContextTypes.DEFAULT_TYPE):
            """Matnli xabarga AI suhbat tarixi va platforma konteksti bilan javob beradi."""
            lang = await get_lang(update, context)
            text = update.message.text or ""
            await _handle_text(update, context, text, lang)

        async def _handle_waits(update, context, text):
            """Route explicit replies to their own task before consuming any pending prompt."""
            import re
            from apps.pult import dispatcher

            quoted = update.effective_message.reply_to_message
            if quoted and quoted.from_user and quoted.from_user.id == context.bot.id:
                header = (quoted.text or "").partition("\n")[0]
                match = re.match(r"^(?:📋|☀️).*?№(\d+)$", header)
                if match and dispatcher.DAY_ANSWER.fullmatch(text):
                    reply = await sync_to_async(dispatcher.day_answer)(
                        update.effective_chat.id, text, int(match[1]))
                    pending = context.user_data.get("pd_wait") or {}
                    if pending.get("a") == "days" and pending["n"] == int(match[1]):
                        context.user_data.pop("pd_wait", None)
                    await _send_reply(update.effective_chat, reply, context)
                    return True
            wait = (_take_wait(context, "decline") or _take_wait(context, "terms")
                    or _take_wait(context, "rework") or _take_wait(context, "days"))
            if wait:
                reply = await sync_to_async(dispatcher.handle_text)(update.effective_chat.id, wait, text)
                await _send_reply(update.effective_chat, reply, context)
                return True
            wait = _take_wait(context, "zr_amount")
            if wait:
                from apps.ai_agents import supply

                user = await sync_to_async(_user_by_chat_sync)(update.effective_chat.id)
                lang = await get_lang(update, context)
                reply = await sync_to_async(supply.set_amount)(user, wait["n"], text, lang)
                await _send_reply(update.effective_chat, reply, context)
                return True
            if not quoted and dispatcher.DAY_ANSWER.fullmatch(text):
                reply = await sync_to_async(dispatcher.day_answer)(update.effective_chat.id, text)
                if reply:
                    await _send_reply(update.effective_chat, reply, context)
                    return True
            return False

        async def coordinator_callback(update, context):
            from apps.ai_agents import telegram_coordinator

            query = update.callback_query
            await query.answer()
            chat = update.effective_chat
            if not chat or chat.type != "private" or query.from_user.id != chat.id:
                return
            user = await _get_user_by_chat_id(chat.id)
            replies = await sync_to_async(telegram_coordinator.callback)(user, query.data, chat.id)
            for reply in replies:
                await _send_reply(chat, reply, context)

        async def _handle_text(update, context, text, lang, voice_seconds=None):
            """Matn (yoki ovozdan olingan matn): kutilgan javob -> o'rgatish -> agent -> chat."""
            from apps.ai_agents import telegram_coordinator

            explicit = telegram_coordinator.PREFIX.match(text.strip())
            if not explicit and await _handle_waits(update, context, text):
                return
            teach = None if explicit else _take_teach(context)
            if teach:
                await _apply_teach(update, context, teach, text, lang)
                return
            chat = update.effective_chat
            user = await _get_user_by_chat_id(chat.id)
            if explicit and chat.type != "private":
                await chat.send_message("Koordinatorga shaxsiy chatda murojaat qiling.")
                return
            history, followup = await _load_conversation(user, chat.id)
            if chat.type == "private" and (explicit or not followup):
                replies = await sync_to_async(telegram_coordinator.handle)(user, text, chat.id, update.message.message_id)
                if replies:
                    for reply in replies:
                        await _send_reply(chat, reply, context)
                    return
            if user and await _orchestrate(chat, context, user, text, lang, history, followup):
                return
            await chat.send_action("typing")
            try:
                state, answer, documents, buttons = await _ai_answer(user, text, lang, history)
            except Exception:
                await chat.send_message(t("ai.error", lang))
                raise
            if state == AI_NOT_LINKED:
                await chat.send_message(t("ai.not_linked", lang))
            elif state == AI_RATE_LIMITED:
                await chat.send_message(t("ai.rate_limited", lang))
            elif state == AI_NOT_CONFIGURED or not answer:
                await chat.send_message(t("ai.not_configured", lang))
            else:
                said = f"[ovozli xabar, {voice_seconds}s] {text}" if voice_seconds else text
                _remember_last(context, "chat", text, answer)
                await chat.send_message(answer, reply_markup=_markup(buttons or _teach_only(lang)))
                await _save_turn(user, chat.id, said, answer)
                if documents:
                    await _send_found_documents(update, documents)

        VOICE_MAX_SECONDS = 180  # 3 daqiqa

        @sync_to_async
        def _transcribe(data, mime_type):
            from apps.ai_agents.services import stt_provider, transcribe

            if stt_provider() is None:
                return None, False
            return transcribe((data, mime_type)), True

        async def voice_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
            """Ovozli xabar -> matn (Whisper/Gemini/lokal) -> matn bilan bir xil yo'l:
            vazifa, to'lov, zayavka, doработка sababi, o'rgatish yoki chat (ТЗ: «голосом»)."""
            lang = await get_lang(update, context)
            voice = update.message.voice or update.message.audio
            if voice.duration and voice.duration > VOICE_MAX_SECONDS:
                await update.message.reply_text(t("voice.too_long", lang))
                return
            await update.effective_chat.send_action("typing")
            try:
                tg_file = await context.bot.get_file(voice.file_id)
                data = bytes(await tg_file.download_as_bytearray())
                transcript, configured = await _transcribe(data, voice.mime_type or "audio/ogg")
            except Exception:
                await update.message.reply_text(t("ai.error", lang))
                raise
            if not configured:
                await update.message.reply_text(t("voice.no_stt", lang))
                return
            if not transcript:
                await update.message.reply_text(t("voice.not_heard", lang))
                return
            # Foydalanuvchi nima eshitilganini ko'radi — xato bo'lsa tasdiqlamaydi.
            await update.message.reply_text(t("voice.heard", lang, text=transcript[:900]))
            await _handle_text(update, context, transcript, lang, voice_seconds=voice.duration)

        # --- Boshqaruv ekranlari (apps/ai_agents/control.py) ------------------

        CONTROL_SCREENS = {"menu.tasks": "tasks", "menu.load": "load", "menu.review": "review",
                           "menu.finance": "finance", "menu.journal": "journal", "menu.zavxoz": "zavxoz",
                           "menu.jobs": "jobs"}

        @sync_to_async
        def _control(chat_id, data, lang):
            from apps.ai_agents import control

            return control.handle_callback(_user_by_chat_sync(chat_id), data, lang)

        async def control_screen(update, context, screen):
            lang = await get_lang(update, context)
            for reply in await _control(update.effective_chat.id, f"ct:{screen}", lang):
                await _send_reply(update.effective_chat, reply, context)

        def _screen_cmd(screen):
            async def handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
                await control_screen(update, context, screen)
            return handler

        async def ct_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
            query = update.callback_query
            await query.answer()
            lang = await get_lang(update, context)
            for reply in await _control(update.effective_chat.id, query.data, lang):
                await _send_reply(update.effective_chat, reply, context)

        def _sync_reply(module, func):
            @sync_to_async
            def call(chat_id, data, lang):
                import importlib

                mod = importlib.import_module(module)
                return getattr(mod, func)(_user_by_chat_sync(chat_id), data, lang)
            return call

        _journal_cb = _sync_reply("apps.ai_agents.journal", "handle_callback")
        _kpi_cb = _sync_reply("apps.ai_agents.control", "publish_kpi")
        _supply_cb = _sync_reply("apps.ai_agents.supply", "decide")

        async def jr_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
            """Jurnal: ↩️ orqaga qaytarish (tasdiq bilan)."""
            query = update.callback_query
            await query.answer()
            lang = await get_lang(update, context)
            text, buttons = await _journal_cb(update.effective_chat.id, query.data, lang)
            if query.data.startswith(("jr:y:", "jr:n")):
                try:
                    await query.edit_message_reply_markup(reply_markup=None)
                except Exception:
                    pass
            await update.effective_chat.send_message(text, reply_markup=_markup(buttons))

        async def one_shot_callback(update, context, call):
            """Bir marta bosiladigan tugma: tugmalar olib tashlanadi, javob yuboriladi."""
            query = update.callback_query
            await query.answer()
            lang = await get_lang(update, context)
            reply = await call(update.effective_chat.id, query.data, lang)
            try:
                await query.edit_message_reply_markup(reply_markup=None)
            except Exception:
                pass
            await _send_reply(update.effective_chat, reply, context)

        async def kp_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
            """KPI: rahbar oy reytingini tasdiqlaydi -> hammaga e'lon."""
            await one_shot_callback(update, context, _kpi_cb)

        async def zr_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
            """Zavxoz zayavkasi: ✅ / ❌ (rahbar)."""
            await one_shot_callback(update, context, _supply_cb)

        async def post_init(app):
            # Telegram'ning chap pastki "Menu" tugmasidagi buyruqlar ro'yxati —
            # har bir interfeys tili uchun alohida o'rnatiladi.
            commands = {
                None: [  # standart (til aniqlanmaganda)
                    ("start", "Botni ishga tushirish"), ("tasks", "Vazifalarim"),
                    ("load", "Yuklama (rahbar)"), ("review", "Tekshiruvdagilar"),
                    ("finance", "Moliya (rahbar)"), ("zavxoz", "Zavxoz: zayavkalar"),
                    ("jobs", "Chizmalar navbati"), ("journal", "Agentlar jurnali"),
                    ("whoami", "Profil ma'lumotlari"),
                    ("report", "Kunlik hisobot (foiz)"), ("kpi", "KPI ballarim"),
                    ("agents", "AI agentlar va ularni o'rgatish"),
                    ("coordinator", "Koordinator · topshiriqlarni taqsimlash"),
                    ("link", "Hisobni ulash"), ("unlink", "Hisobni uzish"),
                    ("help", "Yordam"),
                ],
                "ru": [
                    ("start", "Запустить бота"), ("tasks", "Мои задачи"),
                    ("load", "Загрузка (руководитель)"), ("review", "На проверке"),
                    ("finance", "Финансы (руководитель)"), ("zavxoz", "Завхоз: заявки"),
                    ("jobs", "Очередь чертежей"), ("journal", "Журнал агентов"),
                    ("whoami", "Данные профиля"),
                    ("report", "Ежедневный отчёт (%)"), ("kpi", "Мои баллы KPI"),
                    ("agents", "AI-агенты и их обучение"),
                    ("coordinator", "Координатор · распределить задания"),
                    ("link", "Привязать аккаунт"), ("unlink", "Отвязать аккаунт"),
                    ("help", "Помощь"),
                ],
                "en": [
                    ("start", "Start the bot"), ("tasks", "My tasks"),
                    ("load", "Workload (manager)"), ("review", "To review"),
                    ("finance", "Finance (manager)"), ("zavxoz", "Office requests"),
                    ("jobs", "Drawing queue"), ("journal", "Agent log"),
                    ("whoami", "Profile info"),
                    ("report", "Daily report (%)"), ("kpi", "My KPI points"),
                    ("agents", "AI agents and teaching them"),
                    ("coordinator", "Coordinator · assign work"),
                    ("link", "Link account"), ("unlink", "Unlink account"),
                    ("help", "Help"),
                ],
            }
            for language_code, items in commands.items():
                await app.bot.set_my_commands(
                    [BotCommand(name, desc) for name, desc in items],
                    language_code=language_code,
                )

        async def watch_token(app):
            while True:
                await asyncio.sleep(self.TOKEN_POLL_SECONDS)
                try:
                    current = await sync_to_async(get_config)("TELEGRAM_BOT_TOKEN")
                except Exception:
                    continue
                if current != token:
                    restart["requested"] = True
                    app.stop_running()
                    return

        async def post_init_with_watch(app):
            await post_init(app)
            app.create_task(watch_token(app))

        application = (
            Application.builder().token(token).post_init(post_init_with_watch).build()
        )
        # group=-1: barcha xabar/buyruqlarni asosiy handlerlardan oldin jurnalga
        # yozadi, ularning ishlashiga xalaqit bermaydi.
        application.add_handler(TypeHandler(Update, record_update), group=-1)
        application.add_handler(CommandHandler("start", start))
        application.add_handler(CommandHandler("help", help_cmd))
        application.add_handler(CommandHandler("whoami", whoami))
        application.add_handler(CommandHandler("myinfo", whoami))
        application.add_handler(CommandHandler("link", link))
        application.add_handler(CommandHandler("unlink", unlink))
        application.add_handler(CommandHandler("report", pd_report))
        application.add_handler(CommandHandler("kpi", pd_kpi))
        application.add_handler(CommandHandler("agents", agents_cmd))
        application.add_handler(CommandHandler("coordinator", ai_chat))
        application.add_handler(CallbackQueryHandler(coordinator_callback, pattern=r"^co:"))
        application.add_handler(CommandHandler("cancel", cancel_cmd))
        for name in ("tasks", "load", "review", "finance", "zavxoz", "jobs", "journal"):
            application.add_handler(CommandHandler(name, _screen_cmd(name)))
        application.add_handler(CallbackQueryHandler(ct_callback, pattern=r"^ct:"))
        application.add_handler(CallbackQueryHandler(jr_callback, pattern=r"^jr:"))
        application.add_handler(CallbackQueryHandler(kp_callback, pattern=r"^kp:"))
        application.add_handler(CallbackQueryHandler(zr_callback, pattern=r"^zr:"))
        application.add_handler(CallbackQueryHandler(ai_callback, pattern=r"^ai:"))
        application.add_handler(MessageHandler(filters.Document.ALL | filters.PHOTO, receive_file))
        application.add_handler(MessageHandler(filters.VOICE | filters.AUDIO, voice_message))
        application.add_handler(CallbackQueryHandler(upload_step, pattern=r"^tgdoc:"))
        application.add_handler(CallbackQueryHandler(pd_callback, pattern=r"^pd:"))
        application.add_handler(CallbackQueryHandler(ag_callback, pattern=r"^ag:"))
        application.add_handler(CallbackQueryHandler(sg_callback, pattern=r"^sg:"))
        application.add_handler(CallbackQueryHandler(settings_callback, pattern=r"^settings:"))
        application.add_handler(CallbackQueryHandler(set_language, pattern=r"^setlang:"))
        application.add_handler(CallbackQueryHandler(start_language, pattern=r"^startlang:"))
        # Menyu tugmalari ai_chat'dan oldin turishi shart — aks holda tugma
        # matni AI'ga oddiy savol sifatida ketadi.
        application.add_handler(MessageHandler(filters.Text(all_menu_labels()), menu_router))
        application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, ai_chat))

        self.stdout.write(self.style.SUCCESS("Starting Telegram bot (long polling)..."))
        # Python 3.14 removed the implicit event-loop creation that
        # application.run_polling() relies on internally — create one explicitly.
        asyncio.set_event_loop(asyncio.new_event_loop())
        application.run_polling()
        return restart["requested"]
