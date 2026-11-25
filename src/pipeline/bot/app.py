"""The Telegram bot: search, changes, questions and invoice PDFs, for allowed users only."""

import asyncio
import logging

from sqlalchemy.orm import Session, sessionmaker
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters

from pipeline.bot.format import (
    format_answer,
    format_books,
    format_changes,
    format_invoice,
    is_authorized,
    unauthorized_message,
)
from pipeline.catalog.search import list_categories, parse_query, search_books
from pipeline.catalog.store import latest_changes
from pipeline.config import Settings
from pipeline.db.session import open_db
from pipeline.extraction.pdf import InvalidPDFError, NoTextLayerError
from pipeline.extraction.service import process_invoice
from pipeline.llm.base import ConfigError, LLMClient, LLMError, LLMUnavailableError
from pipeline.llm.factory import get_llm
from pipeline.rag.answer import answer_question
from pipeline.rag.retrievers import Retriever, build_retriever

log = logging.getLogger(__name__)

HELP = """Commands:
/search <text> - find books, e.g. /search poetry under 20 with 4 stars
/changes - latest price and stock changes
/ask <question> - ask the shop handbook, e.g. /ask how long do I have to return a book?
Send an invoice PDF to extract and check it.
Any other message is treated as a question."""

USER_ERRORS = (InvalidPDFError, NoTextLayerError, LLMUnavailableError, ConfigError, LLMError)
SORRY = "Sorry, something went wrong. Please try again."


class Handlers:
    """Each handler checks the allow-list first and runs blocking work in a thread."""

    def __init__(
        self,
        settings: Settings,
        llm: LLMClient | None = None,
        retriever: Retriever | None = None,
    ):
        self.settings = settings
        self._llm = llm
        self._retriever = retriever
        self._sessions: sessionmaker[Session] | None = None

    def sessions(self) -> sessionmaker[Session]:
        if self._sessions is None:
            self._sessions = open_db(self.settings)
        return self._sessions

    def llm(self) -> LLMClient:
        if self._llm is None:
            self._llm = get_llm(self.settings)
        return self._llm

    def retriever(self) -> Retriever:
        if self._retriever is None:
            self._retriever = build_retriever(self.settings)
        return self._retriever

    async def _allowed(self, update: Update) -> bool:
        user_id = update.effective_user.id if update.effective_user else None
        if is_authorized(user_id, self.settings.telegram_allowed_user_ids):
            return True
        if update.effective_message:
            await update.effective_message.reply_text(unauthorized_message(user_id))
        return False

    async def _reply_with(self, update: Update, work, *args) -> None:
        try:
            text = await asyncio.to_thread(work, *args)
        except USER_ERRORS as exc:
            text = str(exc)
        except Exception:
            log.exception("Bot request failed")
            text = SORRY
        await update.effective_message.reply_text(text)

    async def help(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if await self._allowed(update):
            await update.effective_message.reply_text(HELP)

    async def search(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not await self._allowed(update):
            return
        query = " ".join(context.args or [])
        if not query:
            await update.effective_message.reply_text("Usage: /search poetry under 20")
            return
        await self._reply_with(update, self._search, query)

    async def changes(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if await self._allowed(update):
            await self._reply_with(update, self._changes)

    async def ask(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not await self._allowed(update):
            return
        question = " ".join(context.args or [])
        if not question:
            await update.effective_message.reply_text("Usage: /ask how much is standard delivery?")
            return
        await self._reply_with(update, self._answer, question)

    async def text(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if await self._allowed(update):
            await self._reply_with(update, self._answer, update.effective_message.text)

    async def document(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not await self._allowed(update):
            return
        document = update.effective_message.document
        limit = self.settings.max_upload_mb * 1024 * 1024
        if document.file_size and document.file_size > limit:
            await update.effective_message.reply_text(
                f"File is larger than {self.settings.max_upload_mb} MB."
            )
            return
        try:
            telegram_file = await document.get_file()
            data = bytes(await telegram_file.download_as_bytearray())
        except Exception:
            log.exception("Could not download the document")
            await update.effective_message.reply_text(SORRY)
            return
        await self._reply_with(update, self._invoice, document.file_name or "invoice.pdf", data)

    def _search(self, query: str) -> str:
        with self.sessions()() as session:
            filters = parse_query(query, self.llm(), list_categories(session))
            return format_books(search_books(session, filters, limit=10))

    def _changes(self) -> str:
        with self.sessions()() as session:
            changes = latest_changes(session, limit=50)
            if not changes:
                return (
                    "No changes recorded yet. Run `pipeline scrape` twice, "
                    "or `pipeline simulate-changes` for a demo."
                )
            return format_changes(changes)

    def _answer(self, question: str) -> str:
        return format_answer(answer_question(question, self.retriever(), self.llm()))

    def _invoice(self, file_name: str, data: bytes) -> str:
        with self.sessions()() as session:
            invoice, created = process_invoice(
                session, file_name, data, self.llm(), self.settings.invoice_fixtures_dir
            )
            return format_invoice(invoice, duplicate=not created)


async def _log_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    log.error("Unhandled bot error", exc_info=context.error)


def build_application(settings: Settings) -> Application:
    application = Application.builder().token(settings.telegram_bot_token).build()
    handlers = Handlers(settings)
    application.add_handler(CommandHandler(["start", "help"], handlers.help))
    application.add_handler(CommandHandler("search", handlers.search))
    application.add_handler(CommandHandler("changes", handlers.changes))
    application.add_handler(CommandHandler("ask", handlers.ask))
    application.add_handler(MessageHandler(filters.Document.PDF, handlers.document))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handlers.text))
    application.add_error_handler(_log_error)
    return application
