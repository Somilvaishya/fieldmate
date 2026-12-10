"""An order on a shop nobody has approved yet: taken for cash, held, decided with the shop."""

import frappe

from fieldmate.services import order as order_service
from fieldmate.tests.test_order import OrderFixture


class NewShopOrderFixture(OrderFixture):
	def setUp(self):
		super().setUp()
		frappe.db.set_value("FieldMate Outlet", self.outlet.name, "approval_status",
		                    "Pending Approval")

	def decide_shop(self, decision):
		shop = frappe.get_doc("FieldMate Outlet", self.outlet.name)
		shop.approval_status = decision
		shop.save(ignore_permissions=True)

	def order(self, name):
		return frappe.get_doc("FieldMate Order", name)


class TestAnOrderOnANewShop(NewShopOrderFixture):
	def test_it_is_taken_and_held_for_the_shop(self):
		booked = self.book()
		doc = self.order(booked["name"])
		self.assertEqual(doc.docstatus, 1)
		self.assertEqual(doc.order_status, "Pending Approval")
		self.assertEqual(doc.awaiting_outlet_approval, 1)
		self.assertEqual(doc.approval_status, "Pending")

	def test_credit_becomes_cash_on_delivery(self):
		doc = self.order(self.book(payment_term="Credit")["name"])
		self.assertEqual(doc.payment_term, "Cash on Delivery")
		self.assertEqual(doc.credit_days, 0)

	def test_upi_on_delivery_is_left_alone(self):
		doc = self.order(self.book(payment_term="UPI on Delivery")["name"])
		self.assertEqual(doc.payment_term, "UPI on Delivery")

	def test_approving_the_shop_sends_the_order_on(self):
		name = self.book()["name"]
		self.decide_shop("Approved")
		doc = self.order(name)
		self.assertEqual(doc.awaiting_outlet_approval, 0)
		self.assertEqual(doc.approval_status, "Approved")
		self.assertEqual(doc.order_status, "Sent To Distributor")

	def test_rejecting_the_shop_cancels_the_order(self):
		name = self.book()["name"]
		self.decide_shop("Rejected")
		doc = self.order(name)
		self.assertEqual(doc.docstatus, 2)
		self.assertEqual(doc.approval_status, "Rejected")

	def test_the_order_cannot_be_approved_ahead_of_the_shop(self):
		name = self.book()["name"]
		with self.assertRaises(frappe.ValidationError) as ctx:
			order_service.approve(name, "Approved", approver="Administrator")
		self.assertIn("Approve the shop", str(ctx.exception))
		self.assertEqual(self.order(name).order_status, "Pending Approval")

	def test_a_rejected_shop_takes_no_order(self):
		self.decide_shop("Rejected")
		with self.assertRaises(frappe.ValidationError) as ctx:
			self.book()
		self.assertIn("rejected", str(ctx.exception))


class TestAnApprovedShopIsNotHeld(OrderFixture):
	def test_an_order_on_an_approved_shop_goes_straight_on(self):
		doc = frappe.get_doc("FieldMate Order", self.book()["name"])
		self.assertEqual(doc.awaiting_outlet_approval, 0)
		self.assertEqual(doc.order_status, "Sent To Distributor")
