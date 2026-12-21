"""The Me screen's own changes: name, photo, phone number, password.

Every method acts on the signed-in person and takes no user. An endpoint that accepted one would be
an endpoint that could change somebody else's name or password; the session is the only identity.

All of it is online-only, on purpose. A password cannot be changed "later", and a number or name
queued on a phone and sent days afterwards would land on whatever the record had become by then.
The phone says so plainly when there is no signal instead of pretending to have saved it.
"""

from __future__ import annotations

import frappe

from fieldmate.api._base import Err, FieldMateError, endpoint, ok
from fieldmate.api.auth import FIELDMATE_ROLES
from fieldmate.services import profile as profile_service

# The portal's distributors sign in elsewhere and have no Me screen.
PEOPLE_ROLES = tuple(r for r in FIELDMATE_ROLES if r != "FieldMate Distributor")


def _assert_staff() -> None:
	if not set(PEOPLE_ROLES) & set(frappe.get_roles()):
		raise FieldMateError(Err.PERMISSION_DENIED, "This account is not set up for the field app.")


@frappe.whitelist()
@endpoint()
def mine():
	"""Name, photo, number, and any number waiting on the office."""
	_assert_staff()
	return ok(profile_service.summary())


@frappe.whitelist(methods=["POST"])
@endpoint()
def save_details(full_name: str | None = None, photo: str | None = None):
	"""Change the name and/or the photo. Takes effect at once."""
	_assert_staff()
	return ok(profile_service.save_details(full_name=full_name, photo=photo))


@frappe.whitelist(methods=["POST"])
@endpoint()
def request_mobile(new_mobile_no: str | None = None, reason: str | None = None):
	"""Ask the office for a new number. The old one works until it is approved."""
	_assert_staff()
	return ok(profile_service.request_mobile(new_mobile_no, reason))


@frappe.whitelist(methods=["POST"])
@endpoint()
def change_password(old_password: str | None = None, new_password: str | None = None):
	"""Change the signed-in person's password. Every other phone is signed out."""
	_assert_staff()
	return ok(profile_service.change_password(old_password, new_password))
