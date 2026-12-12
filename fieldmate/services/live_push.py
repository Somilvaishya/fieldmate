"""Pushing a rep's new fixes to the managers who have the Live Map open.

The map polls as well, so this is an accelerator, never the only way a position gets there. It
is built the way a dispatch screen is: **only screens that are actually watching get anything**.
A Live Map registers itself on every poll (`note_viewer`), and a phone's upload is pushed to the
watchers whose team includes that rep and to nobody else. With no map open, an upload costs one
cache read and publishes nothing - so this adds no load at all to a site nobody is watching.

Scoped by the same rule as every manager screen (`field_user.team_scope`): a manager is sent
positions for their own reporting line only, the Sales Head and the office for everybody.
"""

from __future__ import annotations

import time

import frappe
from frappe.utils import cint, flt

EVENT = "fieldmate_rep_moved"
VIEWERS_KEY = "fieldmate_live_viewers"
# A map that has not polled for this long is closed, asleep, or on another page.
VIEWER_TTL_S = 120
# How long a watcher's team is remembered. Reporting lines change rarely; a manager moved to
# another team gets the right pushes again within this, and the poll was always scoped anyway.
SCOPE_TTL_S = 300


def note_viewer(user: str | None = None) -> None:
	"""Called by the Live Map on each poll: this person is watching right now."""
	try:
		frappe.cache().hset(VIEWERS_KEY, user or frappe.session.user, time.time())
	except Exception:
		# Redis being down must never stop the map from loading. It just won't be pushed to.
		pass


def watchers() -> list[str]:
	"""Users whose Live Map polled recently. Forgets the ones that went away."""
	rows = frappe.cache().hgetall(VIEWERS_KEY) or {}
	now, live = time.time(), []
	for user, seen in rows.items():
		user = user.decode() if isinstance(user, bytes) else user
		if now - flt(seen) <= VIEWER_TTL_S:
			live.append(user)
		else:
			frappe.cache().hdel(VIEWERS_KEY, user)
	return live


def _may_see(viewer: str, field_user: str) -> bool:
	from fieldmate.services import field_user as field_user_service

	key = f"fieldmate_live_scope::{viewer}"
	scope = frappe.cache().get_value(key, expires=True)
	if scope is None:
		team = field_user_service.team_scope(viewer)
		scope = "*" if team is None else team
		frappe.cache().set_value(key, scope, expires_in_sec=SCOPE_TTL_S)
	return scope == "*" or field_user in scope


def points_of(pings: list[dict]) -> list[list]:
	"""Usable fixes as [lat, lon, site-time] in time order - the shape `day_of` draws."""
	from fieldmate.services.trail import MAX_ACCURACY_M, ping_time_on_site

	out = []
	for p in sorted(pings or [], key=lambda p: str(p.get("t") or "")):
		if p.get("lat") in (None, "") or p.get("lon") in (None, "") or not p.get("t"):
			continue
		if p.get("acc") not in (None, "") and flt(p["acc"]) > MAX_ACCURACY_M:
			continue
		try:
			seen = str(ping_time_on_site(p["t"]))
		except Exception:
			continue
		out.append([flt(p["lat"]), flt(p["lon"]), seen, cint(p.get("acc") or 0)])
	return out


def publish(field_user: str, fresh: list[dict]) -> int:
	"""Send these new fixes to every watcher allowed to see this rep. Returns how many got it."""
	from fieldmate.services import settings as settings_service

	try:
		if not cint(settings_service.value("live_map_push", 1)):
			return 0
		points = points_of(fresh)
		if not points:
			return 0
		viewers = watchers()
		if not viewers:
			return 0
		newest = points[-1]
		message = {
			"field_user": field_user,
			"latitude": newest[0],
			"longitude": newest[1],
			"located_on": newest[2],
			"accuracy_m": newest[3],
			"points": [p[:3] for p in points],
		}
		sent = 0
		for viewer in viewers:
			if _may_see(viewer, field_user):
				# After commit: a manager must never see a position the database then rolls back.
				frappe.publish_realtime(EVENT, message, user=viewer, after_commit=True)
				sent += 1
		return sent
	except Exception:
		# A push is a nicety on top of a saved fix. Losing one must never fail the upload that
		# carried it - the rep's phone would retry the batch, and the map polls anyway.
		frappe.log_error(title="FieldMate: live map push failed")
		return 0
