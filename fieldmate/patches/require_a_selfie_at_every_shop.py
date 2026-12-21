"""Switch on the selfie at every shop, once, on the sites that already have the setting.

`FieldMate Settings.require_visit_selfie` used to default to 0, so every existing site has stored a 0
that nobody chose. Changing the default only helps a new install; this writes the new answer onto the
sites that are already running.

It runs once (Frappe records a patch as done), so an admin who switches the setting off afterwards
keeps their answer. One who had switched it off *before* this deploy loses it - there is no telling
a chosen 0 from the old default, and the rule is now that every visit carries a selfie.
"""

import frappe

DOCTYPE = "FieldMate Settings"
FIELD = "require_visit_selfie"


def execute():
	if not frappe.get_meta(DOCTYPE).get_field(FIELD):
		return
	frappe.db.set_single_value(DOCTYPE, FIELD, 1)
	frappe.clear_document_cache(DOCTYPE, DOCTYPE)
	frappe.cache().delete_value("fieldmate_settings")
	print("  FieldMate: a selfie is now required at every shop")
