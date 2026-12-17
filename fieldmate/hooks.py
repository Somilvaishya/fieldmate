from fieldmate.compat import desk_tile_route

app_name = "fieldmate"
app_title = "FieldMate"
app_publisher = "somilvaishya"
app_description = "Sales Force Automation for field sales teams - offline-first PWA on Frappe and ERPNext"
app_email = "nexaflowtech007@gmail.com"
app_license = "mit"

# Apps
# ------------------

required_apps = ["erpnext"]  # hrms is optional - probed via fieldmate.compat.capabilities()

# Each item in the list will be shown as an app in the apps page
add_to_apps_screen = [
	{
		"name": "fieldmate",
		"logo": "/assets/fieldmate/images/fieldmate-logo.png",
		"title": "FieldMate",
		# "/app/fieldmate" on v15. On v16 a page that sends each person where they belong - see
		# `compat.desk_tile_route`.
		"route": desk_tile_route(),
		"has_permission": "fieldmate.permissions.check_app_permission",
	}
]

# Includes in <head>
# ------------------

# include js, css files in header of desk.html
# app_include_css = "/assets/fieldmate/css/fieldmate.css"
# app_include_js = "/assets/fieldmate/js/fieldmate.js"

# include js, css files in header of web template
# web_include_css = "/assets/fieldmate/css/fieldmate.css"
# web_include_js = "/assets/fieldmate/js/fieldmate.js"

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "fieldmate/public/scss/website"

# include js, css files in header of web form
# webform_include_js = {"doctype": "public/js/doctype.js"}
# webform_include_css = {"doctype": "public/css/doctype.css"}

# include js in page
# page_js = {"page" : "public/js/file.js"}

# include js in doctype views
# doctype_js = {"doctype" : "public/js/doctype.js"}
# doctype_list_js = {"doctype" : "public/js/doctype_list.js"}
# doctype_tree_js = {"doctype" : "public/js/doctype_tree.js"}
# doctype_calendar_js = {"doctype" : "public/js/doctype_calendar.js"}

# Svg Icons
# ------------------
# include app icons in desk
# app_include_icons = "fieldmate/public/icons.svg"

# Home Pages
# ----------

# application home page (will override Website Settings)
# home_page = "login"

# website user home page (by Role)
# A depot login is a Website User. Without this it lands on the site's home page - often `app`,
# which is Desk - and sees "Not permitted" instead of its order queue.
role_home_page = {
	"FieldMate Distributor": "distributor",
}

# Generators
# ----------

# automatically create page for each record of this doctype
# website_generators = ["Web Page"]

# Jinja
# ----------

# add methods and filters to jinja environment
# jinja = {
# 	"methods": "fieldmate.utils.jinja_methods",
# 	"filters": "fieldmate.utils.jinja_filters"
# }

# Installation
# ------------

before_install = "fieldmate.setup.install.before_install"
after_install = "fieldmate.setup.install.after_install"

# The idempotency keys have to reach sites that were installed before Phase 6, not only new ones.
# Both are idempotent, so running them on every migrate costs nothing and means an existing site
# is never left with adapters that refuse to post.
after_migrate = [
	"fieldmate.setup.install.create_roles",
	"fieldmate.setup.install.create_idempotency_fields",
	# The channel fields on ERPNext Customer. A party we bill is a Customer with a tier, not a
	# record of our own (Phase 1).
	"fieldmate.setup.install.create_customer_fields",
	# Somewhere on Item to record the printed price, which ERPNext has no field for. Creates the
	# field and never a value, and refuses where the site already has an `mrp` column of its own
	# (Phase 1, step 3).
	"fieldmate.setup.install.create_item_mrp_field",
	# The five exception rules, created once and never edited again - a site that has tuned a
	# threshold keeps its own (Phase 8).
	"fieldmate.services.alerts.install_starter_rules",
	# Point Insights at the snapshot, on the sites that have Insights. Silent everywhere else,
	# which is most of them (Phase 8).
	"fieldmate.setup.insights.after_migrate",
]

# Uninstallation
# ------------

# What Frappe's own uninstall leaves on other apps' records: territory permissions, scheduled
# jobs, attached photos, custom fields. See uninstall.py for why each one matters.
before_uninstall = "fieldmate.uninstall.before_uninstall"

# Integration Setup
# ------------------
# To set up dependencies/integrations with other apps
# Name of the app being installed is passed as an argument

# before_app_install = "fieldmate.utils.before_app_install"
# after_app_install = "fieldmate.utils.after_app_install"

