"""Live tracking: the settings that steer the phones, the push to the Live Map, road matching.

Found on kgopldummy, 12 Dec 2026: a rep on a bike produced five fixes in fourteen minutes, 300 m
apart, the map drew them as straight chords through buildings, and the marker sat still between
45-second polls. These pin the pieces that replace that.
"""

import inspect
from unittest.mock import MagicMock, patch

import frappe
from frappe.utils import add_days, today

from fieldmate.services import live_push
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


class TestTheMapGetsTheRoad(FieldUserFixture):
	def test_the_map_is_told_how_often_to_refresh(self):
		from fieldmate.services import live_map

		with _settings(live_map_refresh_seconds=2):
			self.assertEqual(live_map.live_config()["refresh_seconds"], 5)
