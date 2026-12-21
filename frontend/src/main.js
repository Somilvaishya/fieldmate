import { createApp } from 'vue'
import { createRouter, createWebHashHistory } from 'vue-router'
import App from './App.vue'
import Login from './screens/Login.vue'
import Today from './screens/Today.vue'
import Outlets from './screens/Outlets.vue'
import OutletDetail from './screens/OutletDetail.vue'
import OutletNew from './screens/OutletNew.vue'
import Beats from './screens/Beats.vue'
import DayStart from './screens/DayStart.vue'
import DayEnd from './screens/DayEnd.vue'
import VisitCheckIn from './screens/VisitCheckIn.vue'
import Visit from './screens/Visit.vue'
import VisitChecklist from './screens/VisitChecklist.vue'
import VisitMerchandising from './screens/VisitMerchandising.vue'
import VisitCheckOut from './screens/VisitCheckOut.vue'
import { startLanguage } from './lib/i18n'
import { getMeta } from './db'
import * as role from './stores/role'
import './style.css'

// The language before the first screen draws. A rep who set Hindi must not watch the app render
// in English and then switch - and `getMeta` is the cached profile, so this works with no signal.
getMeta('profile')
  .then((profile) => startLanguage(profile?.language))
  .catch(() => startLanguage(null))

