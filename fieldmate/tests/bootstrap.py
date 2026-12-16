"""Set a site up before its first test runs - on v15 and on v16.

`hooks.before_tests` points here. ERPNext v15 shipped `erpnext.setup.utils.before_tests`, which
completes the setup wizard when the site has no Company. That is what creates `All Territories`,
`All Item Groups`, a fiscal year and a chart of accounts, and every fixture in this suite links to
them.

ERPNext v16 removed that function. It keeps the two helpers it used and moved its own test data
into `erpnext.tests.utils`, which this suite does not load - so on v16 a fresh site had none of the
above, and the whole run died in setUp on "Could not find Item Group: All Item Groups".

So: where ERPNext still has the function, call it, and nothing changes on v15. Where it does not,
do the same job with the helpers v16 kept. The company is "Wind Power LLC" either way, because that
is the name ERPNext's own hook gives it and the name this suite's sites already carry.

Like the rest of `tests/`, this imports ERPNext directly. It is not production code and nothing
outside the test runner calls it.
"""

import frappe
from frappe.utils.data import now_datetime


def before_tests() -> None:
	from erpnext.setup import utils as erpnext_setup

	erpnext_hook = getattr(erpnext_setup, "before_tests", None)
	if erpnext_hook:
		return erpnext_hook()

	frappe.clear_cache()

	# complete setup if missing
	if not frappe.db.a_row_exists("Company"):
		from frappe.desk.page.setup_wizard.setup_wizard import setup_complete

		year = now_datetime().year
		setup_complete(
			{
				"currency": "USD",
				"full_name": "Test User",
				"company_name": "Wind Power LLC",
				"timezone": "America/New_York",
				"company_abbr": "WP",
				"industry": "Manufacturing",
				"country": "United States",
				"fy_start_date": f"{year}-01-01",
				"fy_end_date": f"{year}-12-31",
				"language": "english",
				"company_tagline": "Testing",
				"email": "test@erpnext.com",
				"password": "test",
				"chart_of_accounts": "Standard",
			}
		)

	# Same as the v15 hook, which also clears prices before each run. Fine on a site kept for
	# tests, and one more reason not to point a test run at anything else.
	frappe.db.delete("Item Price")

	erpnext_setup._enable_all_roles_for_admin()
	erpnext_setup.set_defaults_for_tests()

	frappe.db.commit()
