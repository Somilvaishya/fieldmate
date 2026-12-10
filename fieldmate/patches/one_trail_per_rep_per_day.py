"""Fold each rep's same-day trails into one, then let the database refuse a second.

Two uploads racing at the start of a day each found no trail and each created one. The day's
path - and the distance an expense claim is paid against - was split across two rows, and every
reader took whichever row the database returned first.

Runs before the model sync: the unique key cannot be added while duplicates exist.
"""

import json

import frappe

from fieldmate.fieldmate.doctype.fieldmate_location_trail.fieldmate_location_trail import (
	on_doctype_update,
)
from fieldmate.services.trail import merge_pings, summarise


def execute():
	if not frappe.db.table_exists("FieldMate Location Trail"):
		return
	groups = frappe.db.sql("""
		select field_user, trail_date
		from `tabFieldMate Location Trail`
		group by field_user, trail_date
		having count(*) > 1""", as_dict=True)

	for g in groups:
		rows = frappe.get_all(
			"FieldMate Location Trail",
			filters={"field_user": g.field_user, "trail_date": g.trail_date},
			fields=["name", "trail", "day", "device_id"],
			order_by="creation asc")
		paths = [_pings(r.trail) for r in rows]
		# Keep the row holding most of the day, so the fewest references move.
		keep = max(range(len(rows)), key=lambda i: len(paths[i]))
		pings = sorted(merge_pings(*paths), key=lambda p: str(p.get("t") or ""))

		values = {"trail": json.dumps(pings, separators=(",", ":"), default=str), **summarise(pings)}
		values["day"] = rows[keep].day or next((r.day for r in rows if r.day), None)
		values["device_id"] = rows[keep].device_id or next((r.device_id for r in rows if r.device_id), None)
		frappe.db.set_value("FieldMate Location Trail", rows[keep].name, values, update_modified=False)

		gone = [r.name for i, r in enumerate(rows) if i != keep]
		frappe.db.delete("FieldMate Location Trail", {"name": ["in", gone]})
		print(f"FieldMate: merged {len(rows)} trails for {g.field_user} on {g.trail_date} "
		      f"into {rows[keep].name} ({len(pings)} pings)")

	frappe.db.commit()
	on_doctype_update()


def _pings(raw):
	try:
		return json.loads(raw or "[]")
	except ValueError:
		return []
