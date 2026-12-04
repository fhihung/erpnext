// Copyright (c) 2016, Frappe Technologies Pvt. Ltd. and contributors
// For license information, please see license.txt

const translated_options = (values) => values.map((value) => ({ value, label: __(value) }));

frappe.query_reports["Work Order Summary"] = {
	filters: [
		{
			label: __("Company"),
			fieldname: "company",
			fieldtype: "Link",
			options: "Company",
			default: frappe.defaults.get_user_default("Company"),
			reqd: 1,
		},
		{
			label: __("Based On"),
			fieldname: "based_on",
			fieldtype: "Select",
			options: translated_options(["Creation Date", "Planned Date", "Actual Date"]),
			default: "Creation Date",
		},
		{
			label: __("From Posting Date"),
			fieldname: "from_date",
			fieldtype: "Date",
			default: frappe.datetime.add_months(frappe.datetime.get_today(), -3),
			reqd: 1,
		},
		{
			label: __("To Posting Date"),
			fieldname: "to_date",
			fieldtype: "Date",
			default: frappe.datetime.get_today(),
			reqd: 1,
		},
		{
			label: __("Status"),
			fieldname: "status",
			fieldtype: "Select",
			options: [
				{ value: "", label: "" },
				...translated_options(["Not Started", "In Process", "Completed", "Stopped", "Closed"]),
			],
		},
		{
			label: __("Sales Orders"),
			fieldname: "sales_order",
			fieldtype: "MultiSelectList",
			options: "Sales Order",
			get_data: function (txt) {
				return frappe.db.get_link_options("Sales Order", txt);
			},
		},
		{
			label: __("Production Item"),
			fieldname: "production_item",
			fieldtype: "MultiSelectList",
			options: "Item",
			get_data: function (txt) {
				return frappe.db.get_link_options("Item", txt);
			},
		},
		{
			label: __("Age", null, "Work Order Summary"),
			fieldname: "age",
			fieldtype: "Int",
			default: "0",
		},
		{
			label: __("Charts Based On"),
			fieldname: "charts_based_on",
			fieldtype: "Select",
			options: [
				{ value: "Status", label: __("Status") },
				{ value: "Age", label: __("Age", null, "Work Order Summary") },
				{ value: "Quantity", label: __("Quantity") },
			],
			default: "Status",
		},
	],

	formatter: function (value, row, column, data, default_formatter) {
		if (column.fieldname === "status" && value) {
			value = __(value);
		}
		return default_formatter(value, row, column, data);
	},
};
