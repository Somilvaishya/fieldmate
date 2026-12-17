// Live Map — where the team is, and the shops they cover.
//
// Read the way a delivery operator's screen is read: rider markers that move as fixes arrive,
// coloured by what each rep is doing; shops clustered into counts until you zoom in; click a
// rep to draw the road they rode today and the shops they walked into. OpenStreetMap tiles, from
// Frappe's own map defaults - no key, nothing to pay for.
//
// Layout follows the FieldMate Operations design (Stitch): a title row with the team's KPIs, a
// filter bar over the map, floating map controls and legend, and a "Team today" panel on the
// right. Styles are written out below and scoped to .fml - Tailwind's reset would restyle the
// whole of Desk - and icons are inline SVG so the page loads nothing from a CDN.

const METHOD = 'fieldmate.fieldmate.page.fieldmate_live_map.fieldmate_live_map';
// How often the map polls. FieldMate Settings -> Live Map Refresh replaces this on load; new fixes
// are also pushed over the socket the moment they arrive (`services/live_push.py`), so the poll
// is the safety net, not the heartbeat.
const DEFAULT_REFRESH_MS = 10 * 1000;
// A selected rep's road is re-read no more often than this; pushes extend it in between.
const DAY_REFRESH_MS = 15 * 1000;
// Longest a marker takes to glide to its new place. Beyond this distance it simply jumps.
const GLIDE_MAX_MS = 4000;
const GLIDE_MAX_M = 3000;
// The rider marker: a 40 px square centred on the fix, the name hanging below it.
const RIDER_SIZE = [40, 40];
const RIDER_ANCHOR = [20, 20];
const CLUSTER_PX = 56;
const CLUSTER_BELOW_ZOOM = 16;

// Server status -> how the screen shows it.
const STATUS = {
	on_visit: { colour: '#2563EB', bg: '#DBE1FF', fg: '#00174B', label: __('In a shop'), short: __('Shop') },
	active: { colour: '#16A34A', bg: '#DCFCE7', fg: '#002109', label: __('Moving'), short: __('Move') },
	stale: { colour: '#D97706', bg: '#FEF3C7', fg: '#2F1500', label: __('No fix lately'), short: __('Idle') },
	offline: { colour: '#6B7280', bg: '#F1F5F9', fg: '#334155', label: __('Offline'), short: __('Off') },
	// Only on a past date: the live states mean nothing about a day that is over.
	worked: { colour: '#4F46E5', bg: '#E0E7FF', fg: '#1E1B4B', label: __('Worked'), short: __('Worked') },
};
const STATUS_ORDER = { on_visit: 0, active: 1, worked: 1, stale: 2, offline: 3 };
const LIVE_STATES = ['on_visit', 'active', 'stale', 'offline'];
const PAST_STATES = ['worked', 'offline'];

const SHOP_COLOUR = {
	visited: '#16A34A',
	pending: '#D97706',
	rejected: '#DC2626',
	not_visited: '#6B7280',
};

const ICON = {
	storefront: '<path d="M4 4h16l1.5 5a3 3 0 0 1-5.5 1.7A3 3 0 0 1 12 12a3 3 0 0 1-4-1.3A3 3 0 0 1 2.5 9L4 4Zm1 9.7V20h14v-6.3" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"/>',
	bike: '<circle cx="5.5" cy="17" r="3" fill="none" stroke="currentColor" stroke-width="2"/><circle cx="18.5" cy="17" r="3" fill="none" stroke="currentColor" stroke-width="2"/><path d="M5.5 17 9 11h6l3.5 6M15 11l1.5-4H19" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>',
	location_off: '<path d="M12 21s7-6.1 7-11a7 7 0 0 0-11.6-5.3M5.2 7.3A7 7 0 0 0 5 10c0 4.9 7 11 7 11M3 3l18 18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/>',
	cloud_off: '<path d="M7 18h10.5a4 4 0 0 0 1.9-7.5A6 6 0 0 0 9 7.1M5.3 9.4A4.5 4.5 0 0 0 7 18M3 3l18 18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/>',
	search: '<circle cx="11" cy="11" r="6.5" fill="none" stroke="currentColor" stroke-width="2"/><path d="m16 16 4.5 4.5" stroke="currentColor" stroke-width="2" stroke-linecap="round"/>',
	refresh: '<path d="M20 11a8 8 0 1 0-2.3 5.7M20 4v7h-7" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>',
	add: '<path d="M12 5v14M5 12h14" stroke="currentColor" stroke-width="2" stroke-linecap="round"/>',
	remove: '<path d="M5 12h14" stroke="currentColor" stroke-width="2" stroke-linecap="round"/>',
	fit: '<path d="M4 9V4h5M15 4h5v5M20 15v5h-5M9 20H4v-5" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/><circle cx="12" cy="12" r="3" fill="currentColor"/>',
	layers: '<path d="m12 3 9 5-9 5-9-5 9-5Zm-9 9 9 5 9-5M3 16l9 5 9-5" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"/>',
	chevron: '<path d="m6 9 6 6 6-6" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>',
	route: '<circle cx="6" cy="19" r="2.5" fill="none" stroke="currentColor" stroke-width="2"/><circle cx="18" cy="5" r="2.5" fill="none" stroke="currentColor" stroke-width="2"/><path d="M8.5 19H16a3.5 3.5 0 0 0 0-7H8a3.5 3.5 0 0 1 0-7h7.5" fill="none" stroke="currentColor" stroke-width="2"/>',
	locating: '<circle cx="12" cy="12" r="7" fill="none" stroke="currentColor" stroke-width="2"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3" stroke="currentColor" stroke-width="2" stroke-linecap="round"/>',
};

function icon(name, size = 18) {
	return `<svg viewBox="0 0 24 24" width="${size}" height="${size}" aria-hidden="true">${ICON[name]}</svg>`;
}

function esc(text) {
	return frappe.utils.escape_html(text == null ? '' : String(text));
}

// The rep: a rider on a scooter seen from above, the way Ola, Uber and Rapido draw their vehicles,
// so it can be turned to face the road it is on. (The phone's route-map picture is a side view on
// a white square; turned to face west it would ride upside down.) No badge around it - just the
// rider, over a ring in the colour of what they are doing that pulses while they move.
const RIDER_SVG = `<svg viewBox="0 0 24 40" width="20" height="33" aria-hidden="true">
	<ellipse cx="12.6" cy="21" rx="8" ry="17" fill="rgba(15,23,42,.18)"/>
	<rect x="10.4" y="0.8" width="3.2" height="8" rx="1.6" fill="#1F2937"/>
	<rect x="10.4" y="31" width="3.2" height="8" rx="1.6" fill="#1F2937"/>
	<path d="M8.6 7.5h6.8l1.2 6v17.5a3.6 3.6 0 0 1-3.6 3.6h-2a3.6 3.6 0 0 1-3.6-3.6V13.5z" fill="#EA580C"/>
	<path d="M3.5 9.6h17" stroke="#1F2937" stroke-width="1.8" stroke-linecap="round"/>
	<rect x="6.6" y="24.5" width="10.8" height="9.5" rx="1.6" fill="#FBBF24" stroke="#B45309" stroke-width="0.9"/>
	<path d="M6.6 29.2h10.8" stroke="#B45309" stroke-width="0.7"/>
	<ellipse cx="12" cy="18.5" rx="6.6" ry="4.2" fill="#F97316"/>
	<path d="M6.2 17.6 4.2 11.2M17.8 17.6l2-6.4" stroke="#F97316" stroke-width="2" stroke-linecap="round"/>
	<circle cx="12" cy="16.6" r="3.7" fill="#FB923C" stroke="#C2410C" stroke-width="0.8"/>
	<path d="M9.4 14.6a3.7 3.7 0 0 1 5.2 0" stroke="#1E293B" stroke-width="1.3" fill="none" stroke-linecap="round"/>
</svg>`;

