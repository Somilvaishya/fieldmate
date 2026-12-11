"""The live map's reads. Every decision about who may see what is in `services.live_map`."""

import frappe

from fieldmate.services import live_map as live_map_service


@frappe.whitelist()
def reps(field_user: str | None = None, territory: str | None = None, date: str | None = None):
	return live_map_service.reps(field_user=field_user, territory=territory, date=date)


@frappe.whitelist()
def outlets(south, west, north, east, territory: str | None = None, beat: str | None = None,
            approval_status: str | None = None, channel: str | None = None,
            field_user: str | None = None, date: str | None = None):
	return live_map_service.outlets(south, west, north, east, territory=territory, beat=beat,
	                                approval_status=approval_status, channel=channel,
	                                field_user=field_user, date=date)


@frappe.whitelist()
def day(field_user: str, date: str | None = None):
	return live_map_service.day_of(field_user, date)


@frappe.whitelist()
def options():
	return live_map_service.filter_options()
