"""Find/request to join an existing family.

Signed-up user searches by name (no phone exposure, phone-like
queries match nothing), an existing adult member approves/declines
in-app or on WhatsApp, approval merges history into one family
(one number, one family). Fictional people/555 numbers only.
"""
import json
from datetime import timedelta

from django.utils import timezone

from apps.communications.inbound import handle_button_payload
from apps.communications.models import NotificationLog, WhatsAppPhoneSuppression
from apps.communications.providers import button_payload
from apps.families.models import Family, FamilyJoinRequest, FamilyMember
from apps.programs.models import Program
from apps.shelters.models import Shelter
from apps.shifts.models import ServiceRecord

from .tests import AnnalakshmiAPITestCase, join_program, make_user
from .tests_roles import auth


class FamilyJoinRequestTests(AnnalakshmiAPITestCase):
    def setUp(self):
        self.program = Program.objects.create(
            name="Annalakshmi", slug="annalakshmi-join-test")
        self.shelter = Shelter.objects.create(
            program=self.program, name="Porchlight", meals_needed=50)
        # Existing family: two adults (one with a login), one child.
        self.approver = make_user("+14255550101", "Ananya Sharma")
        self.target = Family.objects.create(
            name="Sharma family", home_address="9 Private Lane")
        self.ananya = FamilyMember.objects.create(
            family=self.target, user=self.approver, name="Ananya Sharma",
            relationship="self", phone="+14255550101",
            phone_verified=True, is_primary=True)
        self.rohan = FamilyMember.objects.create(
            family=self.target, name="Rohan Sharma",
            relationship="spouse", phone="+14255550102")
        self.child = FamilyMember.objects.create(
            family=self.target, name="Kabir Sharma",
            relationship="child", is_minor_override=True)
        join_program(self.target, self.program)
        ServiceRecord.objects.create(
            family=self.target, shelter=self.shelter,
            service_date=timezone.localdate() - timedelta(days=30),
            meals_served=50)
        # Signed-up spouse who registered alone, with own history.
        self.requester = make_user("+14255550103", "Priya Sharma")
        self.own_family = Family.objects.create(name="My family")
        self.priya = FamilyMember.objects.create(
            family=self.own_family, user=self.requester,
            name="Priya Sharma", relationship="self",
            phone="+14255550103", phone_verified=True, is_primary=True)
        join_program(self.own_family, self.program)
        ServiceRecord.objects.create(
            family=self.own_family, shelter=self.shelter,
            service_date=timezone.localdate() - timedelta(days=10),
            meals_served=45)
        auth(self.client, self.requester)

    def search(self, q):
        return self.client.get("/api/v1/families/search/", {"q": q})

    def request_join(self, family=None, **extra):
        body = {"family_id": str((family or self.target).id),
                "relationship": "spouse",
                "message": "I am Rohan's sister-in-law, just signed up."}
        body.update(extra)
        return self.client.post("/api/v1/families/join-requests/",
                                body, format="json")

    # -- search privacy -------------------------------------------------
    def test_search_by_family_and_adult_name_no_phone_exposure(self):
        for q in ("Sharma", "Ananya", "Rohan"):
            resp = self.search(q)
            self.assertEqual(resp.status_code, 200, resp.data)
            ids = [r["id"] for r in resp.data["results"]]
            self.assertIn(str(self.target.id), ids, q)
            blob = json.dumps(resp.data)
            for leaked in ("+14255550101", "+14255550102", "5550101",
                           "Private Lane", "example.invalid", "Kabir"):
                self.assertNotIn(leaked, blob, q)
        result = [r for r in self.search("Sharma").data["results"]
                  if r["id"] == str(self.target.id)][0]
        self.assertEqual(result["name"], "Sharma family")
        self.assertNotIn("city", result)
        self.assertNotIn("area", result)
        self.assertEqual(result["adult_first_names"],
                         ["Ananya", "Rohan"])
        self.assertFalse(result["already_requested"])

    def test_search_never_matches_phone_or_minor_name(self):
        for q in ("+14255550101", "4255550101", "(425) 555-0101",
                  "Kabir"):
            resp = self.search(q)
            self.assertEqual(resp.status_code, 200, resp.data)
            self.assertNotIn(str(self.target.id),
                             [r["id"] for r in resp.data["results"]], q)

    def test_search_short_query_and_signed_out_refused(self):
        resp = self.search("Sh")
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.data["code"], "query_too_short")
        self.client.credentials()
        self.assertIn(self.search("Sharma").status_code, (401, 403))

    def test_search_excludes_own_and_placeholder_families(self):
        resp = self.search("family")
        ids = [r["id"] for r in resp.data["results"]]
        self.assertNotIn(str(self.own_family.id), ids)
        self.assertIn(str(self.target.id), ids)

    # -- request + notify ------------------------------------------------
    def test_request_notifies_adult_members_on_whatsapp(self):
        resp = self.request_join()
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(resp.data["status"], "pending")
        self.assertEqual(resp.data["family"]["name"], "Sharma family")
        self.assertNotIn("5550101", json.dumps(resp.data))
        logs = NotificationLog.objects.filter(
            template="family_join_request")
        self.assertEqual({log.phone for log in logs},
                         {"+14255550101", "+14255550102"})
        for log in logs:
            buttons = log.payload["button_payloads"]
            self.assertEqual(len(buttons), 2)
            self.assertIn(":family_join:approve:", buttons[0])
            self.assertIn(":family_join:decline:", buttons[1])
            self.assertNotIn("+14255550103", log.body)
        # One open request per person.
        resp = self.request_join()
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(resp.data["code"], "request_already_pending")
        result = [r for r in self.search("Sharma").data["results"]
                  if r["id"] == str(self.target.id)][0]
        self.assertTrue(result["already_requested"])

    def test_request_own_family_and_unknown_family_refused(self):
        resp = self.request_join(family=self.own_family)
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(resp.data["code"], "already_your_family")
        resp = self.client.post(
            "/api/v1/families/join-requests/",
            {"family_id": "00000000-0000-0000-0000-000000000001"},
            format="json")
        self.assertEqual(resp.status_code, 404)

    def test_established_family_cannot_be_merged_by_one_person(self):
        FamilyMember.objects.create(
            family=self.own_family, name="Dev Sharma",
            relationship="spouse", phone="+14255550104")
        resp = self.request_join()
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(resp.data["code"], "established_family")
        self.assertFalse(FamilyJoinRequest.objects.exists())

    def test_opted_out_adult_not_messaged_other_adult_is(self):
        # WhatsApp-off adult: no WhatsApp, but inbox still lands.
        WhatsAppPhoneSuppression.objects.create(phone="+14255550101")
        self.assertEqual(self.request_join().status_code, 201)
        logs = {log.phone: log for log in NotificationLog.objects.filter(
            template="family_join_request")}
        self.assertEqual(logs["+14255550101"].status, "blocked")
        self.assertNotEqual(logs["+14255550102"].status, "blocked")

    # -- in-app approve / decline ---------------------------------------
    def test_approver_sees_request_without_requester_phone(self):
        self.request_join()
        auth(self.client, self.approver)
        resp = self.client.get("/api/v1/families/me/join-requests/")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(len(resp.data["results"]), 1)
        item = resp.data["results"][0]
        self.assertEqual(item["requester_name"], "Priya Sharma")
        self.assertEqual(item["adults_joining"], 1)
        self.assertEqual(item["children_joining"], 0)
        self.assertNotIn("5550103", json.dumps(resp.data))
        # The requester has no incoming requests on their own family.
        auth(self.client, self.requester)
        resp = self.client.get("/api/v1/families/me/join-requests/")
        self.assertEqual(resp.data["results"], [])

    def test_in_app_approve_merges_history_one_number_one_family(self):
        request_id = self.request_join().data["id"]
        auth(self.client, self.approver)
        with self.captureOnCommitCallbacks(execute=True):
            resp = self.client.post(
                f"/api/v1/families/join-requests/{request_id}/approve/",
                {}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["status"], "approved")
        self.assertTrue(resp.data["merged"])
        # Requester's family record is gone; history counts together.
        self.assertFalse(Family.objects.filter(
            pk=self.own_family.pk).exists())
        self.assertEqual(ServiceRecord.objects.filter(
            family=self.target).count(), 2)
        self.assertEqual(
            sum(r.meals_served for r in ServiceRecord.objects.filter(
                family=self.target)), 95)
        # Exactly one member carries the requester's number, in the
        # target family, linked to their login.
        members = FamilyMember.objects.filter(phone="+14255550103")
        self.assertEqual(members.count(), 1)
        member = members.get()
        self.assertEqual(member.family, self.target)
        self.assertEqual(member.user, self.requester)
        self.assertEqual(member.relationship, "spouse")
        self.assertFalse(member.is_primary)
        join_request = FamilyJoinRequest.objects.get(pk=request_id)
        self.assertEqual(join_request.decided_via, "app")
        self.assertEqual(join_request.decided_by_member, self.ananya)
        # Requester is told, and now signs into the Sharma family.
        self.assertTrue(NotificationLog.objects.filter(
            phone="+14255550103", template="family_join_decision").exists())
        auth(self.client, self.requester)
        mine = self.client.get("/api/v1/families/join-requests/mine/")
        self.assertEqual(mine.data["results"][0]["status"], "approved")
        my_family = self.client.get("/api/v1/families/me/")
        self.assertEqual(my_family.data["id"], str(self.target.id))
        # Deciding again is a stale 409, never a second merge.
        auth(self.client, self.approver)
        resp = self.client.post(
            f"/api/v1/families/join-requests/{request_id}/approve/",
            {}, format="json")
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(resp.data["code"], "already_decided")

    def test_in_app_decline_changes_nothing_and_allows_reask(self):
        request_id = self.request_join().data["id"]
        auth(self.client, self.approver)
        resp = self.client.post(
            f"/api/v1/families/join-requests/{request_id}/decline/",
            {}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["status"], "declined")
        self.assertTrue(Family.objects.filter(
            pk=self.own_family.pk).exists())
        self.priya.refresh_from_db()
        self.assertEqual(self.priya.family, self.own_family)
        self.assertEqual(ServiceRecord.objects.filter(
            family=self.target).count(), 1)
        auth(self.client, self.requester)
        mine = self.client.get("/api/v1/families/join-requests/mine/")
        self.assertEqual(mine.data["results"][0]["status"], "declined")
        self.assertEqual(self.request_join().status_code, 201)

    def test_stranger_and_requester_cannot_approve(self):
        request_id = self.request_join().data["id"]
        # Requester approving their own request.
        resp = self.client.post(
            f"/api/v1/families/join-requests/{request_id}/approve/",
            {}, format="json")
        self.assertEqual(resp.status_code, 403)
        # Adult of an unrelated family.
        stranger = make_user("+14255550105", "Meera Nair")
        other = Family.objects.create(name="Nair family")
        FamilyMember.objects.create(
            family=other, user=stranger, name="Meera Nair",
            relationship="self", phone="+14255550105", is_primary=True)
        auth(self.client, stranger)
        resp = self.client.post(
            f"/api/v1/families/join-requests/{request_id}/approve/",
            {}, format="json")
        self.assertEqual(resp.status_code, 403)
        self.assertTrue(FamilyJoinRequest.objects.filter(
            pk=request_id, status="pending").exists())

    def test_withdraw_then_approve_is_stale(self):
        request_id = self.request_join().data["id"]
        auth(self.client, self.approver)
        resp = self.client.post(
            f"/api/v1/families/join-requests/{request_id}/withdraw/",
            {}, format="json")
        self.assertEqual(resp.status_code, 403)  # not the requester
        auth(self.client, self.requester)
        resp = self.client.post(
            f"/api/v1/families/join-requests/{request_id}/withdraw/",
            {}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["status"], "withdrawn")
        auth(self.client, self.approver)
        resp = self.client.post(
            f"/api/v1/families/join-requests/{request_id}/approve/",
            {}, format="json")
        self.assertEqual(resp.status_code, 409)

    # -- WhatsApp approve / decline --------------------------------------
    def test_whatsapp_approve_by_adult_member_without_login(self):
        request_id = self.request_join().data["id"]
        payload = button_payload("family_join", "approve", request_id)
        # Requester's own tap and an unknown number do nothing.
        for phone in ("+14255550103", "+14255550199"):
            result = handle_button_payload(phone, payload)
            self.assertNotEqual(result["action"], "family_join_approved")
            self.assertTrue(FamilyJoinRequest.objects.filter(
                pk=request_id, status="pending").exists())
        # Rohan has no login; his number is the credential.
        result = handle_button_payload("+14255550102", payload)
        self.assertEqual(result["action"], "family_join_approved")
        join_request = FamilyJoinRequest.objects.get(pk=request_id)
        self.assertEqual(join_request.decided_via, "whatsapp")
        self.assertEqual(join_request.decided_by_member, self.rohan)
        self.priya.refresh_from_db()
        self.assertEqual(self.priya.family, self.target)
        self.assertFalse(Family.objects.filter(
            pk=self.own_family.pk).exists())

    def test_whatsapp_decline_by_adult_member(self):
        request_id = self.request_join().data["id"]
        result = handle_button_payload(
            "+14255550101",
            button_payload("family_join", "decline", request_id))
        self.assertEqual(result["action"], "family_join_declined")
        self.priya.refresh_from_db()
        self.assertEqual(self.priya.family, self.own_family)

    # -- requester with no family record yet -----------------------------
    def test_no_family_requester_joins_as_new_member(self):
        newcomer = make_user("+14255550106", "Asha Verma")
        auth(self.client, newcomer)
        resp = self.client.post(
            "/api/v1/families/join-requests/",
            {"family_id": str(self.target.id),
             "relationship": "parent"}, format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        auth(self.client, self.approver)
        resp = self.client.post(
            f"/api/v1/families/join-requests/{resp.data['id']}/approve/",
            {}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        member = FamilyMember.objects.get(phone="+14255550106")
        self.assertEqual(member.family, self.target)
        self.assertEqual(member.user, newcomer)
        self.assertEqual(member.relationship, "parent")
        self.assertTrue(member.phone_verified)

    def test_approve_claims_unlinked_member_with_same_number(self):
        # Family added the number before the person signed up.
        unlinked = FamilyMember.objects.create(
            family=self.target, name="Priya Sharma",
            relationship="spouse", phone="+14255550107")
        newcomer = make_user("+14255550107", "Priya Sharma")
        auth(self.client, newcomer)
        resp = self.client.post(
            "/api/v1/families/join-requests/",
            {"family_id": str(self.target.id)}, format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        auth(self.client, self.approver)
        self.client.post(
            f"/api/v1/families/join-requests/{resp.data['id']}/approve/",
            {}, format="json")
        members = FamilyMember.objects.filter(phone="+14255550107")
        self.assertEqual(members.count(), 1)
        self.assertEqual(members.get().pk, unlinked.pk)
        self.assertEqual(members.get().user, newcomer)

# CI trigger: family join requests.