# Integration Cleanup
# -------------------
# To clean up dependencies/integrations with other apps
# Name of the app being uninstalled is passed as an argument

# before_app_uninstall = "fieldmate.utils.before_app_uninstall"
# after_app_uninstall = "fieldmate.utils.after_app_uninstall"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "fieldmate.notifications.get_notification_config"

# Permissions
# -----------
# Permissions evaluated in scripted ways

# A distributor portal session is narrowed to its own depot by the framework as well as by
# `services.portal`, which is the only thing that calls it. Belt and braces on purpose: the
# service layer covers the portal's own screens, and these two cover every other route into the
# same rows - a report, a Desk list, an api.resource call, anything added later that forgets.
# Both return a no-op for every session that is not a portal user, which is nearly all of them.
#
# Phase 7 adds a second, narrower rule on the four DocTypes that carry somebody's own numbers.
# Territory scoping cannot cover these: a target belongs to a person, not to a place, and two
# reps routinely share a territory. A rep sees the rows that name them; every manager keeps the
# full view.
permission_query_conditions = {
	"FieldMate Order": "fieldmate.services.portal.order_query",
	"FieldMate Claim": "fieldmate.services.portal.claim_query",
	"FieldMate Target Plan": "fieldmate.services.field_user.target_plan_query",
	"FieldMate Achievement": "fieldmate.services.field_user.achievement_query",
	"FieldMate Incentive Payout": "fieldmate.services.field_user.incentive_payout_query",
	"FieldMate Expense Claim": "fieldmate.services.field_user.expense_claim_query",
	# Phase 8. A rep's own numbers, for the same reason as the four above.
	"FieldMate KPI Snapshot": "fieldmate.services.field_user.kpi_snapshot_query",
	# Where a person was all day. The most personal row the app keeps, and the one the Field Rep
	# role could read for every colleague until this line existed.
	"FieldMate Location Trail": "fieldmate.services.field_user.location_trail_query",
	# Phase 10. The rest of what is personal - the day and its selfie, the shops walked into, the
	# phone carried. A rep sees their own, a manager their team, the Sales Head everybody.
	"FieldMate Day": "fieldmate.services.field_user.day_query",
	"FieldMate Visit": "fieldmate.services.field_user.visit_query",
	"FieldMate Device Registry": "fieldmate.services.field_user.device_query",
	# Which shops a rep walks, on which day. A rep read every colleague's plan, a manager every
	# team's (Phase 10).
	"FieldMate Journey Plan": "fieldmate.services.field_user.journey_plan_query",
	# Which shops a rep sold to and what each was given - a rep read every colleague's (L3).
	"FieldMate Scheme Ledger": "fieldmate.services.field_user.scheme_ledger_query",
}

# A rep's territory is a Territory User Permission, and a user with none is not filtered at all.
# So a Field Rep whose record is inactive or missing does not get a session - by any login path.
on_login = "fieldmate.services.field_user.refuse_a_rep_without_an_active_record"

has_permission = {
	"FieldMate Order": "fieldmate.services.portal.order_permission",
	"FieldMate Claim": "fieldmate.services.portal.claim_permission",
	"FieldMate Target Plan": "fieldmate.services.field_user.own_row_permission",
	"FieldMate Achievement": "fieldmate.services.field_user.own_row_permission",
	"FieldMate Incentive Payout": "fieldmate.services.field_user.own_row_permission",
	"FieldMate Expense Claim": "fieldmate.services.field_user.own_row_permission",
	"FieldMate KPI Snapshot": "fieldmate.services.field_user.own_row_permission",
	# The query condition scopes a list; this one refuses a trail opened by name directly.
	"FieldMate Location Trail": "fieldmate.services.field_user.team_row_permission",
	"FieldMate Day": "fieldmate.services.field_user.team_row_permission",
	"FieldMate Visit": "fieldmate.services.field_user.team_row_permission",
	"FieldMate Device Registry": "fieldmate.services.field_user.device_permission",
	"FieldMate Journey Plan": "fieldmate.services.field_user.team_row_permission",
	"FieldMate Scheme Ledger": "fieldmate.services.field_user.own_row_permission",
}

# DocType Class
# ---------------
# Override standard doctype classes

# override_doctype_class = {
# 	"ToDo": "custom_app.overrides.CustomToDo"
# }

# Document Events
# ---------------
# Hook on document methods and events

# doc_events = {
# 	"*": {
# 		"on_update": "method",
# 		"on_cancel": "method",
# 		"on_trash": "method"
# 	}
# }

# Scheduled Tasks
# ---------------

