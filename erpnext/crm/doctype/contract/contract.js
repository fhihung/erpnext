// Copyright (c) 2018, Frappe Technologies Pvt. Ltd. and contributors
// For license information, please see license.txt

frappe.ui.form.on("Contract", {
	setup(frm) {
		// DAICHU: dashboard "+" and Create button prefill Sales Order from the Contract
		frm.make_methods = {
			"Sales Order": () => frm.events.make_sales_order(frm),
		};
	},

	refresh(frm) {
		if (!frm.is_new() && frm.doc.docstatus < 2 && frappe.model.can_create("Sales Order")) {
			frm.add_custom_button(
				__("Create Sales Order"),
				() => frm.events.make_sales_order(frm),
				__("Create")
			);
		}
	},

	make_sales_order(frm) {
		const values = {
			custom_hop_dong: frm.doc.name,
			project: frm.doc.project || frm.doc.custom_project,
		};
		if (frm.doc.party_type === "Customer" && frm.doc.party_name) {
			values.customer = frm.doc.party_name;
		}
		frappe.new_doc("Sales Order", values);
	},

	contract_template: function (frm) {
		if (frm.doc.contract_template) {
			frappe.call({
				method: "erpnext.crm.doctype.contract_template.contract_template.get_contract_template",
				args: {
					template_name: frm.doc.contract_template,
					doc: frm.doc,
				},
				callback: function (r) {
					if (r && r.message) {
						let contract_template = r.message.contract_template;
						frm.set_value("contract_terms", r.message.contract_terms);
						frm.set_value("requires_fulfilment", contract_template.requires_fulfilment);

						if (frm.doc.requires_fulfilment) {
							// Populate the fulfilment terms table from a contract template, if any
							r.message.contract_template.fulfilment_terms.forEach((element) => {
								let d = frm.add_child("fulfilment_terms");
								d.requirement = element.requirement;
							});
							frm.refresh_field("fulfilment_terms");
						}
					}
				},
			});
		}
	},
	party_name: function (frm) {
		let field = frm.doc.party_type.toLowerCase() + "_name";
		frappe.db.get_value(frm.doc.party_type, frm.doc.party_name, field, (r) => {
			frm.set_value("party_full_name", r[field]);
		});
	},
	project: function (frm) {
		if (!frm.doc.project) {
			frm.set_value("lo", "");
			frm.set_value("document_type", "");
			frm.set_value("document_name", "");
			return;
		}

		frm.set_value("document_type", "Project");
		frm.set_value("document_name", frm.doc.project);

		frappe.db.get_value("Project", frm.doc.project, ["lo", "customer"], (r) => {
			if (!r) return;
			frm.set_value("lo", r.lo || "");
			if (frm.doc.party_type === "Customer" && r.customer && !frm.doc.party_name) {
				frm.set_value("party_name", r.customer);
			}
		});
	},
});
