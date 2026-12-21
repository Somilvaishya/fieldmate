"""What a person may change about themselves from the Me screen: name, photo, phone number, password.

Four things and no more, chosen because none of them can hurt anyone if it is wrong:

- **Name and photo** go straight through. Neither is a key to anything - the login is the email,
  the territory is a permission - so a typo is a typo and the rep fixes it themselves.
- **The phone number** goes to the Sales Head first. It is the number the office rings, and where
  mobile login is switched on it is also the rep's way in, so a wrong or borrowed number is either
  a rep who cannot be reached or one who cannot sign in. Nothing changes until somebody at the
  office has looked at it.
- **The password** is Frappe's own: the old one is checked, the site's strength policy is applied,
  and every other phone is signed out.

Email and address are deliberately not here. The email *is* the login id, and an address has no
home on any record the app keeps.
"""

from __future__ import annotations

import re

import frappe
from frappe.utils import cint

from fieldmate.services import field_user as field_user_service
from fieldmate.services import files as file_service
from fieldmate.services import settings as settings_service

# Who may decide a number. The Sales Head, as asked, with the two roles that sit above the line.
APPROVER_ROLES = ("FieldMate Sales Head", "FieldMate Admin", "System Manager")

REQUEST = "FieldMate Profile Change Request"

MIN_PASSWORD = 8
MAX_PASSWORD = 128

# Wrong old passwords allowed before the screen asks the rep to wait. Counted per login, not per
# address: a whole depot's staff share one mobile network address, and an address count would lock
# the lot of them out for one man's typing.
TRIES = 5
TRY_WINDOW_SECONDS = 15 * 60


# --------------------------------------------------------------------------------------
# what the screen shows
# --------------------------------------------------------------------------------------


def current_mobile(user: str) -> str | None:
	"""The number the app has for this person: the Field User's, else the login's."""
	fu = field_user_service.for_user(user)
	if fu:
		number = frappe.db.get_value("FieldMate Field User", fu, "mobile_no")
		if number:
			return number
	return frappe.db.get_value("User", user, "mobile_no") or None


def waiting_request(user: str) -> dict | None:
	row = frappe.db.get_value(
		REQUEST, {"user": user, "status": "Pending"},
		["name", "new_mobile_no", "reason", "creation"], as_dict=True,
		order_by="creation desc",
	)
	return dict(row) if row else None


def summary(user: str | None = None) -> dict:
	"""The three details and any number waiting on the office. Small - it rides on every boot."""
	user = user or frappe.session.user
	row = frappe.db.get_value("User", user, ["full_name", "user_image"], as_dict=True) or {}
	waiting = waiting_request(user)
	return {
		"full_name": row.get("full_name"),
		"photo": row.get("user_image") or None,
		"mobile_no": current_mobile(user),
		"mobile_waiting": waiting["new_mobile_no"] if waiting else None,
		"mobile_status": last_decision(user),
	}


def last_decision(user: str) -> dict | None:
	"""The most recent answer to a number, so a rep who was refused is told once, in words."""
	row = frappe.db.get_value(
		REQUEST, {"user": user, "status": ["in", ["Approved", "Rejected"]]},
		["name", "status", "new_mobile_no", "decision_notes", "decided_on"],
		as_dict=True, order_by="decided_on desc",
	)
	if not row:
		return None
	# Only a recent answer is news. Last month's approval is just the number now.
	if row.decided_on and (frappe.utils.now_datetime() - row.decided_on).days > 14:
		return None
	return {"status": row.status, "new_mobile_no": row.new_mobile_no, "notes": row.decision_notes}


# --------------------------------------------------------------------------------------
# name and photo
# --------------------------------------------------------------------------------------


def clean_name(value: str | None) -> str:
	name = re.sub(r"\s+", " ", (value or "")).strip()
	if len(name) < 2:
		frappe.throw(frappe._("Enter your name."))
	if len(name) > 80:
		frappe.throw(frappe._("That name is too long."))
	if re.search(r"[<>&\\/]", name):
		frappe.throw(frappe._("Use letters and spaces in your name."))
	return name