# scheduler_events = {
# 	"all": [
# 		"fieldmate.tasks.all"
# 	],
# 	"daily": [
# 		"fieldmate.tasks.daily"
# 	],
# 	"hourly": [
# 		"fieldmate.tasks.hourly"
# 	],
# 	"weekly": [
# 		"fieldmate.tasks.weekly"
# 	],
# 	"monthly": [
# 		"fieldmate.tasks.monthly"
# 	],
# }

# Testing
# -------

# Set a site up before its first test runs: complete the setup wizard when there is no Company,
# which is what creates `All Territories`, `All Item Groups`, a fiscal year and a chart of
# accounts - every one of which this suite's fixtures link to.
#
# Frappe calls the hook belonging to **the app being tested**, so `--app fieldmate` looks here and
# nowhere else. Without this line a fresh site runs 1272 tests and 906 of them die in setUp on
# "Could not find Parent Territory: All Territories". It never showed on a developer machine
# because those sites were set up by hand months ago.
#
# It points at our own function because ERPNext v16 removed its `before_tests`. Ours calls
# ERPNext's where it exists (v15, unchanged) and does the same work where it does not. It also
# clears `tabItem Price` before every run: fine on a site kept for tests, and one more reason not
# to point a test run at anything else.
before_tests = "fieldmate.tests.bootstrap.before_tests"

# Overriding Methods
# ------------------------------
#
# override_whitelisted_methods = {
# 	"frappe.desk.doctype.event.event.get_events": "fieldmate.event.get_events"
# }
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
# override_doctype_dashboards = {
# 	"Task": "fieldmate.task.get_dashboard_data"
# }

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

# ignore_links_on_delete = ["Communication", "ToDo"]

# Request Events
# ----------------
# before_request = ["fieldmate.utils.before_request"]
# after_request = ["fieldmate.utils.after_request"]

# Job Events
# ----------
# before_job = ["fieldmate.utils.before_job"]
# after_job = ["fieldmate.utils.after_job"]

# User Data Protection
# --------------------

# user_data_fields = [
# 	{
# 		"doctype": "{doctype_1}",
# 		"filter_by": "{filter_by}",
# 		"redact_fields": ["{field_1}", "{field_2}"],
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_2}",
# 		"filter_by": "{filter_by}",
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_3}",
# 		"strict": False,
# 	},
# 	{
# 		"doctype": "{doctype_4}"
# 	}
# ]

# Authentication and authorization
# --------------------------------

# auth_hooks = [
# 	"fieldmate.auth.validate"
# ]

# Automatically update python controller files with type annotations for this app.
# export_python_type_annotations = True

# default_log_clearing_doctypes = {
# 	"Logging DocType Name": 30  # days to retain logs
# }

# Translation
# ------------
# List of apps whose translatable strings should be excluded from this app's translations.
# ignore_translatable_strings_from = []

# The PWA is served straight from fieldmate/www/fieldmate/ and routes on the hash,
# so no website_route_rules rewrite is needed.

# ---------------------------------------------------------------------------
# Scheduled work
# ---------------------------------------------------------------------------
scheduler_events = {
	"daily": [
		# Close days a rep forgot to end, so tomorrow starts cleanly. The record is marked
		# Auto Closed rather than Closed: a forgotten day is not a finished one.
		"fieldmate.tasks.close_stale_days",
		# A season booking whose money is late, told to the rep who collects it and the manager
		# who asks. Once a booking per day - the job running twice must not tell anybody twice.
		"fieldmate.tasks.remind_booking_payments",
		# GPS trails track a named employee. Keep them only as long as FieldMate Settings says.
		"fieldmate.tasks.purge_old_trails",
		# Re-measure every live target plan. This is what makes a rep's performance screen a
		# read of one stored row rather than a count over a month of orders on every open
		# (Gate 7 criterion 5).
		"fieldmate.tasks.measure_targets",
		# What every shop owed at the end of the day, frozen before the rollup reads it. The
		# rollup answers "what is owed" as this figure plus what was billed today, so running
		# it the other way round would report yesterday's position as today's.
		"fieldmate.tasks.snapshot_outstanding",
		# Phase 8. The KPI snapshot is what every chart, report and screen reads, so it is
		# rebuilt before anybody looks at it, and the alerts run after - they read the rows the
		# rollup just wrote, and running them first would judge yesterday on the day before's
		# numbers.
		"fieldmate.tasks.roll_up_kpis",
		"fieldmate.tasks.run_alerts",
	],
	"hourly": [
		# Today only. A manager watching the morning should not be reading last night.
		"fieldmate.tasks.refresh_today_kpis",
	],
}
