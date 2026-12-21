"""Sync logic: idempotent push, delta pull, conflict capture.

The one rule everything here serves: **the client assigns identity, the server honours it.**
Every field-created record carries a device-generated uuid with a unique index. Push upserts on
it and returns whatever already exists, so a retry after a dropped connection is free.

Plain functions, no `frappe.request` — callable from a controller, a test or a job alike.
"""

from __future__ import annotations

import json

import frappe
from frappe.utils import cint, now_datetime, strip_html_tags

from fieldmate.services import field_user as field_user_service
from fieldmate.services import registry

# A batch larger than this is refused rather than allowed to time out mid-way.
MAX_BATCH_SIZE = 500


# --------------------------------------------------------------------------------------
# pull
# --------------------------------------------------------------------------------------


def pull(user: str, since: str | None = None, doctypes: list[str] | None = None) -> dict:
	"""Everything that changed since the watermark, scoped to what this user may read.

	The watermark is taken *before* reading, never after. Taking it after would silently drop
	anything written during the read.
	"""
	watermark = now_datetime()
	wanted = set(doctypes or [])
	changes: dict[str, list] = {}

	for entry in registry.pullable():
		if wanted and entry.doctype not in wanted:
			continue
		if not frappe.has_permission(entry.doctype, "read", user=user):
			continue

		filters = {}
		if since:
			filters["modified"] = [">", since]

		# frappe.get_all forces ignore_permissions=True and silently discards any value passed
		# for it, so using it here would hand every rep every outlet on the site. get_list is
		# the permission-respecting query, and `user` is what applies that rep's territory.
		changes[entry.doctype] = frappe.get_list(
			entry.doctype,
			filters=filters,
			fields=list(entry.pull_fields) or ["*"],
			limit_page_length=0,
			user=user,
			ignore_permissions=False,
		)

	return {
		"watermark": str(watermark),
		"since": since,
		"changes": changes,
		"counts": {dt: len(rows) for dt, rows in changes.items()},
	}


# --------------------------------------------------------------------------------------
# push
# --------------------------------------------------------------------------------------


def push(user: str, device, batch_uuid: str, records: list[dict], app_version: str | None = None) -> dict:
	"""Apply a batch of device-created records. Safe to call repeatedly with the same batch."""
	if not batch_uuid:
		raise ValueError("batch_uuid is required")
	if len(records) > MAX_BATCH_SIZE:
		raise ValueError(f"Batch of {len(records)} exceeds the limit of {MAX_BATCH_SIZE}")

	batch = _open_batch(batch_uuid, device, user, records, app_version)

	# A batch already completed is answered from what is on the server rather than re-applied.
	if batch.status in ("Completed", "Partial", "Failed") and batch.get("__already_done"):
		return {**_batch_summary(batch, replayed=True), "results": _replay_results(records)}

	results = []
	resolved: dict[str, str] = {}  # client_uuid -> server name, within this batch

	for record in records:
		results.append(_apply(record, user, device, batch, resolved))

	batch.accepted_count = sum(
		1 for r in results if r["status"] in ("created", "updated", "duplicate"))
	batch.rejected_count = sum(1 for r in results if r["status"] in ("rejected", "held"))
	batch.conflict_count = sum(1 for r in results if r["status"] == "conflict")
	batch.complete()

	device.touch(synced=True)

	summary = _batch_summary(batch)
	summary["results"] = results
	return summary


