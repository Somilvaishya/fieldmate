"""The live map: who each manager sees, what state each rep is in, and the shops in view."""

import frappe
from frappe.utils import add_to_date, now_datetime

from fieldmate.services import live_map as live_map_service
from fieldmate.tests.test_outlet import OutletFixture


class LiveMapFixture(OutletFixture):
	def setUp(self):
		super().setUp()
		self.area = self.make_territory()
		self.manager = self.make_field_user(
			user=self.make_user(role="FieldMate Area Manager"), designation="Area Manager",
			territory=self.area)
		self.mine = self.make_field_user(territory=self.area, reports_to=self.manager.name)
		self.theirs = self.make_field_user(territory=self.area)
		for rep, lat in ((self.mine, 28.61), (self.theirs, 28.62)):
			frappe.db.set_value("FieldMate Field User", rep.name, {
				"last_latitude": lat, "last_longitude": 77.2, "last_accuracy_m": 9,
				"last_location_on": now_datetime()})

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def as_user(self, user, fn, *args, **kwargs):
		frappe.set_user(user)
		try:
			return fn(*args, **kwargs)
		finally:
			frappe.set_user("Administrator")

	def names(self, rows):
		return {r["name"] for r in rows}


class TestWhoTheMapShows(LiveMapFixture):
	def test_an_area_manager_sees_their_own_team(self):
		seen = self.names(self.as_user(self.manager.user, live_map_service.reps))
		self.assertIn(self.mine.name, seen)
		self.assertNotIn(self.theirs.name, seen)

	def test_a_system_manager_sees_everyone(self):
		seen = self.names(live_map_service.reps(user="Administrator"))
		self.assertTrue({self.mine.name, self.theirs.name} <= seen)

	def test_a_rep_cannot_open_it(self):
		with self.assertRaises(frappe.PermissionError):
			self.as_user(self.mine.user, live_map_service.reps)

	def test_a_manager_cannot_read_another_teams_day(self):
		with self.assertRaises(frappe.PermissionError):
			self.as_user(self.manager.user, live_map_service.day_of, self.theirs.name)

	def test_a_manager_reads_their_own_reps_day(self):
		day = self.as_user(self.manager.user, live_map_service.day_of, self.mine.name)
		self.assertEqual(day["field_user"], self.mine.name)
		self.assertEqual(day["path"], [])

	def test_the_marker_is_where_the_phone_last_was(self):
		row = next(r for r in live_map_service.reps(user="Administrator")
		           if r["name"] == self.mine.name)
		self.assertAlmostEqual(row["latitude"], 28.61)
		self.assertAlmostEqual(row["longitude"], 77.2)


class TestWhatStateARepIsIn(LiveMapFixture):
	def row(self, minutes_ago):
		return {"last_location_on": add_to_date(now_datetime(), minutes=-minutes_ago)}

	def test_a_rep_in_a_shop_is_in_a_shop(self):
		self.assertEqual(live_map_service.status_of(self.row(40), on_visit=True), "on_visit")

	def test_a_fresh_fix_on_an_open_day_is_moving(self):
		self.assertEqual(live_map_service.status_of(self.row(3), day_open=True), "active")

	def test_a_fresh_fix_with_no_day_open_is_not_live(self):
		self.assertEqual(live_map_service.status_of(self.row(3), day_open=False), "stale")

	def test_an_old_fix_is_offline(self):
		self.assertEqual(live_map_service.status_of(self.row(180), day_open=True), "offline")

	def test_no_fix_at_all_is_offline(self):
		self.assertEqual(live_map_service.status_of({"last_location_on": None}), "offline")


class TestTheShopsInView(LiveMapFixture):
	def test_only_shops_inside_the_box_come_back(self):
		inside = self.make_outlet(territory=self.area, latitude=28.6, longitude=77.2)
		outside = self.make_outlet(territory=self.area, latitude=19.0, longitude=72.8)
		got = {o.name for o in live_map_service.outlets(28.0, 77.0, 29.0, 78.0,
		                                                  user="Administrator")["outlets"]}
		self.assertIn(inside.name, got)
		self.assertNotIn(outside.name, got)

	def test_a_shop_without_a_pin_is_left_off(self):
		blank = self.make_outlet(territory=self.area)
		got = {o.name for o in live_map_service.outlets(-90, -180, 90, 180,
		                                                  user="Administrator")["outlets"]}
		self.assertNotIn(blank.name, got)


class TestWhatTheScreenIsGiven(LiveMapFixture):
	def test_the_rep_filter_offers_only_the_managers_team(self):
		options = self.as_user(self.manager.user, live_map_service.filter_options)
		offered = {p["name"] for p in options["reps"]}
		self.assertIn(self.mine.name, offered)
		self.assertNotIn(self.theirs.name, offered)
		self.assertIn(self.area, options["territories"])

	def test_a_system_manager_is_offered_everyone(self):
		offered = {p["name"] for p in live_map_service.filter_options(user="Administrator")["reps"]}
		self.assertTrue({self.mine.name, self.theirs.name} <= offered)

	def test_a_rep_is_offered_nothing(self):
		with self.assertRaises(frappe.PermissionError):
			self.as_user(self.mine.user, live_map_service.filter_options)

	def test_a_rep_row_says_when_the_day_began_and_which_shop(self):
		row = next(r for r in live_map_service.reps(user="Administrator") if r["name"] == self.mine.name)
		for key in ("day_started", "beat", "in_shop_name"):
			self.assertIn(key, row)
		self.assertIsNone(row["day_started"])

	def test_a_shop_says_where_it_is_and_when_it_was_visited(self):
		self.make_outlet(territory=self.area, latitude=28.6, longitude=77.2)
		shop = live_map_service.outlets(28.0, 77.0, 29.0, 78.0, user="Administrator")["outlets"][0]
		self.assertIn("territory", shop)
		self.assertIn("visited_at", shop)
		self.assertFalse(shop["visited_today"])