function rider_html(rep, s, selected, heading) {
	const first = (rep.full_name || '').split(' ')[0];
	const moving = rep.status === 'active';
	return `<div class="fml-rider ${selected ? 'is-selected' : ''} ${moving ? 'is-moving' : ''}" style="--sc:${s.colour}">
		<span class="fml-rider-halo"></span>
		<div class="fml-rider-body" style="transform:rotate(${heading || 0}deg)">${RIDER_SVG}</div>
		<span class="fml-rider-name">${esc(first)}</span>
	</div>`;
}

function shop_pin_html(colour, selected) {
	return `<div class="fml-shop-pin ${selected ? 'is-selected' : ''}">
		<svg width="26" height="32" viewBox="0 0 26 32" fill="none" aria-hidden="true">
			<path d="M13 1C6.925 1 2 5.925 2 12C2 20.25 13 30.5 13 30.5C13 30.5 24 20.25 24 12C24 5.925 19.075 1 13 1Z" fill="${colour}" stroke="#FFFFFF" stroke-width="2"/>
			<path d="M8.5 10.5H17.5L16.8 8H9.2L8.5 10.5ZM17 11.5H9V15.5H14V13H15.5V15.5H17V11.5Z" fill="#FFFFFF"/>
		</svg>
	</div>`;
}

function shop_state(o) {
	if (o.approval_status === 'Rejected') return 'rejected';
	if (o.approval_status !== 'Approved') return 'pending';
	if (o.visited_today) return 'visited';
	return 'not_visited';
}

function seen(when) {
	if (!when) return __('Never seen');
	return __('Seen {0}', [frappe.datetime.prettyDate(when)]);
}

function clock(when) {
	return when ? moment(when).format('h:mm A') : '';
}

function rupees(value) {
	return format_currency(value || 0, frappe.boot.sysdefaults.currency, 0);
}

// Compass bearing between two [lat, lng] points, in degrees.
function bearing(a, b) {
	const rad = (d) => (d * Math.PI) / 180;
	const y = Math.sin(rad(b[1] - a[1])) * Math.cos(rad(b[0]));
	const x = Math.cos(rad(a[0])) * Math.sin(rad(b[0]))
		- Math.sin(rad(a[0])) * Math.cos(rad(b[0])) * Math.cos(rad(b[1] - a[1]));
	return ((Math.atan2(y, x) * 180) / Math.PI + 360) % 360;
}

function initials(name) {
	return (name || '?').split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0].toUpperCase()).join('');
}

// Leaflet. v15 loads it into every Desk page; v16 does not, and Frappe's own map screens pull it in
// with `frappe.require("leaflet.bundle.js")` when they open. This page used `L` without asking, so
// on v16 it threw "L.map is not a function" (another script's `L`, or none) and showed a blank page.
// Test for the real Leaflet rather than for `L`, so a stray global of that name does not pass.
const leaflet_ready = () => !!(window.L && typeof window.L.map === 'function' && window.L.tileLayer);

function load_leaflet() {
	if (leaflet_ready()) return Promise.resolve();
	return Promise.all([frappe.require('leaflet.bundle.js'), frappe.require('leaflet.bundle.css')])
		.then(() => { if (!leaflet_ready()) throw new Error('Leaflet did not load'); });
}

// The street tiles to draw. v15 keeps one URL and its options; v16 keeps a set of named layers.
function street_tiles() {
	const d = frappe.utils.map_defaults;
	return typeof d.tiles === 'string' ? { url: d.tiles, options: d.options } : d.tiles.default_tile;
}

frappe.pages['fieldmate-live-map'].on_page_load = function (wrapper) {
	load_leaflet().then(() => build_page(wrapper)).catch((err) => {
		console.error('FieldMate live map', err); // eslint-disable-line no-console
		frappe.ui.make_app_page({ parent: wrapper, title: __('Live Map'), single_column: true });
		$(wrapper).find('.layout-main-section').html(
			`<div class="text-muted" style="padding:48px;text-align:center">${__('The map library could not be loaded. Reload the page; if it keeps failing, ask an administrator.')}</div>`
		);
	});
};

