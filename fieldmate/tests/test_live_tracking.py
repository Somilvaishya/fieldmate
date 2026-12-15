"""Live tracking: the settings that steer the phones, the push to the Live Map, road matching.

Found on kgopldummy, 12 Dec 2026: a rep on a bike produced five fixes in fourteen minutes, 300 m
apart, the map drew them as straight chords through buildings, and the marker sat still between
45-second polls. These pin the pieces that replace that.
"""

import inspect
import itertools
from unittest.mock import MagicMock, patch

import frappe
import requests
from frappe.utils import add_days, now_datetime, today

from fieldmate.services import live_push, road_snap
from fieldmate.services import settings as settings_service
from fieldmate.services import trail as trail_service
from fieldmate.tests.test_field_user import FieldUserFixture


def _settings(**over):
	values = dict(settings_service.DEFAULTS)
	values.update(over)
	return patch.object(settings_service, "get", return_value=values)


class TestTrackingSettings(FieldUserFixture):
	def test_defaults_reach_the_phone(self):
		with _settings():
			t = settings_service.tracking_settings()
		self.assertTrue(t["live_tracking"])
		self.assertEqual((t["live_fix_seconds"], t["live_fix_metres"], t["live_upload_seconds"]),
		                 (10, 25, 15))
		self.assertFalse(t["pause_location_uploads"])

	def test_a_value_that_never_went_through_the_form_is_clamped(self):
		# A zero fix gap would be a fix on every GPS callback; a zero upload gap, a request each.
		with _settings(live_fix_seconds=0, live_upload_seconds=1, live_fix_metres=99999):
			t = settings_service.tracking_settings()
		self.assertEqual(t["live_fix_seconds"], 10)
		self.assertEqual(t["live_upload_seconds"], 10)
		self.assertEqual(t["live_fix_metres"], 500)

	def test_bootstrap_carries_them(self):
		with _settings(live_upload_seconds=120):
			self.assertEqual(settings_service.client_settings()["live_upload_seconds"], 120)

	def test_the_form_refuses_a_flood(self):
		doc = frappe.get_doc("FieldMate Settings")
		doc.live_fix_seconds = 1
		with self.assertRaises(frappe.ValidationError):
			doc.validate_bounds()


class TestPausedUploads(FieldUserFixture):
	def test_a_paused_server_answers_without_saving(self):
		from fieldmate.api import day as day_api

		rep = self.make_field_user()
		frappe.set_user(rep.user)
		try:
			with _settings(pause_location_uploads=1), \
					patch.object(trail_service, "append") as append:
				# The undecorated function: the device check is the decorator's business.
				result = inspect.unwrap(day_api.trail_upload)(pings="[{}]", _device=MagicMock())
		finally:
			frappe.set_user("Administrator")
		append.assert_not_called()
		data = result.get("data", result)
		self.assertTrue(data["held"])
		self.assertEqual(data["retry_after_s"], day_api.PAUSED_RETRY_S)
		self.assertTrue(data["tracking"]["pause_location_uploads"])


