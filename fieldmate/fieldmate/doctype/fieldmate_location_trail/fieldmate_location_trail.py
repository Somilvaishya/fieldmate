import frappe
from frappe.model.document import Document

# One trail per rep per day. Two uploads racing at the start of a day each found no row and each
# created one, splitting the day's path - and the distance a rep is paid for - across two records.
UNIQUE_REP_DAY = "unique_rep_trail_per_day"


class FieldMateLocationTrail(Document):
	pass


def on_doctype_update():
	frappe.db.add_unique("FieldMate Location Trail", ["field_user", "trail_date"],
	                     constraint_name=UNIQUE_REP_DAY)
