// Item links in a transaction row get the row's item_name appended (see add_link_title in utils.js).
// That name belongs to item_code only; the substitute columns point at another item, so show its own title.
(function () {
	const SUBSTITUTE_FIELDS = ["ma_bi_thay_the", "ma_hang_thay_the"];
	const item_formatter = frappe.form.link_formatters["Item"];

	frappe.form.link_formatters["Item"] = function (value, doc, df) {
		if (df && SUBSTITUTE_FIELDS.includes(df.fieldname)) {
			const title = value && frappe.utils.get_link_title("Item", value);
			return title && title !== value ? `${value}: ${title}` : value;
		}
		return item_formatter ? item_formatter(value, doc, df) : value;
	};

	// load titles of the substitute items shown in the rows, then redraw the grid
	const load_substitute_titles = (frm) => {
		const codes = new Set();
		(frm.doc.items || []).forEach((row) =>
			SUBSTITUTE_FIELDS.forEach((f) => {
				if (row[f] && frappe.utils.get_link_title("Item", row[f]) === undefined) codes.add(row[f]);
			})
		);
		if (!codes.size) return;

		frappe.db
			.get_list("Item", { filters: { name: ["in", [...codes]] }, fields: ["name", "item_name"], limit: 0 })
			.then((items) => {
				items.forEach((d) => frappe.utils.add_link_title("Item", d.name, d.item_name));
				frm.refresh_field("items");
			});
	};

	["Material Request", "Purchase Order", "Purchase Receipt", "Purchase Invoice"].forEach((doctype) =>
		frappe.ui.form.on(doctype, { refresh: load_substitute_titles })
	);
})();
