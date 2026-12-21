"""What a person may change about themselves on the Me screen: name, photo, number, password.

The shape that matters: name and photo go straight through, a number waits for the office, the
password is Frappe's own. And what none of it may do - reach somebody else's record, or move the
login id.
"""

import base64

import frappe

from fieldmate.api import auth as auth_api
from fieldmate.api import profile as profile_api
from fieldmate.services import profile as svc
from fieldmate.tests.test_field_user import FieldUserFixture

# A one-pixel PNG: the smallest thing the file service will take as a photo.
PIXEL = "data:image/png;base64," + base64.b64encode(bytes.fromhex(
	"89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6300"
	"010000000500010d0a2db40000000049454e44ae426082")).decode()


# A different picture. Frappe keeps one file per distinct content, so the same bytes twice would be
# the same file and prove nothing about a replacement.
PIXEL_TWO = "data:image/png;base64," + base64.b64encode(bytes.fromhex(
	"89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6360"
	"60600000000400012734270a0000000049454e44ae426082")).decode()


def as_user(user, fn, *args, **kwargs):
	frappe.set_user(user)
	try:
		return fn(*args, **kwargs)
	finally:
		frappe.set_user("Administrator")


class ProfileFixture(FieldUserFixture):
	def setUp(self):
		super().setUp()
		self.rep = self.make_field_user()
		self.login = self.rep.user
		self.head = self.make_user(role="FieldMate Sales Head")
		frappe.db.set_value("FieldMate Field User", self.rep.name, "mobile_no", "9000000001")
		frappe.db.set_value("User", self.login, "mobile_no", "9000000001")

	def tearDown(self):
		frappe.set_user("Administrator")
		for name in frappe.get_all(svc.REQUEST, filters={"user": ["in", [self.login, self.head]]},
		                           pluck="name"):
			frappe.delete_doc(svc.REQUEST, name, force=True, ignore_permissions=True)
		for file in frappe.get_all("File", filters={"attached_to_doctype": "User",
		                                            "attached_to_name": self.login}, pluck="name"):
			frappe.delete_doc("File", file, force=True, ignore_permissions=True)
		frappe.cache.delete_value(svc._tries_key(self.login))
		super().tearDown()


class TestTheName(ProfileFixture):
	def test_a_name_goes_straight_through(self):
		out = as_user(self.login, svc.save_details, full_name="  Rajesh   Kumar ")
		self.assertEqual(out["full_name"], "Rajesh Kumar")
		user = frappe.db.get_value("User", self.login, ["first_name", "last_name", "full_name"],
		                           as_dict=True)
		self.assertEqual((user.first_name, user.last_name, user.full_name),
		                 ("Rajesh", "Kumar", "Rajesh Kumar"))

	def test_the_field_user_follows_so_the_desk_and_the_phone_agree(self):
		as_user(self.login, svc.save_details, full_name="Rajesh Kumar")
		self.assertEqual(frappe.db.get_value("FieldMate Field User", self.rep.name, "full_name"),
		                 "Rajesh Kumar")

	def test_one_word_is_a_first_name_with_no_surname(self):
		as_user(self.login, svc.save_details, full_name="Rajesh")
		user = frappe.db.get_value("User", self.login, ["first_name", "last_name"], as_dict=True)
		self.assertEqual((user.first_name, user.last_name), ("Rajesh", ""))

	def test_three_words_keep_the_first_two_as_the_first_name(self):
		as_user(self.login, svc.save_details, full_name="Rajesh Kumar Singh")
		user = frappe.db.get_value("User", self.login, ["first_name", "last_name"], as_dict=True)
		self.assertEqual((user.first_name, user.last_name), ("Rajesh Kumar", "Singh"))

	def test_an_empty_or_markup_name_is_refused(self):
		for bad in ("", " ", "A", "<b>x</b>", "x" * 81):
			with self.assertRaises(frappe.ValidationError, msg=repr(bad)):
				as_user(self.login, svc.save_details, full_name=bad)

	def test_it_cannot_move_the_login(self):
		as_user(self.login, svc.save_details, full_name="Somebody Else")
		self.assertTrue(frappe.db.exists("User", self.login))
		self.assertEqual(frappe.db.get_value("FieldMate Field User", self.rep.name, "user"),
		                 self.login)

	def test_nothing_to_save_is_said_so(self):
		with self.assertRaises(frappe.ValidationError):
			as_user(self.login, svc.save_details)