def _apply(record: dict, user: str, device, batch, resolved: dict) -> dict:
	doctype = record.get("doctype")
	client_uuid = record.get("client_uuid")

	base = {"client_uuid": client_uuid, "doctype": doctype}

	if not doctype or not client_uuid:
		return {**base, "status": "rejected", "code": "BAD_RECORD",
		        "message": "Record is missing doctype or client_uuid."}

	entry = registry.get(doctype)
	if not entry or not entry.push:
		return {**base, "status": "rejected", "code": "NOT_SYNCABLE",
		        "message": f"{doctype} cannot be created from the field app."}

	data = dict(record.get("data") or {})

	# A record that opens and closes is pushed twice - a day the rep started in the morning and
	# finished at night, both queued on a handset with no signal in between. The second push
	# names what it closes and updates it; it cannot be another insert, because there is one
	# day. Checked before the idempotency test below, which would otherwise see the record
	# already there and drop the close on the floor.
	if entry.closes_field and data.get(entry.closes_field):
		return _apply_close(entry, data, client_uuid, base, resolved, batch, device, user)

	# Idempotency: already here means already done.
	existing = frappe.db.get_value(doctype, {entry.uuid_field: client_uuid}, "name")
	if existing:
		return {**base, "status": "duplicate", "name": existing}

	# Dependencies must already exist, either from an earlier batch or earlier in this one.
	for link_field in entry.depends_on:
		ref = data.get(link_field)
		if not ref:
			continue
		if ref in resolved:
			data[link_field] = resolved[ref]
			continue
		target = doctype_of(entry, link_field)
		if frappe.db.exists(target, ref):
			continue
		# A parent that landed in an earlier batch - or was told to the server directly, the way a
		# visit is once the signal comes back mid-visit - is still named by the id the phone gave
		# it. Without this the record waited for a parent that was already here, forever.
		name = _name_by_client_uuid(target, ref)
		if name:
			data[link_field] = name
			continue
		# Held, not failed. The client retries once the parent lands.
		return {**base, "status": "held", "code": "MISSING_PARENT",
		        "message": f"Waiting for {link_field} to sync first."}

	# The device never sets evidence. Whatever it sent for these is discarded.
	for owned in entry.server_owned:
		data.pop(owned, None)

	# Whose record this is, filled from the session rather than trusted from the payload.
	# The phone has no reason to know its rep's FieldMate Field User id, and every offline
	# record was being rejected for a missing mandatory field because of it. Filling it here
	# also closes the obvious hole: a device cannot push work onto a colleague's name.
	if frappe.get_meta(doctype).has_field("field_user"):
		mine = field_user_service.for_user(user)
		if mine:
			data["field_user"] = mine

	# A submittable record must go in as a draft and then be submitted, never inserted with
	# docstatus already 1 - Frappe would take that at face value and skip before_submit
	# entirely, which is where the visit checks it is actually finished.
	wants_submit = cint(data.pop("docstatus", 0)) == 1 and entry.submit_on_push

	data.update({"doctype": doctype, entry.uuid_field: client_uuid})

	# One record per savepoint. A bad record must undo only itself — a bare rollback would
	# discard the batch, the device touch, and every record already accepted in this push,
	# which is the opposite of what a partial batch is for.
	save_point = "fm_" + frappe.generate_hash(length=8)
	frappe.db.savepoint(save_point)

	try:
		doc = frappe.get_doc(data)
		# insert() keeps the permission check: `create` is the gate that decides whether this
		# rep may push this DocType at all, and the controllers enforce that the record names
		# them and nobody else.
		doc.insert()
		if wants_submit:
			# Submit is elevated, for the same reason as everywhere else: a rep holds create
			# and read on their own records and never submit (ADR-004). Without this every
			# submit_on_push record came back as a permission conflict for a real rep, and
			# nothing caught it because every gate ran as Administrator.
			doc.flags.ignore_permissions = True
			doc.submit()
		resolved[client_uuid] = doc.name
		return {**base, "status": "created", "name": doc.name,
		        "docstatus": cint(doc.docstatus)}

	except frappe.DuplicateEntryError:
		# Lost a race with a concurrent replay of the same record. Still idempotent.
		frappe.db.rollback(save_point=save_point)
		name = frappe.db.get_value(doctype, {entry.uuid_field: client_uuid}, "name")
		return {**base, "status": "duplicate", "name": name}

	except frappe.PermissionError as e:
		frappe.db.rollback(save_point=save_point)
		conflict = record_conflict(batch, device, user, doctype, client_uuid,
		                          "Permission Denied", data, str(e))
		return {**base, "status": "conflict", "conflict": conflict, "code": "PERMISSION_DENIED",
		        "message": "You do not have access to create this."}

	except Exception as e:
		frappe.db.rollback(save_point=save_point)
		conflict = record_conflict(batch, device, user, doctype, client_uuid,
		                          "Validation Failed", data, str(e))
		return {**base, "status": "conflict", "conflict": conflict, "code": "VALIDATION_FAILED",
		        "message": phone_message(e)}


def phone_message(e: Exception) -> str:
	"""The reason a record failed, fit to show the rep - never the server's own error text.

	A `frappe.throw` is written for the person at the counter ("Choose a reason for the missed
	order") and is passed on as it is. Anything else - a database error, a missing column, a bug -
	carries table and column names, SQL and paths, which SECURITY.md keeps off the phone (Phase 10
	M12). The full text is still kept on the server, in the conflict record, for whoever fixes it.
	"""
	# Not the rep's to fix, so nothing on the phone can say what went wrong.
	return user_message(e) or frappe._("This could not be saved. It is kept for your manager to look at.")


