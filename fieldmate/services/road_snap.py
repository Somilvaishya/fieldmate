"""Fitting a recorded trail onto the road map, for the Live Map to draw.

GPS fixes are points. Joined straight, two fixes 80 m apart cut across a block of houses, and the
manager cannot tell which street the rep took. OSRM's `match` service - the same OSRM the phone's
route map already uses - takes the points with their accuracy and time and answers with the road
geometry that most plausibly produced them, the way a delivery app draws its rider's path.

**Display only.** Distance, and the travel claim paid against it, stay measured from the fixes
themselves (`trail.summarise`). A snapped line can take a road the rep did not, and a payment
must not rest on a third party's guess.

Built to fail quietly, because it depends on a server we do not run:

- every answer is cached by its exact input, so a day already drawn costs nothing to draw again,
  and only the newest stretch of a live day is ever sent;
- each map request may make only a few new calls; the rest is drawn straight and fills in on the
  next refresh;
- a timeout, a 429 or a 5xx marks the server down for five minutes, during which nothing is sent
  and every line is drawn straight - the map never waits on a dead server twice.
"""

from __future__ import annotations

import hashlib
import itertools
import json

import frappe
import requests
from frappe.utils import cint, flt, get_datetime

# Coordinates one match request may carry. OSRM's own default is 100, which is what a server we
# run ourselves allows. The free public server is cut far lower: measured 12 Dec 2026, it matched
# 10 and answered 11 and above with "TooBig". A server that refuses a size is remembered as
# allowing half of it (`_limit`), so a self-hosted one set lower still works without a setting.
MAX_POINTS = 100
PUBLIC_SERVER = "router.project-osrm.org"
PUBLIC_MAX_POINTS = 10
MIN_POINTS = 5
# How far OSRM may move a fix to find its road: the fix's own accuracy, between these. The public
# server refuses a search radius of 45 m or more for the whole request ("Radius search size is too
# large", also code TooBig - measured 15 Dec 2026, 40 m matched). One poor fix at 56 m once left a
# rep's whole day drawn straight. A server that refuses a radius is remembered as allowing half.
MAX_RADIUS_M = 40
MIN_RADIUS_M = 10
DEFAULT_RADIUS_M = 20
# Points closer than this to the last one kept add nothing to the road shape - a rep standing in a
# shop produces dozens - and only use up the window.
THIN_M = 15
# New calls one map request may make. A day not seen before fills in over a few refreshes.
CALLS_PER_REQUEST = 8
TIMEOUT_S = 3
DOWN_KEY = "fieldmate_road_snap_down"
DOWN_FOR_S = 300
CACHE_TTL_S = 7 * 24 * 3600
# A matched stretch this much longer than the fixes themselves is OSRM routing round a one-way
# or a missing road, not the road ridden. Drawn straight instead.
MAX_DETOUR = 2.5


def _km(a, b) -> float:
	from fieldmate.services.trail import haversine_km

	return haversine_km(a[0], a[1], b[0], b[1])


def _length(line) -> float:
	return sum(_km(a, b) for a, b in itertools.pairwise(line))


def thin(points: list[list]) -> list[list]:
	"""Drop points within THIN_M of the last one kept. The first and last always stay."""
	if len(points) < 3:
		return list(points)
	kept = [points[0]]
	for p in points[1:-1]:
		if _km(kept[-1], p) * 1000 >= THIN_M:
			kept.append(p)
	kept.append(points[-1])
	return kept


def chunks(points: list[list], size: int = MAX_POINTS) -> list[list[list]]:
	"""Windows of at most `size`, each starting on the last point of the one before.

	Fixed from the start of the segment, so on a live day every window but the last is the same
	on every refresh and comes from the cache.
	"""
	if len(points) <= size:
		return [points]
	step = size - 1
	return [points[i:i + size] for i in range(0, len(points) - 1, step)]


def _limit_key(server: str) -> str:
	return "fieldmate_snap_limit::" + hashlib.sha1(server.encode()).hexdigest()


def limit(server: str) -> int:
	"""How many coordinates this server takes in one match."""
	learned = _get(_limit_key(server))
	if learned:
		return cint(learned)
	return PUBLIC_MAX_POINTS if PUBLIC_SERVER in server else MAX_POINTS


def _radius_key(server: str) -> str:
	return "fieldmate_snap_radius::" + hashlib.sha1(server.encode()).hexdigest()


def radius_cap(server: str) -> int:
	"""The widest search radius, in metres, this server takes for one fix."""
	return cint(_get(_radius_key(server))) or MAX_RADIUS_M


def radiuses(server: str, chunk: list[list]) -> list[int]:
	cap = radius_cap(server)
	return [min(cap, max(MIN_RADIUS_M, cint(p[3]) if len(p) > 3 and p[3] else DEFAULT_RADIUS_M))
	        for p in chunk]


def _straight(points) -> list[list[float]]:
	return [[flt(p[0]), flt(p[1])] for p in points]


