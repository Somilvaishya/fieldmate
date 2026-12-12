"""The GPS trail: one row per rep per day, plus the arithmetic that makes it useful.

Storing a row per ping would add roughly 30 million rows a year at 250 reps pinging every 90
seconds, and every location report would then scan them. The whole day goes on one row as JSON
with the summary figures kept alongside, so reports read the summary and never the path.

The distance here is what expense claims are paid against, so it is computed from the path rather
than typed by the person being reimbursed.
"""

from __future__ import annotations

import itertools
import json
import math

import frappe
from frappe.utils import cint, flt, get_datetime, getdate, now_datetime
from frappe.utils.data import convert_utc_to_system_timezone

EARTH_RADIUS_KM = 6371.0

# Above this, a segment is recorded as implausible. Not proof of anything - GPS drifts badly
# indoors and a bad fix can jump a kilometre - but a day full of them is worth a look.
MAX_PLAUSIBLE_KMPH = 140.0

# Segments shorter than this are dropped from the distance total. A phone sitting on a counter
# wanders a few metres continuously, and summing that noise inflates every expense claim.
MIN_SEGMENT_KM = 0.02

# A fix this coarse is not a GPS fix at all. It is the network's guess from a cell tower or a
# wifi scan, it lands a hundred metres or so from where the phone actually is, and it arrives
# looking exactly like a real fix. The one thing that tells them apart is the accuracy the
# device itself reported, which this file used to record and never read.
#
# Measured on a real day: 93 pings from a rep who never left the office summed to 2.069 km. All
# thirteen jumps over 100 m ran good fix -> acc 100 -> good fix and back, so each excursion was
# paid for twice. Dropping the coarse fixes took the day to 0.000 km, against a net displacement
# of 53 m. At 3.50 a kilometre that difference is the whole of what a travel claim is for.
MAX_ACCURACY_M = 75.0


def haversine_km(lat1, lon1, lat2, lon2) -> float:
	"""Great-circle distance. Straight-line, so it under-reports road travel rather than over."""
	p1, p2 = math.radians(flt(lat1)), math.radians(flt(lat2))
	dp = math.radians(flt(lat2) - flt(lat1))
	dl = math.radians(flt(lon2) - flt(lon1))
	a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
	return 2 * EARTH_RADIUS_KM * math.asin(min(1.0, math.sqrt(a)))


def summarise(pings: list[dict]) -> dict:
	"""Distance, speed and plausibility for an ordered list of pings."""
	clean = [
		p for p in pings
		if p.get("lat") not in (None, "") and p.get("lon") not in (None, "")
	]
	clean.sort(key=lambda p: p.get("t") or "")

	# Kept in the trail, left out of the distance. The row is evidence and deleting it would
	# destroy the record of where the phone said it was; it simply cannot carry the weight of a
	# claim. A fix with no accuracy reported at all is trusted, because older devices sent none
	# and refusing those would silently zero their days.
	usable = [p for p in clean
	          if p.get("acc") in (None, "") or flt(p["acc"]) <= MAX_ACCURACY_M]

	summary = {
		"ping_count": len(clean),
		"coarse_ping_count": len(clean) - len(usable),
		"total_distance_km": 0.0,
		"max_speed_kmph": 0.0,
		"implausible_jumps": 0,
		"mock_ping_count": sum(1 for p in clean if p.get("mock")),
		"first_ping_on": clean[0].get("t") if clean else None,
		"last_ping_on": clean[-1].get("t") if clean else None,
	}

	for previous, current in itertools.pairwise(usable):
		km = haversine_km(previous["lat"], previous["lon"], current["lat"], current["lon"])

		# A move smaller than the combined uncertainty of the two fixes that describe it is not
		# evidence of a move. Two fixes 25 m apart, each good to 16 m, say nothing. The flat 20 m
		# floor still applies underneath, for devices that report no accuracy.
		floor = MIN_SEGMENT_KM
		slack = flt(previous.get("acc") or 0) + flt(current.get("acc") or 0)
		if slack:
			floor = max(floor, slack / 1000.0)
		if km < floor:
			continue

		seconds = 0.0
		if previous.get("t") and current.get("t"):
			try:
				seconds = (get_datetime(current["t"]) - get_datetime(previous["t"])).total_seconds()
			except Exception:
				seconds = 0.0

		if seconds > 0:
			kmph = km / (seconds / 3600.0)
			if kmph > MAX_PLAUSIBLE_KMPH:
				# Counted, and excluded from the distance: paying for a teleport would be worse
				# than under-reporting a real drive.
				summary["implausible_jumps"] += 1
				continue
			summary["max_speed_kmph"] = max(summary["max_speed_kmph"], kmph)

		summary["total_distance_km"] += km

	summary["total_distance_km"] = round(summary["total_distance_km"], 3)
	summary["max_speed_kmph"] = round(summary["max_speed_kmph"], 1)
	return summary


