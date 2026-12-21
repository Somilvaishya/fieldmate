/**
 * The selfie at a shop. Where the site requires it (the shipped default) the check-in screen asks
 * for a selfie from the front camera, marks the box, and will not check in without one.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'

const checkIn = vi.fn()
let settings = { require_visit_selfie: true }

vi.mock('../src/lib/geo', () => ({
  getPosition: async () => ({ latitude: 28.6, longitude: 77.2, accuracy_m: 8, location_provider: 'gps' }),
}))
vi.mock('../src/lib/image', () => ({
  compress: async () => ({ dataUrl: 'data:image/webp;base64,AAAA', kb: 40, width: 10, height: 10 }),
}))
vi.mock('../src/lib/photoStamp', () => ({ stampFor: async () => [], shopPlace: () => '' }))
vi.mock('../src/db', () => ({ getMeta: async () => ({ settings }) }))
vi.mock('../src/stores/outlets', () => ({
  localOutlet: async () => ({ name: 'OUT-1', outlet_name: 'Sharma Store', city: 'Delhi' }),
}))
vi.mock('../src/stores/day', () => ({
  loaded: { value: true }, openDay: { value: { day: 'FM-DAY-1' } }, ensure: async () => {},
}))
vi.mock('../src/stores/visit', () => ({
  activeVisit: { value: null },
  OpenVisitError: class OpenVisitError extends Error {},
  checkIn: (...a) => checkIn(...a),
}))
vi.mock('../src/api/client', () => ({ ApiError: class ApiError extends Error {} }))
vi.mock('vue-router', () => ({
  useRoute: () => ({ params: { name: 'OUT-1' } }),
  useRouter: () => ({ replace: vi.fn(), push: vi.fn(), back: vi.fn() }),
}))

const { default: VisitCheckIn } = await import('../src/screens/VisitCheckIn.vue')

async function screen() {
  const w = mount(VisitCheckIn, { global: { stubs: { Icon: true } } })
  await flushPromises()
  return w
}

beforeEach(() => {
  checkIn.mockReset()
  checkIn.mockResolvedValue({ clientUuid: 'v1' })
  settings = { require_visit_selfie: true }
})

describe('check-in where a selfie is required', () => {
  it('shows a marked selfie box that opens the front camera', async () => {
    const w = await screen()
    const box = w.find('label.photo')
    expect(box.exists()).toBe(true)
    expect(box.classes()).toContain('need')
    expect(box.text()).toContain('Take your selfie at this shop')
    expect(box.find('input').attributes('capture')).toBe('user')
  })

  it('turns the box red and checks nothing in when there is no selfie', async () => {
    const w = await screen()
    await w.find('button.btn-primary').trigger('click')
    await flushPromises()
    expect(checkIn).not.toHaveBeenCalled()
    expect(w.find('label.photo').classes()).toContain('bad')
    expect(w.text()).toContain('Take your selfie at the shop before you check in.')
  })

  it('checks in with the selfie once it is taken', async () => {
    const w = await screen()
    const input = w.find('label.photo input')
    Object.defineProperty(input.element, 'files', {
      value: [new File(['x'], 's.jpg', { type: 'image/jpeg' })], configurable: true,
    })
    await input.trigger('change')
    await flushPromises()
    expect(w.find('label.photo').classes()).toContain('done')
    await w.find('button.btn-primary').trigger('click')
    await flushPromises()
    expect(checkIn.mock.calls[0][1]).toMatchObject({ checkInPhoto: 'data:image/webp;base64,AAAA' })
  })
})

describe('a site that switched it off', () => {
  it('shows no selfie box and checks in bare', async () => {
    settings = { require_visit_selfie: false }
    const w = await screen()
    expect(w.find('label.photo').exists()).toBe(false)
    await w.find('button.btn-primary').trigger('click')
    await flushPromises()
    expect(checkIn).toHaveBeenCalledTimes(1)
  })
})
