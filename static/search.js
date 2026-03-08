
function searchTable(){
let input=document.getElementById("search").value.toLowerCase();
let rows=document.querySelectorAll("tbody tr");
rows.forEach(r=>{
r.style.display=r.innerText.toLowerCase().includes(input)?"":"none";
});
}

// Inline edit behavior for person names: click a .editable span to turn into an input,
// submit on blur or Enter and send an AJAX POST to /update_person/<id>.
document.addEventListener('click', function (e) {
	const el = e.target.closest && e.target.closest('.editable');
	if (!el) return;
	// prevent creating another input if already editing
	if (el.dataset.editing === '1') return;
	el.dataset.editing = '1';
		const personId = el.getAttribute('data-person-id');
		const field = el.getAttribute('data-field') || 'name';
		const oldText = el.innerText;
		const input = document.createElement('input');
		input.type = field === 'email' ? 'email' : 'text';
	input.className = 'form-control form-control-sm';
	input.value = oldText;
	// replace span with input
	el.replaceWith(input);
	input.focus();

	function finish(save) {
		// only run once
		if (!input) return;
		const newValue = save ? input.value.trim() : oldText;
		// replace input with span again
			const span = document.createElement('span');
			span.className = 'editable';
			span.setAttribute('data-person-id', personId);
			span.setAttribute('data-field', field);
			span.innerText = newValue || oldText;
		input.replaceWith(span);

			if (save && newValue !== oldText) {
				// send update for the specific field
				const url = `/update_person/${personId}`;
				const body = new URLSearchParams();
				body.append(field, newValue);
						// send update with a single retry if server responds 423 (locked)
						const trySend = (attemptsLeft) => {
							fetch(url, { method: 'POST', body: body, headers: { 'X-Requested-With': 'XMLHttpRequest' } }).then(r => {
								if (r.status === 423 && attemptsLeft > 0) {
									showToast('File busy — retrying...', 'error');
									// retry after short delay
									setTimeout(() => trySend(attemptsLeft - 1), 800);
									return;
								}
								if (!r.ok) {
									console.error('Update failed', r.status);
									// show failure flash and revert
									span.classList.add('flash-fail');
									setTimeout(() => span.classList.remove('flash-fail'), 1400);
									span.innerText = oldText;
									showToast('Save failed', 'error');
								} else {
									// success feedback
									span.classList.add('flash-success');
									setTimeout(() => span.classList.remove('flash-success'), 1400);
									showToast('Saved', 'success');
								}
							}).catch(err => {
								console.error('Update error', err);
								span.classList.add('flash-fail');
								setTimeout(() => span.classList.remove('flash-fail'), 1400);
								span.innerText = oldText;
								showToast('Save failed', 'error');
							});
						};
						trySend(1);
			}
	}

	input.addEventListener('keydown', function (ev) {
		if (ev.key === 'Enter') {
			finish(true);
		} else if (ev.key === 'Escape') {
			finish(false);
		}
	});
	input.addEventListener('blur', function () { finish(true); });
});

	// Simple toast helper
	function showToast(message, type) {
		try {
			const container = document.getElementById('toast-container');
			if (!container) return;
			const item = document.createElement('div');
			item.className = 'toast-item ' + (type === 'success' ? 'toast-success' : 'toast-fail');
			item.innerText = message;
			container.appendChild(item);
			setTimeout(() => {
				item.style.opacity = '0';
				setTimeout(() => item.remove(), 400);
			}, 2000);
		} catch (e) { console.error(e); }
	}

	// Team actions: remove from team and delete person
	document.addEventListener('click', function (e) {
		const rem = e.target.closest && e.target.closest('.remove-from-team');
		if (rem) {
			e.preventDefault();
			const appId = rem.getAttribute('data-app-id');
			const personId = rem.getAttribute('data-person-id');
			if (!confirm('Remove this person from the team?')) return;
			const body = new URLSearchParams(); body.append('app_id', appId); body.append('person_id', personId);
			fetch('/team/remove', { method: 'POST', body: body, headers: { 'X-Requested-With': 'XMLHttpRequest' } }).then(r => {
				if (r.status === 423) { showToast('File busy — try again', 'error'); return; }
				if (!r.ok) { showToast('Remove failed', 'error'); return; }
				// remove the row from DOM
				const row = rem.closest('tr'); if (row) row.remove();
				showToast('Removed from team', 'success');
			}).catch(err => { console.error(err); showToast('Remove failed', 'error'); });
			return;
		}

		const del = e.target.closest && e.target.closest('.delete-person');
		if (del) {
			e.preventDefault();
			const personId = del.getAttribute('data-person-id');
			if (!confirm('Delete this person entirely (will remove them from all teams)?')) return;
			const body = new URLSearchParams();
			fetch(`/person/delete/${personId}`, { method: 'POST', body: body, headers: { 'X-Requested-With': 'XMLHttpRequest' } }).then(r => {
				if (r.status === 423) { showToast('File busy — try again', 'error'); return; }
				if (!r.ok) { showToast('Delete failed', 'error'); return; }
				const row = del.closest('tr'); if (row) row.remove();
				showToast('Person deleted', 'success');
			}).catch(err => { console.error(err); showToast('Delete failed', 'error'); });
			return;
		}
	});

	// If server redirected with ?locked=1 after a blocked write, show a toast once
	document.addEventListener('DOMContentLoaded', function () {
		try {
			const params = new URLSearchParams(window.location.search);
			if (params.get('locked')) {
				showToast('File busy — try again', 'error');
				// remove the query param so toast only shows once
				const newUrl = window.location.pathname + window.location.hash;
				history.replaceState(null, '', newUrl);
			}
		} catch (e) { /* ignore */ }
	});
