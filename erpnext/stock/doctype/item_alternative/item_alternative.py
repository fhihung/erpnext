# Copyright (c) 2018, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt


import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint


class ItemAlternative(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		alternative_item_code: DF.Link | None
		alternative_item_name: DF.ReadOnly | None
		item_code: DF.Link | None
		item_name: DF.ReadOnly | None
		two_way: DF.Check
	# end: auto-generated types

	def validate(self):
		self.has_alternative_item()
		self.validate_alternative_item()
		self.validate_duplicate()

	def has_alternative_item(self):
		if self.item_code and not frappe.db.get_value("Item", self.item_code, "allow_alternative_item"):
			frappe.throw(_("Not allow to set alternative item for the item {0}").format(self.item_code))

	def validate_alternative_item(self):
		if self.item_code == self.alternative_item_code:
			frappe.throw(_("Alternative item must not be same as item code"))

		item_meta = frappe.get_meta("Item")
		fields = [
			"is_stock_item",
			"include_item_in_manufacturing",
			"has_serial_no",
			"has_batch_no",
			"allow_alternative_item",
		]
		item_data = frappe.db.get_value("Item", self.item_code, fields, as_dict=1)
		alternative_item_data = frappe.db.get_value("Item", self.alternative_item_code, fields, as_dict=1)

		for field in fields:
			if item_data.get(field) != alternative_item_data.get(field):
				raise_exception, alert = [1, False] if field == "is_stock_item" else [0, True]

				frappe.msgprint(
					_("The value of {0} differs between Items {1} and {2}").format(
						frappe.bold(item_meta.get_label(field)),
						frappe.bold(self.alternative_item_code),
						frappe.bold(self.item_code),
					),
					alert=alert,
					raise_exception=raise_exception,
					indicator="Orange",
				)

		alternate_item_check_msg = _("Allow Alternative Item must be checked on Item {}")

		if not item_data.allow_alternative_item:
			frappe.throw(alternate_item_check_msg.format(self.item_code))
		if self.two_way and not alternative_item_data.allow_alternative_item:
			frappe.throw(alternate_item_check_msg.format(self.alternative_item_code))

	def validate_duplicate(self):
		if frappe.db.get_value(
			"Item Alternative",
			{
				"item_code": self.item_code,
				"alternative_item_code": self.alternative_item_code,
				"name": ("!=", self.name),
			},
		):
			frappe.throw(_("Already record exists for the item {0}").format(self.item_code))

	def on_update(self):
		self.sync_substitute_tables()

	def on_trash(self):
		self.sync_substitute_tables(exclude_self=True)

	def sync_substitute_tables(self, exclude_self=False):
		items = {self.item_code, self.alternative_item_code}
		if before := self.get_doc_before_save():
			items |= {before.item_code, before.alternative_item_code}
		for item_code in filter(None, items):
			rebuild_substitute_table(item_code, exclude=self.name if exclude_self else None)


def get_substitutes(item_code, exclude=None):
	"""Items usable in place of item_code: its alternatives plus two-way pairs pointing at it."""
	not_excluded = ("!=", exclude or "")
	forward = frappe.get_all(
		"Item Alternative",
		filters={"item_code": item_code, "name": not_excluded},
		pluck="alternative_item_code",
		order_by="creation",
	)
	reverse = frappe.get_all(
		"Item Alternative",
		filters={"alternative_item_code": item_code, "two_way": 1, "name": not_excluded},
		pluck="item_code",
		order_by="creation",
	)
	return list(dict.fromkeys(forward + reverse))


def rebuild_substitute_table(item_code, exclude=None):
	"""Rewrite Item.hang_thay_the from Item Alternative, keeping existing notes."""
	if frappe.flags.substitute_sync_item == item_code or not frappe.get_meta("Item").has_field(
		"hang_thay_the"
	):
		# the Item being saved already holds the rows the user entered
		return

	wanted = get_substitutes(item_code, exclude)
	rows = frappe.get_all(
		"Item Substitute",
		filters={"parent": item_code, "parenttype": "Item", "parentfield": "hang_thay_the"},
		fields=["name", "alternative_item_code"],
		order_by="idx",
	)
	if [r.alternative_item_code for r in rows] == wanted:
		return

	have = {r.alternative_item_code: r.name for r in rows}
	for code, name in have.items():
		if code not in wanted:
			frappe.db.delete("Item Substitute", {"name": name})

	notes = frappe.flags.substitute_notes or {}
	for idx, code in enumerate(wanted, start=1):
		if code in have:
			frappe.db.set_value("Item Substitute", have[code], "idx", idx, update_modified=False)
			continue
		frappe.get_doc(
			{
				"doctype": "Item Substitute",
				"parent": item_code,
				"parenttype": "Item",
				"parentfield": "hang_thay_the",
				"idx": idx,
				"alternative_item_code": code,
				"alternative_item_name": frappe.db.get_value("Item", code, "item_name"),
				"ghi_chu": notes.get((item_code, code)),
			}
		).db_insert()

	# also bumps `modified`, so a form opened before this change must be reloaded before saving
	frappe.db.set_value("Item", item_code, "allow_alternative_item", 1)


def sync_from_item(doc, method=None):
	"""Item.hang_thay_the is edited on the Item form: mirror it into two-way Item Alternative records."""
	if not doc.meta.has_field("hang_thay_the") or frappe.flags.substitute_sync_item:
		return

	wanted = {}
	for row in doc.hang_thay_the:
		if row.alternative_item_code == doc.name:
			frappe.throw(_("Row {0}: an item cannot be its own substitute").format(row.idx))
		if row.alternative_item_code in wanted:
			frappe.throw(_("Row {0}: {1} is listed twice").format(row.idx, row.alternative_item_code))
		wanted[row.alternative_item_code] = row.ghi_chu

	current = set(get_substitutes(doc.name))
	pairs = frappe.get_all(
		"Item Alternative",
		or_filters={"item_code": doc.name, "alternative_item_code": doc.name},
		fields=["name", "item_code", "alternative_item_code", "two_way"],
	)
	if set(wanted) == current and all(p.two_way for p in pairs if p.item_code == doc.name):
		return

	frappe.flags.substitute_sync_item = doc.name
	frappe.flags.substitute_notes = {(code, doc.name): note for code, note in wanted.items()}
	try:
		if wanted and not doc.allow_alternative_item:
			doc.db_set("allow_alternative_item", 1)

		for p in pairs:
			other = p.alternative_item_code if p.item_code == doc.name else p.item_code
			if other not in wanted:
				frappe.delete_doc("Item Alternative", p.name, ignore_permissions=True)
			elif not p.two_way:
				frappe.db.set_value("Item", other, "allow_alternative_item", 1)
				alt = frappe.get_doc("Item Alternative", p.name)
				alt.two_way = 1
				alt.save(ignore_permissions=True)

		linked = {p.alternative_item_code if p.item_code == doc.name else p.item_code for p in pairs}
		for code in wanted:
			if code in linked:
				continue
			frappe.db.set_value("Item", code, "allow_alternative_item", 1)
			frappe.get_doc(
				{
					"doctype": "Item Alternative",
					"item_code": doc.name,
					"alternative_item_code": code,
					"two_way": 1,
				}
			).insert(ignore_permissions=True)
	finally:
		frappe.flags.substitute_sync_item = None
		frappe.flags.substitute_notes = None


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def get_alternative_items(doctype, txt, searchfield, start, page_len, filters):
	# every word typed must match the substitute's code or name; the name is returned for the dropdown
	values = {"item_code": filters.get("item_code")}
	conditions = []
	for i, word in enumerate((txt or "").split()):
		values[f"w{i}"] = f"%{word}%"
		conditions.append(f"(item.name like %(w{i})s or item.item_name like %(w{i})s)")
	match = " and ".join(conditions) or "1=1"

	# include_item: also offer the item itself (e.g. to switch a row back from a substitute)
	include_item = (
		f"(select item.name, item.item_name from `tabItem` item where item.name = %(item_code)s and {match}) union"
		if cint(filters.get("include_item"))
		else ""
	)

	return frappe.db.sql(
		f""" {include_item}
			(select item.name, item.item_name from `tabItem Alternative` alt
			join `tabItem` item on item.name = alt.alternative_item_code
			where alt.item_code = %(item_code)s and {match})
		union
			(select item.name, item.item_name from `tabItem Alternative` alt
			join `tabItem` item on item.name = alt.item_code
			where alt.alternative_item_code = %(item_code)s and alt.two_way = 1 and {match})
		order by name = %(item_code)s desc, name limit {cint(page_len)} offset {cint(start)}
		""",
		values,
	)
