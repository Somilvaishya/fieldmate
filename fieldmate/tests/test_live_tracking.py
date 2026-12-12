"""Live tracking: the settings that steer the phones, the push to the Live Map, road matching.

Found on kgopldummy, 12 Dec 2026: a rep on a bike produced five fixes in fourteen minutes, 300 m
apart, the map drew them as straight chords through buildings, and the marker sat still between
45-second polls. These pin the pieces that replace that.
"""

import inspect
from unittest.mock import MagicMock, patch

import frappe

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