class TestPushToWatchingMaps(FieldUserFixture):
	def setUp(self):
		super().setUp()
		self.rep = self.make_field_user()
		frappe.cache().delete_value(live_push.VIEWERS_KEY)

	def tearDown(self):
		frappe.cache().delete_value(live_push.VIEWERS_KEY)
		for name in frappe.get_all("FieldMate Location Trail",
		                           filters={"field_user": self.rep.name}, pluck="name"):
			frappe.delete_doc("FieldMate Location Trail", name, force=True, ignore_permissions=True)
		super().tearDown()

	def fixes(self, on=None):
		on = on or today()
		return [{"t": f"{on} 06:00:00", "lat": 28.61, "lon": 77.20, "acc": 8},
		        {"t": f"{on} 06:00:10", "lat": 28.6108, "lon": 77.20, "acc": 8}]

	def test_nobody_watching_costs_nothing(self):
		with patch("frappe.publish_realtime") as pub:
			self.assertEqual(live_push.publish(self.rep.name, self.fixes()), 0)
		pub.assert_not_called()

	def test_only_a_manager_whose_team_it_is_is_sent_it(self):
		live_push.note_viewer("boss@fieldmate.test")
		live_push.note_viewer("stranger@fieldmate.test")
		for who in ("boss@fieldmate.test", "stranger@fieldmate.test"):
			frappe.cache().delete_value(f"fieldmate_live_scope::{who}")

		def scope(user):
			return [self.rep.name] if user == "boss@fieldmate.test" else ["somebody-else"]

		with patch("fieldmate.services.field_user.team_scope", side_effect=scope), \
				patch("frappe.publish_realtime") as pub:
			sent = live_push.publish(self.rep.name, self.fixes())
		self.assertEqual(sent, 1)
		event, message = pub.call_args.args[:2]
		self.assertEqual(event, live_push.EVENT)
		self.assertEqual(pub.call_args.kwargs["user"], "boss@fieldmate.test")
		self.assertEqual(message["field_user"], self.rep.name)
		self.assertEqual(len(message["points"]), 2)
		self.assertAlmostEqual(message["latitude"], 28.6108)

	def test_a_map_closed_two_minutes_ago_is_forgotten(self):
		frappe.cache().hset(live_push.VIEWERS_KEY, "gone@fieldmate.test", 0)
		self.assertEqual(live_push.watchers(), [])

	def test_switched_off_in_settings(self):
		live_push.note_viewer("Administrator")
		with _settings(live_map_push=0), patch("frappe.publish_realtime") as pub:
			self.assertEqual(live_push.publish(self.rep.name, self.fixes()), 0)
		pub.assert_not_called()

	def test_a_coarse_fix_is_not_pushed(self):
		live_push.note_viewer("Administrator")
		with patch("frappe.publish_realtime") as pub:
			live_push.publish(self.rep.name, [{"t": f"{today()} 06:00:00", "lat": 28.6,
			                                   "lon": 77.2, "acc": 400}])
		pub.assert_not_called()

	def test_an_upload_of_today_pushes_and_a_late_one_from_yesterday_does_not(self):
		with patch.object(live_push, "publish") as publish:
			trail_service.append(self.rep.name, self.fixes(add_days(today(), -1)))
			publish.assert_not_called()
			trail_service.append(self.rep.name, self.fixes())
			publish.assert_called_once()

	def test_a_failing_push_never_fails_the_upload(self):
		live_push.note_viewer("Administrator")
		with patch("frappe.publish_realtime", side_effect=RuntimeError("redis gone")), \
				patch("frappe.log_error") as logged:
			self.assertEqual(live_push.publish(self.rep.name, self.fixes()), 0)
		logged.assert_called_once()


def _osrm_ok(points):
	response = MagicMock(status_code=200)
	response.json.return_value = {"code": "Ok", "matchings": [{
		"confidence": 0.9,
		"geometry": {"coordinates": [[p[1], p[0]] for p in points]}}]}
	return response