def save_details(full_name: str | None = None, photo: str | None = None,
                 user: str | None = None) -> dict:
	"""Change the name and/or the photo. Either may be left out; neither waits for anybody."""
	user = user or frappe.session.user
	if full_name is None and not photo:
		frappe.throw(frappe._("There is nothing to save."))

	if full_name is not None:
		_set_name(user, clean_name(full_name))
	if photo:
		_set_photo(user, photo)

	frappe.clear_cache(user=user)
	return summary(user)


def _set_name(user: str, name: str) -> None:
	# A single box on the phone, so the last word is the surname. Frappe wants it in two columns,
	# and `full_name` is what every other screen reads - so all three are written together, or
	# the name on the Desk and the name on the phone drift apart.
	parts = name.split(" ")
	first, last = (" ".join(parts[:-1]), parts[-1]) if len(parts) > 1 else (name, "")
	frappe.db.set_value("User", user, {
		"first_name": first, "middle_name": "", "last_name": last, "full_name": name,
	}, update_modified=False)
	fu = field_user_service.for_user(user)
	if fu:
		frappe.db.set_value("FieldMate Field User", fu, "full_name", name, update_modified=False)


def _set_photo(user: str, photo: str) -> None:
	if not file_service.is_data_url(photo):
		frappe.throw(frappe._("That photo is not in a format we can read. Take it again."))

	url = file_service.save_data_url(
		photo, filename=f"profile-{frappe.generate_hash(length=8)}",
		doctype="User", name=user, fieldname="user_image",
		max_kb=settings_service.value("photo_max_kb"),
	)
	frappe.db.set_value("User", user, "user_image", url, update_modified=False)

	# The old picture is of the same person and is no use to anybody now.
	for stale in frappe.get_all(
		"File",
		filters={"attached_to_doctype": "User", "attached_to_name": user,
		         "attached_to_field": "user_image", "file_url": ["!=", url]},
		pluck="name",
	):
		frappe.delete_doc("File", stale, ignore_permissions=True, force=True)


# --------------------------------------------------------------------------------------
# the phone number
# --------------------------------------------------------------------------------------


def clean_mobile(value) -> str:
	"""Ten digits, however it was typed: spaces, dashes, a +91 or a leading 0 are all forgiven."""
	digits = re.sub(r"\D", "", str(value or ""))
	if len(digits) == 12 and digits.startswith("91"):
		digits = digits[2:]
	elif len(digits) == 11 and digits.startswith("0"):
		digits = digits[1:]
	if not re.fullmatch(r"\d{10}", digits):
		frappe.throw(frappe._("Enter a 10 digit number."))
	return digits


def _same_number(column: str) -> str:
	return f"replace(replace(replace({column}, ' ', ''), '-', ''), '+', '') like %s"


def in_use_by_someone_else(number: str, user: str) -> bool:
	"""Whether another login or another Field User already carries this number."""
	like = f"%{number}"
	on_a_login = frappe.db.sql(
		f"select name from `tabUser` where {_same_number('mobile_no')} and name != %s limit 1",
		(like, user))
	if on_a_login:
		return True
	on_a_rep = frappe.db.sql(
		f"select name from `tabFieldMate Field User` where {_same_number('mobile_no')} "
		"and `user` != %s limit 1", (like, user))
	return bool(on_a_rep)


def request_mobile(new_mobile_no, reason: str | None = None, user: str | None = None) -> dict:
	"""Ask the office to change this person's number.

	A second ask while one is waiting corrects the first rather than adding to it: the likely
	reason for it is a mistyped digit, and two open requests would leave the Sales Head deciding
	between a number the rep has already abandoned and the one they meant.
	"""
	user = user or frappe.session.user
	number = clean_mobile(new_mobile_no)

	if _digits(current_mobile(user)) == number:
		frappe.throw(frappe._("That is already your number."))
	if in_use_by_someone_else(number, user):
		frappe.throw(frappe._("That number is already in use."))

	reason = (reason or "").strip()[:300] or None
	waiting = frappe.db.get_value(REQUEST, {"user": user, "status": "Pending"}, "name")
	if waiting:
		doc = frappe.get_doc(REQUEST, waiting)
		doc.new_mobile_no = number
		doc.reason = reason
		doc.old_mobile_no = current_mobile(user)
	else:
		doc = frappe.get_doc({
			"doctype": REQUEST, "user": user,
			"field_user": field_user_service.for_user(user),
			"old_mobile_no": current_mobile(user),
			"new_mobile_no": number, "reason": reason, "status": "Pending",
		})
	doc.flags.ignore_permissions = True
	if waiting:
		doc.save()
	else:
		doc.insert()
	return summary(user)