class TestThePhoto(ProfileFixture):
	def test_a_photo_is_kept_private_and_on_the_login(self):
		out = as_user(self.login, svc.save_details, photo=PIXEL)
		self.assertTrue(out["photo"].startswith("/private/files/"))
		file = frappe.db.get_value("File", {"file_url": out["photo"]},
		                           ["is_private", "attached_to_doctype", "attached_to_name"],
		                           as_dict=True)
		self.assertEqual((file.is_private, file.attached_to_doctype, file.attached_to_name),
		                 (1, "User", self.login))

	def test_a_new_photo_replaces_the_old_one(self):
		first = as_user(self.login, svc.save_details, photo=PIXEL)["photo"]
		second = as_user(self.login, svc.save_details, photo=PIXEL_TWO)["photo"]
		self.assertNotEqual(first, second)
		self.assertFalse(frappe.db.exists("File", {"file_url": first}), "the old picture is gone")
		self.assertTrue(frappe.db.exists("File", {"file_url": second}))

	def test_a_path_is_not_accepted_in_place_of_a_photo(self):
		"""Taken as given, a path would let somebody point their picture at any file on the site."""
		with self.assertRaises(frappe.ValidationError):
			as_user(self.login, svc.save_details, photo="/private/files/somebody-elses.jpg")

	def test_garbage_is_not_a_photo(self):
		with self.assertRaises(frappe.ValidationError):
			as_user(self.login, svc.save_details, photo="data:image/png;base64,@@@@")

	def test_a_photo_over_the_limit_is_refused(self):
		self.apply_settings(photo_max_kb=20)
		big = "data:image/png;base64," + base64.b64encode(b"\x00" * 40960).decode()
		try:
			with self.assertRaises(frappe.ValidationError):
				as_user(self.login, svc.save_details, photo=big)
		finally:
			# The teardown commits, so a changed limit would outlive this test.
			self.apply_settings(photo_max_kb=120)