class TestRoadMatching(FieldUserFixture):
	ROAD = tuple([28.6100 + i * 0.0005, 77.2000, f"2026-12-12 06:00:{i * 5:02d}", 8] for i in range(6))

	def setUp(self):
		super().setUp()
		frappe.cache().delete_value(road_snap.DOWN_KEY)
		frappe.cache().delete_value(road_snap._limit_key("https://osrm.test"))
		frappe.cache().delete_value(road_snap._radius_key("https://osrm.test"))
		for size in (road_snap.MAX_POINTS, 3):
			for chunk in road_snap.chunks(road_snap.thin(self.ROAD), size):
				frappe.cache().delete_value(road_snap._cache_key("https://osrm.test", chunk))

	def tearDown(self):
		frappe.cache().delete_value(road_snap.DOWN_KEY)
		super().tearDown()

	def test_the_line_follows_the_road_and_is_asked_for_once(self):
		bend = [[28.6100, 77.2000], [28.6110, 77.2004], [28.6125, 77.2000]]
		with _settings(road_snap_server="https://osrm.test/"), \
				patch("requests.get", return_value=_osrm_ok(bend)) as get:
			first = road_snap.snap([self.ROAD])
			second = road_snap.snap([self.ROAD])
		self.assertEqual(get.call_count, 1)
		self.assertTrue(get.call_args.args[0].startswith("https://osrm.test/match/v1/driving/77.200000,28.610000;"))
		self.assertEqual(first["segments"][0], bend)
		self.assertEqual(second, first)
		self.assertTrue(first["complete"])

	def test_a_dead_server_is_left_alone_for_five_minutes(self):
		with _settings(road_snap_server="https://osrm.test"), \
				patch("requests.get", side_effect=requests.Timeout()) as get:
			snapped = road_snap.snap([self.ROAD])
			self.assertFalse(snapped["complete"])
			self.assertEqual([p[:2] for p in self.ROAD], snapped["segments"][0])
			self.assertIsNone(road_snap.snap([self.ROAD]))
		self.assertEqual(get.call_count, 1)

	def test_a_wild_detour_is_drawn_straight(self):
		far = [[28.6100, 77.2000], [28.7000, 77.3000], [28.6125, 77.2000]]
		with _settings(road_snap_server="https://osrm.test"), \
				patch("requests.get", return_value=_osrm_ok(far)):
			snapped = road_snap.snap([self.ROAD])
		self.assertEqual(snapped["segments"][0], [p[:2] for p in self.ROAD])

	def test_the_public_server_is_asked_in_small_windows(self):
		self.assertEqual(road_snap.limit("https://router.project-osrm.org"), road_snap.PUBLIC_MAX_POINTS)
		self.assertEqual(road_snap.limit("https://osrm.test"), road_snap.MAX_POINTS)

	def test_too_big_is_learned_not_remembered_as_no_road(self):
		too_big = MagicMock(status_code=400)
		too_big.json.return_value = {"code": "TooBig", "message": "Too many trace coordinates"}
		with _settings(road_snap_server="https://osrm.test"), \
				patch("requests.get", return_value=too_big):
			snapped = road_snap.snap([self.ROAD])
		self.assertFalse(snapped["complete"])
		self.assertEqual(road_snap.limit("https://osrm.test"), road_snap.MIN_POINTS)

	def test_a_poor_fix_never_asks_for_a_wider_search_than_the_public_server_takes(self):
		# tester1, 15 Dec: one fix at 56 m went as radius 50, the public server refused the
		# request, and the rest of the day was drawn straight.
		poor = [list(p) for p in self.ROAD]
		poor[2][3] = 56
		poor[3][3] = None
		self.assertEqual(road_snap.radiuses("https://osrm.test", poor),
		                 [10, 10, road_snap.MAX_RADIUS_M, road_snap.DEFAULT_RADIUS_M, 10, 10])
		self.assertLess(road_snap.MAX_RADIUS_M, 45)

	def test_a_radius_refusal_shrinks_the_radius_not_the_window(self):
		too_wide = MagicMock(status_code=400)
		too_wide.json.return_value = {"code": "TooBig",
		                              "message": "Radius search size is too large for map matching."}
		bend = [[28.6100, 77.2000], [28.6110, 77.2004], [28.6125, 77.2000]]
		with _settings(road_snap_server="https://osrm.test"), \
				patch("requests.get", side_effect=[too_wide, _osrm_ok(bend)]) as get:
			first = road_snap.snap([self.ROAD])
			self.assertFalse(first["complete"])
			self.assertEqual(road_snap.limit("https://osrm.test"), road_snap.MAX_POINTS)
			self.assertEqual(road_snap.radius_cap("https://osrm.test"), road_snap.MAX_RADIUS_M // 2)
			second = road_snap.snap([self.ROAD])
		self.assertEqual(second["segments"][0], bend)
		self.assertTrue(second["complete"])
		self.assertEqual(get.call_count, 2)

	def test_a_refusal_at_the_smallest_size_is_drawn_straight_for_good(self):
		too_wide = MagicMock(status_code=400)
		too_wide.json.return_value = {"code": "TooBig", "message": "Radius search size is too large"}
		frappe.cache().set_value(road_snap._radius_key("https://osrm.test"), road_snap.MIN_RADIUS_M,
		                         expires_in_sec=60)
		with _settings(road_snap_server="https://osrm.test"), \
				patch("requests.get", return_value=too_wide) as get:
			first = road_snap.snap([self.ROAD])
			second = road_snap.snap([self.ROAD])
		self.assertTrue(first["complete"])
		self.assertEqual(second["segments"][0], [p[:2] for p in self.ROAD])
		self.assertEqual(get.call_count, 1)

	def test_switched_off(self):
		with _settings(snap_trail_to_roads=0), patch("requests.get") as get:
			self.assertIsNone(road_snap.snap([self.ROAD]))
		get.assert_not_called()

	def test_a_counter_full_of_jitter_is_thinned(self):
		# Wandering a few metres either way, as a phone on a counter does.
		still = [[28.61 + (i % 2) * 0.00005, 77.20, f"2026-12-12 06:{i:02d}:00", 8] for i in range(30)]
		self.assertEqual(len(road_snap.thin(still)), 2)

	def test_a_long_day_goes_in_windows_that_join_up(self):
		points = [[28.6 + i * 0.001, 77.2, f"t{i}"] for i in range(250)]
		windows = road_snap.chunks(points)
		self.assertTrue(all(len(w) <= road_snap.MAX_POINTS for w in windows))
		for before, after in itertools.pairwise(windows):
			self.assertEqual(before[-1], after[0])
		self.assertEqual(windows[-1][-1], points[-1])


class TestTheMapGetsTheRoad(FieldUserFixture):
	def setUp(self):
		super().setUp()
		self.rep = self.make_field_user()

	def tearDown(self):
		for name in frappe.get_all("FieldMate Location Trail",
		                           filters={"field_user": self.rep.name}, pluck="name"):
			frappe.delete_doc("FieldMate Location Trail", name, force=True, ignore_permissions=True)
		super().tearDown()

	def test_day_of_carries_road_segments_and_keeps_the_raw_path(self):
		from fieldmate.services import live_map

		trail_service.append(self.rep.name, [
			{"t": f"{today()} 06:00:00", "lat": 28.61, "lon": 77.20, "acc": 8},
			{"t": f"{today()} 06:00:10", "lat": 28.6108, "lon": 77.20, "acc": 8},
		])
		road = {"segments": [[[28.61, 77.20], [28.6104, 77.2002], [28.6108, 77.20]]], "complete": True}
		with patch.object(road_snap, "snap", return_value=road) as snap:
			day = live_map.day_of(self.rep.name)
		# The matcher is given each fix's accuracy; the map is given the plain path, as before.
		self.assertEqual(snap.call_args.args[0][0][0][3], 8)
		self.assertEqual(len(day["path"][0]), 3)
		self.assertEqual(day["road_segments"], road["segments"])
		self.assertTrue(day["road_complete"])

	def test_the_map_is_told_how_often_to_refresh(self):
		from fieldmate.services import live_map

		with _settings(live_map_refresh_seconds=2):
			self.assertEqual(live_map.live_config()["refresh_seconds"], 5)


class TestTheRiderFacesTheRoad(FieldUserFixture):
	"""The map turns the rider to face the way they were going, as a ride app turns its car."""

	def setUp(self):
		super().setUp()
		self.rep = self.make_field_user()

	def tearDown(self):
		for name in frappe.get_all("FieldMate Location Trail",
		                           filters={"field_user": self.rep.name}, pluck="name"):
			frappe.delete_doc("FieldMate Location Trail", name, force=True, ignore_permissions=True)
		super().tearDown()

	def heading(self):
		return frappe.db.get_value("FieldMate Field User", self.rep.name, "last_heading")

	def test_compass_bearings(self):
		self.assertEqual(trail_service.heading_of(28.60, 77.20, 28.61, 77.20), 360.0)  # north, never 0
		self.assertAlmostEqual(trail_service.heading_of(28.60, 77.20, 28.60, 77.21), 90.0, delta=0.1)
		self.assertAlmostEqual(trail_service.heading_of(28.61, 77.20, 28.60, 77.20), 180.0, delta=0.1)

	def test_riding_east_is_stored_and_served(self):
		from fieldmate.services import live_map

		trail_service.append(self.rep.name, [
			{"t": f"{today()} 06:00:00", "lat": 28.61, "lon": 77.2000, "acc": 8},
			{"t": f"{today()} 06:00:10", "lat": 28.61, "lon": 77.2008, "acc": 8},
		])
		self.assertAlmostEqual(self.heading(), 90.0, delta=0.5)
		row = live_map.reps(field_user=self.rep.name)[0]
		self.assertAlmostEqual(row["heading"], 90.0, delta=0.5)

	def test_standing_still_keeps_the_heading_they_arrived_with(self):
		trail_service.append(self.rep.name, [
			{"t": f"{today()} 06:00:00", "lat": 28.61, "lon": 77.2000, "acc": 8},
			{"t": f"{today()} 06:00:10", "lat": 28.6108, "lon": 77.2000, "acc": 8},
		])
		trail_service.append(self.rep.name, [
			{"t": f"{today()} 06:05:00", "lat": 28.61081, "lon": 77.20001, "acc": 8},
		])
		self.assertEqual(round(self.heading()), 360)

	def test_a_rep_who_never_moved_has_no_heading(self):
		from fieldmate.services import live_map

		trail_service.append(self.rep.name, [{"t": f"{today()} 06:00:00", "lat": 28.61, "lon": 77.2, "acc": 8}])
		self.assertIsNone(live_map.reps(field_user=self.rep.name)[0]["heading"])