def user_message(e: Exception, log_title: str | None = None) -> str | None:
	"""The text of an error written for a person, or None if it was not written for anybody.

	The rule `phone_message` applies, for every other screen that shows a failure per row - the
	distributor's bulk actions and the importer (Phase 10 L7). With `log_title`, an error that
	is not shown is written to the Error Log instead, so it is not simply lost.
	"""
	if isinstance(e, frappe.ValidationError):
		text = strip_html_tags(str(e)).strip()
		if text:
			return text[:200]
	if log_title:
		frappe.log_error(title=log_title)
	return None


def _apply_close(entry, data: dict, client_uuid: str, base: dict, resolved: dict,
                 batch, device, user: str) -> dict:
	"""The second push for a record that opens and closes.

	Restricted to the fields `entry.update_fields` names, and that allow-list - not the
	permission - is what makes writing to an already-submitted record safe. A device that also
	sent `distance_km`, or a colleague's `field_user`, is ignored rather than trusted: what the
	day produced is counted on the server from the records.
	"""
	target = data.pop(entry.closes_field)

	# Idempotent on the closing id, separately from the record's own. The outbox retries, so a
	# close that already landed is the ordinary case on a bad connection rather than an error.
	done = frappe.db.get_value(entry.doctype, {entry.update_uuid_field: client_uuid}, "name")
	if done:
		return {**base, "status": "duplicate", "name": done}

	# The phone names the day by whatever it knows it as: the server name when the day was
	# opened online, its own client id when the open is still in this same batch or landed in
	# an earlier one.
	name = (
		resolved.get(target)
		or frappe.db.get_value(entry.doctype, {entry.uuid_field: target}, "name")
		or (target if frappe.db.exists(entry.doctype, target) else None)
	)
	if not name:
		# Held, not failed: the opening half may simply not have landed yet.
		return {**base, "status": "held", "code": "MISSING_PARENT",
		        "message": f"Waiting for the {entry.doctype} this closes to sync first."}

	values = {f: data[f] for f in entry.update_fields if f in data}
	if not values:
		return {**base, "status": "rejected", "code": "BAD_RECORD",
		        "message": "The close carried none of the fields this record accepts."}
	values[entry.update_uuid_field] = client_uuid

	save_point = "fm_" + frappe.generate_hash(length=8)
	frappe.db.savepoint(save_point)

	try:
		doc = frappe.get_doc(entry.doctype, name)
		# Read, deliberately: a Field Rep's read is `if_owner`, so this is the check that a
		# device cannot close a colleague's day. There is no `write` to test - a rep holds
		# none, by ADR-004 - which is why the elevation below is needed at all.
		if not frappe.has_permission(entry.doctype, "read", doc=doc):
			raise frappe.PermissionError(f"{entry.doctype} {name}")
		doc.update(values)
		doc.flags.ignore_permissions = True
		doc.save()
		resolved[client_uuid] = doc.name
		return {**base, "status": "updated", "name": doc.name,
		        "docstatus": cint(doc.docstatus)}

	except frappe.DuplicateEntryError:
		frappe.db.rollback(save_point=save_point)
		done = frappe.db.get_value(entry.doctype, {entry.update_uuid_field: client_uuid}, "name")
		return {**base, "status": "duplicate", "name": done}

	except frappe.PermissionError as e:
		frappe.db.rollback(save_point=save_point)
		conflict = record_conflict(batch, device, user, entry.doctype, client_uuid,
		                          "Permission Denied", data, str(e))
		return {**base, "status": "conflict", "conflict": conflict, "code": "PERMISSION_DENIED",
		        "message": "You do not have access to close this."}

	except Exception as e:
		frappe.db.rollback(save_point=save_point)
		conflict = record_conflict(batch, device, user, entry.doctype, client_uuid,
		                          "Validation Failed", data, str(e))
		return {**base, "status": "conflict", "conflict": conflict, "code": "VALIDATION_FAILED",
		        "message": phone_message(e)}


def _name_by_client_uuid(doctype: str, client_uuid: str) -> str | None:
	"""The record a phone-side id belongs to, if it has one and the record is here."""
	if not frappe.get_meta(doctype).has_field("client_uuid"):
		return None
	return frappe.db.get_value(doctype, {"client_uuid": client_uuid}, "name")


def doctype_of(entry, link_field: str) -> str:
	"""Target DocType of a dependency link field."""
	return frappe.get_meta(entry.doctype).get_field(link_field).options


# --------------------------------------------------------------------------------------
# conflicts
# --------------------------------------------------------------------------------------


