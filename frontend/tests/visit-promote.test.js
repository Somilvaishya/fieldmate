/**
 * A visit started with no signal, once the signal is back.
 *
 * **The bug this pins.** A visit checked in offline exists only on the phone; its record goes up
 * whole when the rep finishes it. The signal often returns halfway through a visit - the rep walks
 * in from the road - and the screens that call the server directly (an order, a stock count, a
 * collection) then named the visit by its phone-side id. The server had never heard of it and
 * answered "Could not find Visit", so the work could not be saved in the shop it was done in.
 *
 * `ensureOnServer` tells the server about the visit first. The server knows a visit by its
 * `client_uuid`, so saying it again is safe.
 *
 * The rule it must not break is the one the whole app is built on: **work done with no signal is
 * never thrown away.** No signal changes nothing, and an answer the rep already gave survives.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'

const checkIn = vi.fn()
const put = vi.fn()
const remember = vi.fn()

vi.mock('../src/db', () => ({
  db: {
    visits: {
      put: (...a) => put(...a),
      update: vi.fn(),
      where: () => ({ equals: () => ({ toArray: async () => [] }) }),
    },
  },
  deviceUuid: async () => 'device-1',
  getMeta: async (_k, fallback = null) => fallback,
  setMeta: async () => {},
  putRecord: async () => {},
  rememberName: (...a) => remember(...a),
}))
vi.mock('../src/api/client', () => ({
  api: { checkIn: (...a) => checkIn(...a), currentVisit: async () => ({ open: false }) },
  ApiError: class ApiError extends Error {
    constructor(code, message) { super(message); this.code = code }
  },
}))
vi.mock('../src/sync/outbox', () => ({ enqueue: vi.fn() }))
vi.mock('../src/sync/photos', () => ({ pendingCount: async () => 0 }))
vi.mock('../src/sync/pinger', () => ({ flushSoon: async () => {} }))
vi.mock('../src/stores/day', () => ({ openDay: { value: { day: 'FM-DAY-1' } } }))

const visitStore = await import('../src/stores/visit')
const { ApiError } = await import('../src/api/client')

/** A visit as the phone holds one that was checked in with no signal. */
function offlineVisit(extra = {}) {
  return {
    clientUuid: 'visit-1',
    serverName: null,
    day: 'FM-DAY-1',
    outlet: 'FM-OUT-05814',
    outletName: 'Mohan Kirana',
    visitDate: '2026-12-18',
    checkInTime: '2026-12-18 17:04:18',
    checkInLatitude: 28.681359,
    checkInLongitude: 77.147162,
    accuracyM: 12,
    checkInPhoto: 'data:image/webp;base64,AAAA',
    locationProvider: 'gps',
    isMockLocation: 0,
    deviationNote: null,
    checklist: [],
    tasks: [],
    createdOffline: 1,
    state: 'open',
    ...extra,
  }
}

const SERVER_ANSWER = {
  visit: 'FM-VIS-000310',
  distance_from_outlet_m: 18,
  is_geo_fence_breach: false,
  min_visit_minutes: 5,
  tasks: [{ task_type: 'Stock Audit', status: 'Pending' }],
  checklist: [],
}

beforeEach(() => {
  visitStore.activeVisit.value = null
  checkIn.mockReset()
  put.mockReset()
  remember.mockReset()
  checkIn.mockResolvedValue(SERVER_ANSWER)
})

