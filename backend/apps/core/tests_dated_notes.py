"""Dated notes on shelters and signups. Fictional data only."""
from datetime import timedelta
from importlib import import_module

from django.apps import apps
from django.utils import timezone

from apps.programs.models import ProgramSupervisor, get_default_program
from apps.shelters.models import Shelter
from apps.shifts.models import Shift

from .tests import AnnalakshmiAPITestCase, join_program, make_family, make_user
from .tests_roles import auth


class DatedNotesTests(AnnalakshmiAPITestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.program = get_default_program()
        self.shelter = Shelter.objects.create(
            name="Example Shelter", slug="example-shelter",
            address="1 Example Avenue", program=self.program,
            notes="Use the side door.")
        self.shift = Shift.objects.create(
            shelter=self.shelter, date=self.today + timedelta(days=7))
        self.organizer = make_user("+14255550701", "Organizer")
        ProgramSupervisor.objects.create(
            program=self.program, user=self.organizer)
        self.volunteer = make_user("+14255550702", "Volunteer")
        family, _ = make_family(
            "Volunteer Family", phone=self.volunteer.phone,
            user=self.volunteer)
        join_program(family, self.program)

    def test_closing_note_has_date_kind_and_text(self):
        auth(self.client, self.organizer)
        with self.assertLogs("apps.shifts.services", "WARNING") as logs:
            resp = self.client.post(
                f"/api/v1/shelters/{self.shelter.id}/closure/",
                {"note": "Renovation"}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        line = f"[{self.today.isoformat()} shelter_closure] Renovation"
        self.shelter.refresh_from_db()
        self.shift.refresh_from_db()
        self.assertEqual(
            self.shelter.notes, f"Use the side door.\n{line}")
        self.assertEqual(self.shift.notes, line)
        # Who did it is kept in the server log, by user id.
        self.assertTrue(any(
            f"shelter {self.shelter.pk} by user {self.organizer.pk}" in row
            for row in logs.output), logs.output)
        self.assertNotIn(self.organizer.phone, "".join(logs.output))

        auth(self.client, self.volunteer)
        for path in (f"shelters/{self.shelter.id}/",
                     f"shelters/{self.shelter.id}/detail/",
                     f"shelters/?program={self.program.slug}",
                     f"shifts/{self.shift.id}/"):
            resp = self.client.get(f"/api/v1/{path}")
            self.assertEqual(resp.status_code, 200, path)
            self.assertNotIn(
                self.organizer.phone, resp.content.decode(), path)

    def test_saved_notes_are_rewritten(self):
        typed = "[2027-01-01 delivery by 5 pm] Ring the bell by door 2"
        old = (f"{typed}\n"
               "[2026-12-30 shelter_closure by +14255550701] Renovation\n"
               "[2026-12-31 no_show by +14255550701] Seen by staff")
        Shelter.objects.filter(pk=self.shelter.pk).update(notes=old)
        Shift.objects.filter(pk=self.shift.pk).update(notes=old)
        import_module(
            "apps.shelters.migrations.0007_dated_note_format"
        ).rewrite(apps, None)
        for row in (self.shelter, self.shift):
            row.refresh_from_db()
            self.assertEqual(
                row.notes,
                f"{typed}\n[2026-12-30 shelter_closure] Renovation\n"
                "[2026-12-31 no_show] Seen by staff")