def _digits(value) -> str:
	digits = re.sub(r"\D", "", str(value or ""))
	return digits[-10:]


def decide(name: str, decision: str, notes: str | None = None, user: str | None = None) -> dict:
	"""Approve or refuse a waiting number. Approving is what changes it."""
	user = user or frappe.session.user
	if decision not in ("Approved", "Rejected"):
		frappe.throw(frappe._("A number change is either Approved or Rejected."))
	if user != "Administrator" and not set(APPROVER_ROLES) & set(frappe.get_roles(user)):
		frappe.throw(frappe._("Deciding a number change is the sales head's job."),
		             frappe.PermissionError)

	doc = frappe.get_doc(REQUEST, name)
	if doc.status != "Pending":
		frappe.throw(frappe._("This has already been decided."))
	if doc.user == user and user != "Administrator":
		frappe.throw(frappe._("You cannot decide your own number."), frappe.PermissionError)
	if decision == "Rejected" and not (notes or "").strip():
		frappe.throw(frappe._("Say why, so the rep is told."))

	if decision == "Approved":
		# Checked again here: the number may have been given to somebody else since it was asked.
		if in_use_by_someone_else(_digits(doc.new_mobile_no), doc.user):
			frappe.throw(frappe._("That number is already in use."))
		frappe.db.set_value("User", doc.user, "mobile_no", doc.new_mobile_no,
		                    update_modified=False)
		fu = field_user_service.for_user(doc.user)
		if fu:
			frappe.db.set_value("FieldMate Field User", fu, "mobile_no", doc.new_mobile_no,
			                    update_modified=False)
		frappe.clear_cache(user=doc.user)

	doc.status = decision
	doc.decided_by = user
	doc.decided_on = frappe.utils.now_datetime()
	doc.decision_notes = (notes or "").strip() or None
	doc.flags.ignore_permissions = True
	doc.save()
	return {"name": doc.name, "status": doc.status}


# --------------------------------------------------------------------------------------
# the password
# --------------------------------------------------------------------------------------


def _tries_key(user: str) -> str:
	return f"fieldmate_pwd_tries:{user}"


def change_password(old_password: str | None, new_password: str | None,
                    user: str | None = None) -> dict:
	"""Change the signed-in person's own password, and sign out every other phone.

	The old password is asked for even though the session is already signed in: a handset left
	unlocked on a counter is exactly the situation in which somebody else could otherwise change
	it and lock the rep out of their own account.
	"""
	from frappe.core.doctype.user.user import test_password_strength
	from frappe.utils.password import check_password, update_password

	user = user or frappe.session.user
	if user == "Guest":
		frappe.throw(frappe._("Please sign in again."), frappe.PermissionError)
	if not old_password or not new_password:
		frappe.throw(frappe._("Fill in all three boxes."))

	tries = cint(frappe.cache.get_value(_tries_key(user)))
	if tries >= TRIES:
		frappe.throw(frappe._("Too many wrong tries. Wait a few minutes and try again."))

	try:
		check_password(user, old_password, delete_tracker_cache=False)
	except frappe.AuthenticationError:
		frappe.cache.set_value(_tries_key(user), tries + 1, expires_in_sec=TRY_WINDOW_SECONDS)
		frappe.throw(frappe._("Old password is not right."))

	if len(new_password) < MIN_PASSWORD or len(new_password) > MAX_PASSWORD:
		frappe.throw(frappe._("Use at least 8 letters or numbers."))
	if new_password == old_password:
		frappe.throw(frappe._("The new password must be different from the old one."))

	# The site's own policy, when it has one switched on. Answers {} when it does not.
	verdict = test_password_strength(new_password) or {}
	feedback = verdict.get("feedback") or {}
	if feedback and not feedback.get("password_policy_validation_passed", True):
		frappe.throw(frappe._("That password is too easy to guess. Make it longer."))

	update_password(user, new_password, logout_all_sessions=True)
	frappe.cache.delete_value(_tries_key(user))
	return {"changed": True}
