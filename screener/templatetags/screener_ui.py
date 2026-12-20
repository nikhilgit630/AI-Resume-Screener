"""Small template helpers for the dashboard."""
from django import template

from ..stats import BUCKET_LABELS

register = template.Library()

ICONS = {"shortlisted": "✓", "review": "?", "rejected": "✕", "failed": "!", "pending": "…"}


@register.filter
def get(mapping, key):
    """{{ counts|get:"shortlisted" }}"""
    try:
        return mapping.get(key) if hasattr(mapping, "get") else getattr(mapping, key)
    except (AttributeError, TypeError):
        return None


@register.filter
def pct(value, total):
    """Share of total as a 0-100 number, for widths and labels."""
    try:
        return round(100 * float(value) / float(total), 1) if total else 0
    except (TypeError, ValueError):
        return 0


@register.filter
def bucket_label(bucket):
    return BUCKET_LABELS.get(bucket, str(bucket).title())


@register.filter
def bucket_icon(bucket):
    return ICONS.get(bucket, "•")


@register.filter
def initials(name):
    parts = [p for p in str(name or "").replace("_", " ").replace(".", " ").split() if p[:1].isalpha()]
    return ("".join(p[0] for p in parts[:2]) or "?").upper()
