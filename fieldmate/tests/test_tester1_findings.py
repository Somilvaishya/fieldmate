"""What tester1's day on kgopldummy (11 Dec 2026) turned up, one test per finding.

  * a check-in with no GPS fix was saved as 0,0 and then measured 8,759 km from a Delhi shop;
  * a trail of sixty good pings that came to 0 km was thrown away for the route, which took a
    no-fix visit's shop pin 3.4 km off and closed a desk-bound day at 6.97 km;
  * a shop opened on the road filled a planned slot, so a day that skipped a shop read 100%;
  * an order held for approval never reached its visit, which read "Order Taken" worth nothing -
    and a rejected order, still submitted, was counted as sold;
  * a System Manager who also held the depot role saw no orders anywhere.
"""

import frappe
from frappe.utils import now_datetime, today

from fieldmate.services import day as day_service
from fieldmate.services import order as order_service
from fieldmate.services import portal as portal_service
from fieldmate.services import trail as trail_service
from fieldmate.services import visit as visit_service
from fieldmate.tests.test_approval_rules import ApprovalRuleFixture
from fieldmate.tests.test_field_user import FieldUserFixture
from fieldmate.tests.test_trail import MODEL_TOWN
from fieldmate.tests.test_visit import VisitFixture


class TestNoFixIsNotZeroZero(VisitFixture):
	def test_zero_zero_is_unmeasurable(self):
		geo = visit_service.geo_check(self.outlet, 0.0, 0.0)
		self.assertEqual(geo["unmeasurable"], "no gps fix")
		self.assertEqual(geo["is_geo_fence_breach"], 0)

	def test_a_visit_without_a_fix_is_not_a_breach_after_checkout(self):
		"""Checkout saves the visit again, and the save used to read the stored 0.0 as a place."""
		result = self.check_in(latitude=None, longitude=None, created_offline=1)
		self.check_out(result["visit"])

		doc = frappe.get_doc("FieldMate Visit", result["visit"])
		self.assertFalse(doc.is_geo_fence_breach)
		self.assertFalse(doc.distance_from_outlet_m)


class TestATrailThatStayedPutIsTheAnswer(VisitFixture):
	def tearDown(self):
		for name in frappe.get_all("FieldMate Location Trail",
		                           filters={"field_user": self.rep.name}, pluck="name"):
			frappe.delete_doc("FieldMate Location Trail", name, force=True, ignore_permissions=True)
		super().tearDown()

	def test_zero_km_over_good_pings_beats_the_route(self):
		shop = self.make_outlet(territory=self.territory, latitude=MODEL_TOWN[0],
		                        longitude=MODEL_TOWN[1], enable_geo_fence=0,
		                        approval_status="Approved")
		visit = self.check_in(outlet=shop.name, latitude=None, longitude=None, created_offline=1)
		self.check_out(visit["visit"])
		# The no-fix visit falls back to its pin, ~14 km from the day start.
		self.assertGreater(trail_service.route_distance_for(self.rep.name, today()), 10)

		start = self.start_day()  # idempotent; the day is already open
		self.assertTrue(start)
		trail_service.append(self.rep.name, [
			{"t": f"{today()} 09:{m:02d}:00", "lat": 28.6139, "lon": 77.2090, "acc": 12}
			for m in range(0, 30, 3)
		], trail_date=today())

		measured = trail_service.measure(self.rep.name, today())
		self.assertEqual(measured["basis"], "trail")
		self.assertEqual(measured["km"], 0)

	def test_a_single_ping_is_still_not_a_trail(self):
		"""One fix measures nothing, so the route is still the better answer."""
		trail_service.append(self.rep.name, [
			{"t": f"{today()} 09:00:00", "lat": 28.6139, "lon": 77.2090, "acc": 12},
		], trail_date=today())
		self.assertNotEqual(trail_service.measure(self.rep.name, today())["basis"], "trail")


