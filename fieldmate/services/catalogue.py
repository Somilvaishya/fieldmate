"""What a rep sees when the order screen opens at a shop.

Two reads, and between them they are the whole screen: the list of things this shop may be sold,
and what this shop ordered last time. Nothing here writes anything and nothing here commits the
company to anything. A FieldMate Order taken at a retail outlet is a secondary sale, terminal in
our books, routed to the distributor's queue and posting nothing (ADR-023) - so this module reads
prices and masters and stops there.

Three constraints shape every line of it.

**An item with no price is not an item priced at zero.** A Currency column is NOT NULL DEFAULT 0,
`flt(None)` is `0.0`, and every convenience in the framework wants to collapse the two. A rate of
0.00 on this screen lets a rep book a pallet of soap for nothing, and nobody finds out until the
distributor reads his own invoice weeks later. So an unpriced item comes back with `rate: None`
and `unpriceable: True`, loudly enough that the screen can grey it out rather than sell it.

**The screen asks for hundreds of SKUs on a 2G uplink.** Every price, every conversion factor and
every item name for the whole catalogue arrives in one call to `compat.get_item_details`. A loop
calling `get_item_price` per row would be correct and unusable - a rep watching a spinner in a
market closes the app and writes the order in a notebook.

**Scoping is the security boundary.** Reads go through `frappe.get_list(user=...)`, never
`frappe.get_all`, which forces `ignore_permissions=True` and would hand every rep the catalogue,
the prices and the order history of every shop on the site.
"""

from __future__ import annotations

import math

import frappe
from frappe.utils import cint, flt, getdate, today

from fieldmate import compat
from fieldmate.services import credit as credit_service
from fieldmate.services import pricing, scope
from fieldmate.services import season as season_service
from fieldmate.services import settings as settings_service
from fieldmate.services import tax as tax_service

# --------------------------------------------------------------------------------------
# the sellable list
# --------------------------------------------------------------------------------------


