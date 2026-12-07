"""API key authentication for DRF.

Clients send:   Authorization: Api-Key rs_xxxxxxxx
       or:      X-API-Key: rs_xxxxxxxx
"""
from django.utils import timezone
from rest_framework import authentication, exceptions

from .models import ApiKey


class ApiKeyAuthentication(authentication.BaseAuthentication):
    keyword = "Api-Key"

    def authenticate(self, request):
        raw = request.headers.get("X-API-Key")
        if not raw:
            header = request.headers.get("Authorization", "")
            if not header.startswith(self.keyword + " "):
                return None  # let other authenticators (session) try
            raw = header[len(self.keyword) + 1:].strip()

        try:
            key = ApiKey.objects.select_related("user").get(key_hash=ApiKey.hash(raw), revoked=False)
        except ApiKey.DoesNotExist:
            raise exceptions.AuthenticationFailed("Invalid or revoked API key")

        ApiKey.objects.filter(pk=key.pk).update(last_used_at=timezone.now())
        return (key.user, key)

    def authenticate_header(self, request):
        return self.keyword
