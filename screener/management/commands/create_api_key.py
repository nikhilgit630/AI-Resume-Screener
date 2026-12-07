from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from screener.models import ApiKey


class Command(BaseCommand):
    help = "Create an API key for a user:  python manage.py create_api_key <username> [--name NAME]"

    def add_arguments(self, parser):
        parser.add_argument("username")
        parser.add_argument("--name", default="cli")

    def handle(self, username, name, **opts):
        try:
            user = get_user_model().objects.get(username=username)
        except get_user_model().DoesNotExist:
            raise CommandError(f"No user '{username}'. Create one with createsuperuser first.")
        _, raw = ApiKey.create_for(user, name)
        self.stdout.write(self.style.SUCCESS(f"API key (shown once, save it now):\n{raw}"))
