"""What the live map shows: where each rep is, the shops on the map, and a rep's day.

Built the way a delivery operator's map is: every rep's last known point is a single column
read (`FieldMate Field User.last_*`, kept current by `trail.remember_position`), shops are read
for the visible map area only, and a rep's full trail is read only when somebody asks for it.

Scoped the way every manager screen is since the Phase 10 pass: an Area or Regional Manager sees
their own reporting line, the Sales Head and above see the company (`field_user.team_scope`).
Shops are read with the caller's own permissions, so a territory-bound manager never gets a pin
outside their territory either.
"""

from __future__ import annotations

import json

import frappe
from frappe.utils import cint, flt, get_datetime, getdate, now_datetime, today

from fieldmate.services import field_user as field_user_service

# How fresh a fix has to be for the rep to count as live. The phone sends one within about a
# minute of moving and at least every five minutes while a day is open (`sync/pinger.js`).
LIVE_MINUTES = 15
# Beyond this the marker is shown greyed with how long ago it was.
STALE_MINUTES = 60
# A ceiling on shops per request. Zoomed out over a whole state, the map clusters anyway.
MAX_OUTLETS = 5000

MAP_ROLES = ("System Manager", "FieldMate Admin", "FieldMate Sales Head",
             "FieldMate Regional Manager", "FieldMate Area Manager")


def assert_may_view(user: str | None = None) -> None:
	user = user or frappe.session.user
	if user == "Administrator" or set(frappe.get_roles(user)) & set(MAP_ROLES):
		return
	frappe.throw(frappe._("The live map is for managers."), frappe.PermissionError)


def _people(user: str | None, field_user: str | None, territory: str | None) -> list[str] | None:
	"""The Field Users this caller may see, narrowed by what they filtered on. None is all."""
	scope = field_user_service.team_scope(user)
	if field_user:
		if scope is not None and field_user not in scope:
			return []
		return [field_user]
	if territory:
		from fieldmate.fieldmate.doctype.fieldmate_beat.fieldmate_beat import (
			territory_and_descendants,
		)
		inside = frappe.get_all("FieldMate Field User",
		                        filters={"territory": ["in", territory_and_descendants(territory)]},
		                        pluck="name")
		return [p for p in inside if scope is None or p in scope]
	return scope


def status_of(row, now=None, on_visit: bool = False, day_open: bool = False) -> str:
	"""on_visit, moving (a fresh fix), stale (a fix up to an hour old), or offline."""
	if on_visit:
		return "on_visit"
	if not row.get("last_location_on"):
		return "offline"
	age = ((now or now_datetime()) - get_datetime(row["last_location_on"])).total_seconds() / 60
	if age <= LIVE_MINUTES and day_open:
		return "active"
	if age <= STALE_MINUTES:
		return "stale"
	return "offline"


def reps(user: str | None = None, field_user: str | None = None,
         territory: str | None = None) -> list[dict]:
	assert_may_view(user)
	people = _people(user, field_user, territory)
	filters = {"status": "Active"}
	if people is not None:
		if not people:
			return []
		filters["name"] = ["in", people]

	rows = frappe.get_all(
		"FieldMate Field User", filters=filters,
		fields=["name", "full_name", "designation", "territory", "mobile_no",
		        "last_latitude", "last_longitude", "last_accuracy_m", "last_location_on"],
		limit_page_length=0)
	if not rows:
		return []
	names = [r.name for r in rows]

	days = {d.field_user: d for d in frappe.get_all(
		"FieldMate Day", filters={"field_user": ["in", names], "day_date": today(),
		                          "status": "Open", "docstatus": 1},
		fields=["field_user", "start_time", "planned_beat"])}
	open_days = set(days)
	in_shop = {}
	for v in frappe.get_all(
			"FieldMate Visit",
			filters={"field_user": ["in", names], "visit_date": today(),
			         "check_out_time": ["is", "not set"], "docstatus": ["<", 2]},
			fields=["field_user", "outlet"]):
		in_shop[v.field_user] = v.outlet
	shop_names = dict(frappe.get_all(
		"FieldMate Outlet", filters={"name": ["in", list(in_shop.values())]},
		fields=["name", "outlet_name"], as_list=True)) if in_shop else {}
	done = {}
	for v in frappe.get_all(
			"FieldMate Visit",
			filters={"field_user": ["in", names], "visit_date": today(), "docstatus": ["<", 2]},
			fields=["field_user", "count(name) as visits", "sum(order_value) as ordered"],
			group_by="field_user"):
		done[v.field_user] = v

	now = now_datetime()
	out = []
	for r in rows:
		has_fix = r.last_latitude not in (None, 0) or r.last_longitude not in (None, 0)
		today_row = done.get(r.name) or {}
		out.append({
			"name": r.name,
			"full_name": r.full_name or r.name,
			"designation": r.designation,
			"territory": r.territory,
			"mobile_no": r.mobile_no,
			"latitude": flt(r.last_latitude) if has_fix else None,
			"longitude": flt(r.last_longitude) if has_fix else None,
			"accuracy_m": cint(r.last_accuracy_m),
			"located_on": str(r.last_location_on) if r.last_location_on else None,
			"day_open": r.name in open_days,
			"day_started": str(days[r.name].start_time) if days.get(r.name) and days[r.name].start_time else None,
			"beat": days[r.name].planned_beat if days.get(r.name) else None,
			"in_shop": in_shop.get(r.name),
			"in_shop_name": shop_names.get(in_shop.get(r.name)),
			"visits_today": cint(today_row.get("visits")),
			"ordered_today": flt(today_row.get("ordered")),
			"status": status_of(r, now, on_visit=r.name in in_shop,
			                    day_open=r.name in open_days),
		})
	return out