def _cache_key(server: str, chunk: list[list]) -> str:
	body = json.dumps([server] + [[round(flt(p[0]), 6), round(flt(p[1]), 6), str(p[2] or "")]
	                              for p in chunk], separators=(",", ":"))
	return "fieldmate_snap::" + hashlib.sha1(body.encode()).hexdigest()


def _get(key):
	# `expires=True` for anything stored with an expiry: without it Frappe keeps the first answer
	# - even "nothing" - in the request's own cache, and a server marked down a moment ago would
	# still read as up for the rest of the request.
	return frappe.cache().get_value(key, expires=True)


def _mark_down():
	frappe.cache().set_value(DOWN_KEY, 1, expires_in_sec=DOWN_FOR_S)


def _timestamps(chunk) -> list[int] | None:
	"""Unix seconds, only if strictly increasing - OSRM refuses the request otherwise."""
	try:
		stamps = [int(get_datetime(p[2]).timestamp()) for p in chunk]
	except Exception:
		return None
	if any(b <= a for a, b in itertools.pairwise(stamps)):
		return None
	return stamps


def match(server: str, chunk: list[list], budget: dict) -> list[list[float]] | None:
	"""The road geometry for one window, or None to draw it straight."""
	key = _cache_key(server, chunk)
	cached = _get(key)
	if cached is not None:
		return cached or None  # [] is a remembered "no match": do not ask again.
	if budget["left"] <= 0 or _get(DOWN_KEY):
		return None
	budget["left"] -= 1

	coords = ";".join(f"{flt(p[1]):.6f},{flt(p[0]):.6f}" for p in chunk)
	params = {
		"geometries": "geojson",
		"overview": "full",
		"tidy": "true",
		"gaps": "split",
		# How far each fix may be moved onto a road: its own reported accuracy, within reason.
		"radiuses": ";".join(map(str, radiuses(server, chunk))),
	}
	stamps = _timestamps(chunk)
	if stamps:
		params["timestamps"] = ";".join(map(str, stamps))
	try:
		r = requests.get(f"{server}/match/v1/driving/{coords}", params=params, timeout=TIMEOUT_S)
	except requests.RequestException:
		_mark_down()
		return None
	if r.status_code == 429 or r.status_code >= 500:
		_mark_down()
		return None
	try:
		data = r.json()
	except ValueError:
		_mark_down()
		return None
	if data.get("code") == "TooBig":
		# Not an answer about this stretch: the request was too big for this server - too many
		# points, or too wide a search round a poor fix. OSRM uses one code for both; the message
		# tells them apart. Remember a smaller size and leave the stretch unanswered, so the next
		# refresh asks again. Already at the smallest, there is nothing left to shrink: draw it
		# straight for good rather than ask the same question on every refresh.
		if "radius" in str(data.get("message") or "").lower():
			cap = radius_cap(server)
			if cap <= MIN_RADIUS_M:
				frappe.cache().set_value(key, [], expires_in_sec=CACHE_TTL_S)
				return None
			frappe.cache().set_value(_radius_key(server), max(MIN_RADIUS_M, cap // 2),
			                         expires_in_sec=CACHE_TTL_S)
		else:
			if len(chunk) <= MIN_POINTS:
				frappe.cache().set_value(key, [], expires_in_sec=CACHE_TTL_S)
				return None
			frappe.cache().set_value(_limit_key(server), max(MIN_POINTS, len(chunk) // 2),
			                         expires_in_sec=CACHE_TTL_S)
		budget["left"] = 0
		return None

	line: list[list[float]] = []
	if data.get("code") == "Ok":
		for m in data.get("matchings") or []:
			coordinates = ((m.get("geometry") or {}).get("coordinates")) or []
			line.extend([[flt(c[1]), flt(c[0])] for c in coordinates])
	# A refused or implausible match is remembered as "draw it straight", not asked again.
	if len(line) < 2 or _length(line) > MAX_DETOUR * _length(chunk) + 0.3:
		line = []
	frappe.cache().set_value(key, line, expires_in_sec=CACHE_TTL_S)
	return line or None


def snap(segments: list[list[list]]) -> dict | None:
	"""The day's segments along roads. None when switched off or the server is down.

	`complete` is False when some stretch is still drawn straight because this request ran out of
	calls - the map asks again on its next refresh and that stretch fills in.
	"""
	from fieldmate.services import settings as settings_service

	s = settings_service.get()
	if not cint(s.get("snap_trail_to_roads")):
		return None
	server = (s.get("road_snap_server") or "").strip().rstrip("/")
	if not server.startswith(("http://", "https://")):
		return None
	if _get(DOWN_KEY):
		return None

	budget = {"left": CALLS_PER_REQUEST}
	out, complete = [], True
	for segment in segments:
		points = thin(segment)
		if len(points) < 2:
			out.append(_straight(segment))
			continue
		line: list[list[float]] = []
		for chunk in chunks(points, limit(server)):
			got = match(server, chunk, budget)
			if got is None:
				complete = complete and _get(_cache_key(server, chunk)) is not None
				got = _straight(chunk)
			line.extend(got)
		out.append(line)
	return {"segments": out, "complete": complete}
