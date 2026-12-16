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

from fieldmate import compat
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
         territory: str | None = None, date=None) -> list[dict]:
	"""Every rep in view and what they are doing - today by default.

	A past date is a look back, not a live view: each rep stands where their last fix of that day
	put them, with that day's visits and orders, and a status of how the day went rather than
	what they are doing now.
	"""
	assert_may_view(user)
	on = getdate(date or today())
	if on > getdate(today()):
		on = getdate(today())
	if on < getdate(today()):
		return _reps_on(user, field_user, territory, on)
	# This screen is watching now: new fixes for its team are pushed to it as they arrive.
	from fieldmate.services import live_push

	live_push.note_viewer(user)
	people = _people(user, field_user, territory)
	filters = {"status": "Active"}
	if people is not None:
		if not people:
			return []
		filters["name"] = ["in", people]

	rows = frappe.get_all(
		"FieldMate Field User", filters=filters,
		fields=["name", "full_name", "designation", "territory", "mobile_no",
		        "last_latitude", "last_longitude", "last_accuracy_m", "last_location_on",
		        "last_heading"],
		limit_page_length=0)
	if not rows:
		return []
	names = [r.name for r in rows]

	# Any day of today's, not only an open one: a rep who has already finished still started.
	today_days = frappe.get_all(
		"FieldMate Day", filters={"field_user": ["in", names], "day_date": today(), "docstatus": 1},
		fields=["field_user", "start_time", "planned_beat", "status"])
	days = {d.field_user: d for d in today_days}
	open_days = {d.field_user for d in today_days if d.status == "Open"}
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
			fields=["field_user", compat.aggregate("count", "name", "visits"),
		        compat.aggregate("sum", "order_value", "ordered")],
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
			# 0 is a Float never written, not north; `trail.heading_of` stores north as 360.
			"heading": flt(r.last_heading) % 360 if flt(r.last_heading) else None,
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


def _reps_on(user: str | None, field_user: str | None, territory: str | None, on) -> list[dict]:
	"""`reps` for a past date: where each rep ended that day, and what the day produced."""
	people = _people(user, field_user, territory)
	filters = {"status": "Active"}
	if people is not None:
		if not people:
			return []
		filters["name"] = ["in", people]
	rows = frappe.get_all("FieldMate Field User", filters=filters,
	                      fields=["name", "full_name", "designation", "territory", "mobile_no"],
	                      limit_page_length=0)
	if not rows:
		return []
	names = [r.name for r in rows]

	days = {d.field_user: d for d in frappe.get_all(
		"FieldMate Day", filters={"field_user": ["in", names], "day_date": on, "docstatus": 1},
		fields=["field_user", "start_time", "planned_beat"])}
	done = {v.field_user: v for v in frappe.get_all(
		"FieldMate Visit",
		filters={"field_user": ["in", names], "visit_date": on, "docstatus": ["<", 2]},
		fields=["field_user", compat.aggregate("count", "name", "visits"),
		        compat.aggregate("sum", "order_value", "ordered")],
		group_by="field_user")}
	last_fix = {}
	for t in frappe.get_all("FieldMate Location Trail",
	                        filters={"field_user": ["in", names], "trail_date": on},
	                        fields=["field_user", "trail"]):
		path = _usable_path(t.trail)
		if path:
			last_fix[t.field_user] = path[-1]

	from fieldmate.services.trail import ping_time_on_site

	out = []
	for r in rows:
		fix = last_fix.get(r.name)
		day = days.get(r.name)
		row = done.get(r.name) or {}
		out.append({
			"name": r.name,
			"full_name": r.full_name or r.name,
			"designation": r.designation,
			"territory": r.territory,
			"mobile_no": r.mobile_no,
			"latitude": fix[0] if fix else None,
			"longitude": fix[1] if fix else None,
			"accuracy_m": 0,
			"located_on": str(ping_time_on_site(fix[2])) if fix and fix[2] else None,
			"day_open": False,
			"day_started": str(day.start_time) if day and day.start_time else None,
			"beat": day.planned_beat if day else None,
			"in_shop": None,
			"in_shop_name": None,
			"visits_today": cint(row.get("visits")),
			"ordered_today": flt(row.get("ordered")),
			# Worked that day or not. Live states mean nothing about a day that is over.
			"status": "worked" if (day or fix or row) else "offline",
		})
	return out