function build_page(wrapper) {
	frappe.ui.make_app_page({ parent: wrapper, title: __('Live Map'), single_column: true });
	const $wrapper = $(wrapper).addClass('fml-page');
	$wrapper.find('.page-head').hide();

	const state = {
		territory: '', field_user: '', beat: '', approval_status: '', channel: '',
		tab: 'all', query: '', show_shops: true, legend_open: true,
		selected: null, selected_shop: null, reps: [],
		options: { reps: [], beats: [], territories: [], channels: [] },
		updated_at: null, day: null, day_loaded_at: 0,
		live: { refresh_seconds: DEFAULT_REFRESH_MS / 1000, push: true, uploads_paused: false },
		date: '', // '' is today: the live view. A past date is a look back.
	};
	const today = () => frappe.datetime.get_today();
	const is_past = () => !!state.date && state.date < today();
	const day_label = () => frappe.datetime.str_to_user(state.date);

	const $root = $(`
	<div class="fml">
		<section class="fml-head">
			<div class="fml-title">
				<h1>${__('Live Map')}</h1>
				<span class="fml-sep">|</span>
				<span class="fml-subtitle"></span>
			</div>
			<div class="fml-kpis">
				<div class="fml-kpi"><span class="fml-kpi-icon" style="background:#DBE1FF;color:#2563EB">${icon('storefront', 14)}</span>
					<b data-kpi="on_visit">0</b><span>${__('In a shop')}</span></div>
				<div class="fml-kpi"><span class="fml-kpi-icon" style="background:#DCFCE7;color:#16A34A">${icon('bike', 14)}</span>
					<b data-kpi="active">0</b><span>${__('Moving')}</span></div>
				<div class="fml-kpi"><span class="fml-kpi-icon" style="background:#FEF3C7;color:#D97706">${icon('location_off', 14)}</span>
					<b data-kpi="stale">0</b><span>${__('No recent location')}</span></div>
				<div class="fml-kpi"><span class="fml-kpi-icon" style="background:#F1F5F9;color:#6B7280">${icon('cloud_off', 14)}</span>
					<b data-kpi="offline">0</b><span>${__('Offline')}</span></div>
				<div class="fml-kpi fml-kpi-total"><span data-kpi-label="ordered">${__('Total ordered today')}</span><b data-kpi="ordered">0</b></div>
			</div>
		</section>

		<main class="fml-main">
			<section class="fml-mapcol">
				<div class="fml-filters">
					<div class="fml-filter-row">
						<input type="date" class="fml-date" data-date aria-label="${__('Date')}" title="${__('Today, or a past day to look back on')}">
						<select data-filter="territory" aria-label="${__('Territory')}"></select>
						<select data-filter="field_user" aria-label="${__('Rep')}"></select>
						<select data-filter="beat" aria-label="${__('Beat')}"></select>
						<select data-filter="approval_status" aria-label="${__('Shop approval')}">
							<option value="">${__('Shop approval: All')}</option>
							<option value="Approved">${__('Approved')}</option>
							<option value="Pending Approval">${__('Pending')}</option>
							<option value="Rejected">${__('Rejected')}</option>
						</select>
						<select data-filter="channel" aria-label="${__('Channel')}"></select>
						<button type="button" class="fml-link" data-action="clear">${__('Clear filters')}</button>
					</div>
					<div class="fml-live-row">
						<span class="fml-live"><i></i>${__('Live')}</span>
						<span class="fml-updated"></span>
						<button type="button" class="fml-iconbtn" data-action="refresh" aria-label="${__('Refresh live map')}">${icon('refresh', 16)}</button>
					</div>
				</div>

				<div class="fml-viewport">
					<div class="fml-map"></div>

					<div class="fml-banner hidden">${icon('route', 16)}<span></span></div>

					<div class="fml-controls">
						<div class="fml-zoom">
							<button type="button" data-action="zoom-in" aria-label="${__('Zoom in')}">${icon('add')}</button>
							<button type="button" data-action="zoom-out" aria-label="${__('Zoom out')}">${icon('remove')}</button>
						</div>
						<button type="button" class="fml-ctl" data-action="fit" title="${__('Fit all reps')}" aria-label="${__('Fit all reps')}">${icon('fit')}</button>
						<button type="button" class="fml-ctl is-on" data-action="shops" title="${__('Show or hide shops')}" aria-pressed="true">${icon('layers')}</button>
					</div>

					<div class="fml-legend">
						<button type="button" class="fml-legend-head" data-action="legend">
							<span>${__('Map legend')}</span><span class="fml-chev">${icon('chevron', 16)}</span>
						</button>
						<div class="fml-legend-body">
							<p>${__('Reps')}</p>
							<div class="fml-legend-grid">
								${LIVE_STATES.map((k) => STATUS[k]).map((s) => `<span><i style="background:${s.colour}"></i>${s.label}</span>`).join('')}
							</div>
							<p class="fml-legend-split">${__('Shops')}</p>
							<div class="fml-legend-grid">
								<span><i style="background:${SHOP_COLOUR.visited}"></i>${__('Visited')}</span>
								<span><i style="background:${SHOP_COLOUR.pending}"></i>${__('Pending')}</span>
								<span><i style="background:${SHOP_COLOUR.rejected}"></i>${__('Rejected')}</span>
								<span><i style="background:${SHOP_COLOUR.not_visited}"></i>${__('Not visited')}</span>
							</div>
						</div>
					</div>
				</div>
			</section>

			<aside class="fml-side">
				<div class="fml-side-head">
					<div class="fml-side-title"><h2 data-side-title>${__('Team today')}</h2><span class="fml-count"></span></div>
					<label class="fml-search">${icon('search', 16)}
						<input type="search" placeholder="${__('Search rep')}" aria-label="${__('Search rep')}">
					</label>
					<div class="fml-tabs" role="tablist"></div>
				</div>
				<div class="fml-list"></div>
			</aside>
		</main>
	</div>`).appendTo($wrapper.find('.layout-main-section'));

	// ---------------------------------------------------------------- map
	const defaults = frappe.utils.map_defaults;
	const tiles = street_tiles();
	const map = L.map($root.find('.fml-map')[0], { zoomControl: false }).setView(defaults.center, 5);
	L.tileLayer(tiles.url, tiles.options).addTo(map);
	setTimeout(() => map.invalidateSize(), 300);
	$(window).on('resize', frappe.utils.debounce(() => map.invalidateSize(), 200));

	const day_layer = L.layerGroup().addTo(map);
	const shop_layer = L.layerGroup().addTo(map);
	const rep_layer = L.layerGroup().addTo(map);
	// One marker per rep for the life of the page, moved rather than redrawn, so a rider glides
	// from fix to fix instead of blinking out and reappearing somewhere else.
	const markers = new Map();
	// The selected rep's newest pushed fixes, drawn on from the end of the road until the next read.
	let tail = null;
	let shops = [];
	let fitted = false;
	let shop_popup = null;

	// ---------------------------------------------------------------- filters
	function fill_select(name, first, rows) {
		const $s = $root.find(`[data-filter="${name}"]`);
		$s.html(`<option value="">${esc(first)}</option>` +
			rows.map(([value, label]) => `<option value="${esc(value)}">${esc(label)}</option>`).join(''));
		$s.val(state[name]);
	}

	function load_options() {
		return frappe.call(`${METHOD}.options`).then((r) => {
			state.options = r.message || state.options;
			const o = state.options;
			if (o.live) {
				state.live = o.live;
				start_refresh();
			}
			fill_select('territory', __('Territory: All'), o.territories.map((t) => [t, t]));
			fill_select('field_user', __('Rep: All ({0})', [o.reps.length]), o.reps.map((p) => [p.name, p.full_name]));
			fill_select('beat', __('Beat: All'), o.beats.map((b) => [b.name, b.beat_name || b.name]));
			fill_select('channel', __('Channel: All'), o.channels.map((c) => [c, c]));
		});
	}

	const $date = $root.find('[data-date]').attr('max', today()).val(today());
	$date.on('change', function () {
		const value = $(this).val() || today();
		// A future day has nothing to show; the input's max already stops most of them.
		state.date = value >= today() ? '' : value;
		if (!state.date) $(this).val(today());
		fitted = false;
		day_layer.clearLayers();
		reload();
		if (state.selected) select(state.selected);
	});

	$root.on('change', 'select[data-filter]', function () {
		const name = $(this).data('filter');
		state[name] = $(this).val() || '';
		if (name === 'field_user' && state.field_user) select(state.field_user);
		reload();
	});

	$root.on('click', '[data-action]', function (e) {
		const action = $(this).data('action');
		if (action === 'clear') {
			Object.assign(state, { territory: '', field_user: '', beat: '', approval_status: '', channel: '', tab: 'all', query: '', date: '' });
			$root.find('select[data-filter]').val('');
			$date.val(today());
			day_layer.clearLayers();
			$root.find('.fml-search input').val('');
			reload();
		} else if (action === 'refresh') {
			reload();
		} else if (action === 'zoom-in') {
			map.zoomIn();
		} else if (action === 'zoom-out') {
			map.zoomOut();
		} else if (action === 'fit') {
			fit_reps(true);
		} else if (action === 'shops') {
			state.show_shops = !state.show_shops;
			$(this).toggleClass('is-on', state.show_shops).attr('aria-pressed', state.show_shops);
			if (state.show_shops) load_shops();
			else { shop_layer.clearLayers(); map.closePopup(); }
		} else if (action === 'legend') {
			state.legend_open = !state.legend_open;
			$root.find('.fml-legend').toggleClass('is-closed', !state.legend_open);
		} else if (action === 'route') {
			e.stopPropagation();
			fit_day();
		} else if (action === 'open-rep') {
			e.stopPropagation();
			frappe.set_route('Form', 'FieldMate Field User', $(this).data('rep'));
		}
	});

	$root.find('.fml-search input').on('input', frappe.utils.debounce(function () {
		state.query = ($(this).val() || '').trim().toLowerCase();
		render_reps();
	}, 150));

	$root.on('click', '[data-tab]', function () {
		state.tab = $(this).data('tab');
		render_reps();
	});

	$root.on('click', '.fml-card', function () {
		select($(this).data('rep'));
	});

	// ---------------------------------------------------------------- reps
	function reload() {
		load_reps();
		load_shops();
	}

	function load_reps() {
		return frappe.call({ method: `${METHOD}.reps`, args: { field_user: state.field_user || null, territory: state.territory || null,
			date: state.date || null } })
			.then((r) => {
				state.reps = r.message || [];
				state.updated_at = moment();
				update_clock();
				render_reps();
				fit_reps(false);
			});
	}

	// Beat narrows the team to whoever rides it: today's planned beat, or whose beat it is.
	function in_beat(rep) {
		if (!state.beat) return true;
		if (rep.beat === state.beat) return true;
		const beat = state.options.beats.find((b) => b.name === state.beat);
		return !!beat && beat.assigned_to === rep.name;
	}

	function visible_reps() {
		return state.reps
			.filter(in_beat)
			.filter((r) => state.tab === 'all' || r.status === state.tab)
			.filter((r) => !state.query || (r.full_name || '').toLowerCase().includes(state.query))
			.sort((a, b) => STATUS_ORDER[a.status] - STATUS_ORDER[b.status]
				|| (a.full_name || '').localeCompare(b.full_name || ''));
	}

	function render_kpis() {
		const team = state.reps.filter(in_beat);
		const count = (s) => team.filter((r) => r.status === s).length;
		for (const s of Object.keys(STATUS)) $root.find(`[data-kpi="${s}"]`).text(count(s));
		$root.find('[data-kpi="ordered"]').text(rupees(team.reduce((t, r) => t + (r.ordered_today || 0), 0)));
		$root.find('.fml-subtitle').text(state.territory || __('All territories'));
		const past = is_past();
		// Live counts are about now; on a past date only the day's total means anything.
		$root.find('.fml-kpi:not(.fml-kpi-total)').toggle(!past);
		$root.find('.fml-live').toggle(!past);
		$root.find('[data-kpi-label="ordered"]').text(past ? __('Total ordered on {0}', [day_label()]) : __('Total ordered today'));
		$root.find('[data-side-title]').text(past ? __('Team on {0}', [day_label()]) : __('Team today'));

		const tabs = [['all', __('All'), team.length]].concat(
			(past ? PAST_STATES : LIVE_STATES).map((k) => [k, STATUS[k].short, count(k)]));
		$root.find('.fml-tabs').html(tabs.map(([k, label, n]) =>
			`<button type="button" role="tab" data-tab="${k}" aria-selected="${state.tab === k}"
				class="${state.tab === k ? 'is-on' : ''}">${esc(label)} <span>(${n})</span></button>`).join(''));
	}

	function render_reps() {
		render_kpis();
		const reps = visible_reps();
		const $list = $root.find('.fml-list').empty();
		$root.find('.fml-count').text(reps.length === 1 ? __('1 rep') : __('{0} reps', [reps.length]));

		if (!state.reps.some((r) => r.latitude != null)) {
			$list.append(`<div class="fml-empty">
				<div class="fml-empty-icon">${icon('locating', 24)}</div>
				<h3>${__('No reps have shared a location yet')}</h3>
				<p>${__('As soon as your field team starts their day in the FieldMate app, their positions and shop visits appear here.')}</p>
			</div>`);
		}
		if (state.reps.length && !reps.length) {
			$list.append(`<div class="fml-nomatch">${__('No reps match the current filters.')}</div>`);
		}

		for (const rep of reps) {
			const s = STATUS[rep.status] || STATUS.offline;
			const on = state.selected === rep.name;
			$list.append(`
			<article class="fml-card ${on ? 'is-selected' : ''}" data-rep="${esc(rep.name)}">
				<div class="fml-card-top">
					<div class="fml-who">
						<div class="fml-avatar" style="background:${s.bg};color:${s.fg}">${esc(initials(rep.full_name))}</div>
						<div class="fml-who-text">
							<h3>${esc(rep.full_name)}</h3>
							<p>${esc(seen(rep.located_on))}</p>
						</div>
					</div>
					<span class="fml-pill" style="background:${s.bg};color:${s.fg}"><i style="background:${s.colour}"></i>${s.label}</span>
				</div>
				<div class="fml-figures">
					<span>${__('{0} visits', [rep.visits_today])}</span>
					<span>${is_past() ? __('{0} ordered', [rupees(rep.ordered_today)]) : __('{0} ordered today', [rupees(rep.ordered_today)])}</span>
				</div>
				${on ? `
				<div class="fml-more">
					<div class="fml-more-row">
						<span>${rep.day_started ? __('Day started {0}', [clock(rep.day_started)]) : __('Day not started')}</span>
						${rep.in_shop_name ? `<span class="fml-at">${esc(rep.in_shop_name)}</span>` : ''}
					</div>
					<div class="fml-actions">
						<button type="button" class="fml-btn-primary" data-action="route">${is_past() ? __('Show route') : __("Show today's route")}</button>
						<button type="button" class="fml-btn" data-action="open-rep" data-rep="${esc(rep.name)}">${__('Open rep')}</button>
					</div>
				</div>` : ''}
			</article>`);
		}
		draw_reps(reps);
	}

	function draw_reps(reps) {
		const keep = new Set();
		for (const rep of reps) {
			if (rep.latitude == null) continue;
			keep.add(rep.name);
			const s = STATUS[rep.status] || STATUS.offline;
			const on = state.selected === rep.name;
			const key = `${rep.status}|${on}|${rep.full_name}`;
			let m = markers.get(rep.name);
			if (!m) {
				m = { marker: null, key, target: [rep.latitude, rep.longitude], heading: rep.heading, anim: null };
				m.marker = L.marker(m.target, {
					icon: L.divIcon({ className: 'fml-icon', html: rider_html(rep, s, on, m.heading),
						iconSize: RIDER_SIZE, iconAnchor: RIDER_ANCHOR }),
				}).on('click', () => select(rep.name)).addTo(rep_layer);
				m.marker.bindTooltip('', { direction: 'top', offset: [0, -20] });
				markers.set(rep.name, m);
			} else if (m.key !== key) {
				m.key = key;
				m.marker.setIcon(L.divIcon({ className: 'fml-icon', html: rider_html(rep, s, on, m.heading),
					iconSize: RIDER_SIZE, iconAnchor: RIDER_ANCHOR }));
			}
			// The server's last heading, until the marker has moved on this screen and knows better.
			if (m.heading == null && rep.heading != null) set_heading(m, rep.heading);
			m.marker.setZIndexOffset(on ? 2000 : 1000);
			m.marker.setTooltipContent(`<b>${esc(rep.full_name)}</b><br>${s.label} · ${esc(seen(rep.located_on))}`);
			glide(m, [[rep.latitude, rep.longitude]]);
		}
		for (const [name, m] of markers) {
			if (keep.has(name)) continue;
			cancelAnimationFrame(m.anim);
			rep_layer.removeLayer(m.marker);
			markers.delete(name);
		}
	}

	// Move a marker through these points in order - the fixes the phone actually took - easing
	// along each leg, so the rider follows the road it reported instead of cutting a corner.
	function glide(m, points) {
		const last = points[points.length - 1];
		if (!last || (m.target[0] === last[0] && m.target[1] === last[1])) return;
		m.target = last;
		cancelAnimationFrame(m.anim);
		const from = m.marker.getLatLng();
		const legs = [];
		let prev = [from.lat, from.lng];
		for (const p of points) {
			const d = map.distance(prev, p);
			if (d > 0.5) legs.push({ from: prev, to: p, d });
			prev = p;
		}
		if (!legs.length) return;
		const total = legs.reduce((t, l) => t + l.d, 0);
		const moved = legs.filter((l) => l.d > 8);
		if (is_past() || document.visibilityState !== 'visible' || total > GLIDE_MAX_M) {
			if (moved.length) set_heading(m, bearing(moved[moved.length - 1].from, moved[moved.length - 1].to));
			m.marker.setLatLng(last);
			return;
		}
		const duration = Math.min(GLIDE_MAX_MS, Math.max(700, total * 12));
		const t0 = performance.now();
		const step = (now) => {
			let along = Math.min(1, (now - t0) / duration);
			along = along < 0.5 ? 2 * along * along : 1 - Math.pow(-2 * along + 2, 2) / 2;
			let left = along * total;
			for (const leg of legs) {
				if (left <= leg.d || leg === legs[legs.length - 1]) {
					// Turn to face each leg as the rider starts along it, as a ride app's car does.
					if (leg !== m.leg) {
						m.leg = leg;
						if (leg.d > 3) set_heading(m, bearing(leg.from, leg.to));
					}
					const k = Math.min(1, left / leg.d);
					m.marker.setLatLng([leg.from[0] + (leg.to[0] - leg.from[0]) * k,
						leg.from[1] + (leg.to[1] - leg.from[1]) * k]);
					break;
				}
				left -= leg.d;
			}
			if (now - t0 < duration) m.anim = requestAnimationFrame(step);
		};
		m.anim = requestAnimationFrame(step);
	}

	// Turned the short way round: from 350° to 10° is twenty degrees clockwise, not a full spin
	// back through south. The angle is kept unwrapped so the CSS transition takes that path.
	function set_heading(m, degrees) {
		const was = m.heading == null ? degrees : m.heading;
		const delta = ((degrees - was) % 360 + 540) % 360 - 180;
		m.heading = was + delta;
		const el = m.marker.getElement && m.marker.getElement();
		const body = el && el.querySelector('.fml-rider-body');
		if (body) body.style.transform = `rotate(${m.heading}deg)`;
	}

	function fit_reps(force) {
		if (fitted && !force) return;
		const points = state.reps.filter((r) => r.latitude != null).map((r) => [r.latitude, r.longitude]);
		if (!points.length) return;
		map.fitBounds(points, { padding: [60, 60], maxZoom: 15 });
		fitted = true;
	}

	function select(name) {
		state.selected = name;
		render_reps();
		const rep = state.reps.find((r) => r.name === name);
		if (rep && rep.latitude != null) map.setView([rep.latitude, rep.longitude], Math.max(map.getZoom(), 15));
		load_day();
	}

	function load_day() {
		const name = state.selected;
		if (!name) return Promise.resolve();
		state.day_loaded_at = Date.now();
		return frappe.call({ method: `${METHOD}.day`, args: { field_user: name, date: state.date || null } }).then((r) => {
			if (state.selected !== name) return;
			state.day = r.message;
			// Part of the road is still drawn straight because the matching server was asked for
			// only so much at once: read it again on the next refresh, not in fifteen seconds.
			if (state.day && state.day.road_segments && !state.day.road_complete) state.day_loaded_at = 0;
			draw_day();
		});
	}

	// A push for the selected rep: draw on from the end of the road while the next read is due.
	function extend_tail(points) {
		if (!state.day || is_past() || !points.length) return;
		const latlngs = points.map((p) => [p[0], p[1]]);
		if (!tail) {
			const path = state.day.path || [];
			const end = path.length ? [path[path.length - 1][0], path[path.length - 1][1]] : null;
			tail = L.polyline(end ? [end].concat(latlngs) : latlngs,
				{ color: '#2563EB', weight: 5, opacity: 0.8, lineCap: 'round', lineJoin: 'round' }).addTo(day_layer);
		} else {
			latlngs.forEach((ll) => tail.addLatLng(ll));
		}
	}

	// ---------------------------------------------------------------- a rep's day
	function draw_day() {
		day_layer.clearLayers();
		tail = null;
		const day = state.day;
		const $banner = $root.find('.fml-banner');
		const rep = state.reps.find((r) => r.name === state.selected);
		const has_path = !!day && day.path.length > 1;
		const stops = day ? day.visits.filter((v) => v.check_in_latitude != null) : [];
		if (!has_path && !stops.length) {
			$banner.removeClass('hidden').find('span')
				.text(is_past() ? __('{0} has no route recorded on {1}.', [rep ? rep.full_name : '', day_label()])
					: __('{0} has no route recorded today.', [rep ? rep.full_name : '']));
			return;
		}
		$banner.addClass('hidden');
		if (has_path) {
			// The phone reports only while the app is open. Where it went quiet for a while, the
			// two ends are joined faintly and dashed - "we don't know the road here" - instead of
			// a confident blue line straight across the city.
			// Along the roads where the matching server could place them; the raw fixes otherwise.
			const road = day.road_segments && day.road_segments.length === (day.segments || []).length
				? day.road_segments : null;
			const segments = (road || (day.segments && day.segments.length ? day.segments : [day.path]))
				.map((seg) => seg.map((p) => [p[0], p[1]]));
			segments.forEach((line, i) => {
				if (i > 0) {
					const prev = segments[i - 1];
					L.polyline([prev[prev.length - 1], line[0]], { color: '#94A3B8', weight: 3, opacity: 0.9,
						dashArray: '4 8', lineCap: 'round' })
						.bindTooltip(__('No location recorded in between'), { sticky: true })
						.addTo(day_layer);
				}
				if (line.length < 2) return;
				L.polyline(line, { color: '#fff', weight: 9, opacity: 0.95, lineCap: 'round', lineJoin: 'round' }).addTo(day_layer);
				L.polyline(line, { color: '#2563EB', weight: 5, lineCap: 'round', lineJoin: 'round' }).addTo(day_layer);
			});
		}
		stops.forEach((v, i) => {
			L.marker([v.check_in_latitude, v.check_in_longitude], {
				icon: L.divIcon({ className: 'fml-icon', html: `<span class="fml-stop">${i + 1}</span>`,
					iconSize: [22, 22], iconAnchor: [11, 11] }),
				zIndexOffset: 1500,
			}).bindTooltip(`${i + 1}. ${esc(v.outlet_name)}<br>${clock(v.check_in_time)}`
				+ (v.order_value ? ` · ${rupees(v.order_value)}` : ''), { direction: 'top' })
				.addTo(day_layer);
		});
	}

	function fit_day() {
		const day = state.day;
		if (!day) return;
		const points = day.path.map((p) => [p[0], p[1]])
			.concat(day.visits.filter((v) => v.check_in_latitude != null)
				.map((v) => [v.check_in_latitude, v.check_in_longitude]));
		if (points.length) map.fitBounds(points, { padding: [60, 60], maxZoom: 17 });
	}

	// ---------------------------------------------------------------- shops
	let shop_timer = null;
	function load_shops() {
		clearTimeout(shop_timer);
		shop_timer = setTimeout(() => {
			if (!state.show_shops) return;
			const b = map.getBounds();
			frappe.call(`${METHOD}.outlets`, {
				south: b.getSouth(), west: b.getWest(), north: b.getNorth(), east: b.getEast(),
				territory: state.territory || null, beat: state.beat || null,
				approval_status: state.approval_status || null, channel: state.channel || null,
				field_user: state.field_user || null, date: state.date || null,
			}).then((r) => {
				shops = (r.message || {}).outlets || [];
				draw_shops();
			});
		}, 250);
	}

	function shop_card(o) {
		const pill = {
			Approved: ['#DCFCE7', '#002109', '#16A34A', __('Approved')],
			Rejected: ['#FEE2E2', '#93000B', '#DC2626', __('Rejected')],
		}[o.approval_status] || ['#FEF3C7', '#2F1500', '#D97706', __('Pending approval')];
		const meta = [o.channel, o.territory || o.city].filter(Boolean).map(esc).join(' • ');
		return `<div class="fml-shopcard">
			<h3>${esc(o.outlet_name)}</h3>
			${meta ? `<p>${meta}</p>` : ''}
			<span class="fml-pill" style="background:${pill[0]};color:${pill[1]}"><i style="background:${pill[2]}"></i>${pill[3]}</span>
			<div class="fml-shopcard-foot">
				<span>${o.visited_today ? __('Visited today at {0}', [clock(o.visited_at)]) : __('Not visited today')}</span>
				<a href="/app/fieldmate-outlet/${encodeURIComponent(o.name)}" data-shop="${esc(o.name)}">${__('Open shop')}</a>
			</div>
		</div>`;
	}

	// The popup lives in Leaflet's pane, outside $root, so its link is caught on the map element.
	$(map.getContainer()).on('click', '.fml-shopcard a[data-shop]', function (e) {
		e.preventDefault();
		frappe.set_route('Form', 'FieldMate Outlet', $(this).data('shop'));
	});

	// Grid clustering: shops falling in the same square of screen pixels become one counted
	// marker until the map is zoomed in far enough to tell them apart.
	function draw_shops() {
		shop_layer.clearLayers();
		if (!state.show_shops) return;
		const zoom = map.getZoom();
		const cells = new Map();
		for (const o of shops) {
			const pt = map.project([o.latitude, o.longitude], zoom);
			const key = zoom >= CLUSTER_BELOW_ZOOM ? o.name
				: `${Math.floor(pt.x / CLUSTER_PX)}:${Math.floor(pt.y / CLUSTER_PX)}`;
			if (!cells.has(key)) cells.set(key, []);
			cells.get(key).push(o);
		}
		for (const group of cells.values()) {
			if (group.length === 1) {
				const o = group[0];
				const on = state.selected_shop === o.name;
				L.marker([o.latitude, o.longitude], {
					icon: L.divIcon({ className: 'fml-icon', html: shop_pin_html(SHOP_COLOUR[shop_state(o)], on),
						iconSize: [26, 32], iconAnchor: [13, 32] }),
					zIndexOffset: on ? 900 : 0,
				}).on('click', () => {
					state.selected_shop = o.name;
					shop_popup = L.popup({ className: 'fml-popup', offset: [0, -28], maxWidth: 280, minWidth: 240 })
						.setLatLng([o.latitude, o.longitude]).setContent(shop_card(o)).openOn(map);
					draw_shops();
				}).addTo(shop_layer);
				continue;
			}
			const lat = group.reduce((t, o) => t + o.latitude, 0) / group.length;
			const lng = group.reduce((t, o) => t + o.longitude, 0) / group.length;
			const size = group.length < 10 ? 32 : group.length < 100 ? 38 : 46;
			L.marker([lat, lng], {
				icon: L.divIcon({ className: 'fml-icon',
					html: `<span class="fml-cluster" style="width:${size}px;height:${size}px">${group.length}</span>`,
					iconSize: [size, size], iconAnchor: [size / 2, size / 2] }),
			}).on('click', () => map.fitBounds(group.map((o) => [o.latitude, o.longitude]), { padding: [40, 40] }))
				.addTo(shop_layer);
		}
	}

	map.on('popupclose', (e) => {
		if (e.popup === shop_popup) {
			state.selected_shop = null;
			shop_popup = null;
			draw_shops();
		}
	});
	map.on('moveend', load_shops);
	map.on('zoomend', draw_shops);

	// ---------------------------------------------------------------- live clock
	function update_clock() {
		if (!state.updated_at) return;
		const s = moment().diff(state.updated_at, 'seconds');
		const text = s < 5 ? __('Updated just now')
			: s < 60 ? __('Updated {0}s ago', [s]) : __('Updated {0} min ago', [Math.floor(s / 60)]);
		$root.find('.fml-updated').text(state.live.uploads_paused && !is_past()
			? `${text} · ${__('Location uploads are paused in FieldMate Settings')}` : text);
	}
	setInterval(update_clock, 1000);

	function on_this_page() {
		return document.visibilityState === 'visible' && frappe.get_route_str() === 'fieldmate-live-map';
	}

	function refresh_live() {
		if (is_past() || !on_this_page()) return;
		load_reps();
		if (state.selected && Date.now() - state.day_loaded_at >= Math.max(DAY_REFRESH_MS, state.live.refresh_seconds * 1000)) {
			load_day();
		}
	}

	let refresh_timer = null;
	function start_refresh() {
		clearInterval(refresh_timer);
		refresh_timer = setInterval(refresh_live, Math.max(5, state.live.refresh_seconds || 10) * 1000);
	}
	start_refresh();

	// ---------------------------------------------------------------- pushed fixes
	// A rep's phone uploads; the server sends the new fixes here at once if this manager may see
	// them. The marker glides through them and the selected rep's line grows, without a poll.
	let render_due = null;
	function render_soon() {
		if (render_due) return;
		render_due = setTimeout(() => { render_due = null; render_reps(); }, 1500);
	}

	function on_moved(msg) {
		if (!msg || is_past()) return;
		const rep = state.reps.find((r) => r.name === msg.field_user);
		if (!rep) return;
		if (rep.located_on && msg.located_on && msg.located_on < rep.located_on) return;
		Object.assign(rep, { latitude: msg.latitude, longitude: msg.longitude,
			located_on: msg.located_on, accuracy_m: msg.accuracy_m });
		if (rep.status !== 'on_visit' && rep.day_open) rep.status = 'active';
		const m = markers.get(rep.name);
		const points = (msg.points || []).map((p) => [p[0], p[1]]);
		if (m) glide(m, points.length ? points : [[msg.latitude, msg.longitude]]);
		if (state.selected === rep.name) extend_tail(msg.points || []);
		state.updated_at = moment();
		update_clock();
		render_soon();
	}
	if (frappe.realtime && frappe.realtime.on) frappe.realtime.on('fieldmate_rep_moved', on_moved);

	// Coming back to the tab: catch up at once rather than at the next tick.
	document.addEventListener('visibilitychange', () => { if (on_this_page()) refresh_live(); });

	load_options().then(reload);
}