class TestTheNumber(ProfileFixture):
	def test_the_forms_people_type_are_all_forgiven(self):
		for typed in ("98765 43210", "+91 98765-43210", "098765 43210", "9876543210"):
			self.assertEqual(svc.clean_mobile(typed), "9876543210", typed)

	def test_anything_that_is_not_ten_digits_is_refused(self):
		for bad in ("", "12345", "98765432101234", "abcdefghij"):
			with self.assertRaises(frappe.ValidationError, msg=repr(bad)):
				svc.clean_mobile(bad)

	def test_asking_changes_nothing_until_somebody_decides(self):
		out = as_user(self.login, svc.request_mobile, "9876543210", "lost my SIM")
		self.assertEqual(out["mobile_waiting"], "9876543210")
		self.assertEqual(out["mobile_no"], "9000000001", "the old number still stands")
		self.assertEqual(frappe.db.get_value("User", self.login, "mobile_no"), "9000000001")
		self.assertEqual(frappe.db.get_value("FieldMate Field User", self.rep.name, "mobile_no"),
		                 "9000000001")

	def test_the_request_remembers_what_the_number_was(self):
		as_user(self.login, svc.request_mobile, "9876543210")
		row = frappe.get_all(svc.REQUEST, filters={"user": self.login},
		                     fields=["old_mobile_no", "new_mobile_no", "status", "field_user"])[0]
		self.assertEqual((row.old_mobile_no, row.new_mobile_no, row.status, row.field_user),
		                 ("9000000001", "9876543210", "Pending", self.rep.name))

	def test_asking_again_corrects_the_first_rather_than_adding_one(self):
		as_user(self.login, svc.request_mobile, "9876543210")
		as_user(self.login, svc.request_mobile, "9876543211", "typo")
		rows = frappe.get_all(svc.REQUEST, filters={"user": self.login},
		                      fields=["new_mobile_no", "reason"])
		self.assertEqual(len(rows), 1)
		self.assertEqual((rows[0].new_mobile_no, rows[0].reason), ("9876543211", "typo"))

	def test_the_same_number_is_not_a_change(self):
		with self.assertRaises(frappe.ValidationError):
			as_user(self.login, svc.request_mobile, "90000 00001")

	def test_somebody_elses_number_is_refused(self):
		other = self.make_field_user()
		frappe.db.set_value("FieldMate Field User", other.name, "mobile_no", "98111 22233")
		with self.assertRaises(frappe.ValidationError):
			as_user(self.login, svc.request_mobile, "9811122233")
		login = self.make_user()
		frappe.db.set_value("User", login, "mobile_no", "9811122244")
		with self.assertRaises(frappe.ValidationError):
			as_user(self.login, svc.request_mobile, "9811122244")

	def test_approving_changes_the_login_and_the_field_user(self):
		as_user(self.login, svc.request_mobile, "9876543210")
		name = frappe.get_all(svc.REQUEST, filters={"user": self.login}, pluck="name")[0]
		as_user(self.head, svc.decide, name, "Approved")
		self.assertEqual(frappe.db.get_value("User", self.login, "mobile_no"), "9876543210")
		self.assertEqual(frappe.db.get_value("FieldMate Field User", self.rep.name, "mobile_no"),
		                 "9876543210")
		row = frappe.db.get_value(svc.REQUEST, name, ["status", "decided_by"], as_dict=True)
		self.assertEqual((row.status, row.decided_by), ("Approved", self.head))
		self.assertIsNone(svc.waiting_request(self.login))

	def test_rejecting_changes_nothing_and_needs_a_reason(self):
		as_user(self.login, svc.request_mobile, "9876543210")
		name = frappe.get_all(svc.REQUEST, filters={"user": self.login}, pluck="name")[0]
		with self.assertRaises(frappe.ValidationError):
			as_user(self.head, svc.decide, name, "Rejected")
		as_user(self.head, svc.decide, name, "Rejected", "Not your number")
		self.assertEqual(frappe.db.get_value("User", self.login, "mobile_no"), "9000000001")
		told = svc.summary(self.login)["mobile_status"]
		self.assertEqual((told["status"], told["notes"]), ("Rejected", "Not your number"))

	def test_a_decision_is_made_once(self):
		as_user(self.login, svc.request_mobile, "9876543210")
		name = frappe.get_all(svc.REQUEST, filters={"user": self.login}, pluck="name")[0]
		as_user(self.head, svc.decide, name, "Approved")
		with self.assertRaises(frappe.ValidationError):
			as_user(self.head, svc.decide, name, "Rejected", "too late")

	def test_the_number_is_checked_again_at_approval(self):
		"""It may have been given to somebody else in the days the request sat there."""
		as_user(self.login, svc.request_mobile, "9876543210")
		name = frappe.get_all(svc.REQUEST, filters={"user": self.login}, pluck="name")[0]
		other = self.make_user()
		frappe.db.set_value("User", other, "mobile_no", "9876543210")
		with self.assertRaises(frappe.ValidationError):
			as_user(self.head, svc.decide, name, "Approved")
		self.assertEqual(frappe.db.get_value("User", self.login, "mobile_no"), "9000000001")

	def test_a_rep_cannot_decide_their_own_number(self):
		as_user(self.login, svc.request_mobile, "9876543210")
		name = frappe.get_all(svc.REQUEST, filters={"user": self.login}, pluck="name")[0]
		with self.assertRaises(frappe.PermissionError):
			as_user(self.login, svc.decide, name, "Approved")

	def test_an_area_manager_cannot_decide_it_either(self):
		"""Asked for the Sales Head, not the whole reporting line."""
		area = self.make_user(role="FieldMate Area Manager")
		as_user(self.login, svc.request_mobile, "9876543210")
		name = frappe.get_all(svc.REQUEST, filters={"user": self.login}, pluck="name")[0]
		with self.assertRaises(frappe.PermissionError):
			as_user(area, svc.decide, name, "Approved")

	def test_the_sales_head_cannot_decide_their_own(self):
		as_user(self.head, svc.request_mobile, "9876543210")
		name = frappe.get_all(svc.REQUEST, filters={"user": self.head}, pluck="name")[0]
		with self.assertRaises(frappe.PermissionError):
			as_user(self.head, svc.decide, name, "Approved")

	def test_a_rep_reads_only_their_own_requests(self):
		as_user(self.login, svc.request_mobile, "9876543210")
		stranger = self.make_user()
		# `get_list`, not `get_all`: only the first applies the DocType's permissions.
		mine = as_user(self.login, frappe.get_list, svc.REQUEST)
		theirs = as_user(stranger, frappe.get_list, svc.REQUEST)
		self.assertEqual(len(mine), 1)
		self.assertEqual(theirs, [])