describe('a visit the server has not heard of, with a signal', () => {
  it('is told to the server, and now has a name', async () => {
    visitStore.activeVisit.value = offlineVisit()

    const visit = await visitStore.ensureOnServer()

    expect(visit.serverName).toBe('FM-VIS-000310')
    expect(checkIn).toHaveBeenCalledTimes(1)
  })

  it('is told under the id the phone gave it, so the server does not make a second one', async () => {
    visitStore.activeVisit.value = offlineVisit()
    await visitStore.ensureOnServer()
    const [device, payload] = checkIn.mock.calls[0]
    expect(device).toBe('device-1')
    expect(payload.client_uuid).toBe('visit-1')
  })

  it('is told as created offline, with the time and photo it really had', async () => {
    visitStore.activeVisit.value = offlineVisit()
    await visitStore.ensureOnServer()
    const payload = checkIn.mock.calls[0][1]
    expect(payload.created_offline).toBe(1)
    expect(payload.check_in_time).toBe('2026-12-18 17:04:18')
    expect(payload.latitude).toBe(28.681359)
    expect(payload.check_in_photo).toBe('data:image/webp;base64,AAAA')
  })

  it('keeps what the server answered, on the phone as well', async () => {
    visitStore.activeVisit.value = offlineVisit()
    const visit = await visitStore.ensureOnServer()

    expect(visit.distanceM).toBe(18)
    expect(visit.minVisitMinutes).toBe(5)
    expect(visit.tasks).toHaveLength(1)
    expect(remember).toHaveBeenCalledWith('visit-1', 'FieldMate Visit', 'FM-VIS-000310')
    expect(put).toHaveBeenCalledWith(expect.objectContaining({ serverName: 'FM-VIS-000310' }))
  })

  it('keeps an answer the rep already gave, over the server\'s blank row', async () => {
    visitStore.activeVisit.value = offlineVisit({
      checklist: [
        { question_code: 'Q1', question: 'Fridge clean?', answer: 'Yes', answer_number: 0,
          is_answered: true, answer_type: 'Yes/No' },
        { question_code: 'Q2', question: 'Banner up?', answer: null, answer_number: 0,
          is_answered: false, answer_type: 'Yes/No' },
      ],
    })
    checkIn.mockResolvedValue({
      ...SERVER_ANSWER,
      checklist: [
        { question_code: 'Q1', answer: null, answer_number: 0, is_answered: 0, template: 'T-1' },
        { question_code: 'Q2', answer: null, answer_number: 0, is_answered: 0, template: 'T-1' },
      ],
    })

    const visit = await visitStore.ensureOnServer()
    const q1 = visit.checklist.find((q) => q.question_code === 'Q1')
    const q2 = visit.checklist.find((q) => q.question_code === 'Q2')

    expect(q1.answer).toBe('Yes')
    expect(q1.is_answered).toBeTruthy()
    expect(q1.template).toBe('T-1')       // the server's definition still wins
    expect(q1.answer_type).toBe('Yes/No') // and the rendering rules are not lost
    expect(q2.is_answered).toBeFalsy()
  })
})

describe('a visit that is already on the server', () => {
  it('is not told again', async () => {
    visitStore.activeVisit.value = offlineVisit({ serverName: 'FM-VIS-000301' })
    const visit = await visitStore.ensureOnServer()
    expect(visit.serverName).toBe('FM-VIS-000301')
    expect(checkIn).not.toHaveBeenCalled()
  })
})

describe('with no signal', () => {
  it('changes nothing, because a dead link is not an error', async () => {
    visitStore.activeVisit.value = offlineVisit()
    checkIn.mockRejectedValue(new ApiError('OFFLINE', 'no connection'))

    const visit = await visitStore.ensureOnServer()

    expect(visit.serverName).toBeNull()
    expect(visit.clientUuid).toBe('visit-1')
    expect(put).not.toHaveBeenCalled()
  })
})

describe('when the server says no', () => {
  it('raises its reason for the screen to show, rather than sending the work on blind', async () => {
    visitStore.activeVisit.value = offlineVisit()
    checkIn.mockRejectedValue(new ApiError('VALIDATION_FAILED', 'Start your day before visiting a shop.'))

    await expect(visitStore.ensureOnServer()).rejects.toThrow('Start your day')
  })
})

describe('with no visit open', () => {
  it('has nothing to tell', async () => {
    expect(await visitStore.ensureOnServer()).toBeNull()
    expect(checkIn).not.toHaveBeenCalled()
  })
})

describe('two screens asking at once', () => {
  it('make one call, not two', async () => {
    visitStore.activeVisit.value = offlineVisit()
    const [a, b] = await Promise.all([visitStore.ensureOnServer(), visitStore.ensureOnServer()])
    expect(checkIn).toHaveBeenCalledTimes(1)
    expect(a.serverName).toBe(b.serverName)
  })
})
