"""Give every active depot login FieldMate as its default app.

New ones get it when their Portal User is saved. These are the ones made before that: without
it, signing in sends a depot to whichever app on the bench shows its tile to everybody, where it
meets "Not permitted" instead of its order queue. Safe to re-run.
"""

import frappe

from fieldmate.fieldmate.doctype.fieldmate_portal_user.fieldmate_portal_user import (
	land_on_the_portal,
)


def execute():
	for user in frappe.get_all("FieldMate Portal User", filters={"is_active": 1}, pluck="user"):
		if frappe.db.exists("User", user):
			land_on_the_portal(user)
