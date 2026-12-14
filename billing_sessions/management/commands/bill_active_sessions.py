"""Management command to run synchronous per-minute billing across active sessions."""

from django.core.management.base import BaseCommand

from billing_sessions.services import bill_all_active_sessions


class Command(BaseCommand):
    help = "Run synchronous per-minute billing for all active (in_progress) sessions."

    def handle(self, *args, **options):
        results = bill_all_active_sessions()
        self.stdout.write(
            self.style.SUCCESS(f"Processed {len(results)} active session(s).")
        )
        for res in results:
            status_msg = (
                f"AUTO-ENDED ({res.end_reason})" if res.session_ended else "ACTIVE"
            )
            self.stdout.write(
                f"  Session #{res.session_id}: +{res.newly_billed_minutes} min "
                f"(charged {res.amount_charged}), balance={res.wallet_balance}, status={status_msg}"
            )