SUMMARY_FIELDS = ("ping_count", "coarse_ping_count", "total_distance_km", "max_speed_kmph",
                  "implausible_jumps", "mock_ping_count", "first_ping_on", "last_ping_on")


def merge_pings(*batches: list[dict]) -> list[dict]:
	"""Several lists of pings as one, each timestamp once, first copy kept.

	Repeats inside one batch count too: a phone that saved the same fix twice sent it twice.
	"""
	seen = set()
	out = []
	for batch in batches:
		for p in batch or []:
			if p.get("t") in seen:
				continue
			seen.add(p.get("t"))
			out.append(p)
	return out


def _day_of_ping(p: dict):
	"""The site's calendar day a ping was taken on. A ping with no usable time is today's."""
	try:
		return getdate(ping_time_on_site(p["t"])) if p.get("t") else getdate(now_datetime())
	except Exception:
		return getdate(now_datetime())


def _day_doc(field_user: str, on) -> str | None:
	"""The FieldMate Day a past date's pings belong to, if the rep had one."""
	return frappe.db.get_value("FieldMate Day", {"field_user": field_user, "day_date": on,
	                                             "docstatus": 1}, "name")


def _fill(doc, existing: list[dict], pings: list[dict], day=None, device_id=None) -> list[dict]:
	"""Put the merged path and its summary on the trail row; return the pings that were new."""
	before = merge_pings(existing)
	combined = merge_pings(before, pings)
	fresh = combined[len(before):]
	doc.trail = json.dumps(combined, separators=(",", ":"), default=str)
	for key, value in summarise(combined).items():
		doc.set(key, value)
	if day:
		doc.day = day
	if device_id:
		doc.device_id = device_id
	return fresh


def append(field_user: str, pings: list[dict], day: str | None = None,
           device_id: str | None = None, trail_date=None) -> dict:
	"""Add a batch of pings to today's trail, creating it if this is the first batch.

	Safe to call repeatedly: pings carrying the same timestamp are not added twice, so a retried
	upload after a dropped connection does not inflate the distance a rep is paid for.

	Each ping goes to the trail of **the day it was taken**, not the day it arrived. A phone that
	queued last evening's fixes and sent them with this morning's put yesterday's position at the
	head of today's trail - the live map drew a straight line from where the rep was last night,
	and the 6 km between the two was counted as today's travel (kgopldummy, Dec 2026). A caller
	naming `trail_date` keeps the old behaviour: it is saying which day it means.
	"""
	if trail_date is None:
		by_day: dict = {}
		for p in pings or []:
			by_day.setdefault(_day_of_ping(p), []).append(p)
		if len(by_day) > 1:
			results = [
				append(field_user, batch, day=day if on == getdate(now_datetime()) else _day_doc(field_user, on),
				       device_id=device_id, trail_date=on)
				for on, batch in sorted(by_day.items())
			]
			newest = results[-1]
			return {**newest,
			        "added": sum(r["added"] for r in results),
			        "ignored_duplicates": sum(r["ignored_duplicates"] for r in results)}
		if by_day:
			trail_date = next(iter(by_day))
			if trail_date != getdate(now_datetime()):
				day = _day_doc(field_user, trail_date)
	trail_date = getdate(trail_date or now_datetime())
	key = {"field_user": field_user, "trail_date": trail_date}

	name = frappe.db.get_value("FieldMate Location Trail", key, "name")
	if not name:
		# The first batch of the day. Another upload may be creating the same row right now;
		# the unique key on (field_user, trail_date) lets only one of them in, and the other
		# goes back and adds its pings to the row that won.
		frappe.db.savepoint("fm_first_trail")
		try:
			doc = frappe.new_doc("FieldMate Location Trail")
			doc.update(key)
			_fill(doc, [], pings, day, device_id)
			doc.insert(ignore_permissions=True)
			fresh = json.loads(doc.trail)
		except (frappe.UniqueValidationError, frappe.DuplicateEntryError):
			frappe.db.rollback(save_point="fm_first_trail")
			# A locking read sees the row the other upload committed; a plain one would still
			# answer from this transaction's snapshot and find nothing.
			name = frappe.db.get_value("FieldMate Location Trail", key, "name", for_update=True)
			if not name:
				raise
	if name:
		# Read FOR UPDATE, so two batches for the same day queue behind each other instead of
		# both reading the old path and the second save dropping the first one's pings.
		doc = frappe.get_doc("FieldMate Location Trail", name, for_update=True)
		fresh = _fill(doc, json.loads(doc.trail or "[]"), pings, day, device_id)
		doc.save(ignore_permissions=True)

	summary = {k: doc.get(k) for k in SUMMARY_FIELDS}
	remember_position(field_user, fresh)
	if trail_date == getdate(now_datetime()):
		# Today's fixes go straight to any Live Map watching this rep. Never a past day's: an
		# offline morning arriving at noon must not send the marker back to 9 a.m.
		from fieldmate.services import live_push

		live_push.publish(field_user, fresh)
	return {"trail": doc.name, "added": len(fresh), "ignored_duplicates": len(pings or []) - len(fresh),
	        **summary}


