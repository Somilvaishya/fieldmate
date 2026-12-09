"""Server context for the depot's order queue.

The guard is here rather than in the template because a template that renders and then hides
things is a template that has already sent them. `portal.me()` throws for anybody who is not an
active portal user, and a PermissionError on a website page is a 403, which is the right answer.
"""

import frappe

from fieldmate.services import portal as portal_service

no_cache = 1


def get_context(context):
	if frappe.session.user == "Guest":
		frappe.local.flags.redirect_location = "/login?redirect-to=/distributor/orders"
		raise frappe.Redirect

	row = portal_service.me(depot=frappe.form_dict.get("depot"))
	portal_service.touch(row)

	context.no_cache = 1
	context.portal_user = row
	context.page = "orders"
	# A System Manager has no depot of their own and picks one from the header.
	context.depots = portal_service.depots() if row.get("is_overseer") else []
	context.distributor = row.distributor
	context.depot_name = _depot_name(row.distributor)
	context.full_name = frappe.db.get_value("User", row.user, "full_name") or row.user
	context.designation = row.designation
	context.can_act = bool(row.can_accept_orders)
	return context


def _depot_name(distributor: str) -> str:
	"""What to call this depot on its own screens. The distributor is the Customer (step 2d)."""
	return frappe.db.get_value("Customer", distributor, "customer_name") or distributor
