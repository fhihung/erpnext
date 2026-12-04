#!/usr/bin/env python3
"""Import Customers and Suppliers from DAICHU Excel into ERPNext.

Source sheets:
  - KHÁCH HÀNG -> Customer (+ Address)
  - NCC         -> Supplier (+ Address)

Run (from frappe-bench, inside Docker):
  ./env/bin/python apps/erpnext/scripts/import_customers_suppliers.py --dry-run \\
    --excel="/tmp/Danh sach NCC.KHACH HANG.xlsx"

  ./env/bin/python apps/erpnext/scripts/import_customers_suppliers.py \\
    --excel="/tmp/Danh sach NCC.KHACH HANG.xlsx"

Or via bench execute (module under erpnext.setup):
  bench --site hrms.localhost execute erpnext.setup.import_customers_suppliers.main \\
    --kwargs "{'dry_run': True, 'excel_path': '/tmp/Danh sach NCC.KHACH HANG.xlsx'}"
"""

from __future__ import annotations

import os
import re
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

import frappe

SITE = "hrms.localhost"

DEFAULT_EXCEL_PATHS = [
	"/Users/fhihung/Downloads/new_api/Danh sách NCC.KHACH HANG.xlsx",
	# NFC / NFD filename variants on macOS
	"/Users/fhihung/Downloads/new_api/Danh sách NCC.KHACH HANG.xlsx",
	"/tmp/Danh sach NCC.KHACH HANG.xlsx",
	str(Path(__file__).resolve().parent / "data" / "Danh sach NCC.KHACH HANG.xlsx"),
]

CUSTOMER_SHEET = "KHÁCH HÀNG"
SUPPLIER_SHEET = "NCC"
BATCH_SIZE = 50

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
REL_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"


# ---------------------------------------------------------------------------
# Excel helpers (stdlib only — no openpyxl)
# ---------------------------------------------------------------------------


def resolve_excel_path(excel_path: str | None = None) -> str:
	candidates = [excel_path] if excel_path else []
	candidates.extend(DEFAULT_EXCEL_PATHS)
	for path in candidates:
		if path and os.path.isfile(path):
			return path
	raise FileNotFoundError(
		"Excel file not found. Tried:\n  " + "\n  ".join(p for p in candidates if p)
	)


def _shared_strings(zf: zipfile.ZipFile) -> list[str]:
	if "xl/sharedStrings.xml" not in zf.namelist():
		return []
	root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
	strings = []
	for si in root.findall(".//m:si", NS):
		texts = [t.text or "" for t in si.findall(".//m:t", NS)]
		strings.append("".join(texts))
	return strings


def _sheet_targets(zf: zipfile.ZipFile) -> dict[str, str]:
	wb = ET.fromstring(zf.read("xl/workbook.xml"))
	rels = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
	rid_map = {r.get("Id"): r.get("Target") for r in rels}
	out = {}
	for sheet in wb.findall(".//m:sheet", NS):
		name = sheet.get("name")
		rid = sheet.get(f"{REL_NS}id")
		target = rid_map[rid]
		if not target.startswith("xl/"):
			target = "xl/" + target
		out[name] = target
	return out


def _cell_value(cell, shared: list[str]) -> str:
	t = cell.get("t")
	v = cell.find("m:v", NS)
	if v is None or v.text is None:
		return ""
	if t == "s":
		return shared[int(v.text)]
	return v.text


def _col_letters(ref: str) -> str:
	return "".join(ch for ch in ref if ch.isalpha())


def read_sheet_rows(excel_path: str, sheet_name: str) -> list[dict[str, str]]:
	"""Return list of row dicts keyed by header name (first row)."""
	with zipfile.ZipFile(excel_path) as zf:
		shared = _shared_strings(zf)
		targets = _sheet_targets(zf)
		if sheet_name not in targets:
			raise ValueError(f"Sheet not found: {sheet_name!r}. Available: {list(targets)}")

		ws = ET.fromstring(zf.read(targets[sheet_name]))
		xml_rows = ws.findall(".//m:sheetData/m:row", NS)
		if not xml_rows:
			return []

		def row_cells(row) -> dict[str, str]:
			cells = {}
			for c in row.findall("m:c", NS):
				ref = c.get("r", "")
				cells[_col_letters(ref)] = _cell_value(c, shared)
			return cells

		header_cells = row_cells(xml_rows[0])
		# Build ordered columns A, B, C, ...
		cols = sorted(header_cells.keys(), key=lambda x: (len(x), x))
		headers = []
		for col in cols:
			# Normalize multiline header whitespace
			h = re.sub(r"\s+", " ", (header_cells.get(col) or "").strip())
			headers.append((col, h))

		rows = []
		for xml_row in xml_rows[1:]:
			cells = row_cells(xml_row)
			row = {header: (cells.get(col) or "").strip() for col, header in headers}
			# Skip completely empty rows
			if any(row.values()):
				rows.append(row)
		return rows


