#!/usr/bin/env python3
"""Replace DAICHU company Chart of Accounts with Vietnam Circular 99/2025."""

import frappe

COMPANIES = [
	"CONG TY CO PHAN DAICHU VIET NAM",
	"CONG TY CO PHAN DAICHU VIET NAM (Demo)",
]
CHART = "Vietnam - Thông tư 99/2025"

ACCOUNT_LINK_FIELDS = [
	"default_bank_account",
	"default_cash_account",
	"default_receivable_account",
	"default_payable_account",
	"default_expense_account",
	"default_income_account",
	"default_payroll_payable_account",
	"default_employee_advance_account",
	"default_inventory_account",
	"stock_adjustment_account",
	"stock_received_but_not_billed",
	"expenses_included_in_valuation",
	"round_off_account",
	"write_off_account",
	"exchange_gain_loss_account",
	"disposal_account",
	"accumulated_depreciation_account",
	"depreciation_expense_account",
	"capital_work_in_progress_account",
	"asset_received_but_not_billed",
	"default_deferred_revenue_account",
	"default_deferred_expense_account",
	"default_discount_account",
	"default_advance_received_account",
	"default_advance_paid_account",
]


def force_delete_docs(doctype, company):
	names = frappe.get_all(doctype, filters={"company": company}, pluck="name")
	print(f"  {doctype}: {len(names)}")
	for name in names:
		try:
			doc = frappe.get_doc(doctype, name)
			if hasattr(doc, "docstatus") and doc.docstatus == 1:
				try:
					doc.cancel()
				except Exception as e:
					print(f"    cancel fail {doctype} {name}: {e}")
					frappe.db.set_value(doctype, name, "docstatus", 2)
			frappe.delete_doc(doctype, name, force=1, ignore_permissions=True)
		except Exception as e:
			print(f"    delete fail {doctype} {name}: {e}")
			frappe.db.sql(f"DELETE FROM `tab{doctype}` WHERE name=%s", name)


def wipe_company_transactions(company):
	print(f"\n=== Wipe transactions: {company} ===")
	doctypes = [
		"Payment Entry",
		"Sales Invoice",
		"Purchase Invoice",
		"Journal Entry",
		"Stock Entry",
		"Delivery Note",
		"Purchase Receipt",
		"Sales Order",
		"Purchase Order",
		"POS Invoice",
		"Asset",
		"Period Closing Voucher",
		"Process Deferred Accounting",
	]
	for dt in doctypes:
		if frappe.db.exists("DocType", dt):
			force_delete_docs(dt, company)

	for table in ("GL Entry", "Payment Ledger Entry", "Stock Ledger Entry"):
		if frappe.db.table_exists(f"tab{table}"):
			n = frappe.db.sql(
				f"SELECT COUNT(*) FROM `tab{table}` WHERE company=%s", company
			)[0][0]
			print(f"  raw delete {table}: {n}")
			frappe.db.sql(f"DELETE FROM `tab{table}` WHERE company=%s", company)

	for table in (
		"Party Account",
		"Mode of Payment Account",
		"Tax Withholding Account",
	):
		if frappe.db.table_exists(f"tab{table}"):
			frappe.db.sql(f"DELETE FROM `tab{table}` WHERE company=%s", company)

	if frappe.db.table_exists("tabBudget Account"):
		frappe.db.sql(
			"""DELETE ba FROM `tabBudget Account` ba
			   INNER JOIN `tabBudget` b ON ba.parent=b.name
			   WHERE b.company=%s""",
			company,
		)

	frappe.db.commit()


def clear_company_account_links(company):
	print(f"\n=== Clear account links: {company} ===")
	meta = frappe.get_meta("Company")
	for field in ACCOUNT_LINK_FIELDS:
		if meta.has_field(field):
			frappe.db.set_value("Company", company, field, None, update_modified=False)
	frappe.db.commit()


def delete_accounts(company):
	print(f"\n=== Delete accounts: {company} ===")
	frappe.local.flags.ignore_update_nsm = True
	while True:
		leaves = frappe.db.sql(
			"""
			SELECT name FROM `tabAccount`
			WHERE company=%s
			  AND name NOT IN (
				SELECT DISTINCT parent_account FROM `tabAccount`
				WHERE company=%s AND IFNULL(parent_account,'') != ''
			  )
			""",
			(company, company),
			as_dict=True,
		)
		if not leaves:
			break
		print(f"  deleting {len(leaves)} leaf/root batch")
		for row in leaves:
			frappe.db.sql("DELETE FROM `tabAccount` WHERE name=%s", row.name)
		frappe.db.commit()
	remaining = frappe.db.count("Account", {"company": company})
	print(f"  remaining accounts: {remaining}")
	frappe.local.flags.ignore_update_nsm = False
	frappe.db.commit()


