"""The rep's last known position, kept on their record for the live map."""

import frappe
from frappe.utils import add_to_date, get_datetime, now_datetime, today
from frappe.utils.data import convert_utc_to_system_timezone

from fieldmate.services import trail as trail_service
from fieldmate.tests.test_field_user import FieldUserFixture


class TestTheLastKnownPosition(FieldUserFixture):
	def setUp(self):
		super().setUp()
		self.rep = self.make_field_user()

	def tearDown(self):
		for name in frappe.get_all("FieldMate Location Trail",
		                           filters={"field_user": self.rep.name}, pluck="name"):
			frappe.delete_doc("FieldMate Location Trail", name, force=True,
			                  ignore_permissions=True)
		super().tearDown()

	def at(self, clock, lat, lon, acc=8):
		return {"t": f"{today()} {clock}", "lat": lat, "lon": lon, "acc": acc}

	def position(self):
		return frappe.db.get_value(
			"FieldMate Field User", self.rep.name,
			["last_latitude", "last_longitude", "last_accuracy_m", "last_location_on"],
			as_dict=True)

	def test_the_newest_fix_is_kept(self):
		trail_service.append(self.rep.name, [self.at("10:00:00", 28.61, 77.20),
		                                     self.at("10:01:30", 28.62, 77.21, acc=12)])
		where = self.position()
		self.assertAlmostEqual(where.last_latitude, 28.62)
		self.assertAlmostEqual(where.last_longitude, 77.21)
		self.assertEqual(where.last_accuracy_m, 12)
		# The phone's 10:01:30 is UTC; the record holds it in the site's zone.
		expected = convert_utc_to_system_timezone(get_datetime(f"{today()} 10:01:30")).replace(tzinfo=None)
		self.assertEqual(get_datetime(where.last_location_on), expected)

	def test_a_coarse_fix_does_not_move_the_marker(self):
		trail_service.append(self.rep.name, [self.at("10:00:00", 28.61, 77.20)])
		trail_service.append(self.rep.name, [self.at("10:05:00", 28.70, 77.30, acc=900)])
		self.assertAlmostEqual(self.position().last_latitude, 28.61)

	def test_a_late_batch_never_moves_it_backwards(self):
		trail_service.append(self.rep.name, [self.at("12:00:00", 28.65, 77.25)])
		trail_service.append(self.rep.name, [self.at("09:00:00", 28.50, 77.10)])
		self.assertAlmostEqual(self.position().last_latitude, 28.65)

	def test_a_fix_taken_just_now_reads_as_just_now(self):
		"""The phone sends UTC. Read as site time, a fresh fix in India looked 5.5 hours old and
		the live map showed a rep out riding as Offline."""
		from datetime import datetime, timezone
		utc_now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
		trail_service.append(self.rep.name, [{"t": utc_now, "lat": 28.6, "lon": 77.2, "acc": 5}])
		age = (now_datetime() - get_datetime(self.position().last_location_on)).total_seconds()
		self.assertLess(abs(age), 120)

		from fieldmate.services.live_map import status_of
		row = {"last_location_on": self.position().last_location_on}
		self.assertEqual(status_of(row, day_open=True), "active")
		self.assertEqual(status_of(row, now=add_to_date(now_datetime(), hours=2)), "offline")
