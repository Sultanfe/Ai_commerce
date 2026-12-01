from django.core.management.base import BaseCommand, CommandError

from product.ai.client import AIUnavailable, generate_text


class Command(BaseCommand):
    help = "Check that the configured AI provider can generate a response."

    def handle(self, *args, **options):
        try:
            output = generate_text(
                "Reply with a short greeting.",
                "Say hello.",
            )
        except AIUnavailable as exc:
            raise CommandError(f"AI smoke test failed: {exc}") from exc
        if not output.strip():
            raise CommandError("AI smoke test failed: provider returned an empty response.")
        self.stdout.write(self.style.SUCCESS("AI smoke test succeeded."))