def record_conflict(batch, device, user, doctype, client_uuid, conflict_type, payload, error) -> str:
	"""Capture a clash for a human. Never auto-resolved, never silently dropped.

	What the rep captured in the field is kept verbatim in `client_payload` so nothing is lost
	even when we cannot apply it.
	"""
	conflict = frappe.get_doc({
		"doctype": "FieldMate Sync Conflict",
		"batch": batch.name if batch else None,
		"device": device.name if device else None,
		"user": user,
		"reference_doctype": doctype,
		"client_uuid": client_uuid,
		"conflict_type": conflict_type,
		"status": "Open",
		"client_payload": json.dumps(payload, indent=2, default=str),
		"resolution_notes": error[:500] if error else None,
	})
	conflict.insert(ignore_permissions=True)
	return conflict.name


# --------------------------------------------------------------------------------------
# batch bookkeeping
# --------------------------------------------------------------------------------------


def _open_batch(batch_uuid: str, device, user: str, records: list, app_version: str | None):
	existing = frappe.db.get_value("FieldMate Sync Batch", {"batch_uuid": batch_uuid}, "name")
	if existing:
		batch = frappe.get_doc("FieldMate Sync Batch", existing)
		batch.set("__already_done", batch.status in ("Completed", "Partial", "Failed"))
		return batch

	batch = frappe.get_doc({
		"doctype": "FieldMate Sync Batch",
		"batch_uuid": batch_uuid,
		"device": device.name if device else None,
		"user": user,
		"direction": "Push",
		"status": "Processing",
		"record_count": len(records),
		"app_version": app_version,
		"payload_bytes": len(json.dumps(records, default=str)),
	})
	batch.insert(ignore_permissions=True)
	batch.set("__already_done", False)
	return batch


def _replay_results(records: list[dict]) -> list[dict]:
	"""Rebuild per-record outcomes for a batch the server has already applied.

	A replay is the normal end of a bad connection: the server finished the work and the
	response never arrived, so the phone sends the identical batch again. Answering with only
	a summary would be worse than useless - the device would never learn the server names, and
	anything queued against them (a shelf photo waiting for its visit) would be orphaned for
	good. The names are not stored on the batch, but they do not need to be: every record
	carries a client_uuid with a unique index, which is exactly what it is for.
	"""
	results = []
	for record in records:
		doctype = record.get("doctype")
		client_uuid = record.get("client_uuid")
		entry = registry.get(doctype)
		base = {"doctype": doctype, "client_uuid": client_uuid}

		if not entry or not client_uuid:
			results.append({**base, "status": "rejected", "code": "BAD_RECORD"})
			continue

		name = frappe.db.get_value(doctype, {entry.uuid_field: client_uuid}, "name")
		# A close carries its own id, held in a different field from the record's own. Without
		# this the replay reported it as never applied, and the phone would queue it again.
		if not name and entry.update_uuid_field:
			name = frappe.db.get_value(
				doctype, {entry.update_uuid_field: client_uuid}, "name")
		if name:
			results.append({**base, "status": "duplicate", "name": name,
			                "docstatus": cint(frappe.db.get_value(doctype, name, "docstatus"))})
			continue

		conflict = frappe.db.get_value(
			"FieldMate Sync Conflict",
			{"client_uuid": client_uuid, "reference_doctype": doctype},
			"name",
		)
		results.append({
			**base,
			"status": "conflict" if conflict else "rejected",
			"conflict": conflict,
			"code": "VALIDATION_FAILED" if conflict else "NOT_APPLIED",
			"message": "This record did not apply on the first attempt.",
		})
	return results


def _batch_summary(batch, replayed: bool = False) -> dict:
	return {
		"batch_uuid": batch.batch_uuid,
		"status": batch.status,
		"replayed": replayed,
		"record_count": cint(batch.record_count),
		"accepted": cint(batch.accepted_count),
		"rejected": cint(batch.rejected_count),
		"conflicts": cint(batch.conflict_count),
		"duration_ms": cint(batch.duration_ms),
	}


def batch_status(batch_uuid: str) -> dict:
	# Only the caller's own batch (Phase 10 L13). Somebody else's answers "Unknown", exactly like
	# one that never arrived, so a batch id says nothing about whose it is.
	name, owner = frappe.db.get_value("FieldMate Sync Batch", {"batch_uuid": batch_uuid},
	                                  ["name", "user"]) or (None, None)
	if not name or (owner != frappe.session.user
	                and not frappe.has_permission("FieldMate Sync Batch", "write")):
		return {"batch_uuid": batch_uuid, "status": "Unknown"}
	return _batch_summary(frappe.get_doc("FieldMate Sync Batch", name))
