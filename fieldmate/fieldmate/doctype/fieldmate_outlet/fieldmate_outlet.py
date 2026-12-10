import frappe
from frappe.model.document import Document
from frappe.utils import flt, now_datetime, today

from fieldmate.services import credit as credit_service
from fieldmate.services import field_user as field_user_service
from fieldmate.services import settings as settings_service


class FieldMateOutlet(Document):
	def before_insert(self):
		self.onboarding_date = self.onboarding_date or today()
		if not self.created_by_rep:
			self.created_by_rep = field_user_service.for_user()

		# A shop a rep adds in the field is unapproved until a manager says otherwise, whatever
		# the payload claimed. Trusting the client here would make approval decorative.
		if self.created_by_rep and frappe.session.user != "Administrator":
			self.approval_status = "Pending Approval"

		self.place_on_todays_beat()

	def place_on_todays_beat(self):
		"""A shop a rep adds while working a beat belongs to that beat, and to its territory.

		The beat is what the app sent if it is one of this rep's own active beats, else the beat
		of the day they have open. Anything else the device named is dropped: a rep cannot put a
		shop on a colleague's route. Here rather than in `outlet.create` because a shop added
		with no signal arrives through `sync.push`, which inserts straight through this class.
		"""
		if not field_user_service.is_limited_to_own(frappe.session.user):
			return
		rep = self.created_by_rep
		beat = self.primary_beat if rep and self.primary_beat else None
		if beat and not frappe.db.exists(
				"FieldMate Beat", {"name": beat, "assigned_to": rep, "is_active": 1}):
			beat = None
		if not beat and rep:
			beat = frappe.db.get_value(
				"FieldMate Day",
				{"field_user": rep, "status": "Open", "docstatus": 1, "day_date": today()},
				"planned_beat")
			if beat and not frappe.db.exists("FieldMate Beat", {"name": beat, "is_active": 1}):
				beat = None

		self.primary_beat = beat
		if beat:
			self.territory = frappe.db.get_value("FieldMate Beat", beat, "territory")
			self.flags.join_beat = True

	def after_insert(self):
		if self.flags.join_beat:
			join_beat(self.name, self.primary_beat)

	def validate(self):
		if self.is_new():
			self.require_a_shopfront_photo()
		self.store_photos()
		self.validate_geo()
		self.validate_billing()
		self.validate_contacts()

	def require_a_shopfront_photo(self):
		"""A rep adding a shop must photograph it: it is what the manager approves it from.

		Only for a rep in the field. A manager keying a shop into Desk, or an import, is not
		standing in front of it.
		"""
		if not field_user_service.is_limited_to_own(frappe.session.user):
			return
		if not self.shop_photo:
			frappe.throw(frappe._("Take a photo of the shopfront. Your manager approves the "
			                      "shop from it."))

	def store_photos(self):
		"""Turn a camera capture into a File, and keep the path.

		`shop_photo` is an Attach Image: varchar(140) holding a path, not bytes. A phone sends
		a base64 data URL of ~120 KB, which fails with "Data too long for column" - the same
		way the start-of-day selfie did in Phase 2. Handled in the controller rather than in
		outlet.create because the offline queue pushes outlets straight through frappe.get_doc
		and would otherwise hit exactly the same wall.
		"""
		from fieldmate.services import files as file_service
		from fieldmate.services import settings as settings_service

		for fieldname in ("shop_photo", "shop_board_photo"):
			value = self.get(fieldname)
			if not file_service.is_data_url(value):
				continue
			self.set(fieldname, file_service.attach_photo(
				value, filename=f"{fieldname}-{self.name}",
				doctype=self.doctype, name=self.name, fieldname=fieldname,
				max_kb=settings_service.value("photo_max_kb"),
			))

	def validate_geo(self):
		if self.latitude or self.longitude:
			if not (-90 <= flt(self.latitude) <= 90):
				frappe.throw(frappe._("Latitude must be between -90 and 90."))
			if not (-180 <= flt(self.longitude) <= 180):
				frappe.throw(frappe._("Longitude must be between -180 and 180."))
			if not self.geo_captured_on:
				self.geo_captured_on = now_datetime()

		if self.geo_fence_radius_m and not (10 <= self.geo_fence_radius_m <= 5000):
			frappe.throw(frappe._("Geo Fence Radius must be between 10 and 5000 metres."))

	def validate_billing(self):
		"""A Customer here means the company invoices this shop itself, and nothing else.

		This used to be tied to van sales: ADR-016 said the shop was billed on the spot in that
		mode, so a Customer was refused unless van sales was on. ADR-024 corrected it - the
		stock in the vehicle is the distributor's and a van sale is their sale too - so the mode
		has nothing to do with it. What is left is ADR-001's escape hatch, for the rare outlet
		the company genuinely invoices direct, and that is a commercial arrangement rather than
		a switch in Settings.

		It is still worth one check. A shop whose billing account is its own distributor would
		make `credit.we_are_the_seller()` answer yes and no to the same question.
		"""
		if not self.customer:
			return
		if self.customer == self.distributor:
			frappe.throw(
				frappe._("This outlet is billed direct to {0}, which is also its distributor. "
				         "One of the two is wrong: either the shop buys from the distributor, "
				         "or we invoice it ourselves.").format(frappe.bold(self.customer))
			)

	def validate_contacts(self):
		primaries = [c for c in (self.contacts or []) if c.is_primary]
		if len(primaries) > 1:
			frappe.throw(frappe._("Only one contact can be the primary."))

	def on_update(self):
		if self.has_value_changed("approval_status"):
			from fieldmate.services import order as order_service

			if self.approval_status == "Rejected":
				if self.primary_beat:
					# Off the route it joined when it was added. A rejected shop left on a beat
					# would come round every week as a visit nobody should make.
					leave_beat(self.name, self.primary_beat)
				order_service.cancel_for_outlet(self.name)
			elif self.approval_status == "Approved":
				order_service.release_for_outlet(self.name)
			if self.approval_status == "Approved" and not self.approved_by:
				self.db_set("approved_by", frappe.session.user, update_modified=False)
			elif self.approval_status != "Approved" and self.approved_by:
				self.db_set("approved_by", None, update_modified=False)

	# ------------------------------------------------------------------ helpers

	def effective_geo_fence_radius(self) -> int:
		return int(self.geo_fence_radius_m or settings_service.value("default_geo_fence_radius_m"))

	def can_take_order(self) -> tuple[bool, str]:
		"""Visitable is not the same as sellable."""
		if self.approval_status == "Rejected":
			return False, frappe._("This shop was rejected by your manager.")
		if self.outlet_status != "Active":
			return False, frappe._("This shop is marked {0}.").format(self.outlet_status)
		return True, ""

	def billing_party(self) -> str | None:
		"""Who the money is owed by. The whole order and collection path hangs off this.

		Delegated to the credit service so the two sales models branch in exactly one place
		(ADR-016). A second copy of that branch, here, is how the split starts.
		"""
		return credit_service.billing_party(self, field_user_service.for_user())["party"]


def join_beat(outlet: str, beat: str) -> None:
	"""Put a new shop at the end of a beat's route. Elevated: a rep holds no write on beats."""
	doc = frappe.get_doc("FieldMate Beat", beat)
	if any(row.outlet == outlet for row in doc.outlets or []):
		return
	doc.append("outlets", {"outlet": outlet})
	doc.flags.ignore_permissions = True
	doc.save(ignore_permissions=True)


def leave_beat(outlet: str, beat: str) -> None:
	doc = frappe.get_doc("FieldMate Beat", beat)
	keep = [row for row in doc.outlets or [] if row.outlet != outlet]
	if len(keep) == len(doc.outlets or []):
		return
	doc.set("outlets", keep)
	doc.flags.ignore_permissions = True
	doc.save(ignore_permissions=True)
