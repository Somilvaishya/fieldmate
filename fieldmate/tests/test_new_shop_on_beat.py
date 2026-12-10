"""A shop a rep adds while working a beat joins that beat, and needs a shopfront photo."""

import frappe

from fieldmate.services import outlet as outlet_service
from fieldmate.services import sync as sync_service
from fieldmate.tests.test_day import DayFixture

PIXEL = ("data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJ"
         "AAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")


class NewShopFixture(DayFixture):
	def setUp(self):
		super().setUp()
		self.rep.distributor = self.make_distributor()
		self.rep.save(ignore_permissions=True)
		self.beat = self.make_beat(territory=self.territory, assigned_to=self.rep.name)

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def as_rep(self, fn, *args, **kwargs):
		frappe.set_user(self.rep.user)
		try:
			return fn(*args, **kwargs)
		finally:
			frappe.set_user("Administrator")

	def open_day_on(self, beat):
		day = self.start_day()["day"]
		frappe.db.set_value("FieldMate Day", day, "planned_beat", beat)
		return day

	def add_shop(self, **extra):
		payload = {"outlet_name": self.uid("NEWSHOP"), "mobile_no": "9811111111",
		           "shop_photo": PIXEL, "latitude": 28.61, "longitude": 77.2}
		payload.update(extra)
		result = self.as_rep(outlet_service.create, payload)
		self.track("FieldMate Outlet", result["name"])
		return frappe.get_doc("FieldMate Outlet", result["name"])

	def on_beat(self, beat, outlet):
		return frappe.db.exists("FieldMate Beat Outlet", {"parent": beat, "outlet": outlet})


class TestANewShopJoinsTodaysBeat(NewShopFixture):
	def test_a_shop_added_on_an_open_day_joins_its_beat(self):
		self.open_day_on(self.beat.name)
		shop = self.add_shop()
		self.assertEqual(shop.primary_beat, self.beat.name)
		self.assertEqual(shop.territory, self.beat.territory)
		self.assertTrue(self.on_beat(self.beat.name, shop.name))
		self.assertEqual(shop.approval_status, "Pending Approval")

	def test_without_an_open_day_it_joins_no_beat(self):
		shop = self.add_shop()
		self.assertFalse(shop.primary_beat)

	def test_the_app_may_name_one_of_the_reps_own_beats(self):
		shop = self.add_shop(primary_beat=self.beat.name)
		self.assertEqual(shop.primary_beat, self.beat.name)
		self.assertTrue(self.on_beat(self.beat.name, shop.name))

	def test_a_colleagues_beat_is_not_taken_from_the_app(self):
		other = self.make_beat(territory=self.territory)
		shop = self.add_shop(primary_beat=other.name)
		self.assertNotEqual(shop.primary_beat, other.name)
		self.assertFalse(self.on_beat(other.name, shop.name))

	def test_a_rejected_shop_leaves_the_beat(self):
		self.open_day_on(self.beat.name)
		shop = self.add_shop()
		shop.approval_status = "Rejected"
		shop.save(ignore_permissions=True)
		self.assertFalse(self.on_beat(self.beat.name, shop.name))

	def test_an_approved_shop_stays_on_the_beat(self):
		self.open_day_on(self.beat.name)
		shop = self.add_shop()
		shop.approval_status = "Approved"
		shop.save(ignore_permissions=True)
		self.assertTrue(self.on_beat(self.beat.name, shop.name))

	def test_a_shop_pushed_from_offline_joins_too(self):
		self.open_day_on(self.beat.name)
		uuid = self.uid("T")
		record = {"doctype": "FieldMate Outlet", "client_uuid": uuid,
		          "data": {"outlet_name": self.uid("OFFLINE"), "mobile_no": "9811111112",
		                   "distributor": self.rep.distributor, "shop_photo": PIXEL}}
		result = self.as_rep(sync_service.push, self.rep.user, self.device, self.uid("T"),
		                     [record])
		self.assertEqual(result["accepted"], 1, result)
		name = frappe.db.get_value("FieldMate Outlet", {"client_uuid": uuid}, "name")
		self.track("FieldMate Outlet", name)
		self.assertTrue(self.on_beat(self.beat.name, name))


class TestAShopfrontPhotoIsRequired(NewShopFixture):
	def test_a_rep_cannot_add_a_shop_without_a_photo(self):
		with self.assertRaises(frappe.ValidationError) as ctx:
			self.add_shop(shop_photo=None)
		self.assertIn("photo of the shopfront", str(ctx.exception))

	def test_a_shop_keyed_in_desk_needs_no_photo(self):
		self.assertTrue(self.make_outlet(territory=self.territory).name)
