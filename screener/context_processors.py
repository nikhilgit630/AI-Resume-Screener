from django.conf import settings


def ai_mode(request):
    """Makes `ai_mode` / `ai_model` available in every template (shown in the header)."""
    return {
        "ai_mode": settings.AI_MODE,
        "ai_model": settings.GEMINI_MODEL if settings.AI_MODE == "gemini" else "keyword matcher",
    }