# ---------------------------------------------------------------------------
# Defaults / address helpers
# ---------------------------------------------------------------------------


def pick_existing(doctype: str, preferred: list[str], filters: dict | None = None) -> str | None:
	for name in preferred:
		if frappe.db.exists(doctype, name):
			return name
	filters = filters or {}
	existing = frappe.get_all(doctype, filters=filters, pluck="name", limit=1)
	return existing[0] if existing else None


def resolve_defaults() -> dict:
	customer_group = pick_existing(
		"Customer Group",
		["Commercial"],
		{"is_group": 0},
	)
	territory = pick_existing("Territory", ["Vietnam"], {"is_group": 0})
	supplier_group = pick_existing(
		"Supplier Group",
		["Local", "Services"],
		{"is_group": 0},
	)
	country = pick_existing("Country", ["Vietnam"])

	missing = [
		label
		for label, val in [
			("Customer Group", customer_group),
			("Territory", territory),
			("Supplier Group", supplier_group),
			("Country", country),
		]
		if not val
	]
	if missing:
		raise SystemExit(f"Missing required masters: {', '.join(missing)}")

	print(
		f"Defaults: customer_group={customer_group}, territory={territory}, "
		f"supplier_group={supplier_group}, country={country}"
	)
	return {
		"customer_group": customer_group,
		"territory": territory,
		"supplier_group": supplier_group,
		"country": country,
	}


def guess_city(address: str) -> str:
	"""Best-effort city from a Vietnamese free-text address."""
	if not address:
		return "Not Provided"

	text = re.sub(r"\s+", " ", address).strip().rstrip(".")
	# Drop trailing country
	text = re.sub(r",?\s*Việt Nam\s*$", "", text, flags=re.IGNORECASE)
	text = re.sub(r",?\s*Vietnam\s*$", "", text, flags=re.IGNORECASE)

	# Prefer "Thành phố X" / "TP X" / "Tỉnh X"
	m = re.search(
		r"(?:Thành phố|TP\.?|Tỉnh)\s+([^,]+)$",
		text,
		flags=re.IGNORECASE,
	)
	if m:
		return m.group(1).strip() or "Not Provided"

	# Last comma segment
	parts = [p.strip() for p in text.split(",") if p.strip()]
	if parts:
		return parts[-1][:140]
	return "Not Provided"


def create_address(link_doctype: str, link_name: str, party_title: str, address: str, country: str):
	if not address:
		return None

	# Skip if an address already linked
	existing = frappe.get_all(
		"Address",
		filters=[
			["Dynamic Link", "link_doctype", "=", link_doctype],
			["Dynamic Link", "link_name", "=", link_name],
		],
		pluck="name",
		limit=1,
	)
	if existing:
		return existing[0]

	doc = frappe.get_doc(
		{
			"doctype": "Address",
			"address_title": party_title[:140],
			"address_type": "Billing",
			"address_line1": address[:140],
			"city": guess_city(address),
			"country": country,
			"is_primary_address": 1,
			"is_shipping_address": 1,
			"links": [{"link_doctype": link_doctype, "link_name": link_name}],
		}
	)
	doc.insert(ignore_permissions=True, ignore_mandatory=True)

	# Set primary address on party
	primary_field = (
		"customer_primary_address" if link_doctype == "Customer" else "supplier_primary_address"
	)
	frappe.db.set_value(link_doctype, link_name, primary_field, doc.name, update_modified=False)
	return doc.name


def create_contact(link_doctype: str, link_name: str, contact_name: str):
	if not contact_name:
		return None

	existing = frappe.get_all(
		"Contact",
		filters=[
			["Dynamic Link", "link_doctype", "=", link_doctype],
			["Dynamic Link", "link_name", "=", link_name],
		],
		pluck="name",
		limit=1,
	)
	if existing:
		return existing[0]

	parts = contact_name.split(None, 1)
	first = parts[0]
	last = parts[1] if len(parts) > 1 else ""

	doc = frappe.get_doc(
		{
			"doctype": "Contact",
			"first_name": first,
			"last_name": last,
			"is_primary_contact": 1,
			"links": [{"link_doctype": link_doctype, "link_name": link_name}],
		}
	)
	doc.insert(ignore_permissions=True, ignore_mandatory=True)
	return doc.name


