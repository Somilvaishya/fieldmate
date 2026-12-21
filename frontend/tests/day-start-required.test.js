/**
 * Start day: what is required says so, tapping it with something missing says what, and the
 * odometer carries a photo.
 *
 * The rep this is for cannot tell a box that must be filled from one that may be skipped, and a dead
 * Start button told them nothing. So the needed boxes are marked, the button is always live, and a
 * tap with something missing opens a sheet that names it.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'

const start = vi.fn()
let position = { latitude: 28.6, longitude: 77.2, accuracy_m: 8, location_provider: 'gps' }

vi.mock('../src/lib/faceGate', async () => {
  const real = await vi.importActual('../src/lib/faceGate')
  return {
    ...real,
    verifySelfie: async () => ({ status: 'skipped', code: 'off' }),
    warmUp: vi.fn(async () => true),
  }
})
vi.mock('../src/lib/image', () => ({
  compress: async () => ({ dataUrl: 'data:image/webp;base64,AAAA', kb: 40, width: 10, height: 10 }),
}))
vi.mock('../src/lib/photoStamp', () => ({ stampFor: async () => [], territoryPlace: async () => '' }))
vi.mock('../src/lib/geo', () => ({
  getPosition: async () => {
    if (!position) throw new Error('Location is off')
    return position
  },
}))
vi.mock('../src/db', () => ({
  getMeta: async () => ({ settings: { require_day_start_selfie: true, selfie_face_check: false } }),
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

async function pick(input, name = 'x.jpg') {
  Object.defineProperty(input.element, 'files', {
    value: [new File(['x'], name, { type: 'image/jpeg' })], configurable: true,
  })
  await input.trigger('change')
  await flushPromises()
}

const selfieInput = (w) => w.findAll('input[type="file"]')[0]
const odoInput = (w) => w.findAll('input[type="file"]')[1]
const startButton = (w) => w.find('button.btn-primary')

beforeEach(() => {
  start.mockReset()
  start.mockResolvedValue({ day: 'FM-DAY-1' })
  position = { latitude: 28.6, longitude: 77.2, accuracy_m: 8, location_provider: 'gps' }
})

describe('the boxes that are required', () => {
  it('are marked while they are not done, and go green when they are', async () => {
    const w = await screen()
    expect(w.find('#need-location').classes()).not.toContain('need')   // the fix arrived on mount
    expect(w.find('#need-photo').classes()).toContain('need')
    expect(w.find('#need-photo .req').text()).toBe('Required')
    await pick(selfieInput(w))
    expect(w.find('#need-photo').classes()).toContain('done')
    expect(w.find('#need-photo').classes()).not.toContain('need')
    expect(w.find('#need-photo .req').exists()).toBe(false)
  })

  it('marks the location when it could not be taken', async () => {
    position = null
    const w = await screen()
    expect(w.find('#need-location').classes()).toContain('need')
    expect(w.find('#need-location .req').exists()).toBe(true)
  })

  it('turn red only after the rep tried to start without them', async () => {
    const w = await screen()
    expect(w.find('#need-photo').classes()).not.toContain('bad')
    await startButton(w).trigger('click')
    expect(w.find('#need-photo').classes()).toContain('bad')
  })
})

describe('tapping Start day with something missing', () => {
  it('stays live, starts nothing, and opens a sheet that names what is missing', async () => {
    const w = await screen()
    expect(startButton(w).attributes('disabled')).toBeUndefined()
    await startButton(w).trigger('click')
    await flushPromises()
    expect(start).not.toHaveBeenCalled()
    const sheet = w.find('[role="dialog"]')
    expect(sheet.exists()).toBe(true)
    expect(sheet.text()).toContain('You cannot start yet')
    expect(sheet.text()).toContain('start-of-day photo is not taken')
    expect(sheet.text()).not.toContain('location is not captured')
  })

  it('names the location as well when that is missing too', async () => {
    position = null
    const w = await screen()
    await startButton(w).trigger('click')
    await flushPromises()
    const text = w.find('[role="dialog"]').text()
    expect(text).toContain('location is not captured')
    expect(text).toContain('start-of-day photo is not taken')
  })

  it('closes on the button, and the day can then start once everything is done', async () => {
    const w = await screen()
    await startButton(w).trigger('click')
    await flushPromises()
    await w.find('[role="dialog"] button.btn-primary').trigger('click')
    expect(w.find('[role="dialog"]').exists()).toBe(false)
    await pick(selfieInput(w))
    await startButton(w).trigger('click')
    await flushPromises()
    expect(start).toHaveBeenCalledTimes(1)
  })
})

describe('the odometer', () => {
  it('is optional: no reading and no photo starts the day', async () => {
    const w = await screen()
    await pick(selfieInput(w))
    await startButton(w).trigger('click')
    await flushPromises()
    expect(start).toHaveBeenCalledTimes(1)
    const body = start.mock.calls[0][0]
    expect(body.odometer_start).toBeNull()
    expect(body.odometer_start_photo).toBeUndefined()
  })

  it('sends the reading and its photo together', async () => {
    const w = await screen()
    await pick(selfieInput(w))
    await w.find('#odo').setValue('14250')
    await pick(odoInput(w))
    await startButton(w).trigger('click')
    await flushPromises()
    expect(start.mock.calls[0][0]).toMatchObject({
      odometer_start: 14250, odometer_start_photo: 'data:image/webp;base64,AAAA',
    })
  })

  it('does not start with a reading and no photo, and says to add the photo', async () => {
    const w = await screen()
    await pick(selfieInput(w))
    await w.find('#odo').setValue('14250')
    await startButton(w).trigger('click')
    await flushPromises()
    expect(start).not.toHaveBeenCalled()
    expect(w.find('[role="dialog"]').text()).toContain('add a photo of the reading')
    expect(w.find('#need-odometer').classes()).toContain('bad')
  })

  it('does not start with a photo and no reading, and says to type it', async () => {
    const w = await screen()
    await pick(selfieInput(w))
    await pick(odoInput(w))
    await startButton(w).trigger('click')
    await flushPromises()
    expect(start).not.toHaveBeenCalled()
    expect(w.find('[role="dialog"]').text()).toContain('type the reading')
  })

  it('reads 14,250 as a number', async () => {
    const w = await screen()
    await pick(selfieInput(w))
    await w.find('#odo').setValue('14,250')
    await pick(odoInput(w))
    await startButton(w).trigger('click')
    await flushPromises()
    expect(start.mock.calls[0][0].odometer_start).toBe(14250)
  })

  it('says so, and starts nothing, when the reading is not a number', async () => {
    const w = await screen()
    await pick(selfieInput(w))
    await w.find('#odo').setValue('abc')
    await pick(odoInput(w))
    await startButton(w).trigger('click')
    await flushPromises()
    expect(start).not.toHaveBeenCalled()
    expect(w.text()).toContain('must be a number')
  })

  it('opens the back camera for the odometer and the front one for the selfie', async () => {
    const w = await screen()
    expect(selfieInput(w).attributes('capture')).toBe('user')
    expect(odoInput(w).attributes('capture')).toBe('environment')
  })
})
