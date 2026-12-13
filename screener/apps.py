import logging

from django.apps import AppConfig
from django.conf import settings


class ScreenerConfig(AppConfig):
    name = "screener"

    def ready(self):
        # Printed once at start-up, so `docker run` output and Cloud Run logs show which AI is active.
        if settings.AI_MODE == "gemini":
            logging.getLogger(__name__).info("AI mode: gemini (model=%s, embeddings=%s)",
                                             settings.GEMINI_MODEL, settings.GEMINI_EMBED_MODEL)
        else:
            logging.getLogger(__name__).warning("AI mode: FAKE (no GEMINI_API_KEY set) - keyword matcher only")

        db = settings.DATABASES["default"]
        if db["ENGINE"].endswith("sqlite3"):
            logging.getLogger(__name__).warning("Database: SQLite file (DATABASE_URL not set)")
        else:
            logging.getLogger(__name__).info("Database: PostgreSQL at %s:%s", db.get("HOST"), db.get("PORT"))