# ---------------------------------------------------------------------------
# Import
# ---------------------------------------------------------------------------


def import_customers(rows: list[dict], defaults: dict, dry_run: bool = False) -> dict:
	stats = {"created": 0, "skipped": 0, "errors": 0, "addresses": 0}
	pending = 0

	for i, row in enumerate(rows, start=1):
		name = (row.get("Tên khách hàng") or "").strip()
		tax_id = (row.get("Mã số thuế") or "").strip()
		address = (row.get("Địa chỉ") or "").strip()
		contact = (row.get("Họ tên người liên hệ") or "").strip()

		if not name:
			print(f"  [KH {i}] SKIP empty name (tax_id={tax_id})")
			stats["skipped"] += 1
			continue

		if tax_id and frappe.db.exists("Customer", {"tax_id": tax_id}):
			existing = frappe.db.get_value("Customer", {"tax_id": tax_id}, "name")
			print(f"  [KH {i}] SKIP exists: {existing} (tax_id={tax_id})")
			stats["skipped"] += 1
			continue

		customer_name = name
		if frappe.db.exists("Customer", {"customer_name": name}) or frappe.db.exists(
			"Customer", name
		):
			if tax_id:
				customer_name = f"{name} ({tax_id})"
				if frappe.db.exists("Customer", {"tax_id": tax_id}) or frappe.db.exists(
					"Customer", customer_name
				):
					print(f"  [KH {i}] SKIP exists after rename: {customer_name}")
					stats["skipped"] += 1
					continue
				print(f"  [KH {i}] RENAME to avoid name clash: {customer_name}")
			else:
				print(f"  [KH {i}] SKIP exists: {name} (no tax_id to disambiguate)")
				stats["skipped"] += 1
				continue

		if dry_run:
			print(
				f"  [KH {i}] WOULD CREATE: {customer_name} | MST={tax_id} | "
				f"addr={'yes' if address else 'no'}"
			)
			stats["created"] += 1
			continue

		try:
			doc = frappe.get_doc(
				{
					"doctype": "Customer",
					"customer_name": customer_name,
					"customer_type": "Company",
					"customer_group": defaults["customer_group"],
					"territory": defaults["territory"],
					"tax_id": tax_id or None,
				}
			)
			doc.insert(ignore_permissions=True)
			stats["created"] += 1
			pending += 1

			if address:
				create_address("Customer", doc.name, name, address, defaults["country"])
				stats["addresses"] += 1
			if contact:
				create_contact("Customer", doc.name, contact)

			if pending >= BATCH_SIZE:
				frappe.db.commit()
				pending = 0
				print(f"  ... committed batch (customers so far: {stats['created']})")
		except Exception as e:
			frappe.db.rollback()
			pending = 0
			stats["errors"] += 1
			print(f"  [KH {i}] ERROR {name}: {e}")
			frappe.log_error(frappe.get_traceback(), f"Import Customer: {name}")

	if not dry_run and pending:
		frappe.db.commit()
	return stats


def import_suppliers(rows: list[dict], defaults: dict, dry_run: bool = False) -> dict:
	stats = {"created": 0, "skipped": 0, "errors": 0, "addresses": 0}
	pending = 0

	for i, row in enumerate(rows, start=1):
		name = (row.get("Tên nhà cung cấp") or "").strip()
		tax_id = (row.get("Mã số thuế") or "").strip()
		address = (row.get("Địa chỉ") or "").strip()
		contact = (row.get("Họ tên người liên hệ") or "").strip()

		if not name:
			print(f"  [NCC {i}] SKIP empty name (tax_id={tax_id})")
			stats["skipped"] += 1
			continue

		# Same tax_id => true duplicate, skip. Same name + different tax_id
		# (e.g. branches) => disambiguate with MST so naming-by-name still works.
		if tax_id and frappe.db.exists("Supplier", {"tax_id": tax_id}):
			existing = frappe.db.get_value("Supplier", {"tax_id": tax_id}, "name")
			print(f"  [NCC {i}] SKIP exists: {existing} (tax_id={tax_id})")
			stats["skipped"] += 1
			continue

		supplier_name = name
		if frappe.db.exists("Supplier", {"supplier_name": name}) or frappe.db.exists(
			"Supplier", name
		):
			if tax_id:
				supplier_name = f"{name} ({tax_id})"
				if frappe.db.exists("Supplier", {"tax_id": tax_id}) or frappe.db.exists(
					"Supplier", supplier_name
				):
					print(f"  [NCC {i}] SKIP exists after rename: {supplier_name}")
					stats["skipped"] += 1
					continue
				print(f"  [NCC {i}] RENAME to avoid name clash: {supplier_name}")
			else:
				print(f"  [NCC {i}] SKIP exists: {name} (no tax_id to disambiguate)")
				stats["skipped"] += 1
				continue

		if dry_run:
			print(
				f"  [NCC {i}] WOULD CREATE: {supplier_name} | MST={tax_id} | "
				f"addr={'yes' if address else 'no'}"
			)
			stats["created"] += 1
			continue

		try:
			doc = frappe.get_doc(
				{
					"doctype": "Supplier",
					"supplier_name": supplier_name,
					"supplier_type": "Company",
					"supplier_group": defaults["supplier_group"],
					"country": defaults["country"],
					"tax_id": tax_id or None,
				}
			)
			doc.insert(ignore_permissions=True)
			stats["created"] += 1
			pending += 1

			if address:
				create_address("Supplier", doc.name, name, address, defaults["country"])
				stats["addresses"] += 1
			if contact:
				create_contact("Supplier", doc.name, contact)

			if pending >= BATCH_SIZE:
				frappe.db.commit()
				pending = 0
				print(f"  ... committed batch (suppliers so far: {stats['created']})")
		except Exception as e:
			frappe.db.rollback()
			pending = 0
			stats["errors"] += 1
			print(f"  [NCC {i}] ERROR {name}: {e}")
			frappe.log_error(frappe.get_traceback(), f"Import Supplier: {name}")

	if not dry_run and pending:
		frappe.db.commit()
	return stats