def for_outlet(outlet, field_user: str | None = None, price_list: str | None = None,
                party_type: str | None = None) -> dict:
	"""Everything this shop may be sold today, priced, in one payload.

	`price_list` is for our own callers - the order estimate re-prices against the list the
	order was written on. It is never taken from a device: a phone that could name its own
	price list could quote the cart off whichever one is cheapest.
	"""
	doc = readable_party(outlet, party_type)
	on = getdate(today())
	company = resolve_company(field_user)
	channel = credit_service.billing_party(doc, field_user, party_type)
	party = channel["party"]
	# The channel first, then the list, because **a booking is priced from its season's list**
	# and that answer only exists once the channel has been resolved. `cart_for` has done this
	# since step 2; this function and `prices_for` were left reading the party's own list, so
	# during a season the rep browsed and quoted at one set of rates while the server booked the
	# order at another - 8.20 on the screen against 7.38 in the order, on every line. The phone
	# computes its totals from what is here, so the figure read out at the counter was the wrong
	# one and `totals_match` went to zero on every booking.
	#
	# A caller that named a list still wins: the order estimate re-prices against the list the
	# order was actually written on.
	price_list = price_list or channel.get("price_list") or resolve_price_list(doc, field_user)

	# Imported here, not at the top: `order` reaches this module through `scheme_compile`, so a
	# module-level import the other way would close the circle.
	from fieldmate.services import order as order_service

	we_bill = settings_service.is_primary(channel["kind"])

	catalogues = matching_masters("FieldMate Product Catalogue", doc, on)
	rows = catalogue_rows(catalogues)
	units_by_catalogue = catalogue_units(catalogues)
	must_sell = must_sell_rows(matching_masters("FieldMate Must Sell List", doc, on))

	# One call, whatever the length of the list. This is the line the whole module is built
	# around; see the note at the top about what a per-item read costs a rep in a market.
	details = {
		row["item_code"]: row
		for row in compat.get_item_details(
			list(rows), price_list=price_list, company=company, customer=party
		)
	}

	# The rate per item, not the tax amount. The phone computes the amount itself as quantities
	# change - it has the same `round_half_up_div` the server uses - so what travels is one
	# number per item rather than a figure that goes stale on the next tap.
	tax_rates = tax_service.rates_for(
		list(details), company=company, party=party,
		net_rates={code: d["price_list_rate"] for code, d in details.items()},
		item_groups={code: d["item_group"] for code, d in details.items()},
	)

	items = []
	for item_code, (row, catalogue) in rows.items():
		detail = details.get(item_code)
		if not detail or detail["disabled"]:
			# A catalogue naming an item that has since been deleted or disabled is a master
			# nobody tidied, not something to put in front of a shopkeeper.
			continue
		items.append(item_payload(item_code, row, catalogue, detail, must_sell.get(item_code),
		                          tax_bps=tax_rates.get(item_code, 0),
		                          allowed_uoms=units_by_catalogue.get(catalogue)))

	items.sort(key=lambda row: (row["sort_order"], row["item_name"] or row["item_code"]))

	return {
		"outlet": doc.name,
		"outlet_name": doc.outlet_name,
		"as_of": str(on),
		"price_list": price_list,
		"currency": next((i["currency"] for i in items if i["currency"]), None),
		"company": company,
		"billing_party": party,
		# What kind of sale this cart is, and - for a booking - the season it books into. Drawn
		# off the channel rather than guessed from the price list: a season's list is an ordinary
		# Price List, and nothing in its name says the order carries an advance, a delivery
		# window and a change cutoff. `None` here is the ordinary order, which is most of them.
		"order_kind": channel["kind"],
		# Which of our own branches may make this sale, and which one usually does.
		#
		# Only for a party we bill. A retailer order is the distributor's sale and posts nothing,
		# so no branch of ours is involved in it at all. An empty list is how the phone knows not
		# to ask - a site with no Locations has no question to put to a rep.
		#
		# Carried in the catalogue payload rather than fetched when the review screen opens,
		# because a rep books primary orders in a godown with one bar of signal and this has to be
		# on the handset before they get there.
		"locations": order_service.locations_for() if we_bill else [],
		"location": order_service.default_location_for(party) if we_bill else None,
		"season": season_service.describe(channel.get("season")),
		"catalogues": [c.name for c in catalogues],
		"item_count": len(items),
		# Counted rather than left to the screen, because this is the number a manager should be
		# asked about: a catalogue of 400 lines with 90 of them unpriceable is a pricing job
		# nobody has done, and it is invisible unless somebody says it out loud.
		"unpriceable_count": sum(1 for i in items if i["unpriceable"]),
		"items": items,
	}


