"""The sync contract. Thin controllers over `fieldmate.services.sync`."""

from __future__ import annotations

import frappe
from frappe.rate_limiter import rate_limit

from fieldmate.api._base import Err, FieldMateError, endpoint, ok, parse_json
from fieldmate.services import sync as sync_service


@frappe.whitelist()
@endpoint()
def register_device(device_uuid: str | None = None, **kwargs):
	"""Register or re-activate this device for the signed-in user."""
	if not device_uuid:
		raise FieldMateError(Err.BAD_REQUEST, "Device id missing.")
	device = _register(device_uuid, **kwargs)
	return ok(
		{
			"device_uuid": device.device_uuid,
			"status": device.status,
			"registered_on": str(device.registered_on) if device.registered_on else None,
		}
	)


def _register(device_uuid: str, **kwargs):
	"""Idempotent device upsert. Shared with auth.login."""
	name = frappe.db.get_value("FieldMate Device Registry", {"device_uuid": device_uuid}, "name")

	if name:
		device = frappe.get_doc("FieldMate Device Registry", name)
		if device.user != frappe.session.user:
			_hand_over(device)

		# Deregistering is what somebody does to a handset that has been lost or handed back.
		# This used to set it straight back to Active on the next login, which meant the control
		# did nothing at all: whoever had the phone signed in and the device woke up with them.
		# Only a person can undo it, from Desk.
		#
		# `DEVICE_INACTIVE` and not a PermissionError, which the client reads as AUTH_REQUIRED.
		# The session is perfectly good - it is the handset that is barred - so bouncing to the
		# sign-in screen would let the rep sign straight back in, land on Today, be refused here
		# again, and bounce for ever.
		if device.status != "Active":
			raise FieldMateError(
				Err.DEVICE_INACTIVE,
				frappe._("This phone has been {0} and cannot be used until somebody at the "
				         "office turns it back on.").format(device.status.lower()),
			)
	else:
		device = frappe.new_doc("FieldMate Device Registry")
		device.device_uuid = device_uuid
		device.user = frappe.session.user

	for key in ("device_name", "platform", "os_version", "app_version", "push_subscription"):
		if kwargs.get(key):
			device.set(key, kwargs[key])

	device.save(ignore_permissions=True)
	return device


# A handset its rep used this recently is still theirs. Long enough to cover a working day and
# the evening sync after it; short enough that a phone handed on the next morning just works.
HANDOVER_QUIET_HOURS = 12


def _hand_over(device) -> None:
	"""Move a handset to whoever is signing in on it - unless its rep is still using it.

	A handset changing hands is a real event, and re-pointing it used to be unconditional. That
	let anybody who learned a colleague's device id - it is stored on every visit they make -
	take the device record over and log them out of sync (Phase 10 L1). Now a device in use
	today stays with its rep; a quiet one moves, and the office can always move one by hand.
	The move is written on the record, so a handset that wanders between reps is visible.
	"""
	from frappe.utils import add_to_date, get_datetime, now_datetime

	office = frappe.has_permission("FieldMate Device Registry", "write")
	seen = device.last_seen_on or device.registered_on
	recent = seen and get_datetime(seen) > add_to_date(now_datetime(), hours=-HANDOVER_QUIET_HOURS)
	if recent and not office:
		raise FieldMateError(
			Err.DEVICE_MISMATCH,
			frappe._("This phone is in use by another rep today. Ask the office to hand it over to you."),
		)

	note = f"{now_datetime():%Y-%m-%d %H:%M} handed over from {device.user} to {frappe.session.user}"
	device.notes = ((device.notes or "") + "\n" + note).strip()
	device.user = frappe.session.user


@frappe.whitelist()
@endpoint(require_device=True)
def pull(device_uuid: str | None = None, since: str | None = None, doctypes: str | None = None, _device=None, **kwargs):
	"""Delta of everything this user may read, changed since the watermark."""
	_device.touch()
	result = sync_service.pull(
		user=frappe.session.user,
		since=since,
		doctypes=parse_json(doctypes, "doctypes"),
	)
	return ok(result)


@frappe.whitelist(methods=["POST"])
# A day's work is one batch, and a rep syncing hard sends a handful. Sixty an hour per address
# leaves an ordinary day untouched - the whole point of this app is that a rep can sync whenever
# the signal allows - and stops a loop or a stolen device pushing without limit.
@rate_limit(limit=60, seconds=60 * 60, methods=["POST"])
@endpoint(require_device=True)
def push(device_uuid: str | None = None, batch_uuid: str | None = None, records: str | None = None,
         app_version: str | None = None, _device=None, **kwargs):
	"""Apply a batch of device-created records. Idempotent on client_uuid."""
	parsed = parse_json(records, "records") or []
	if not isinstance(parsed, list):
		raise FieldMateError(Err.BAD_REQUEST, "records must be a list.")

	try:
		result = sync_service.push(
			user=frappe.session.user,
			device=_device,
			batch_uuid=batch_uuid,
			records=parsed,
			app_version=app_version,
		)
	except ValueError as e:
		raise FieldMateError(Err.BAD_REQUEST, str(e)) from e

	return ok(result)


@frappe.whitelist()
@endpoint()
def status(batch_uuid: str | None = None, **kwargs):
	"""Server's view of a batch, for a client unsure whether its push landed."""
	if not batch_uuid:
		raise FieldMateError(Err.BAD_REQUEST, "batch_uuid is required.")
	return ok(sync_service.batch_status(batch_uuid))


@frappe.whitelist(methods=["POST"])
@endpoint()
def resolve_conflict(name: str | None = None, resolution: str | None = None, notes: str | None = None, **kwargs):
	"""Apply a human decision to a conflict. Never called automatically.

	The same decision as the manager's phone (`team.resolve_conflict`), not a second copy of it.
	This one checked only write on the DocType - any rep's conflict in the company, "Keep Client"
	recorded with nothing re-applied, the original error written over (Phase 10 L2).
	"""
	if not name:
		raise FieldMateError(Err.BAD_REQUEST, "Conflict id is required.")

	from fieldmate.services import team as team_service

	return ok(team_service.resolve_conflict(name, resolution, notes))