def print_preview(label: str, rows: list[dict], name_key: str, limit: int = 5):
	print(f"\n=== {label}: {len(rows)} rows (preview {min(limit, len(rows))}) ===")
	for row in rows[:limit]:
		print(
			f"  MST={row.get('Mã số thuế', '')} | "
			f"{name_key}={row.get(name_key, '')[:60]} | "
			f"addr={(row.get('Địa chỉ') or '')[:40]}"
		)


def _bench_sites_path() -> str | None:
	"""Locate frappe-bench/sites relative to this file or CWD."""
	here = Path(__file__).resolve()
	# apps/erpnext/scripts/this.py -> frappe-bench/sites
	candidate = here.parents[3] / "sites"
	if candidate.is_dir():
		return str(candidate)
	cwd_sites = Path.cwd() / "sites"
	if cwd_sites.is_dir():
		return str(cwd_sites)
	return None


def ensure_connected(site: str = SITE):
	"""Connect if not already inside a bench request / execute context."""
	if getattr(getattr(frappe, "local", None), "site", None):
		return
	sites_path = _bench_sites_path()
	# Frappe log handlers join site name relative to CWD — must be inside sites/
	if sites_path:
		os.chdir(sites_path)
		frappe.init(site=site, sites_path=".")
	else:
		frappe.init(site=site)
	frappe.connect()


def main(dry_run: bool = False, excel_path: str | None = None):
	ensure_connected()
	frappe.set_user("Administrator")

	path = resolve_excel_path(excel_path)
	print(f"Excel: {path}")
	print(f"Mode: {'DRY RUN' if dry_run else 'IMPORT'}")

	defaults = resolve_defaults()

	customers = read_sheet_rows(path, CUSTOMER_SHEET)
	suppliers = read_sheet_rows(path, SUPPLIER_SHEET)

	print_preview("KHÁCH HÀNG", customers, "Tên khách hàng")
	print_preview("NCC", suppliers, "Tên nhà cung cấp")

	print("\n--- Importing Customers ---")
	kh_stats = import_customers(customers, defaults, dry_run=dry_run)

	print("\n--- Importing Suppliers ---")
	ncc_stats = import_suppliers(suppliers, defaults, dry_run=dry_run)

	print("\n========== SUMMARY ==========")
	print(f"Customers: created={kh_stats['created']} skipped={kh_stats['skipped']} "
		  f"errors={kh_stats['errors']} addresses={kh_stats['addresses']}")
	print(f"Suppliers: created={ncc_stats['created']} skipped={ncc_stats['skipped']} "
		  f"errors={ncc_stats['errors']} addresses={ncc_stats['addresses']}")
	if dry_run:
		print("(dry_run — no data written)")
	print("DONE")
	return {"customers": kh_stats, "suppliers": ncc_stats}


if __name__ == "__main__":
	import sys

	dry = "--dry-run" in sys.argv
	path_arg = None
	for arg in sys.argv[1:]:
		if arg.startswith("--excel="):
			path_arg = arg.split("=", 1)[1]
	main(dry_run=dry, excel_path=path_arg)
