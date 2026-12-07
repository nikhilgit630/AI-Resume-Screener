from django.contrib import admin

from .models import AICache, ApiKey, Job, Resume


@admin.register(Job)
class JobAdmin(admin.ModelAdmin):
    list_display = ["title", "owner", "created_at"]
    exclude = ["embedding"]


@admin.register(Resume)
class ResumeAdmin(admin.ModelAdmin):
    list_display = ["filename", "job", "status", "score", "created_at"]
    list_filter = ["status"]
    exclude = ["embedding"]


@admin.register(ApiKey)
class ApiKeyAdmin(admin.ModelAdmin):
    list_display = ["name", "user", "prefix", "revoked", "last_used_at"]
    readonly_fields = ["prefix", "key_hash"]


@admin.register(AICache)
class AICacheAdmin(admin.ModelAdmin):
    list_display = ["kind", "model", "input_hash", "created_at"]
