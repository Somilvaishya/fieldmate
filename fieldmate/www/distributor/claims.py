"""Server context for the depot's scheme claims."""

import frappe

from fieldmate.services import portal as portal_service

no_cache = 1


def get_context(context):
	if frappe.session.user == "Guest":
		frappe.local.flags.redirect_location = "/login?redirect-to=/distributor/claims"
		raise frappe.Redirect

	row = portal_service.me(depot=frappe.form_dict.get("depot"))
	portal_service.touch(row)

	context.no_cache = 1
	context.page = "claims"
	# A System Manager has no depot of their own and picks one from the header.
	context.depots = portal_service.depots() if row.get("is_overseer") else []
	context.distributor = row.distributor
	context.depot_name = frappe.db.get_value("Customer", row.distributor, "customer_name") \
		or row.distributor
	context.full_name = frappe.db.get_value("User", row.user, "full_name") or row.user
	context.designation = row.designation
	context.can_claim = bool(row.can_raise_claims)
	return context
