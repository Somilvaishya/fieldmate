"""Phase 10, the low-severity findings L1-L15: each test is a hole that was open and is now shut.

The medium and high findings live in `test_security`; this module shares its fixture.
"""

import inspect
from unittest.mock import patch

import frappe
from frappe.utils import add_days, add_to_date, now_datetime, today

from fieldmate.api import auth as auth_api
from fieldmate.api import dashboard as dashboard_api
from fieldmate.api import sync as sync_api
from fieldmate.api import target as target_api
from fieldmate.api import visit as visit_api
from fieldmate.api._base import FieldMateError
from fieldmate.services import catalogue as catalogue_service
from fieldmate.services import field_user as field_user_service
from fieldmate.services import files as file_service
from fieldmate.services import importer as importer_service
from fieldmate.services import order as order_service
from fieldmate.services import outlet as outlet_service
from fieldmate.services import sync as sync_service
from fieldmate.services import team as team_service
from fieldmate.tests.test_security import SecurityFixture


def bare(doctype, **fields):
	"""A row written straight to its table: these tests are about who may read it, not making it."""
	doc = frappe.new_doc(doctype)
	# A creation time first: without one, `db_insert` stamps `owner` with the session user and
	# whatever owner the test named is lost.
	doc.creation = doc.modified = now_datetime()
	doc.update(fields)
	doc.name = fields.get("name") or frappe.generate_hash(length=12)
	doc.db_insert()
	return doc.name


class LowFixture(SecurityFixture):
	def stranger(self):
		"""A rep in a territory this fixture's rep has nothing to do with."""
		return self.make_field_user(territory=self.make_territory())

	def row(self, doctype, **fields):
		return self.track(doctype, bare(doctype, **fields))


class TestL1AHandsetInUseStaysWithItsRep(LowFixture):
	def device(self, last_seen):
		uuid = self.uid("dev")
		self.row("FieldMate Device Registry", name=uuid, device_uuid=uuid, user=self.rep.user,
		         status="Active", registered_on=last_seen, last_seen_on=last_seen)
		return uuid

	def test_a_phone_used_today_cannot_be_taken_over(self):
		uuid = self.device(now_datetime())
		other = self.stranger()
		with self.assertRaises(FieldMateError) as ctx:
			self.as_user(other.user, sync_api._register, uuid)
		self.assertEqual(ctx.exception.code, "DEVICE_MISMATCH")
		self.assertEqual(frappe.db.get_value("FieldMate Device Registry", uuid, "user"),
		                 self.rep.user)

	def test_a_quiet_phone_changes_hands_and_says_so(self):
		uuid = self.device(add_to_date(now_datetime(), hours=-13))
		other = self.stranger()
		self.as_user(other.user, sync_api._register, uuid)
		row = frappe.db.get_value("FieldMate Device Registry", uuid, ["user", "notes"], as_dict=True)
		self.assertEqual(row.user, other.user)
		self.assertIn("handed over", row.notes)


class TestL2OneWayToCloseAConflict(LowFixture):
	def conflict(self):
		return self.row("FieldMate Sync Conflict", user=self.rep.user, status="Open",
		                client_uuid=self.uid("CU"),
		                conflict_type="Validation Failed", reference_doctype="FieldMate Visit",
		                resolution_notes="the original error")

	def resolve(self, user, name, resolution, notes=None):
		return self.as_user(user, inspect.unwrap(sync_api.resolve_conflict),
		                    name=name, resolution=resolution, notes=notes)

	def test_somebody_elses_conflict_is_refused(self):
		name = self.conflict()
		with self.assertRaises(frappe.PermissionError):
			self.resolve(self.another_area_manager(), name, "Discarded")

	def test_keep_client_is_refused(self):
		name = self.conflict()
		with self.assertRaises(frappe.ValidationError):
			self.resolve(self.my_area_manager(), name, "Keep Client")

	def test_the_original_error_survives_the_managers_note(self):
		name = self.conflict()
		self.resolve(self.my_area_manager(), name, "Discarded", notes="phone was reset")
		notes = frappe.db.get_value("FieldMate Sync Conflict", name, "resolution_notes")
		self.assertIn("the original error", notes)
		self.assertIn("phone was reset", notes)