def item_payload(item_code: str, row, catalogue: str, detail: dict, must_sell,
                 tax_bps: int = 0, allowed_uoms: list | None = None) -> dict:
	"""One catalogue line as the phone receives it."""
	order_uom, conversion_factor, fell_back = order_unit(row, detail, allowed_uoms)
	units = order_units(detail, allowed_uoms)
	rate = detail["price_list_rate"]

	return {
		"item_code": item_code,
		"item_name": detail["item_name"] or row.item_name,
		"item_group": detail["item_group"],
		"brand": detail["brand"],
		# The pack shot, as the path ERPNext stores - the phone is served from the same origin,
		# so a relative `/files/...` resolves without this having to know the site's host. None
		# where the item carries no image, which is most items on most sites: the screen draws
		# the item's initials instead rather than a broken frame.
		#
		# Not precached. A pack shot is worth a round trip when there is a signal and worth
		# nothing in a basement, so offline the initials stand in.
		"image": detail.get("image") or None,

		"stock_uom": detail["stock_uom"],
		"sales_uom": detail["sales_uom"],
		# What the rep types a number against. Usually the sales UOM, overridden where the
		# catalogue insists on cases, and forced back to the base unit when the item carries no
		# conversion for it - see order_unit for why that is the safe way to fail.
		"order_uom": order_uom,
		"conversion_factor": conversion_factor,
		"order_uom_fallback": fell_back,
		# Every unit this item may be booked in, with what one of them is worth in base units,
		# so the phone can offer the choice and do its own arithmetic **offline**. A rep in a
		# market cannot ask the server what a case is when they switch the dropdown.
		#
		# Sorted smallest first, so the base unit leads and the dropdown reads from singles
		# upwards the way a shopkeeper talks about it.
		# No per-unit rate here on purpose: the phone holds `rate` per base unit and the factor,
		# and two places holding the same number is two places that can disagree.
		"order_uoms": [
			{"uom": uom, "conversion_factor": factor}
			for uom, factor in sorted(units.items(), key=lambda pair: pair[1])
		],

		# Per base unit, which is the unit every other number here agrees with, and the unit the
		# scheme engine measures in. None means nobody has priced it - never 0.00.
		"rate": rate,
		"order_uom_rate": None if rate is None else flt(rate * conversion_factor, 2),
		"currency": detail["currency"],
		"mrp": detail["mrp"],
		"unpriceable": rate is None,
		# A price list that quotes above the printed price on the pack. Flagged on the catalogue
		# screen so a rep sees it before building a cart, and refused at the order. Both figures
		# are per stock UOM - see `pricing.is_above_mrp` for why `order_uom_rate` is not the one
		# to compare.
		"above_mrp": pricing.is_above_mrp(rate, detail["mrp"]),

		# The distributor's tax rate on this item, in basis points - 1800 is 18%. Zero means no
		# tax template covers it, which is most items on most ERPNext sites. The phone applies it
		# to the line's share of the net; `services/tax` holds the rule and the reason.
		"tax_bps": int(tax_bps or 0),

		"is_focus": bool(cint(row.is_focus)),
		"is_must_sell": bool(must_sell),
		"must_sell_min_qty": (flt(must_sell.min_qty) or None) if must_sell else None,
		# A Float column is NOT NULL DEFAULT 0, so zero here is a limit nobody typed rather than
		# a limit of nothing. None says "no limit", which is what the screen has to show.
		"min_order_qty": flt(row.min_order_qty) or None,
		"max_order_qty": flt(row.max_order_qty) or None,

		"catalogue": catalogue,
		"sort_order": cint(row.sort_order),
		"notes": row.notes or None,
	}


def order_unit(row, detail: dict, allowed: list | None = None) -> tuple[str, float, bool]:
	"""The unit the rep books in by default, and how many base units one of them is.

	A catalogue may ask for orders in cases while the price list quotes pieces, which is ordinary
	and fine as long as the item carries the conversion. Where it does not, we drop back to the
	base unit rather than guess at one: booking "2 Case" against a per-piece rate would bill a
	twelfth of what was sold, and unlike a missing price it would look entirely normal on the
	screen. Ordering in pieces is an inconvenience; a case sold at a piece price is a loss.
	"""
	units = order_units(detail, allowed)
	base = detail["stock_uom"]
	wanted = row.uom or detail["sales_uom"] or base

	factor = units.get(wanted)
	if factor:
		return wanted, factor, False

	# Either the item carries no conversion for the unit asked for, or the catalogue has narrowed
	# the choice and the default is no longer one of them. Same safe failure either way: the
	# smallest unit on offer.
	#
	# **Not the base unit.** A catalogue narrowed to cases does not offer pieces, so falling back
	# to the base unit put a unit in `order_uom` that was not in `order_uoms` - the phone would
	# pre-select something absent from its own dropdown, and the quantity the rep typed would be
	# counted against a conversion nobody offered. Caught by a test, not by reasoning.
	fallback, fallback_factor = min(units.items(), key=lambda pair: pair[1])
	return fallback, fallback_factor, wanted != fallback


def order_units(detail: dict, allowed: list | None = None) -> dict:
	"""Every unit this item may be booked in, mapped to its conversion into base units.

	The set comes from the **item master** - its stock UOM, plus whatever is on its UOM
	Conversion table - and not from a list kept beside it. A unit the item cannot convert is a
	unit nothing can safely price, so offering it would be offering a mistake; `cart_for` refuses
	one for the same reason.

	`allowed` narrows that, from the catalogue's own Units. A catalogue that names units this
	particular item cannot convert would leave the rep with nothing to type a number against, so
	the base unit survives a narrowing that empties the list - the rep orders in pieces, which is
	an inconvenience, rather than being unable to order at all.
	"""
	base = detail["stock_uom"]
	units = {base: 1.0}
	for uom, factor in (detail.get("uom_conversions") or {}).items():
		if uom != base and flt(factor):
			units[uom] = flt(factor)

	if not allowed:
		return units

	narrowed = {uom: factor for uom, factor in units.items() if uom in set(allowed)}
	return narrowed or {base: 1.0}


