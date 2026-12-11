from django.core.management.base import BaseCommand
from django.utils import timezone

from consultations.models import ConsultationSession
from consultations.services import bill_due_minutes


class Command(BaseCommand):
    help = "Bill all due minutes for active consultation sessions."

    def handle(self, *args, **options):
        session_ids = ConsultationSession.objects.filter(status=ConsultationSession.Status.IN_PROGRESS).values_list("id", flat=True)
        now = timezone.now()
        processed = 0
        for session_id in session_ids.iterator():
            bill_due_minutes(session_id, now=now)
            processed += 1
        self.stdout.write(self.style.SUCCESS(f"Processed {processed} active session(s)."))