class TestL3ARepSeesOnlyTheirOwnSchemeLedger(LowFixture):
	def test_rows(self):
		mine = self.row("FieldMate Scheme Ledger", field_user=self.rep.name)
		theirs = self.row("FieldMate Scheme Ledger", field_user=self.stranger().name)

		def visible():
			return set(frappe.get_list("FieldMate Scheme Ledger",
			                           filters={"name": ["in", [mine, theirs]]}, pluck="name"))

		self.assertEqual(self.as_user(self.rep.user, visible), {mine})
		self.assertFalse(frappe.has_permission("FieldMate Scheme Ledger", "read", doc=theirs,
		                                       user=self.rep.user))
		self.assertEqual(self.as_user(self.my_area_manager(), visible), {mine, theirs},
		                 "claims are built across reps, so managers keep the full view")


class TestL4APhotoMustBeYourOwn(LowFixture):
	def file(self, owner):
		url = f"/private/files/{self.uid('pic')}.jpg"
		self.row("File", file_name=url.rsplit("/", 1)[1], file_url=url, is_private=1, owner=owner)
		return url

	def attach(self, url):
		return self.as_user(self.rep.user, file_service.attach_photo, url, "x",
		                    "FieldMate Visit", "NOT-A-VISIT", "check_in_photo")

	def test_somebody_elses_file_is_refused(self):
		with self.assertRaises(frappe.PermissionError):
			self.attach(self.file(self.stranger().user))

	def test_a_file_you_uploaded_is_kept(self):
		url = self.file(self.rep.user)
		self.assertEqual(self.attach(url), url)


class TestL5AnOrdersVisitAndBranchAreChecked(LowFixture):
	def test_a_colleagues_visit_is_refused(self):
		theirs = self.row("FieldMate Visit", field_user=self.stranger().name,
		                  outlet=self.outlet.name, docstatus=1)
		with self.assertRaises(frappe.PermissionError):
			self.book(visit=theirs)

	def test_a_group_location_is_refused(self):
		group = frappe.db.get_value("Location", {"is_group": 1}, "name")
		if not group:
			self.skipTest("no group Location on this site")
		with self.assertRaises(frappe.ValidationError):
			self.book(location=group)


class TestL6AReplayedIdTellsNothing(LowFixture):
	def test_somebody_elses_id_is_refused(self):
		uuid = self.uid("VIS")
		self.row("FieldMate Visit", field_user=self.rep.name, outlet=self.outlet.name,
		         client_uuid=uuid, owner=self.stranger().user)
		with self.assertRaises(frappe.PermissionError):
			self.as_user(self.rep.user, field_user_service.replay_of, "FieldMate Visit", uuid)

	def test_your_own_id_comes_back(self):
		uuid = self.uid("VIS")
		name = self.row("FieldMate Visit", field_user=self.rep.name, outlet=self.outlet.name,
		                client_uuid=uuid, owner=self.rep.user)
		self.assertEqual(
			self.as_user(self.rep.user, field_user_service.replay_of, "FieldMate Visit", uuid), name)


class TestL7FailuresSaySentencesNotSql(LowFixture):
	def test_a_validation_message_is_passed_on(self):
		self.assertEqual(sync_service.user_message(frappe.ValidationError("Pick a beat.")),
		                 "Pick a beat.")

	def test_anything_else_is_logged_not_shown(self):
		with patch("frappe.log_error") as logged:
			text = importer_service._row_failure(KeyError("tabCustomer.secret_column"))
		self.assertNotIn("secret_column", text)
		logged.assert_called_once()


class TestL8AManagerSeesTheirTeamsQueue(LowFixture):
	def test_scoped_and_paged(self):
		booked = self.book()
		distributor = frappe.db.get_value("FieldMate Order", booked["name"], "distributor")
		names = {r["name"] for r in order_service.for_distributor(distributor, field_users=[])}
		self.assertNotIn(booked["name"], names)
		names = {r["name"] for r in order_service.for_distributor(distributor,
		                                                           field_users=[self.rep.name])}
		self.assertIn(booked["name"], names)
		self.assertLessEqual(len(order_service.for_distributor(distributor, limit=1)), 1)


