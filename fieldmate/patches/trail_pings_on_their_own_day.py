"""Move every ping to the trail of the day it was taken on.

Uploads used to land in the trail of the day they *arrived*. A phone that sent last evening's
queued fixes with this morning's put yesterday's position at the head of today's trail: the live
map drew a straight line from where the rep was last night, and that distance was counted as
today's travel (kgopldummy, Dec 2026). `trail.append` now files each ping by its own date; this
moves the ones already misfiled, and re-summarises every trail it touches.
"""

import json

import frappe

from fieldmate.services import trail as trail_service


def execute():
	if not frappe.db.table_exists("FieldMate Location Trail"):
		return

	moved = 0
	for row in frappe.get_all("FieldMate Location Trail",
	                          fields=["name", "field_user", "trail_date", "trail"]):
		try:
			pings = json.loads(row.trail or "[]")
		except ValueError:
			continue
		stray = [p for p in pings if trail_service._day_of_ping(p) != row.trail_date]
		if not stray:
			continue

		keep = [p for p in pings if trail_service._day_of_ping(p) == row.trail_date]
		values = {"trail": json.dumps(keep, separators=(",", ":"), default=str),
		          **trail_service.summarise(keep)}
		frappe.db.set_value("FieldMate Location Trail", row.name, values, update_modified=False)

		by_day = {}
		for p in stray:
			by_day.setdefault(trail_service._day_of_ping(p), []).append(p)
		for on, batch in by_day.items():
			trail_service.append(row.field_user, batch,
			                     day=trail_service._day_doc(row.field_user, on), trail_date=on)
		moved += len(stray)

	if moved:
		print(f"FieldMate: moved {moved} GPS ping(s) to the trail of the day they were taken.")
