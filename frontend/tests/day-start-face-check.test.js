/**
 * The Start day screen with the face check on it.
 *
 * What a rep sees, in order: a photo that passes is simply taken; one the detector cannot judge
 * is taken too, marked unchecked; one with no face asks for a retake, and after two tries offers
 * "Use this photo anyway". Nothing here may leave Start day dead.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'

const verifySelfie = vi.fn()
const start = vi.fn()

vi.mock('../src/lib/faceGate', async () => {
  const real = await vi.importActual('../src/lib/faceGate')
  return { ...real, verifySelfie: (...a) => verifySelfie(...a), warmUp: vi.fn(async () => true) }
})
vi.mock('../src/lib/image', () => ({
  compress: async () => ({ dataUrl: 'data:image/webp;base64,AAAA', kb: 40, width: 10, height: 10 }),
}))
vi.mock('../src/lib/photoStamp', () => ({ stampFor: async () => [], territoryPlace: async () => '' }))
vi.mock('../src/lib/geo', () => ({
  getPosition: async () => ({ latitude: 28.6, longitude: 77.2, accuracy_m: 8, location_provider: 'gps' }),
}))
vi.mock('../src/db', () => ({
  getMeta: async () => ({ settings: { require_day_start_selfie: true, selfie_face_check: true } }),
}))
vi.mock('../src/stores/day', () => ({
  plannedToday: { value: null }, refresh: async () => {}, start: (...a) => start(...a),
}))
vi.mock('../src/stores/role', () => ({ homeRoute: { value: '/' } }))
vi.mock('../src/api/client', () => ({ ApiError: class ApiError extends Error {} }))
vi.mock('vue-router', () => ({ useRouter: () => ({ replace: vi.fn() }) }))

const { default: DayStart } = await import('../src/screens/DayStart.vue')

async function screen() {
  const w = mount(DayStart, { global: { stubs: { Icon: true } } })
  await flushPromises()
  return w
}

async function takePhoto(w) {
  const input = w.find('input[type="file"]')
  Object.defineProperty(input.element, 'files', { value: [new File(['x'], 'me.jpg', { type: 'image/jpeg' })], configurable: true })
  await input.trigger('change')
  await flushPromises()
}

const startButton = (w) => w.find('button.btn-primary')

beforeEach(() => {
  verifySelfie.mockReset()
  start.mockReset()
  start.mockResolvedValue({ day: 'FM-DAY-1' })
})

describe('a photo that passes', () => {
  it('is taken, and the day is told it passed', async () => {
    verifySelfie.mockResolvedValue({ status: 'passed', code: 'ok', faces: 1 })
    const w = await screen()
    await takePhoto(w)
    expect(startButton(w).attributes('disabled')).toBeUndefined()
    await startButton(w).trigger('click')
    await flushPromises()
    expect(start.mock.calls[0][0]).toMatchObject({ selfie: 'data:image/webp;base64,AAAA', selfie_face_check: 'Passed' })
  })
})

describe('a photo the detector could not judge', () => {
  it('is taken all the same, marked unchecked - the offline case', async () => {
    verifySelfie.mockResolvedValue({ status: 'unchecked', code: 'load_failed' })
    const w = await screen()
    await takePhoto(w)
    expect(w.text()).not.toContain('No face found')
    expect(startButton(w).attributes('disabled')).toBeUndefined()
    await startButton(w).trigger('click')
    await flushPromises()
    expect(start.mock.calls[0][0]).toMatchObject({ selfie_face_check: 'Unchecked' })
  })

  it('says nothing about the check when it is switched off', async () => {
    verifySelfie.mockResolvedValue({ status: 'skipped', code: 'off' })
    const w = await screen()
    await takePhoto(w)
    await startButton(w).trigger('click')
    await flushPromises()
    expect(start.mock.calls[0][0].selfie_face_check).toBeUndefined()
  })
})

describe('a photo with no face in it', () => {
  it('is not taken the first time, and says what to do', async () => {
    verifySelfie.mockResolvedValue({ status: 'failed', code: 'no_face', faces: 0 })
    const w = await screen()
    await takePhoto(w)
    expect(w.text()).toContain('No face found')
    expect(startButton(w).attributes('disabled')).toBeDefined()
    expect(w.text()).not.toContain('Use this photo anyway')
  })

  it('says how many faces when there are several', async () => {
    verifySelfie.mockResolvedValue({ status: 'failed', code: 'many_faces', faces: 3 })
    const w = await screen()
    await takePhoto(w)
    expect(w.text()).toContain('3 faces found')
  })

  it('can be used anyway after two tries, and the day records that it was', async () => {
    verifySelfie.mockResolvedValue({ status: 'failed', code: 'no_face', faces: 0 })
    const w = await screen()
    await takePhoto(w)
    await takePhoto(w)
    const anyway = w.find('button.anyway')
    expect(anyway.exists()).toBe(true)
    await anyway.trigger('click')
    expect(startButton(w).attributes('disabled')).toBeUndefined()
    await startButton(w).trigger('click')
    await flushPromises()
    expect(start.mock.calls[0][0]).toMatchObject({ selfie: 'data:image/webp;base64,AAAA', selfie_face_check: 'Overridden' })
  })

  it('is replaced by a good retake, and the retake counts as passed', async () => {
    verifySelfie.mockResolvedValueOnce({ status: 'failed', code: 'no_face', faces: 0 })
    verifySelfie.mockResolvedValueOnce({ status: 'passed', code: 'ok', faces: 1 })
    const w = await screen()
    await takePhoto(w)
    await takePhoto(w)
    expect(w.text()).not.toContain('No face found')
    await startButton(w).trigger('click')
    await flushPromises()
    expect(start.mock.calls[0][0]).toMatchObject({ selfie_face_check: 'Passed' })
  })
})