def catalogue_units(catalogues: list) -> dict:
	"""Per catalogue, the units it will take orders in. An empty list means no narrowing.

	Read off the catalogue header. It is **not** per item, because a Table MultiSelect inside a
	child table is accepted by Frappe and then stores nothing at all - checked against a real
	save, twice, and the grandchild table comes back empty with no error. A per-item version
	through that shape would have looked right in the form and lost every tick.
	"""
	return {
		catalogue.name: [row.uom for row in (catalogue.get("uoms") or []) if row.uom]
		for catalogue in catalogues
	}


# --------------------------------------------------------------------------------------
# the repeat order
# --------------------------------------------------------------------------------------


def last_order_for(outlet, field_user: str | None = None) -> dict:
	"""The previous order at this shop, keyed by item code, for the repeat-order prefill.

	DESIGN.md asks for a repeat order in two taps rather than forty, and this is the half of it
	the server owes: the quantities the phone drops straight into the cart.

	Every item that appeared on that order carries `has_order_history: True`, **including the
	ones ordered at zero**. A Float cannot tell a SKU this shop has never stocked from one the
	shopkeeper looked at last month and waved away, and those are opposite instructions to a
	rep: the first is a line to pitch, the second is a line to stop pitching. An item absent
	from this map has no history at all.

	What comes back is what *this rep* booked here. A FieldMate Field Rep reads FieldMate Order
	only as its owner, so `get_list` returns a colleague's order to nobody - a relief rep
	covering the route sees an empty prefill rather than somebody else's.
	"""
	doc = readable_outlet(outlet)
	user = frappe.session.user

	orders = frappe.get_list(
		"FieldMate Order",
		filters={"outlet": doc.name, "docstatus": 1},
		fields=["name", "order_date"],
		order_by="order_date desc, creation desc",
		limit_page_length=1,
		ignore_permissions=False,
		user=user,
	)

	payload = {
		"outlet": doc.name,
		"order": None,
		"order_date": None,
		"has_order_history": False,
		"items": {},
	}
	if not orders:
		return payload

	order = orders[0]
	payload["order"] = order.name
	payload["order_date"] = str(order.order_date) if order.order_date else None
	payload["has_order_history"] = True

	# A child table carries no permissions of its own; the parent was just proved readable above,
	# which is the check that matters.
	lines = frappe.get_all(
		"FieldMate Order Item",
		filters={"parent": order.name, "parenttype": "FieldMate Order"},
		fields=["item_code", "item_name", "qty", "qty_display", "display_uom",
		        "conversion_factor", "is_free_item"],
		order_by="idx asc",
	)

	merged = {}
	for line in lines:
		if cint(line.is_free_item):
			# Free goods were granted by a scheme, not asked for. Prefilling them would have the
			# rep re-ordering what the last scheme gave away, and paying for it this time.
			continue

		factor = flt(line.conversion_factor) or 1.0
		base_qty = flt(line.qty) or flt(line.qty_display) * factor

		entry = merged.get(line.item_code)
		if entry is None:
			merged[line.item_code] = {
				"item_name": line.item_name,
				"last_ordered_uom": line.display_uom,
				"last_ordered_on": payload["order_date"],
				"has_order_history": True,
				"_factor": factor,
				"_base_qty": base_qty,
			}
			continue

		# A rep can add the same SKU twice, and the two rows need not share a unit. Summing in
		# base units and restating in the first row's unit is the only arithmetic that survives
		# a cart holding both "1 Case" and "6 Nos" of the same soap.
		entry["_base_qty"] = entry["_base_qty"] + base_qty

	for item_code, entry in merged.items():
		factor = entry.pop("_factor")
		base_qty = entry.pop("_base_qty")
		entry["last_ordered_qty"] = flt(base_qty / factor, 3)
		entry["last_ordered_base_qty"] = flt(base_qty, 3)
		payload["items"][item_code] = entry

	return payload


