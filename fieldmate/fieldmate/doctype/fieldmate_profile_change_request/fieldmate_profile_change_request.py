import frappe
from frappe.model.document import Document

from fieldmate.services import profile as profile_service


class FieldMateProfileChangeRequest(Document):
	def validate(self):
		self.new_mobile_no = profile_service.clean_mobile(self.new_mobile_no)
		if self.is_new():
			self.status = "Pending"
			if not self.old_mobile_no:
				self.old_mobile_no = profile_service.current_mobile(self.user)
		if self.status == "Pending" and profile_service.in_use_by_someone_else(
			self.new_mobile_no, self.user
		):
			frappe.throw(frappe._("That number is already in use."))


@frappe.whitelist()
def decide(name: str, decision: str, notes: str | None = None) -> dict:
	"""The Approve and Reject buttons. Held to the DocType's own right to write."""
	frappe.has_permission("FieldMate Profile Change Request", "write", throw=True)
	return profile_service.decide(name, decision, notes)
