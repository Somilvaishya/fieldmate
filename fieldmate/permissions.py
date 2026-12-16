import frappe


def check_app_permission():
	"""Whether FieldMate's tile shows on the /apps screen and in the Desk app switcher.

	Only for somebody Desk will let in. A rep, an Area Manager or a Regional Manager is a Website
	User - they work in the PWA - and a tile that leads to /app would end on a 403.
	"""
	if frappe.session.user == "Administrator":
		return True
	if frappe.get_cached_value("User", frappe.session.user, "user_type") != "System User":
		return False
	return bool(frappe.has_permission("FieldMate Outlet", ptype="read"))


OPEN_ROUTE = "/fieldmate-open"


def landing_path(user: str) -> str:
	"""Where FieldMate's app tile should take this person.

	Behind `/fieldmate-open`, the page v16 sends a login to. v15 never reaches it: it picks the
	default app from the tiles the person can see, a depot sees none of ours, and it falls through
	to `role_home_page`. v16 does not look - it answers with the default app's route whether the
	person may open it or not - so a distributor with another app's tile on screen was sent to
	Desk and met "You are not permitted to access this page".

	So the route is one page that asks who is arriving: a depot goes to its portal, a rep to the
	phone app, and somebody Desk will let in to Desk.
	"""
	if user == "Guest":
		return f"/login?redirect-to={OPEN_ROUTE}"
	if frappe.get_cached_value("User", user, "user_type") == "System User":
		return "/app/fieldmate"
	if "FieldMate Distributor" in frappe.get_roles(user):
		return "/distributor"
	return "/fieldmate"