# --------------------------------------------------------------------------------------
# re-pricing a cart that already exists
# --------------------------------------------------------------------------------------


def prices_for(outlet, lines, field_user: str | None = None,
               party_type: str | None = None) -> dict:
	"""Fresh rates for a cart the rep already built, and nothing else.

	The phone holds prices from whenever it last synced, which may have been yesterday morning in
	a different market, and this is the narrow call for re-pricing a cart without fetching the
	whole catalogue again.

	**No screen calls it yet.** `api.cataloguePrices` is wired into the client and nothing invokes
	it; the phone re-fetches the catalogue through `for_outlet` instead, and checks a total through
	`order.estimate`. Said here rather than left to be discovered, because an endpoint nobody
	calls is an endpoint whose bugs nobody finds - this one was quoting the party's own list to a
	season booking and reading a Customer as an Outlet, and neither showed up in the field because
	nothing asked it anything.

	Each line is `{"item_code": ..., "qty": ...}` with the quantity in **base units**, because
	that is what a quantity break on Item Price is measured in and the phone already holds the
	conversion factor from `for_outlet`. A bare item code is accepted too.

	Only items this shop's own catalogue holds are priced. An endpoint that priced anything on
	the site would be a way to read the whole price book one item at a time from a phone.
	"""
	doc = readable_party(outlet, party_type)
	on = getdate(today())
	company = resolve_company(field_user)
	# `party_type` as well, which was missing: without it a Customer is read as an Outlet, which
	# is the same defect `_from_outlet` had and the same cost - the wrong party, and so the wrong
	# list and the wrong tax, on the one call the phone makes before a rep speaks.
	channel = credit_service.billing_party(doc, field_user, party_type)
	party = channel["party"]
	# Same rule as `for_outlet` and `cart_for`: a booking is quoted from its season's list.
	price_list = channel.get("price_list") or resolve_price_list(doc, field_user)

	wanted = {}
	for line in lines or []:
		if isinstance(line, str):
			wanted.setdefault(line, 0.0)
			continue
		code = line.get("item_code") or line.get("item")
		if code:
			wanted[code] = flt(wanted.get(code)) + flt(line.get("qty"))

	catalogues = matching_masters("FieldMate Product Catalogue", doc, on)
	sellable = catalogue_rows(catalogues)
	units_by_catalogue = catalogue_units(catalogues)
	off_catalogue = sorted(code for code in wanted if code not in sellable)
	codes = [code for code in wanted if code in sellable]

	details = {
		row["item_code"]: row
		for row in compat.get_item_details(
			codes,
			price_list=price_list,
			company=company,
			customer=party,
			quantities={code: qty for code, qty in wanted.items() if qty},
		)
	}

	priced = {}
	for code in codes:
		detail = details.get(code)
		if not detail:
			continue
		row, catalogue = sellable[code]
		# The same narrowing `for_outlet` applies, or this would answer a different default unit
		# than the screen the rep is looking at.
		order_uom, conversion_factor, _ = order_unit(
			row, detail, units_by_catalogue.get(catalogue))
		rate = detail["price_list_rate"]
		priced[code] = {
			"rate": rate,
			"order_uom": order_uom,
			"conversion_factor": conversion_factor,
			"order_uom_rate": None if rate is None else flt(rate * conversion_factor, 2),
			"currency": detail["currency"],
			"mrp": detail["mrp"],
			"unpriceable": rate is None,
			# Per stock UOM on both sides, never `order_uom_rate` - see `pricing.is_above_mrp`.
			"above_mrp": pricing.is_above_mrp(rate, detail["mrp"]),
		}

	return {
		"outlet": doc.name,
		"as_of": str(on),
		"price_list": price_list,
		"currency": next((p["currency"] for p in priced.values() if p["currency"]), None),
		"items": priced,
		"unpriceable": sorted(code for code, p in priced.items() if p["unpriceable"]),
		"above_mrp": sorted(code for code, p in priced.items() if p["above_mrp"]),
		# Named rather than dropped in silence. A cart holding a line this shop may not be sold
		# is a bug somewhere upstream, and the rep is the last person who should discover it.
		"not_in_catalogue": off_catalogue,
	}


