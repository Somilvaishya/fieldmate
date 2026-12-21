import { getMeta } from '../db'
import { t } from './i18n'

/**
 * The lines burned into the bottom of every photo the phone sends: where, exactly where, when,
 * and who took it.
 *
 * One place builds them, so a selfie, a shopfront, a shelf and a new shop all read the same way and
 * a manager learns the layout once. The place is a name we already hold - the shop and its city,
 * or the rep's territory for the start of the day - and never the answer of a map service: that
 * would send where the rep is standing to a third party, and say nothing offline.
 *
 * It is a convenience for the person reading the photo, not proof. The phone's own clock and fix
 * are what is drawn, and an edited picture can say anything. The evidence is the record beside it
 * on the server: the visit's position, its distance from the shop, `clock_corrected`.
 */

const WEEKDAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat']
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

/**
 * "Fri, 18 Dec 2026  17:04:18", on the phone's own clock.
 *
 * Written out rather than asked of `toLocaleString`: the commas and spacing that gives differ from
 * one phone's browser to the next, and a stamp that reads differently on every handset is one a
 * manager has to stop and decode.
 */
export function stampTime(at = new Date()) {
  const two = (n) => String(n).padStart(2, '0')
  const day = `${WEEKDAYS[at.getDay()]}, ${two(at.getDate())} ${MONTHS[at.getMonth()]} ` +
              `${at.getFullYear()}`
  const time = `${two(at.getHours())}:${two(at.getMinutes())}:${two(at.getSeconds())}`
  return `${day}  ${time}`
}

/** A shop as a person says it: "Mohan Kirana, Delhi". */
export function shopPlace(outlet) {
  if (!outlet) return ''
  const name = outlet.outlet_name || outlet.outletName || outlet.name || ''
  return [name, outlet.city].filter(Boolean).join(', ')
}

/**
 * The lines for one photo.
 *
 * `fix` is the GPS fix the screen already holds; none (or one with no position) says so on the
 * photo rather than leaving the line off, because a photo with no position is something the person
 * reading it should be told, not left to notice.
 */
export function stampLines({ fix = null, place = '', who = '', at = new Date() } = {}) {
  const hasFix = fix && (Number(fix.latitude) || Number(fix.longitude))
  const where = hasFix
    ? `Lat ${fix.latitude}, Long ${fix.longitude}` +
      (fix.accuracy_m != null ? `  ±${fix.accuracy_m} m` : '')
    : t('Location not available')
  return [place, where, stampTime(at), who].filter(Boolean)
}

/** The lines, with the rep's name read from what the phone holds about who is signed in. */
export async function stampFor({ fix = null, place = '', at = new Date() } = {}) {
  const profile = (await getMeta('profile')) || {}
  return stampLines({ fix, place, who: profile.full_name || '', at })
}

/** The rep's territory, for a photo taken before there is a shop to name. */
export async function territoryPlace() {
  const profile = (await getMeta('profile')) || {}
  return profile.field_user?.territory || ''
}
