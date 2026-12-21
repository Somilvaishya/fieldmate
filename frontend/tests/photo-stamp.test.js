/**
 * What is burned into the bottom of a photo the phone sends.
 *
 * **What this pins.** A selfie and a shop photo were sent as bare pictures. Nothing in them said
 * where or when they were taken, so a manager approving a day had to open the visit to find out -
 * and the new-shop photo, which did carry a stamp, never showed the rep's name because it read it
 * from a field the profile does not have.
 *
 * The place is a name the phone already holds. It is never looked up from a map service: that
 * would send where the rep stands to a third party, and say nothing with no signal.
 */
import { describe, it, expect, vi } from 'vitest'

let profile = { full_name: 'Somil Vaishya', field_user: { territory: 'Delhi North' } }
vi.mock('../src/db', () => ({ getMeta: async () => profile }))

const { stampLines, stampFor, stampTime, shopPlace, territoryPlace } =
  await import('../src/lib/photoStamp')

const AT = new Date(2026, 11, 18, 17, 4, 18)   // 18 Dec 2026, 17:04:18 local
const FIX = { latitude: 28.681359, longitude: 77.147162, accuracy_m: 12 }

describe('a photo taken at a shop', () => {
  const lines = stampLines({
    fix: FIX, place: 'Mohan Kirana, Delhi', who: 'Somil Vaishya', at: AT,
  })

  it('says which shop first', () => {
    expect(lines[0]).toBe('Mohan Kirana, Delhi')
  })

  it('says exactly where, and how sure the phone was', () => {
    expect(lines[1]).toBe('Lat 28.681359, Long 77.147162  ±12 m')
  })

  it('says when, to the second, with the day of the week', () => {
    expect(lines[2]).toBe('Fri, 18 Dec 2026  17:04:18')
  })

  it('says who took it, last', () => {
    expect(lines[3]).toBe('Somil Vaishya')
    expect(lines).toHaveLength(4)
  })
})

describe('a photo with no position', () => {
  it('says so on the photo, rather than leaving the line off', () => {
    const lines = stampLines({ fix: null, place: 'Mohan Kirana', who: 'Somil', at: AT })
    expect(lines).toContain('Location not available')
    expect(lines.join(' ')).not.toMatch(/Lat /)
  })

  it('treats a fix with no coordinates the same way', () => {
    // Visit photos ask for a fix and fall back to `{}` when the phone cannot give one.
    const lines = stampLines({ fix: {}, place: 'Mohan Kirana', at: AT })
    expect(lines).toContain('Location not available')
  })

  it('leaves the accuracy off when the phone did not say', () => {
    const lines = stampLines({ fix: { latitude: 28.6, longitude: 77.2 }, at: AT })
    expect(lines[0]).toBe('Lat 28.6, Long 77.2')
  })
})

describe('what is left out', () => {
  it('skips a place or a name that is not known', () => {
    const lines = stampLines({ fix: FIX, at: AT })
    expect(lines).toHaveLength(2)   // the position and the time, nothing blank between them
  })
})

describe('the place', () => {
  it('is a shop and its city, as a person says it', () => {
    expect(shopPlace({ outlet_name: 'Mohan Kirana', city: 'Delhi' })).toBe('Mohan Kirana, Delhi')
  })

  it('is the shop alone when its city is not held', () => {
    expect(shopPlace({ outlet_name: 'Mohan Kirana' })).toBe('Mohan Kirana')
  })

  it('reads a visit row too, which keeps the name as `outletName`', () => {
    expect(shopPlace({ outletName: 'Raja Kirana' })).toBe('Raja Kirana')
  })

  it('is nothing when there is no shop', () => {
    expect(shopPlace(null)).toBe('')
  })

  it('is the rep\'s territory at the start of the day, when there is no shop yet', async () => {
    expect(await territoryPlace()).toBe('Delhi North')
  })
})

describe('the rep\'s name', () => {
  it('comes from the profile the phone holds', async () => {
    const lines = await stampFor({ fix: FIX, place: 'Delhi North', at: AT })
    expect(lines[lines.length - 1]).toBe('Somil Vaishya')
  })

  it('is left off, not blank, when the profile has none', async () => {
    profile = { field_user: {} }
    const lines = await stampFor({ fix: FIX, place: 'Delhi North', at: AT })
    expect(lines.every(Boolean)).toBe(true)
    expect(lines).toHaveLength(3)
  })
})

describe('the time', () => {
  it('is the phone\'s own clock, in the 24 hour form a manager reads', () => {
    expect(stampTime(new Date(2026, 0, 5, 9, 3, 7))).toBe('Mon, 05 Jan 2026  09:03:07')
  })
})