class TestCoverageCountsThePlanNotTheRoad(VisitFixture):
	def test_a_shop_opened_today_does_not_fill_a_planned_slot(self):
		first = self.check_in()
		self.check_out(first["visit"])

		new_shop = self.make_outlet(territory=self.territory, latitude=self.outlet.latitude,
		                            longitude=self.outlet.longitude, enable_geo_fence=0,
		                            approval_status="Approved", created_by_rep=self.rep.name,
		                            onboarding_date=today())
		second = self.check_in(outlet=new_shop.name)
		self.check_out(second["visit"])
		# It joined the beat, which is what makes its visit "planned".
		frappe.db.set_value("FieldMate Visit", second["visit"], "is_planned", 1)
		frappe.db.set_value("FieldMate Visit", first["visit"], "is_planned", 1)

		self.assertEqual(day_service.day_counts(self.rep.name, today())["planned_covered"], 1)


class TestAHeldOrderReachesItsVisit(ApprovalRuleFixture):
	def setUp(self):
		super().setUp()
		self.rule = self.make_rule(check_order_value=1, min_order_value=1000,
		                           approver_user=self.make_user(role=None))

	def a_visit(self):
		doc = frappe.get_doc({
			"doctype": "FieldMate Visit",
			"outlet": self.outlet.name,
			"field_user": self.rep.name,
			"check_in_time": now_datetime(),
			"visit_date": today(),
		})
		doc.flags.ignore_permissions = True
		doc.flags.ignore_mandatory = True
		doc.insert()
		self.track("FieldMate Visit", doc.name)
		return doc.name

	def test_held_counts_and_rejected_does_not(self):
		result = self.book()
		self.assertEqual(result["order_status"], "Pending Approval")
		visit = self.a_visit()
		frappe.db.set_value("FieldMate Order", result["name"], "visit", visit)

		order_service.route(frappe.get_doc("FieldMate Order", result["name"]))
		net = frappe.db.get_value("FieldMate Order", result["name"], "net_total")
		self.assertEqual(frappe.db.get_value("FieldMate Visit", visit, "order_value"), net)

		order_service.approve(result["name"], "Rejected", remarks="no",
		                      approver=self.rule.approver_user)
		self.assertEqual(frappe.db.get_value("FieldMate Visit", visit, "order_value"), 0)


class TestAnAdminWithTheDepotRole(FieldUserFixture):
	def test_an_overseer_without_a_depot_is_not_scoped(self):
		user = self.make_user(role="System Manager")
		frappe.get_doc("User", user).add_roles(portal_service.PORTAL_ROLE)
		self.assertIsNone(portal_service.distributor_of(user))

	def test_a_plain_depot_login_without_a_mapping_still_sees_nothing(self):
		user = self.make_user(role=portal_service.PORTAL_ROLE)
		self.assertEqual(portal_service.distributor_of(user), portal_service.NO_DEPOT)


class TestAPingBelongsToItsOwnDay(FieldUserFixture):
	"""Last night's queued fixes arrived with this morning's and opened today's trail."""

	def setUp(self):
		super().setUp()
		self.rep = self.make_field_user()

	def tearDown(self):
		for name in frappe.get_all("FieldMate Location Trail",
		                           filters={"field_user": self.rep.name}, pluck="name"):
			frappe.delete_doc("FieldMate Location Trail", name, force=True, ignore_permissions=True)
		super().tearDown()

	def test_one_upload_spanning_two_days_files_each_ping_on_its_day(self):
		from frappe.utils import add_days, getdate

		yesterday, now = add_days(today(), -1), today()
		# Noon UTC is the same calendar day in every zone this suite runs in.
		trail_service.append(self.rep.name, [
			{"t": f"{yesterday} 12:00:00", "lat": 28.7041, "lon": 77.1025, "acc": 10},
			{"t": f"{now} 12:00:00", "lat": 28.6139, "lon": 77.2090, "acc": 10},
			{"t": f"{now} 12:05:00", "lat": 28.6140, "lon": 77.2090, "acc": 10},
		])

		rows = {str(r.trail_date): r for r in frappe.get_all(
			"FieldMate Location Trail", filters={"field_user": self.rep.name},
			fields=["trail_date", "ping_count", "total_distance_km"])}
		self.assertEqual(rows[str(getdate(yesterday))].ping_count, 1)
		self.assertEqual(rows[str(getdate(now))].ping_count, 2)
		# The 14 km between last night and this morning is nobody's travel today.
		self.assertLess(rows[str(getdate(now))].total_distance_km, 1)