def remember_position(field_user: str, pings: list[dict]) -> bool:
	"""Keep the newest usable fix on the rep's record, for the live map.

	A coarse fix (a cell tower's guess) is skipped for the reason the distance skips it: it lands
	a hundred metres off and would make a rep standing still look like they were moving. A batch
	that arrives late - an offline morning uploading at noon - never moves the marker backwards.
	"""
	usable = [p for p in pings or []
	          if p.get("lat") not in (None, "") and p.get("lon") not in (None, "") and p.get("t")
	          and (p.get("acc") in (None, "") or flt(p["acc"]) <= MAX_ACCURACY_M)]
	if not usable:
		return False
	usable.sort(key=lambda p: str(p["t"]))
	newest = usable[-1]
	seen_on = ping_time_on_site(newest["t"])
	held = frappe.db.get_value("FieldMate Field User", field_user,
	                           ["last_location_on", "last_latitude", "last_longitude"], as_dict=True) or {}
	if held.get("last_location_on") and get_datetime(held["last_location_on"]) >= seen_on:
		return False
	values = {
		"last_latitude": flt(newest["lat"]),
		"last_longitude": flt(newest["lon"]),
		"last_accuracy_m": cint(newest.get("acc") or 0),
		"last_location_on": seen_on,
	}
	# Which way the rep was going, so the map turns the rider to face the road from the moment
	# it opens. Read from the newest fix far enough back to be a move rather than GPS jitter; a
	# rep who has not moved keeps the heading they arrived with.
	earlier = [(flt(p["lat"]), flt(p["lon"])) for p in usable[:-1]]
	if held.get("last_latitude") or held.get("last_longitude"):
		earlier.insert(0, (flt(held["last_latitude"]), flt(held["last_longitude"])))
	for lat, lon in reversed(earlier):
		if haversine_km(lat, lon, newest["lat"], newest["lon"]) * 1000 >= HEADING_MIN_M:
			values["last_heading"] = heading_of(lat, lon, newest["lat"], newest["lon"])
			break
	frappe.db.set_value("FieldMate Field User", field_user, values, update_modified=False)
	return True


# A move shorter than this says nothing about direction: two fixes of a phone on a counter.
HEADING_MIN_M = 10


def heading_of(lat1, lon1, lat2, lon2) -> float:
	"""Compass bearing from the first point to the second, 0 < x <= 360.

	Stored as 360 for due north rather than 0, because a Float column holds "never set" as 0.
	"""
	p1, p2 = math.radians(flt(lat1)), math.radians(flt(lat2))
	dl = math.radians(flt(lon2) - flt(lon1))
	y = math.sin(dl) * math.cos(p2)
	x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
	degrees = round((math.degrees(math.atan2(y, x)) + 360) % 360, 1)
	return degrees or 360.0


def ping_time_on_site(t):
	"""A ping's time as the site's clock reads it.

	The phone stamps pings in UTC (`toISOString`), and the trail keeps them that way - distance
	and speed only ever compare one ping with another, so the zone cancels out. Anything compared
	with the server's own clock must convert first: read as site time, a fix taken a minute ago in
	India is five and a half hours old, and the live map showed a rep who was riding as Offline.
	"""
	return convert_utc_to_system_timezone(get_datetime(t)).replace(tzinfo=None)