frappe.pages['fieldmate-live-map'].on_page_show = function () {
	// The map was laid out while hidden if the page was opened in the background.
	window.dispatchEvent(new Event('resize'));
};

$(`<style>
.fml-page .page-body.container, .fml-page .container.page-body { max-width: 100%; }
.fml-page .layout-main-section-wrapper, .fml-page .layout-main-section { padding: 0; margin: 0; }
.fml-page .layout-main-section { background: transparent; border: 0; box-shadow: none; }
.fml { --b: #E2E8F0; --ink: #0F172A; --muted: #475569; --outline: #64748B; --soft: #F1F5F9;
	--blue: #2563EB; display: flex; flex-direction: column;
	height: calc(100vh - var(--navbar-height, 48px) - 24px); min-height: 640px; background: #F8FAFC;
	color: var(--ink); font-size: 13px; border: 1px solid var(--b); border-radius: 12px; overflow: hidden; margin-top: 12px; }
.fml button { font: inherit; }
.fml .hidden { display: none !important; }
.fml-head { background: #fff; border-bottom: 1px solid var(--b); padding: 8px 16px; display: flex;
	flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 12px; }
.fml-title { display: flex; align-items: center; gap: 12px; }
.fml-title h1 { font-size: 20px; line-height: 28px; font-weight: 600; letter-spacing: -.2px; margin: 0; color: var(--ink); }
.fml-sep { color: var(--b); }
.fml-subtitle { font-size: 12px; color: var(--muted); }
.fml-kpis { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
.fml-kpi { display: flex; align-items: center; gap: 6px; padding: 4px 12px; border-radius: 10px;
	background: #F8FAFC; border: 1px solid var(--b); }
.fml-kpi b { font-size: 14px; font-weight: 600; font-variant-numeric: tabular-nums; }
.fml-kpi span { font-size: 12px; color: var(--muted); }
.fml-kpi-icon { width: 24px; height: 24px; border-radius: 50%; display: grid; place-items: center; }
.fml-kpi-total { background: #DBE1FF; }
.fml-kpi-total span, .fml-kpi-total b { color: #00174B; }
.fml-main { flex: 1; display: flex; min-height: 0; }
.fml-mapcol { flex: 1; display: flex; flex-direction: column; min-width: 0; border-right: 1px solid var(--b); }
.fml-filters { background: #fff; border-bottom: 1px solid var(--b); padding: 8px 16px; display: flex;
	flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px; z-index: 2; }
.fml-filter-row, .fml-live-row { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
.fml-filters select { height: 30px; border: 1px solid var(--b); border-radius: 8px; background-color: #fff;
	font-size: 12px; color: var(--ink); padding: 0 26px 0 8px; max-width: 190px; cursor: pointer; }
.fml-filters select:focus { border-color: var(--blue); outline: none; box-shadow: 0 0 0 1px var(--blue); }
.fml-filters .fml-date { height: 30px; border: 1px solid var(--b); border-radius: 8px; background: #fff;
	font-size: 12px; color: var(--ink); padding: 0 8px; }
.fml-filters .fml-date:focus { border-color: var(--blue); outline: none; box-shadow: 0 0 0 1px var(--blue); }
.fml-link { border: 0; background: none; color: var(--blue); font-size: 12px; font-weight: 500;
	padding: 4px 8px; border-radius: 8px; cursor: pointer; }
.fml-link:hover { background: #DBE1FF; }
.fml-live { display: inline-flex; align-items: center; gap: 4px; padding: 2px 8px; border-radius: 999px;
	background: #DCFCE7; color: #002109; font-size: 11px; font-weight: 600; }
.fml-live i { width: 8px; height: 8px; border-radius: 50%; background: #16A34A; animation: fml-pulse 1.8s ease-in-out infinite; }
@keyframes fml-pulse { 0%, 100% { opacity: 1; transform: scale(1); } 50% { opacity: .45; transform: scale(1.25); } }
.fml-updated { font-size: 12px; color: var(--muted); font-variant-numeric: tabular-nums; }
.fml-iconbtn { width: 32px; height: 32px; border-radius: 8px; border: 1px solid var(--b); background: #fff;
	display: grid; place-items: center; color: var(--ink); cursor: pointer; }
.fml-iconbtn:hover { background: var(--soft); }
.fml-viewport { position: relative; flex: 1; min-height: 480px; }
.fml-map { position: absolute; inset: 0; background: #eef1f5; }
.fml-map .leaflet-tile-pane { filter: grayscale(.75) brightness(1.05) contrast(.92); }
.fml-banner { position: absolute; top: 16px; left: 50%; transform: translateX(-50%); z-index: 500;
	background: #fff; border: 1px solid var(--b); border-radius: 12px; padding: 8px 16px;
	display: flex; align-items: center; gap: 8px; font-size: 12px; color: #D97706;
	box-shadow: 0 4px 12px rgba(15,23,42,.08); }
.fml-banner span { color: var(--ink); }
.fml-controls { position: absolute; right: 16px; top: 16px; z-index: 500; display: flex; flex-direction: column; gap: 8px; }
.fml-zoom { display: flex; flex-direction: column; background: #fff; border: 1px solid var(--b); border-radius: 10px;
	box-shadow: 0 4px 12px rgba(15,23,42,.08); overflow: hidden; }
.fml-zoom button, .fml-ctl { width: 36px; height: 36px; display: grid; place-items: center; border: 0;
	background: #fff; color: var(--ink); cursor: pointer; }
.fml-zoom button:first-child { border-bottom: 1px solid var(--b); }
.fml-zoom button:hover, .fml-ctl:hover { background: var(--soft); }
.fml-ctl { border: 1px solid var(--b); border-radius: 10px; box-shadow: 0 4px 12px rgba(15,23,42,.08); }
.fml-ctl.is-on { border-color: var(--blue); color: var(--blue); }
.fml-legend { position: absolute; left: 16px; bottom: 16px; z-index: 500; width: 240px; background: #fff;
	border: 1px solid var(--b); border-radius: 12px; box-shadow: 0 4px 12px rgba(15,23,42,.08); overflow: hidden; }
.fml-legend-head { width: 100%; display: flex; align-items: center; justify-content: space-between; padding: 8px 12px;
	border: 0; background: #fff; font-size: 12px; font-weight: 500; color: var(--ink); cursor: pointer; }
.fml-legend-head:hover { background: var(--soft); }
.fml-legend .fml-chev { color: var(--muted); display: inline-flex; transition: transform 180ms; }
.fml-legend.is-closed .fml-chev { transform: rotate(180deg); }
.fml-legend.is-closed .fml-legend-body { display: none; }
.fml-legend-body { padding: 4px 12px 12px; border-top: 1px solid var(--b); }
.fml-legend-body p { font-size: 11px; font-weight: 600; letter-spacing: .2px; text-transform: uppercase;
	color: var(--outline); margin: 6px 0 4px; }
.fml-legend-split { border-top: 1px solid var(--b); padding-top: 8px; }
.fml-legend-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 4px 8px; }
.fml-legend-grid span { display: flex; align-items: center; gap: 6px; font-size: 12px; }
.fml-legend-grid i { width: 10px; height: 10px; border-radius: 50%; flex-shrink: 0; }
.fml-side { width: 360px; flex-shrink: 0; background: #fff; display: flex; flex-direction: column; min-height: 0; }
.fml-side-head { padding: 16px; border-bottom: 1px solid var(--b); display: flex; flex-direction: column; gap: 12px; }
.fml-side-title { display: flex; align-items: center; justify-content: space-between; }
.fml-side-title h2 { font-size: 16px; line-height: 22px; font-weight: 600; margin: 0; color: var(--ink); }
.fml-count { font-size: 12px; color: var(--muted); font-variant-numeric: tabular-nums; }
.fml-search { position: relative; display: flex; align-items: center; margin: 0; color: var(--outline); }
.fml-search svg { position: absolute; left: 12px; pointer-events: none; }
.fml-search input { width: 100%; height: 36px; padding: 0 12px 0 36px; border-radius: 8px; border: 1px solid var(--b);
	background: #F8FAFC; font-size: 13px; color: var(--ink); }
.fml-search input:focus { background: #fff; border-color: var(--blue); outline: none; box-shadow: 0 0 0 1px var(--blue); }
.fml-tabs { display: flex; gap: 4px; padding: 4px; background: var(--soft); border: 1px solid var(--b); border-radius: 8px; }
.fml-tabs button { flex: 1; border: 0; background: none; padding: 4px 2px; border-radius: 6px; font-size: 11px;
	font-weight: 600; color: var(--muted); white-space: nowrap; cursor: pointer; }
.fml-tabs button span { font-variant-numeric: tabular-nums; }
.fml-tabs button:hover { color: var(--ink); }
.fml-tabs button.is-on { background: #fff; color: var(--ink); box-shadow: 0 1px 2px rgba(15,23,42,.08); }
.fml-list { flex: 1; overflow-y: auto; padding: 12px; display: flex; flex-direction: column; gap: 8px; }
.fml-card { border: 1px solid var(--b); border-radius: 12px; padding: 12px; background: #fff; cursor: pointer;
	transition: border-color 120ms ease-out; }
.fml-card:hover { border-color: var(--blue); }
.fml-card.is-selected { border: 2px solid var(--blue); padding: 11px; box-shadow: 0 1px 3px rgba(15,23,42,.06); }
.fml-card-top { display: flex; align-items: flex-start; justify-content: space-between; gap: 8px; }
.fml-who { display: flex; align-items: center; gap: 8px; min-width: 0; }
.fml-avatar { width: 36px; height: 36px; border-radius: 50%; display: grid; place-items: center;
	font-size: 13px; font-weight: 600; flex-shrink: 0; }
.fml-who-text { min-width: 0; }
.fml-who-text h3 { font-size: 14px; line-height: 20px; font-weight: 600; margin: 0; color: var(--ink);
	white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.fml-who-text p { font-size: 12px; color: var(--muted); margin: 0; }
.fml-pill { display: inline-flex; align-items: center; gap: 4px; padding: 2px 8px; border-radius: 999px;
	font-size: 11px; font-weight: 600; white-space: nowrap; flex-shrink: 0; }
.fml-pill i { width: 6px; height: 6px; border-radius: 50%; }
.fml-figures { display: flex; gap: 16px; margin-top: 8px; font-size: 12px; font-variant-numeric: tabular-nums; }
.fml-more { margin-top: 8px; padding-top: 8px; border-top: 1px solid var(--b); display: flex; flex-direction: column; gap: 8px; }
.fml-more-row { display: flex; align-items: center; justify-content: space-between; gap: 8px; font-size: 12px; color: var(--muted); }
.fml-at { color: var(--blue); font-size: 11px; font-weight: 600; text-align: right; }
.fml-actions { display: flex; gap: 8px; }
.fml-btn-primary { flex: 1; border: 0; border-radius: 8px; padding: 6px 8px; background: #004AC6; color: #fff;
	font-size: 12px; font-weight: 500; cursor: pointer; }
.fml-btn-primary:hover { background: var(--ink); }
.fml-btn { border: 1px solid var(--b); border-radius: 8px; padding: 6px 10px; background: #fff; color: var(--ink);
	font-size: 12px; font-weight: 500; cursor: pointer; }
.fml-btn:hover { background: var(--soft); }
.fml-empty { padding: 24px; display: flex; flex-direction: column; align-items: center; text-align: center; gap: 8px; }
.fml-empty-icon { width: 48px; height: 48px; border-radius: 50%; background: var(--soft); color: var(--outline);
	display: grid; place-items: center; }
.fml-empty h3 { font-size: 14px; font-weight: 600; margin: 4px 0 0; color: var(--ink); }
.fml-empty p { font-size: 12px; color: var(--muted); margin: 0; max-width: 280px; }
.fml-nomatch { padding: 32px 0; text-align: center; font-size: 12px; color: var(--muted); }
.fml-icon { background: none; border: 0; }
.fml-rider { position: relative; width: 40px; height: 40px; display: grid; place-items: center; }
.fml-rider-halo { position: absolute; left: 50%; top: 50%; width: 22px; height: 22px; margin: -11px 0 0 -11px;
	border-radius: 50%; background: var(--sc); opacity: .28; }
.fml-rider.is-moving .fml-rider-halo { opacity: .55; animation: fml-ping 1.6s ease-out infinite; }
@keyframes fml-ping { 0% { transform: scale(.7); opacity: .6; } 80%, 100% { transform: scale(2.1); opacity: 0; } }
.fml-rider-body { position: relative; width: 20px; height: 33px; transition: transform 450ms ease; transform-origin: 50% 50%;
	filter: drop-shadow(0 1px 1.5px rgba(15,23,42,.35)); }
.fml-rider-body svg { display: block; }
.fml-rider:hover .fml-rider-body, .fml-rider.is-selected .fml-rider-body { width: 24px; height: 40px; }
.fml-rider.is-selected .fml-rider-body svg, .fml-rider:hover .fml-rider-body svg { width: 24px; height: 40px; }
.fml-rider-name { position: absolute; top: 100%; left: 50%; transform: translate(-50%, -4px); padding: 0 5px; border-radius: 999px;
	background: rgba(255,255,255,.92); box-shadow: 0 1px 2px rgba(15,23,42,.15); font-size: 10px; font-weight: 600;
	color: #0F172A; white-space: nowrap; line-height: 15px; pointer-events: none; }
.fml-rider.is-selected .fml-rider-name { background: var(--sc); color: #fff; }
.fml-shop-pin { transition: transform 120ms; transform-origin: bottom center; }
.fml-shop-pin:hover { transform: scale(1.1); }
.fml-shop-pin.is-selected { transform: scale(1.25); }
.fml-cluster { display: grid; place-items: center; border-radius: 50%; background: #0F172A; color: #fff;
	border: 2px solid #fff; box-shadow: 0 4px 12px rgba(15,23,42,.25); font-size: 11px; font-weight: 600;
	font-variant-numeric: tabular-nums; }
.fml-stop { width: 22px; height: 22px; border-radius: 50%; background: #2563EB; color: #fff; border: 2px solid #fff;
	display: grid; place-items: center; font-size: 11px; font-weight: 600; box-shadow: 0 1px 3px rgba(15,23,42,.3); }
.fml-popup .leaflet-popup-content-wrapper { border-radius: 12px; border: 1px solid #E2E8F0; padding: 0;
	box-shadow: 0 4px 12px rgba(15,23,42,.12); }
.fml-popup .leaflet-popup-content { margin: 12px; }
.fml-popup a.leaflet-popup-close-button { top: 8px; right: 8px; color: #64748B; }
.fml-shopcard h3 { font-size: 13px; font-weight: 600; margin: 0 16px 0 0; color: #0F172A; }
.fml-shopcard p { font-size: 12px; color: #475569; margin: 2px 0 8px; }
.fml-shopcard-foot { margin-top: 8px; padding-top: 8px; border-top: 1px solid #E2E8F0; display: flex;
	align-items: center; justify-content: space-between; gap: 8px; font-size: 12px; color: #475569; }
.fml-shopcard-foot a { color: #2563EB; font-weight: 500; white-space: nowrap; }
@media (max-width: 1100px) {
	.fml { height: auto; }
	.fml-main { flex-direction: column; }
	.fml-viewport { min-height: 520px; }
	.fml-side { width: 100%; }
	.fml-list { max-height: 520px; }
}
</style>`).appendTo(document.head);