def cart_for(outlet, lines, field_user: str | None = None, price_list: str | None = None,
             party_type: str | None = None, on=None) -> dict:
	"""A rep's cart restated as the scheme engine's input: base units and integer paise.

	The engine is a pure function and reads no price, no UOM and no clock (ADR-021), so this is
	where a cart of "2 Case of SE-1000" becomes `{"item": "SE-1000", "qty": 24,
	"rate_paise": 12200}`. The rates are the server's own, not the phone's - the phone's figure
	is kept beside the order as what the rep said out loud, and checked, never trusted.

	An item nobody has priced stops the whole cart. There is no safe number to put in its place:
	zero books it free and a guess is a guess, and either way the rep has already read a total
	to a shopkeeper. Throwing here is the only outcome that ends with somebody fixing the price.
	"""
	doc = readable_party(outlet, party_type)
	company = resolve_company(field_user)
	channel = credit_service.billing_party(doc, field_user, party_type, on=on)
	# A booking is priced from its season's list, and that answer is already in `channel` - it
	# has to be, because the list has to be settled before a single line is priced. A caller that
	# named a list still wins: `order.price` passes the one a submitted booking was locked at.
	price_list = price_list or channel.get("price_list") or resolve_price_list(doc, field_user)
	party = channel["party"]

	wanted = {}
	for line in lines or []:
		code = line.get("item_code") or line.get("item")
		if not code:
			continue
		entry = wanted.setdefault(code, {"qty": 0.0, "uom": line.get("uom")})
		entry["qty"] = entry["qty"] + flt(line.get("qty"))

	details = {
		row["item_code"]: row
		for row in compat.get_item_details(
			list(wanted), price_list=price_list, company=company, customer=party
		)
	}

	cart_lines = []
	unpriceable = []
	over_mrp = []
	unknown = []
	unconvertible = []
	for code, entry in wanted.items():
		detail = details.get(code)
		if not detail:
			unknown.append(code)
			continue

		uom = entry["uom"] or detail["sales_uom"] or detail["stock_uom"]
		factor = 1.0 if uom == detail["stock_uom"] else flt(detail["uom_conversions"].get(uom))
		if not factor:
			unconvertible.append(f"{code} ({uom})")
			continue

		rate = detail["price_list_rate"]
		if rate is None:
			unpriceable.append(code)
			continue

		# Collected here because this is where the base-unit rate and the item's MRP are both in
		# hand. Named rather than thrown, like `unpriceable`, and not carried on the line below:
		# those lines are the scheme engine's input and ADR-021 keeps that to units and paise.
		if pricing.is_above_mrp(rate, detail["mrp"]):
			over_mrp.append(code)

		cart_lines.append({
			"item": code,
			# The engine counts whole base units, so a fractional case is rounded once, here,
			# rather than drifting through every slab comparison downstream.
			"qty": int(flt(entry["qty"]) * factor + 0.5),
			"rate_paise": to_paise(rate),
		})

	if unknown:
		frappe.throw(
			frappe._("These items are not on file any more: {0}. Refresh the catalogue and try "
			         "again.").format(", ".join(sorted(unknown)))
		)
	if unconvertible:
		# There is no way to say how much stock a unit nobody has defined means. Stopping is the
		# smaller failure: billing a case at a piece price looks entirely normal on the screen.
		frappe.throw(
			frappe._("These items have no pack size set for the unit the order is in: {0}. Book "
			         "them in the base unit, or ask your manager to set the conversion.")
			.format(", ".join(sorted(unconvertible)))
		)
	# Named, not thrown. A rep with forty lines and one unpriced SKU should see the other
	# thirty-nine price up and be told which one is the problem - throwing kills the whole cart
	# and leaves them nothing to sell. Committing is where it has to be refused, because silently
	# dropping a line from an order the rep believes they booked is worse than either.
	return {
		"outlet": doc.name,
		"price_list": price_list,
		"company": company,
		# The party as a name, which is what every caller has always read, and the whole answer
		# beside it. `channel` carries the kind of sale and whether this company makes that kind
		# at all - `order.create` refuses on it, and reading `.get()` off the bare string was a
		# crash waiting for the first order whose company was not already set.
		"billing_party": party,
		"channel": channel,
		"unpriced_items": sorted(unpriceable),
		"above_mrp_items": sorted(over_mrp),
		# The rate per item, not the tax. What is taxable depends on the cart's discount, which
		# the scheme engine has not run yet - so `scheme_compile.evaluate_for` does the
		# arithmetic once it has a discount to apportion.
		"tax_rates": tax_service.rates_for(
			[l["item"] for l in cart_lines],
			company=company,
			party=party,
			net_rates={code: details[code]["price_list_rate"] for code in details},
			item_groups={code: details[code]["item_group"] for code in details},
		),
		"lines": cart_lines,
	}