def distance_for(field_user: str, date) -> float:
	"""Kilometres travelled, for closing the day and for expense claims.

	The trail is the better answer when there is one: it is where the rep actually was, minute by
	minute. But **a PWA only reports its position while it is open**, and a rep works a day with
	the phone in a pocket. That day has no trail, and this used to answer zero - a day end showing
	no travel at all and an expense claim worth nothing for a day somebody drove forty kilometres.

	So where there is no trail, the route is used instead: day start, then the shops in the order
	they were actually visited. It is straight-line and so under-reports road travel, which is the
	right direction for a figure a claim is paid against.
	"""
	return measure(field_user, date)["km"]


def measure(field_user: str, date) -> dict:
	"""The figure and **where it came from**, for anything that puts it in front of a person.

	The basis has to travel with the number. The claim screen used to badge it "GPS trail" and
	say "more than your trail recorded", and a route figure badged that way is simply false -
	the rep would be reading a sentence about a trail that does not exist, and the manager
	approving it would be told the same thing.
	"""
	trail = frappe.db.get_value(
		"FieldMate Location Trail",
		{"field_user": field_user, "trail_date": getdate(date)},
		["total_distance_km", "ping_count", "coarse_ping_count"],
		as_dict=True,
	)
	# A trail is decided by its pings, not by its distance. Zero km over sixty good pings is a
	# measurement - the rep stayed put - and falling through to the route on it replaced that
	# answer with shop pins: a no-fix visit took its shop's pin 3.4 km away and a desk-bound day
	# closed at 6.97 km (kgopldummy, Dec 2026). Two usable fixes are enough to have measured.
	if trail and cint(trail.ping_count) - cint(trail.coarse_ping_count) >= 2:
		return {"km": flt(trail.total_distance_km), "basis": "trail"}

	# The stop count, not the distance, decides whether anything was measured. A rep who started
	# the day at the shop downstairs and walked back has a real route that comes to zero km, and
	# "nothing recorded" would be the wrong thing to tell them - and the wrong thing to show the
	# manager reading their claim. Two located stops is a measurement; fewer is not.
	points = _route_points(field_user, date)
	return {"km": _distance_along(points), "basis": "route" if len(points) > 1 else None}


def route_distance_for(field_user: str, date) -> float:
	"""Kilometres along the day's own route: day start, then each shop in visiting order.

	Read from the **visits that happened**, not the beat that was planned. A rep who skipped two
	shops and added one did not travel the planned route, and the plan is not evidence of anything.

	Each stop is the check-in fix where there is one and the shop's own pin where there is not: a
	visit always records a position, and a shop that has been pinned always has one, so a stop with
	neither is a shop nobody has ever located and is skipped rather than counted as the equator.
	"""
	return _distance_along(_route_points(field_user, date))


def _route_points(field_user: str, date) -> list[tuple[float, float]]:
	"""The day's stops in the order they were visited, skipping any that have no position."""
	date = getdate(date)
	start = frappe.db.get_value(
		"FieldMate Day",
		{"field_user": field_user, "day_date": date, "docstatus": 1},
		["start_latitude", "start_longitude"], as_dict=True)

	visits = frappe.get_all(
		"FieldMate Visit",
		filters={"field_user": field_user, "visit_date": date, "docstatus": 1},
		fields=["outlet", "check_in_latitude", "check_in_longitude"],
		order_by="check_in_time asc",
	)

	points = []
	if start and start.start_latitude and start.start_longitude:
		points.append((flt(start.start_latitude), flt(start.start_longitude)))

	for visit in visits:
		lat, lon = flt(visit.check_in_latitude), flt(visit.check_in_longitude)
		if not (lat and lon):
			pinned = frappe.db.get_value(
				"FieldMate Outlet", visit.outlet, ["latitude", "longitude"], as_dict=True) or {}
			lat, lon = flt(pinned.get("latitude")), flt(pinned.get("longitude"))
		if lat and lon:
			points.append((lat, lon))

	return points


def _distance_along(points: list[tuple[float, float]]) -> float:
	total = 0.0
	for before, after in itertools.pairwise(points):
		total += haversine_km(before[0], before[1], after[0], after[1])
	return flt(total, 2)


def purge_older_than(days: int) -> int:
	"""Delete trails past the retention period. GPS trails track a named employee."""
	if cint(days) < 1:
		return 0
	cutoff = frappe.utils.add_days(frappe.utils.today(), -cint(days))
	names = frappe.get_all(
		"FieldMate Location Trail", filters={"trail_date": ["<", cutoff]}, pluck="name"
	)
	for name in names:
		frappe.delete_doc("FieldMate Location Trail", name, force=True, ignore_permissions=True)
	return len(names)
