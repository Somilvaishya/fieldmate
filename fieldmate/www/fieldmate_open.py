"""Where v16 sends somebody who picked FieldMate: on to wherever they belong.

Frappe v16 answers a login with the default app's route without asking whether the person can
open it, so a distributor's default app - set so a depot never lands on another app's tile - led to
Desk. This page is that route. It shows nothing; it only redirects. See
`fieldmate.permissions.landing_path` for who goes where.
"""

import frappe

from fieldmate.permissions import landing_path

no_cache = 1


def get_context(context):
	frappe.redirect(landing_path(frappe.session.user))