const router = createRouter({
  // Hash routing: every deep link is still a request for /fieldmate/ itself, so no
  // server-side rewrite is needed and the service worker can serve it offline.
  history: createWebHashHistory(),
  routes: [
    // Home depends on who is signed in; the guard below sends `/` to the right one.
    { path: '/', component: Today, name: 'home' },
    { path: '/login', component: Login, name: 'login' },
    { path: '/today', component: Today, name: 'today' },
    { path: '/outlets', component: Outlets, name: 'outlets' },
    { path: '/outlet/new', component: OutletNew, name: 'outlet-new' },
    { path: '/outlet/:name', component: OutletDetail, name: 'outlet' },
    { path: '/beats', component: Beats, name: 'beats' },
    // Loaded on demand: Leaflet is the biggest thing in the app and only this screen needs it.
    { path: '/map', component: () => import('./screens/RouteMap.vue'), name: 'route-map' },
    { path: '/day/start', component: DayStart, name: 'day-start' },
    { path: '/day/end', component: DayEnd, name: 'day-end' },

    // The visit is one flow with one open record, so the sub-screens carry no id of their
    // own - they act on whichever visit is currently open. That keeps a reloaded phone from
    // landing on a checklist for a visit it has already closed.
    { path: '/visit/start/:name', component: VisitCheckIn, name: 'visit-start' },
    { path: '/visit/:uuid', component: Visit, name: 'visit' },
    { path: '/visit/:uuid/checklist', component: VisitChecklist, name: 'visit-checklist' },
    { path: '/visit/:uuid/shelf', component: VisitMerchandising, name: 'visit-merchandising' },
    { path: '/visit/:uuid/finish', component: VisitCheckOut, name: 'visit-checkout' },

    // The order, which is four views of one cart rather than four screens. The outlet is in the
    // path because a rep walking a beat can have a part-built order at more than one shop, and the
    // cart is keyed by outlet in IndexedDB for exactly that reason - a deep link back into
    // /order/FM-OUT-00042/cart after the app was killed finds the same basket.
    //
    // Loaded on demand, unlike every route above. These four pull in the scheme engine and a
    // catalogue of several hundred SKUs, and a rep opening Today on a four-year-old Android should
    // not be paying for the order screens to get there - the cold-open budget is 2 seconds. It also
    // means a missing screen is a broken route rather than a broken app while these are being built.
    // The way into a primary order. A retailer order starts from a shop on a planned beat; this
    // one starts from the handful of parties a rep sells through.
    { path: '/parties', component: () => import('./screens/Parties.vue'), name: 'parties' },
    { path: '/order/:outlet', component: () => import('./screens/OrderCatalogue.vue'), name: 'order-catalogue' },
    { path: '/order/:outlet/cart', component: () => import('./screens/OrderCart.vue'), name: 'order-cart' },
    { path: '/order/:outlet/schemes', component: () => import('./screens/OrderSchemes.vue'), name: 'order-schemes' },
    { path: '/order/:outlet/review', component: () => import('./screens/OrderReview.vue'), name: 'order-review' },

    // Phase 5. The stock check belongs to a shop, so it carries the shop in the path.
    { path: '/stock/:outlet', component: () => import('./screens/StockCheck.vue'), name: 'stock-check' },

    // Phase 6. Outstanding belongs to a shop; the deposit belongs to the rep's own satchel and
    // so carries no id - there is one of those, and naming it in a URL would only invite a
    // stale link into somebody else's cash.
    { path: '/outstanding/:outlet', component: () => import('./screens/Outstanding.vue'), name: 'outstanding' },
    { path: '/collect/:outlet', component: () => import('./screens/CollectionEntry.vue'), name: 'collect' },
    { path: '/deposit', component: () => import('./screens/DepositDeclare.vue'), name: 'deposit' },

    // Phase 7. Both belong to the rep rather than to a shop or a day, so neither takes an id.
    // Performance is a read of last night's snapshot; the expense claim reads the trail for
    // whichever day it is asked about, which is why the date is a control on the screen and
    // not a parameter in the URL.
    { path: '/performance', component: () => import('./screens/MyPerformance.vue'), name: 'performance' },
    { path: '/expense', component: () => import('./screens/ExpenseClaim.vue'), name: 'expense' },

    // Phase 8. The cockpit is today's own figures, counted live; everything with a month in it
    // reads the snapshot. It takes no id for the same reason the two above do not - a rep has
    // one day, and naming it in a URL would invite a stale link into yesterday's.
    { path: '/cockpit', component: () => import('./screens/DayCockpit.vue'), name: 'cockpit' },

    // The three the bottom bar needs. None of them takes an id: they are the rep's own lists,
    // and a rep has exactly one of each.
    { path: '/orders', component: () => import('./screens/Orders.vue'), name: 'orders' },
    // One order in full, with its lines and the way to cancel it. The list sends a count of
    // lines and never the lines themselves, so this reads `order.detail` for itself.
    { path: '/orders/:name', component: () => import('./screens/OrderDetail.vue'), name: 'order-detail' },
    // The season book. Its own screen rather than a tab on the orders list, because what a
    // booking is read for - the advance still to collect - is not what an order is read for,
    // and the figures behind it are not on the order document at all.
    { path: '/bookings', component: () => import('./screens/Bookings.vue'), name: 'bookings' },
    { path: '/showcase', component: () => import('./screens/Showcase.vue'), name: 'showcase' },
    { path: '/money', component: () => import('./screens/Money.vue'), name: 'money' },
    { path: '/me', component: () => import('./screens/Me.vue'), name: 'me' },
    // The two screens behind it. The password is a sheet on Me, not a screen of its own.
    { path: '/me/details', component: () => import('./screens/MyDetails.vue'), name: 'me-details' },
    { path: '/me/phone', component: () => import('./screens/PhoneReady.vue'), name: 'me-phone' },

    // The manager's two. A manager has no Desk, so these hold every decision they used to take
    // there. `manager` marks them for the guard below - the server refuses a rep anyway, but a
    // rep should land somewhere useful rather than on a screen of refusals.
    { path: '/team', component: () => import('./screens/Team.vue'), name: 'team',
      meta: { manager: true } },
    { path: '/team/:rep', component: () => import('./screens/TeamMember.vue'), name: 'team-member',
      meta: { manager: true } },
    { path: '/approvals', component: () => import('./screens/Approvals.vue'), name: 'approvals',
      meta: { manager: true } },
    // The month and the routes. The rep and the beat are in the path because a manager links
    // from one to the other; the month stays a query so the back button keeps it.
    { path: '/plan', component: () => import('./screens/Plan.vue'), name: 'plan',
      meta: { manager: true } },
    { path: '/plan/rep/:rep', component: () => import('./screens/PlanRep.vue'), name: 'plan-rep',
      meta: { manager: true } },
    { path: '/plan/beat/:name', component: () => import('./screens/BeatEdit.vue'), name: 'plan-beat',
      meta: { manager: true } },
  ],
})

router.beforeEach(async (to) => {
  await role.ready()
  if (to.name === 'home') return role.homeRoute.value
  if (to.meta.manager && !role.isManager.value) return '/today'
  return true
})

createApp(App).use(router).mount('#app')