def to_paise(rupees) -> int:
	"""The one float in the money path, and it runs here on the server (ADR-022).

	`floor(rupees * 100 + 0.5)` exactly as the specification writes it, so that the number the
	compiler turns into paise and the number a cart line turns into paise are the same
	arithmetic. The evaluator on either side of the wire is handed paise and never calls this.
	"""
	return math.floor(flt(rupees) * 100 + 0.5)


# --------------------------------------------------------------------------------------
# masters, scope and the shop itself
# --------------------------------------------------------------------------------------


def readable_party(party, party_type: str | None = None, user: str | None = None):
	"""The party this order is for, shaped so that everything downstream can read it.

	A primary order is on a Customer; a retailer order is on a FieldMate Outlet. Rather than
	teaching `scope`, `pricing`, `matching_masters` and the catalogue readers about two kinds of
	party, a Customer is presented here in the shape they already understand - a name, a
	territory, a price list, and the two fields it genuinely does not have.

	**Blank channel and blank outlet class are the whole scoping rule.** `scope.applies_to_outlet`
	excludes a master that names a channel the party does not match, so a Customer matches only
	those catalogues that name no channel and no class - which reads exactly right: a catalogue
	scoped to General Trade is a shop catalogue, and a distributor is not a shop.

	`customer` is set to the party itself, so `channel.resolve` reads this as a sale we make
	rather than one the distributor makes, which is what a primary sale is.
	"""
	if (party_type or "Outlet") != "Customer":
		return readable_outlet(party, user)

	name = party if isinstance(party, str) else party.name
	from fieldmate.services import party as party_service

	# Reach before existence, for the reason `readable_outlet` gives (L10).
	party_service.assert_reachable(name, user)
	row = frappe.db.get_value(
		"Customer", name,
		["name", "customer_name", "territory", "default_price_list", "disabled"], as_dict=True)
	if not row:
		raise frappe.DoesNotExistError(frappe._("That party no longer exists."))
	if row.disabled:
		frappe.throw(frappe._("{0} is disabled, so nothing can be ordered on them.")
		             .format(row.customer_name or name))

	return frappe._dict(
		doctype="Customer",
		name=row.name,
		outlet_name=row.customer_name or row.name,
		territory=row.territory,
		# Not "unset" but "does not exist for this kind of party" - see the scoping note above.
		channel=None,
		outlet_class=None,
		# What we bill them from. `pricing.price_list_for` reads this first, which is right: a
		# party's own list is the most specific thing anybody has said about what they pay.
		price_list=row.default_price_list,
		# Itself. A scheme scope row naming a distributor means "shops under this party" on a
		# retailer order and "this party" on a primary one, and the two cannot be confused
		# because `applies_to` has already decided which kind of scheme is being asked about.
		distributor=row.name,
		customer=row.name,
		# A beat is a walking route between shops, which a party we bill is not on. Named rather
		# than left missing, so `scope_row_matches` reads a blank instead of raising.
		primary_beat=None,
	)


