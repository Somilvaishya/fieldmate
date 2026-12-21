// A rep's new phone number, decided from its own form.
//
// Approving is what changes the number on the login and on the Field User; until then the old
// number goes on working. Drawn for whoever may write the record - the Sales Head and Admin - which
// is the right the server checks again.

const M = 'fieldmate.fieldmate.doctype.fieldmate_profile_change_request.fieldmate_profile_change_request.';

frappe.ui.form.on('FieldMate Profile Change Request', {
	refresh(frm) {
		if (frm.is_new() || frm.doc.status !== 'Pending') return;
		if (!frappe.perm.has_perm(frm.doctype, 0, 'write')) return;

		frm.add_custom_button(__('Approve'), () => decide(frm, 'Approved', null)).addClass('btn-primary');
		frm.add_custom_button(__('Reject'), () => {
			// A refusal needs a reason: the rep is told it on their phone, and "no" with no
			// reason is the thing they ring the office about.
			frappe.prompt(
				{ fieldname: 'notes', fieldtype: 'Small Text', label: __('Why not?'), reqd: 1 },
				(values) => decide(frm, 'Rejected', values.notes),
				__('Reject this number'),
				__('Reject')
			);
		});
	},
});

function decide(frm, decision, notes) {
	return frappe.call({
		method: M + 'decide',
		args: { name: frm.doc.name, decision, notes },
		freeze: true,
	}).then(() => {
		frappe.show_alert({
			message: decision === 'Approved' ? __('Number changed.') : __('Rejected.'),
			indicator: decision === 'Approved' ? 'green' : 'orange',
		});
		frm.reload_doc();
	});
}