def _usable_path(raw, with_accuracy: bool = False) -> list[list]:
	"""A stored trail as [lat, lon, t] points in time order, coarse and unplaced fixes dropped.

	`with_accuracy` adds each fix's reported accuracy as a fourth element, for road matching,
	which lets an accurate fix move less than a rough one.
	"""
	from fieldmate.services.trail import MAX_ACCURACY_M

	try:
		pings = json.loads(raw or "[]")
	except ValueError:
		return []
	return [[flt(p["lat"]), flt(p["lon"]), p.get("t")]
	        + ([cint(p.get("acc") or 0)] if with_accuracy else [])
	        for p in sorted(pings, key=lambda p: str(p.get("t") or ""))
	        if p.get("lat") not in (None, "") and p.get("lon") not in (None, "")
	        and (p.get("acc") in (None, "") or flt(p["acc"]) <= MAX_ACCURACY_M)]


# A gap longer than this between two fixes is not drawn as a road. The phone only reports while
# the app is open, so two fixes an hour apart say where the rep was twice - not how they got there.
GAP_MINUTES = 15


def segments_of(path: list[list]) -> list[list[list]]:
	"""The path cut wherever the phone went quiet for longer than GAP_MINUTES."""
	out, current, previous = [], [], None
	for point in path:
		if previous is not None and point[2] and previous[2]:
			try:
				quiet = (get_datetime(point[2]) - get_datetime(previous[2])).total_seconds() / 60
			except Exception:
				quiet = 0
			if quiet > GAP_MINUTES and current:
				out.append(current)
				current = []
		current.append(point)
		previous = point
	if current:
		out.append(current)
	return out


def outlets(south: float, west: float, north: float, east: float,
            user: str | None = None, territory: str | None = None, beat: str | None = None,
            approval_status: str | None = None, channel: str | None = None,
            field_user: str | None = None, date=None) -> dict:
	"""Shops with a pin inside the visible box, read with the caller's own permissions.

	"Visited" is about the date the map is showing - today unless the manager looked back.
	"""
	assert_may_view(user)
	on = min(getdate(date or today()), getdate(today()))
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
				filters={"outlet": ["in", [r.name for r in rows]], "visit_date": on,
				         "docstatus": ["<", 2]},
				fields=["outlet", compat.aggregate("min", "check_in_time", "first_in")],
				group_by="outlet"):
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
	path = _usable_path(raw.get("trail"), with_accuracy=True)
	segments = segments_of(path)
	# Along the roads where OSRM can say which ones; None draws the fixes straight, as before.
	from fieldmate.services import road_snap

	snapped = road_snap.snap(segments) if segments else None
	path = [p[:3] for p in path]
	segments = [[p[:3] for p in seg] for seg in segments]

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
	return {"field_user": field_user, "date": str(date), "path": path,
	        "segments": segments, "visits": visits,
	        "road_segments": snapped["segments"] if snapped else None,
	        "road_complete": bool(snapped and snapped["complete"]),
	        "distance_km": flt(raw.get("total_distance_km"))}


def live_config() -> dict:
	"""How the open Live Map should behave, from FieldMate Settings."""
	from fieldmate.services import settings as settings_service

	s = settings_service.get()
	return {
		"refresh_seconds": min(300, max(5, cint(s.get("live_map_refresh_seconds")) or 10)),
		"push": bool(cint(s.get("live_map_push"))),
		"uploads_paused": bool(cint(s.get("pause_location_uploads"))),
	}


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
		"live": live_config(),
		"reps": [{"name": p.name, "full_name": p.full_name or p.name} for p in people],
		"beats": beats,
		"territories": territories,
		"channels": channels,
	}