class TestThePassword(ProfileFixture):
	OLD = "Fieldtest@2026"

	def setUp(self):
		super().setUp()
		from frappe.utils.password import update_password
		update_password(self.login, self.OLD)

	def test_the_right_old_password_changes_it(self):
		from frappe.utils.password import check_password
		self.assertEqual(
			as_user(self.login, svc.change_password, self.OLD, "Brand-new-pass-77"),
			{"changed": True})
		self.assertEqual(check_password(self.login, "Brand-new-pass-77"), self.login)
		with self.assertRaises(frappe.AuthenticationError):
			check_password(self.login, self.OLD)

	def test_a_wrong_old_password_changes_nothing(self):
		from frappe.utils.password import check_password
		with self.assertRaises(frappe.ValidationError):
			as_user(self.login, svc.change_password, "not-it-at-all", "Brand-new-pass-77")
		self.assertEqual(check_password(self.login, self.OLD), self.login)

	def test_the_same_password_again_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			as_user(self.login, svc.change_password, self.OLD, self.OLD)

	def test_a_short_one_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			as_user(self.login, svc.change_password, self.OLD, "abc123")

	def test_empty_boxes_are_refused(self):
		for old, new in ((None, "Brand-new-pass-77"), (self.OLD, ""), ("", "")):
			with self.assertRaises(frappe.ValidationError):
				as_user(self.login, svc.change_password, old, new)

	def test_five_wrong_tries_and_it_asks_for_a_wait_even_with_the_right_one(self):
		for _ in range(svc.TRIES):
			with self.assertRaises(frappe.ValidationError):
				as_user(self.login, svc.change_password, "wrong-wrong", "Brand-new-pass-77")
		with self.assertRaises(frappe.ValidationError) as ctx:
			as_user(self.login, svc.change_password, self.OLD, "Brand-new-pass-77")
		self.assertIn("Too many", str(ctx.exception))

	def test_a_good_change_clears_the_count(self):
		for _ in range(2):
			with self.assertRaises(frappe.ValidationError):
				as_user(self.login, svc.change_password, "wrong-wrong", "Brand-new-pass-77")
		as_user(self.login, svc.change_password, self.OLD, "Brand-new-pass-77")
		self.assertFalse(frappe.cache.get_value(svc._tries_key(self.login)))

	def test_the_site_policy_is_applied_when_it_is_on(self):
		frappe.db.set_single_value("System Settings", "enable_password_policy", 1)
		frappe.db.set_single_value("System Settings", "minimum_password_score", 4)
		try:
			with self.assertRaises(frappe.ValidationError):
				as_user(self.login, svc.change_password, self.OLD, "password1234")
		finally:
			frappe.db.set_single_value("System Settings", "enable_password_policy", 0)

	def test_every_other_session_is_signed_out(self):
		frappe.db.sql(
			"insert into `tabSessions` (user, sid, sessiondata, ipaddress, lastupdate) "
			"values (%s, %s, '{}', '127.0.0.1', now())", (self.login, "fm-test-other-sid"))
		as_user(self.login, svc.change_password, self.OLD, "Brand-new-pass-77")
		left = frappe.db.sql_list("select sid from `tabSessions` where user = %s", self.login)
		self.assertNotIn("fm-test-other-sid", left)


class TestTheApi(ProfileFixture):
	def test_the_summary_rides_on_the_boot_payload(self):
		out = as_user(self.login, auth_api.bootstrap)
		self.assertTrue(out["ok"])
		details = out["data"]["details"]
		self.assertEqual(details["mobile_no"], "9000000001")
		self.assertIn("full_name", details)
		self.assertIsNone(details["mobile_waiting"])

	def test_it_answers_in_the_envelope(self):
		out = as_user(self.login, profile_api.request_mobile, "9876543210")
		self.assertTrue(out["ok"])
		self.assertEqual(out["data"]["mobile_waiting"], "9876543210")

	def test_a_refusal_is_a_message_not_a_stack_trace(self):
		out = as_user(self.login, profile_api.request_mobile, "123")
		self.assertFalse(out["ok"])
		self.assertEqual(out["message"], "Enter a 10 digit number.")

	def test_a_distributor_has_no_me_screen(self):
		portal = self.make_user(role="FieldMate Distributor")
		out = as_user(portal, profile_api.save_details, full_name="Nobody Here")
		self.assertFalse(out["ok"])
		self.assertEqual(out["code"], "PERMISSION_DENIED")

	def test_it_takes_no_user_so_it_cannot_touch_somebody_else(self):
		import inspect
		for fn in (profile_api.mine, profile_api.save_details, profile_api.request_mobile,
		           profile_api.change_password):
			params = inspect.signature(fn).parameters
			self.assertNotIn("user", params)
			self.assertNotIn("field_user", params)