def readable_outlet(outlet, user: str | None = None):
	"""The shop, but only if the signed-in login may see it.

	`frappe.get_doc` applies no user permission of its own, so a service that took a name and
	loaded it would let any device read any shop on the site by guessing a number out of a
	naming series. The permitted list is asked first, by the session user rather than by
	anything the caller passed, because permission is a property of who is signed in and not of
	an argument a caller is free to choose.
	"""
	user = user or frappe.session.user
	name = outlet if isinstance(outlet, str) else outlet.name

	permitted = frappe.get_list(
		"FieldMate Outlet",
		filters={"name": name},
		fields=["name"],
		limit_page_length=1,
		ignore_permissions=False,
		user=user,
	)
	if permitted:
		return frappe.get_cached_doc("FieldMate Outlet", name)

	# Permission first, existence second (Phase 10 L10). The other way round, "no longer exists"
	# for a gap in the series and "not in your territory" for a real shop told a rep which names
	# were shops - and, walking the series, how many the company has. A rep is told the same thing
	# either way; somebody who sees every shop is only ever refused one that is really gone.
	from fieldmate.services import field_user as field_user_service

	if field_user_service.rep_only(user) or frappe.db.exists("FieldMate Outlet", name):
		raise frappe.PermissionError(frappe._("This shop is not in your territory."))
	raise frappe.DoesNotExistError(frappe._("That shop no longer exists."))


def matching_masters(doctype: str, outlet_doc, on) -> list:
	"""The live, in-scope masters of one kind for this shop, narrowest first.

	Read with `get_all` on purpose: these are company masters that every FieldMate role holds
	read on, and what decides whether one reaches this shop is not the reader's permissions but
	`services.scope` - the territory tree, the channel and the class, with blank meaning
	everywhere. The outlet itself was permission-checked on the way in.
	"""
	names = frappe.get_all(doctype, filters={"is_active": 1}, pluck="name")

	matched = []
	for name in names:
		doc = frappe.get_cached_doc(doctype, name)
		if not scope.is_effective_on(doc, on):
			continue
		if not scope.applies_to_outlet(doc, outlet_doc):
			continue
		matched.append(doc)

	matched.sort(key=lambda doc: (-specificity(doc), doc.name))
	return matched


def specificity(scoped) -> int:
	"""How narrowly a master was written, so the narrower one wins where two cover a shop.

	A national catalogue and a regional one both reaching the same shop is the ordinary case,
	not a mistake: the regional one is the exception somebody wrote on purpose, so it takes the
	line. A territory that is only the root counts for nothing here, for the reason
	`scope.narrows_territory` sets out - it is what Frappe fills in when nobody chose.
	"""
	return sum((
		1 if scope.narrows_territory(scoped.get("territory")) else 0,
		1 if scoped.get("channel") else 0,
		1 if scoped.get("outlet_class") else 0,
	))


def catalogue_rows(catalogues: list) -> dict:
	"""Every sellable item across the matching catalogues, mapped to its row and its catalogue.

	Unioned rather than picked from one list, because a shop is usually served by a national
	range plus whatever its region added. Where the same item is in both, the narrower
	catalogue's row wins - `matching_masters` has already put it first - so a region that made
	an item a focus SKU or raised its minimum order is the one that decides.
	"""
	rows = {}
	for catalogue in catalogues:
		for row in catalogue.items or []:
			if row.item_code and row.item_code not in rows:
				rows[row.item_code] = (row, catalogue.name)
	return rows


def must_sell_rows(lists: list) -> dict:
	"""The items this shop is expected to keep in stock, from the narrowest list naming each."""
	rows = {}
	for must_sell in lists:
		for row in must_sell.items or []:
			if row.item_code and row.item_code not in rows:
				rows[row.item_code] = row
	return rows


def resolve_price_list(outlet_doc, field_user: str | None = None) -> str | None:
	"""Which list this shop is quoted from.

	The chain itself is `pricing.price_list_for`, which is also what `channel.resolve` reads, so
	the catalogue, the cart and the channel answer cannot drift apart. The name is kept because
	it is what every caller in this module and the scheme compiler already say.
	"""
	return pricing.price_list_for(outlet_doc, field_user)


def resolve_company(field_user: str | None = None) -> str | None:
	"""Whose books the prices are read against. Same rule, and the same reason, as credit."""
	if field_user:
		company = frappe.db.get_value("FieldMate Field User", field_user, "company")
		if company:
			return company
	return settings_service.value("default_company")