def load_tt99_tree():
	import json
	import os

	path = os.path.abspath(
		os.path.join(
			os.path.dirname(__file__),
			"..",
			"erpnext",
			"accounts",
			"doctype",
			"account",
			"chart_of_accounts",
			"verified",
			"vn_thong_tu_99_chart_of_accounts.json",
		)
	)
	with open(path) as f:
		data = json.load(f)
	if data.get("name") != CHART:
		raise Exception("Unexpected chart name in %s: %s" % (path, data.get("name")))
	return data["tree"]


def import_tt99(company):
	print(f"\n=== Import TT99 COA: {company} ===")
	from erpnext.accounts.doctype.account.chart_of_accounts.chart_of_accounts import (
		create_charts,
	)

	tree = load_tt99_tree()
	print(f"  chart loaded, root keys: {list(tree.keys())}")

	# Pass tree via custom_chart to avoid iterating broken sibling JSON files
	create_charts(company, chart_template=CHART, custom_chart=tree)
	frappe.db.set_value("Company", company, "chart_of_accounts", CHART)
	frappe.db.set_value(
		"Company", company, "create_chart_of_accounts_based_on", "Standard Template"
	)
	frappe.db.commit()
	count = frappe.db.count("Account", {"company": company})
	print(f"  accounts now: {count}")


def set_defaults(company):
	print(f"\n=== Set defaults: {company} ===")
	doc = frappe.get_doc("Company", company)
	doc.update_default_account = 1
	doc.set_default_accounts()

	def find_acc(account_number=None, account_type=None, account_name=None):
		filters = {"company": company, "is_group": 0}
		if account_number:
			filters["account_number"] = account_number
		if account_type:
			filters["account_type"] = account_type
		if account_name:
			filters["account_name"] = account_name
		return frappe.db.get_value("Account", filters)

	mapping = {
		"default_cash_account": find_acc(account_number="111") or find_acc(account_type="Cash"),
		"default_bank_account": find_acc(account_number="112") or find_acc(account_type="Bank"),
		"default_receivable_account": find_acc(account_number="131")
		or find_acc(account_type="Receivable"),
		"default_payable_account": find_acc(account_number="331")
		or find_acc(account_type="Payable"),
		"default_income_account": find_acc(account_number="511"),
		"default_expense_account": find_acc(account_number="632")
		or find_acc(account_type="Cost of Goods Sold"),
		"default_inventory_account": find_acc(account_number="156")
		or find_acc(account_type="Stock"),
		"stock_adjustment_account": find_acc(account_type="Stock Adjustment"),
		"stock_received_but_not_billed": find_acc(account_type="Stock Received But Not Billed"),
		"expenses_included_in_valuation": find_acc(
			account_type="Expenses Included In Valuation"
		),
		"round_off_account": find_acc(account_type="Round Off")
		or find_acc(account_name="Round Off"),
		"write_off_account": find_acc(account_name="Write Off"),
		"exchange_gain_loss_account": find_acc(account_name="Exchange Gain/Loss"),
		"disposal_account": find_acc(account_name="Gain/Loss on Asset Disposal"),
		"accumulated_depreciation_account": find_acc(account_number="2141")
		or find_acc(account_type="Accumulated Depreciation"),
		"depreciation_expense_account": find_acc(account_number="6424")
		or find_acc(account_type="Depreciation"),
		"capital_work_in_progress_account": find_acc(account_number="2412")
		or find_acc(account_type="Capital Work in Progress"),
		"asset_received_but_not_billed": find_acc(
			account_type="Asset Received But Not Billed"
		),
	}

	meta = frappe.get_meta("Company")
	for field, value in mapping.items():
		if meta.has_field(field) and value:
			frappe.db.set_value("Company", company, field, value, update_modified=False)
			print(f"  {field} -> {value}")
		elif meta.has_field(field):
			print(f"  MISSING {field}")

	frappe.db.commit()
	try:
		doc.reload()
		doc.set_mode_of_payment_account()
	except Exception as e:
		print(f"  mode of payment warn: {e}")
	frappe.db.commit()


def main():
	frappe.init(site="hrms.localhost")
	frappe.connect()
	frappe.set_user("Administrator")
	frappe.flags.in_install = True

	from erpnext.accounts.doctype.account.chart_of_accounts.chart_of_accounts import (
		get_charts_for_country,
	)

	charts = get_charts_for_country("Vietnam", with_standard=True)
	print("Charts for Vietnam:", charts)
	if CHART not in charts:
		raise SystemExit("TT99 chart not registered for Vietnam")

	for company in COMPANIES:
		if not frappe.db.exists("Company", company):
			print(f"SKIP missing company {company}")
			continue
		wipe_company_transactions(company)
		clear_company_account_links(company)
		delete_accounts(company)
		import_tt99(company)
		set_defaults(company)

	frappe.clear_cache()
	print("\nDONE")


if __name__ == "__main__":
	main()