class TestL9DistributorsAreHeldToReach(LowFixture):
	def test_a_rep_cannot_file_a_shop_under_a_far_distributor(self):
		far = self.somebody_elses_party()
		rep = frappe.get_doc("FieldMate Field User", self.rep.name)
		with self.assertRaises(frappe.PermissionError):
			self.as_user(self.rep.user, outlet_service.resolve_distributor,
			             {"distributor": far}, rep)

	def test_a_manager_cannot_give_a_rep_a_far_distributor(self):
		far = self.somebody_elses_party()
		with self.assertRaises(frappe.PermissionError):
			team_service._assert_distributor_in_reach(far, [self.rep.territory])


class TestL10AGapInTheSeriesLooksLikeAnyOtherRefusal(LowFixture):
	def test_a_rep_cannot_tell_a_missing_shop_from_a_forbidden_one(self):
		with self.assertRaises(frappe.PermissionError) as missing:
			self.as_user(self.rep.user, catalogue_service.readable_outlet, "FM-OUT-NOPE-0000")
		far = self.make_outlet(territory=self.make_territory(), approval_status="Approved")
		with self.assertRaises(frappe.PermissionError) as forbidden:
			self.as_user(self.rep.user, catalogue_service.readable_outlet, far.name)
		self.assertEqual(str(missing.exception), str(forbidden.exception))

	def test_the_office_still_hears_that_it_is_gone(self):
		with self.assertRaises(frappe.DoesNotExistError):
			catalogue_service.readable_outlet("FM-OUT-NOPE-0000")


class TestL11MastersAreForTheFieldTeam(LowFixture):
	def test_somebody_with_no_fieldmate_role_is_refused(self):
		nobody = self.make_user(role=None)
		for fn in (visit_api.no_order_reasons, visit_api.forms):
			with self.assertRaises(FieldMateError):
				self.as_user(nobody, inspect.unwrap(fn))

	def test_a_rep_still_gets_them(self):
		self.as_user(self.rep.user, inspect.unwrap(visit_api.no_order_reasons))


class TestL12VersionsAreForTheOffice(LowFixture):
	def test_a_rep_is_not_told(self):
		answer = self.as_user(self.rep.user, inspect.unwrap(auth_api.bootstrap))
		self.assertIsNone(answer["data"]["versions"] if "data" in answer else answer["versions"])


class TestL13ABatchIsOnlyItsOwnersToAsk(LowFixture):
	def test_somebody_elses_batch_is_unknown(self):
		uuid = self.uid("BATCH")
		self.row("FieldMate Sync Batch", batch_uuid=uuid, user=self.stranger().user,
		         direction="Push", status="Completed", record_count=3)
		answer = self.as_user(self.rep.user, sync_service.batch_status, uuid)
		self.assertEqual(answer, {"batch_uuid": uuid, "status": "Unknown"})

	def test_your_own_batch_is_answered(self):
		uuid = self.uid("BATCH")
		self.row("FieldMate Sync Batch", batch_uuid=uuid, user=self.rep.user,
		         direction="Push", status="Completed", record_count=3)
		answer = self.as_user(self.rep.user, sync_service.batch_status, uuid)
		self.assertNotEqual(answer.get("status"), "Unknown")


class TestL14PayoutsNeedTheRightToReadThem(LowFixture):
	def test_an_area_manager_cannot_compute_payouts(self):
		with self.assertRaises(FieldMateError):
			self.as_user(self.my_area_manager(), inspect.unwrap(target_api.compute_payouts),
			             from_date=add_days(today(), -30), to_date=today(), dry_run=1)


class TestL15ReadsAreCapped(LowFixture):
	def test_a_decade_of_snapshots_is_refused(self):
		with self.assertRaises(FieldMateError):
			self.as_user(self.rep.user, inspect.unwrap(dashboard_api.rep_month),
			             from_date=add_days(today(), -3650), to_date=today())

	def test_visit_history_is_capped(self):
		with patch("fieldmate.services.visit.history", return_value=[]) as history:
			self.as_user(self.rep.user, inspect.unwrap(visit_api.history), limit=100000)
		self.assertEqual(history.call_args.args[2], 100)
