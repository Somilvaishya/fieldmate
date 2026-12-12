"""Write the Live Tracking settings' defaults into the Single.

A field added to a Single gets no row in `tabSingles`, and an absent Check or Int can read back as
0 (see `switch_on_the_gps_trail` for how that was found). Read as 0, live tracking would be
**off** on every site that deployed it, and the bounds check would refuse the next save of the
settings page with "must be between 5 and 120. Got 0".

Only missing rows are filled, so an admin's own choice is never overwritten and this is safe to
re-run.
"""

import frappe

DOCTYPE = "FieldMate Settings"
FIELDS = ("live_tracking", "live_fix_seconds", "live_fix_metres", "live_upload_seconds",
          "keep_screen_on_while_moving", "pause_location_uploads", "live_map_refresh_seconds",
          "live_map_push", "snap_trail_to_roads", "road_snap_server")


def execute():
	meta = frappe.get_meta(DOCTYPE)
	stored = {row[0] for row in frappe.db.sql(
		"select field from tabSingles where doctype = %s", (DOCTYPE,))}
	written = []
	for field in FIELDS:
		df = meta.get_field(field)
		if not df or field in stored or df.default in (None, ""):
			continue
		frappe.db.sql("insert into tabSingles (doctype, field, value) values (%s, %s, %s)",
		              (DOCTYPE, field, df.default))
		written.append(field)
	if written:
		frappe.clear_document_cache(DOCTYPE, DOCTYPE)
		frappe.cache().delete_value("fieldmate_settings")
	print(f"  FieldMate: live tracking defaults written for {len(written)} setting(s)")