class TestTheMapDoesNotDrawAcrossSilence(FieldUserFixture):
	def test_a_long_quiet_spell_splits_the_line(self):
		from fieldmate.services import live_map

		path = [[28.61, 77.20, "2026-12-11 06:00:00"], [28.612, 77.20, "2026-12-11 06:01:30"],
		        [28.70, 77.10, "2026-12-11 08:00:00"], [28.701, 77.10, "2026-12-11 08:01:30"]]
		segments = live_map.segments_of(path)
		self.assertEqual([len(s) for s in segments], [2, 2])

	def test_a_steady_ride_stays_one_line(self):
		from fieldmate.services import live_map

		path = [[28.61 + i / 1000, 77.20, f"2026-12-11 06:{i * 2:02d}:00"] for i in range(10)]
		self.assertEqual(len(live_map.segments_of(path)), 1)


class TestLookingBackOnADay(FieldUserFixture):
	def setUp(self):
		super().setUp()
		self.rep = self.make_field_user()

	def tearDown(self):
		for name in frappe.get_all("FieldMate Location Trail",
		                           filters={"field_user": self.rep.name}, pluck="name"):
			frappe.delete_doc("FieldMate Location Trail", name, force=True, ignore_permissions=True)
		super().tearDown()

	def test_a_past_date_shows_where_the_day_ended_not_where_they_are(self):
		from frappe.utils import add_days

		from fieldmate.services import live_map

		before = add_days(today(), -2)
		trail_service.append(self.rep.name, [
			{"t": f"{before} 10:00:00", "lat": 28.61, "lon": 77.20, "acc": 10},
			{"t": f"{before} 11:00:00", "lat": 28.70, "lon": 77.10, "acc": 10},
		], trail_date=before)

		rows = live_map.reps(field_user=self.rep.name, date=before)
		self.assertEqual(len(rows), 1)
		self.assertEqual(rows[0]["status"], "worked")
		self.assertAlmostEqual(rows[0]["latitude"], 28.70)

	def test_a_future_date_is_today(self):
		from frappe.utils import add_days

		from fieldmate.services import live_map

		rows = live_map.reps(field_user=self.rep.name, date=add_days(today(), 3))
		self.assertNotEqual(rows[0]["status"], "worked")


class TestNoLocationNoStart(VisitFixture):
	"""Without a position the day does not start and the shop is not checked into."""

	def test_starting_the_day_without_a_fix_is_refused(self):
		with self.assertRaises(frappe.ValidationError) as ctx:
			self.start_day(latitude=None, longitude=None)
		self.assertIn("location", str(ctx.exception).lower())

	def test_zero_zero_does_not_count_as_a_fix(self):
		with self.assertRaises(frappe.ValidationError):
			self.start_day(latitude=0, longitude=0)

	def test_checking_in_without_a_fix_is_refused(self):
		self.start_day()
		with self.assertRaises(frappe.ValidationError) as ctx:
			self.check_in(latitude=None, longitude=None)
		self.assertIn("location", str(ctx.exception).lower())
		self.assertFalse(frappe.db.exists("FieldMate Visit", {"field_user": self.rep.name}))

	def test_a_visit_queued_offline_without_a_fix_is_still_taken(self):
		"""It already happened. Refusing it when the queue lands would delete real work."""
		result = self.check_in(latitude=None, longitude=None, created_offline=1)
		self.assertTrue(result["visit"])
