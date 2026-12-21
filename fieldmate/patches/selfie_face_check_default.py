"""Write the selfie face-check switch's default into the Single.

`FieldMate Settings.selfie_face_check` is a Check with a default of 1. A field added to a Single
gets no row in `tabSingles`, and an absent Check can read back as 0 on some sites (see
`switch_on_the_gps_trail` for how that was found), so a deploy that only meant to add the switch
would have it **off** there, and nobody would know it had ever been on.

Only a missing row is filled: a site where an admin has already switched it off keeps its answer,
and this is safe to re-run.
"""

import frappe

DOCTYPE = "FieldMate Settings"
FIELD = "selfie_face_check"


def execute():
	df = frappe.get_meta(DOCTYPE).get_field(FIELD)
	if not df:
		return
	rows = frappe.db.sql(
		"select value from tabSingles where doctype = %s and field = %s", (DOCTYPE, FIELD))
	if rows:
		print(f"  FieldMate: the selfie face check is already set to {rows[0][0]!r}; left alone")
		return
	default = df.default or "0"
	frappe.db.sql(
		"insert into tabSingles (doctype, field, value) values (%s, %s, %s)",
		(DOCTYPE, FIELD, default))
	frappe.clear_document_cache(DOCTYPE, DOCTYPE)
	frappe.cache().delete_value("fieldmate_settings")
	print(f"  FieldMate: the selfie face check had no stored value; written as {default!r}")