def outlets(south: float, west: float, north: float, east: float,
            user: str | None = None, territory: str | None = None, beat: str | None = None,
            approval_status: str | None = None, channel: str | None = None,
            field_user: str | None = None) -> dict:
	"""Shops with a pin inside the visible box, read with the caller's own permissions."""
	assert_may_view(user)
	# Plain comparisons, not `between`: Frappe builds `between` for dates and treats its values
	# as dates whatever the column is.
	filters = [
		["latitude", ">=", flt(south)], ["latitude", "<=", flt(north)],
		["longitude", ">=", flt(west)], ["longitude", "<=", flt(east)],
		["latitude", "!=", 0], ["longitude", "!=", 0],
	]
	if territory:
		from fieldmate.fieldmate.doctype.fieldmate_beat.fieldmate_beat import (
			territory_and_descendants,
		)
		filters.append(["territory", "in", territory_and_descendants(territory)])
	if beat:
		filters.append(["primary_beat", "=", beat])
	if approval_status:
		filters.append(["approval_status", "=", approval_status])
	if channel:
		filters.append(["channel", "=", channel])
	if field_user:
		beats = frappe.get_all("FieldMate Beat", filters={"assigned_to": field_user}, pluck="name")
		filters.append(["primary_beat", "in", beats or ["__none__"]])

	rows = frappe.get_list(
		"FieldMate Outlet", filters=filters,
		fields=["name", "outlet_name", "latitude", "longitude", "approval_status",
		        "outlet_status", "channel", "outlet_class", "primary_beat", "city", "territory"],
		limit_page_length=MAX_OUTLETS + 1, user=user or frappe.session.user)
	# The first check-in today, per shop: the popup says "Visited today at 11:20".
	visited = {}
	if rows:
		for v in frappe.get_all(
				"FieldMate Visit",
				filters={"outlet": ["in", [r.name for r in rows]], "visit_date": today(),
				         "docstatus": ["<", 2]},
				fields=["outlet", "min(check_in_time) as first_in"], group_by="outlet"):
			visited[v.outlet] = str(v.first_in) if v.first_in else ""
	for r in rows:
		r["visited_today"] = r.name in visited
		r["visited_at"] = visited.get(r.name) or None
	return {"outlets": rows[:MAX_OUTLETS], "truncated": len(rows) > MAX_OUTLETS}


def day_of(field_user: str, date=None, user: str | None = None) -> dict:
	"""One rep's day: the trail they rode and the shops they walked into, in order."""
	assert_may_view(user)
	field_user_service.assert_in_team(field_user, user)
	date = getdate(date or today())

	raw = frappe.db.get_value("FieldMate Location Trail",
	                          {"field_user": field_user, "trail_date": date},
	                          ["trail", "total_distance_km"], as_dict=True) or {}
	try:
		pings = json.loads(raw.get("trail") or "[]")
	except ValueError:
		pings = []
	from fieldmate.services.trail import MAX_ACCURACY_M

	path = [[flt(p["lat"]), flt(p["lon"]), p.get("t")]
	        for p in sorted(pings, key=lambda p: str(p.get("t") or ""))
	        if p.get("lat") not in (None, "") and p.get("lon") not in (None, "")
	        and (p.get("acc") in (None, "") or flt(p["acc"]) <= MAX_ACCURACY_M)]

	visits = frappe.get_all(
		"FieldMate Visit",
		filters={"field_user": field_user, "visit_date": date, "docstatus": ["<", 2]},
		fields=["name", "outlet", "check_in_time", "check_out_time", "order_value",
		        "check_in_latitude", "check_in_longitude"],
		order_by="check_in_time asc")
	names = {v.outlet for v in visits}
	shop_names = dict(frappe.get_all("FieldMate Outlet", filters={"name": ["in", list(names)]},
	                                 fields=["name", "outlet_name"], as_list=True)) if names else {}
	for v in visits:
		v["outlet_name"] = shop_names.get(v.outlet, v.outlet)
	return {"field_user": field_user, "date": str(date), "path": path, "visits": visits,
	        "distance_km": flt(raw.get("total_distance_km"))}


def filter_options(user: str | None = None) -> dict:
	"""What the map's dropdowns offer: only what this manager could filter down to."""
	assert_may_view(user)
	user = user or frappe.session.user
	scope = field_user_service.team_scope(user)
	people_filters = {"status": "Active"}
	if scope is not None:
		people_filters["name"] = ["in", scope or ["__none__"]]
	people = frappe.get_all("FieldMate Field User", filters=people_filters,
	                        fields=["name", "full_name", "territory"], order_by="full_name asc",
	                        limit_page_length=0)
	beat_filters = {"is_active": 1}
	if scope is not None:
		beat_filters["assigned_to"] = ["in", scope or ["__none__"]]
	beats = frappe.get_list("FieldMate Beat", filters=beat_filters,
	                        fields=["name", "beat_name", "assigned_to"], order_by="beat_name asc",
	                        limit_page_length=0, user=user)
	territories = sorted({p.territory for p in people if p.territory})
	channels = frappe.get_all("FieldMate Outlet Channel", pluck="name", order_by="name asc",
	                          limit_page_length=0)
	return {
		"reps": [{"name": p.name, "full_name": p.full_name or p.name} for p in people],
		"beats": beats,
		"territories": territories,
		"channels": channels,
	}
