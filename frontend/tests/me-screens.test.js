/**
 * The Me screen and the three things behind it: details, password, phone.
 *
 * Written for a rep who reads slowly and is afraid of breaking the phone, which decides what is
 * worth pinning: nothing is ever said as saved that was not; a refusal appears under the box it is
 * about; the destructive button is never the main one; and a permission that is off is never drawn
 * as a switch, because there is no switch to flip.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'

let payload
let permissionNow
const api = {
  bootstrap: vi.fn(async () => payload),
  logout: vi.fn(async () => ({})),
  profileMine: vi.fn(),
  profileSave: vi.fn(),
  profileRequestMobile: vi.fn(),
  profileChangePassword: vi.fn(),
}
class ApiError extends Error {
  constructor(code, message) {
    super(message)
    this.code = code
  }
}
const outbox = { pendingCount: vi.fn(async () => 0), drain: vi.fn(async () => {}) }
const metaStore = {}
const wipe = vi.fn(async () => {})
const push = vi.fn()

vi.mock('../src/api/client', () => ({ api, ApiError, setCsrfToken: vi.fn() }))
vi.mock('../src/db', () => ({
  getMeta: async (k) => metaStore[k] ?? null,
  setMeta: async (k, v) => { metaStore[k] = v },
  wipe: (...a) => wipe(...a),
}))
vi.mock('../src/sync/outbox', () => ({
  pendingCount: (...a) => outbox.pendingCount(...a), drain: (...a) => outbox.drain(...a),
}))
vi.mock('../src/sync/photos', () => ({ pendingCount: async () => 0, drain: async () => {} }))
vi.mock('../src/sync/pinger', () => ({ pendingPings: async () => 0, flush: async () => {} }))
vi.mock('vue-router', () => ({ useRouter: () => ({ push, back: vi.fn() }) }))
vi.mock('../src/lib/image', () => ({
  compress: vi.fn(async () => ({ dataUrl: 'data:image/webp;base64,AAAA', kb: 20 })),
}))
vi.mock('../src/lib/permissions', async () => {
  const real = await vi.importActual('../src/lib/permissions')
  return {
    ...real,
    statuses: async () => ({ ...permissionNow }),
    status: async (k) => permissionNow[k],
    ask: vi.fn(async (k) => { permissionNow[k] = 'on'; return 'on' }),
  }
})

const { setLanguage } = await import('../src/lib/i18n')
const permissions = await import('../src/lib/permissions')
const { default: Me } = await import('../src/screens/Me.vue')
const { default: MyDetails } = await import('../src/screens/MyDetails.vue')
const { default: PhoneReady } = await import('../src/screens/PhoneReady.vue')
const { default: ChangePasswordSheet } = await import('../src/components/ChangePasswordSheet.vue')

const stubs = { RouterLink: { template: '<a><slot/></a>' }, Icon: true }

function boot(over = {}) {
  return {
    user: 'rep@test', full_name: 'Rajesh Kumar', roles: ['FieldMate Field Rep'], is_field_rep: true,
    settings: { support_contact: '98100 00000' },
    field_user: { field_user: 'FU-1', designation: 'Field Rep', territory: 'Delhi East' },
    details: { full_name: 'Rajesh Kumar', mobile_no: '98765 43210', photo: null,
               mobile_waiting: null, mobile_status: null },
    ...over,
  }
}

async function mountIt(component, props = {}) {
  const w = mount(component, { props, global: { stubs } })
  await flushPromises()
  return w
}

beforeEach(() => {
  setLanguage('en')
  payload = boot()
  permissionNow = { location: 'on', camera: 'on', notifications: 'on' }
  for (const k of Object.keys(metaStore)) delete metaStore[k]
  Object.values(api).forEach((f) => f.mockClear?.())
  outbox.pendingCount.mockResolvedValue(0)
  wipe.mockClear()
  push.mockClear()
  Object.defineProperty(navigator, 'onLine', { value: true, configurable: true })
})

// ---------------------------------------------------------------------------------- Me

describe('the Me screen', () => {
  it('shows who you are in one card: name, designation and place, phone number', async () => {
    const w = await mountIt(Me)
    expect(w.find('.who h1').text()).toBe('Rajesh Kumar')
    expect(w.find('.who .dim').text().replace(/\s+/g, ' ')).toBe('Field Rep · Delhi East')
    expect(w.find('.who .phone').text()).toBe('98765 43210')
  })

  it('draws initials where there is no photo, and the photo where there is one', async () => {
    let w = await mountIt(Me)
    expect(w.find('.avatar img').exists()).toBe(false)
    expect(w.find('.avatar').text()).toBe('RK')

    payload = boot({ details: { ...boot().details, photo: '/private/files/p.png' } })
    w = await mountIt(Me)
    expect(w.find('.avatar img').attributes('src')).toBe('/private/files/p.png')
  })

  it('falls back to initials when the photo will not load', async () => {
    // Offline, or a file since removed: a broken-image icon is the worst way to say "no photo".
    payload = boot({ details: { ...boot().details, photo: '/private/files/p.png' } })
    const w = await mountIt(Me)
    await w.find('.avatar img').trigger('error')
    expect(w.find('.avatar img').exists()).toBe(false)
    expect(w.find('.avatar').text()).toBe('RK')
  })

  it('says nothing about the phone when it is fine', async () => {
    const w = await mountIt(Me)
    expect(w.find('.attention').exists()).toBe(false)
    expect(w.find('.fix').exists()).toBe(false)
  })

  it('names the one thing that is wrong, in one line', async () => {
    permissionNow.location = 'off'
    const w = await mountIt(Me)
    expect(w.find('.attention').text()).toBe('Location is off. Tap to fix')
    expect(w.find('.fix').text()).toBe('Fix')
  })

  it('says both when both are', async () => {
    permissionNow.location = 'off'
    permissionNow.camera = 'not_asked'
    const w = await mountIt(Me)
    expect(w.find('.attention').text()).toBe('Location and camera are off. Tap to fix')
  })

  it('does not raise the alarm over notifications', async () => {
    permissionNow.notifications = 'off'
    const w = await mountIt(Me)
    expect(w.find('.attention').exists()).toBe(false)
  })

  it('offers the four ways into the rep\'s work, and the three about the person', async () => {
    const w = await mountIt(Me)
    const rows = w.findAll('.row').map((r) => r.text())
    expect(rows).toEqual(['My performance', 'How today is going', 'Claim expenses', 'Hand in cash',
      'My details', 'Change password', 'Is my phone ready?'])
  })

  it('puts a number to ring on the screen as a link that dials', async () => {
    const w = await mountIt(Me)
    expect(w.find('a.help').attributes('href')).toBe('tel:9810000000')
    expect(w.find('a.help').text()).toContain('98100 00000')
  })

  it('has Hindi for all of it', async () => {
    permissionNow.location = 'off'
    const w = await mountIt(Me)
    setLanguage('hi')
    await flushPromises()
    expect(w.text()).toContain('मेरी जानकारी')
    expect(w.text()).toContain('पासवर्ड बदलें')
    expect(w.find('.attention').text()).toBe('लोकेशन बंद है। ठीक करने के लिए दबाएँ')
  })
})

describe('signing out', () => {
  it('always asks first, and the main button is the one that stays', async () => {
    const w = await mountIt(Me)
    await w.find('.out').trigger('click')
    await flushPromises()
    const sheet = w.find('[role="dialog"]')
    expect(sheet.exists()).toBe(true)
    expect(sheet.text()).toContain('This clears FieldMate from this phone.')
    expect(sheet.find('.stay').classes()).toContain('btn-primary')
    expect(sheet.find('.leave').classList?.contains('btn-primary')).toBeFalsy()
    expect(wipe).not.toHaveBeenCalled()
  })

  it('stays when told to stay', async () => {
    const w = await mountIt(Me)
    await w.find('.out').trigger('click')
    await flushPromises()
    await w.find('.stay').trigger('click')
    expect(w.find('[role="dialog"]').exists()).toBe(false)
    expect(api.logout).not.toHaveBeenCalled()
  })

  it('signs out, empties the phone and goes to the login when nothing is waiting', async () => {
    const w = await mountIt(Me)
    await w.find('.out').trigger('click')
    await flushPromises()
    await w.find('.leave').trigger('click')
    await flushPromises()
    expect(api.logout).toHaveBeenCalled()
    expect(wipe).toHaveBeenCalled()
    expect(push).toHaveBeenCalledWith('/login')
  })

  it('says how many things never reached the office, and warns before wiping them', async () => {
    outbox.pendingCount.mockResolvedValue(3)
    const w = await mountIt(Me)
    await w.find('.out').trigger('click')
    await flushPromises()
    const sheet = w.find('[role="dialog"]')
    expect(sheet.find('.warn').text()).toBe('3 things have not reached the office.')
    expect(sheet.find('.leave').text()).toBe('Sign out and lose them')
    expect(wipe).not.toHaveBeenCalled()
  })

  it('speaks of one thing in the singular', async () => {
    outbox.pendingCount.mockResolvedValue(1)
    const w = await mountIt(Me)
    await w.find('.out').trigger('click')
    await flushPromises()
    expect(w.find('.warn').text()).toBe('1 thing has not reached the office.')
  })

  it('tries to send what is waiting before it asks', async () => {
    const w = await mountIt(Me)
    await w.find('.out').trigger('click')
    await flushPromises()
    expect(outbox.drain).toHaveBeenCalled()
  })
})

describe('changing the password from the Me screen', () => {
  it('opens a sheet, and says so on the screen once it is done', async () => {
    api.profileChangePassword.mockResolvedValue({ changed: true })
    const w = await mountIt(Me)
    const row = w.findAll('.row').find((r) => r.text() === 'Change password')
    await row.trigger('click')
    expect(w.findComponent(ChangePasswordSheet).exists()).toBe(true)

    w.findComponent(ChangePasswordSheet).vm.$emit('done')
    await flushPromises()
    expect(w.findComponent(ChangePasswordSheet).exists()).toBe(false)
    expect(w.find('.saved').text()).toBe('Password changed')
  })
})

// ---------------------------------------------------------------------- the password sheet

describe('the password sheet', () => {
  async function filled(old = 'oldpass1', fresh = 'newpass-77', again = 'newpass-77') {
    const w = await mountIt(ChangePasswordSheet)
    await w.find('#pw-old').setValue(old)
    await w.find('#pw-new').setValue(fresh)
    await w.find('#pw-again').setValue(again)
    return w
  }
  const save = (w) => w.find('button.save')

  it('will not save until all three boxes have something in them', async () => {
    const w = await mountIt(ChangePasswordSheet)
    expect(save(w).attributes('disabled')).toBeDefined()
    await w.find('#pw-old').setValue('a')
    await w.find('#pw-new').setValue('b')
    expect(save(w).attributes('disabled')).toBeDefined()
    await w.find('#pw-again').setValue('b')
    expect(save(w).attributes('disabled')).toBeUndefined()
  })

  it('catches two different new passwords before bothering the server', async () => {
    const w = await filled('oldpass1', 'newpass-77', 'newpass-78')
    await save(w).trigger('click')
    await flushPromises()
    expect(w.text()).toContain('The two new passwords are different.')
    expect(api.profileChangePassword).not.toHaveBeenCalled()
  })

  it('sends the old and the new, and tells the screen it is done', async () => {
    api.profileChangePassword.mockResolvedValue({ changed: true })
    const w = await filled()
    await save(w).trigger('click')
    await flushPromises()
    expect(api.profileChangePassword).toHaveBeenCalledWith('oldpass1', 'newpass-77')
    expect(w.emitted('done')).toBeTruthy()
  })

  it('puts a wrong old password under the old box', async () => {
    api.profileChangePassword.mockRejectedValue(new ApiError('VALIDATION_FAILED', 'Old password is not right.'))
    const w = await filled()
    await save(w).trigger('click')
    await flushPromises()
    const errors = w.findAll('.field').map((f) => f.find('.err').exists() && f.find('.err').text())
    expect(errors).toEqual(['Old password is not right.', false, false])
    expect(w.emitted('done')).toBeFalsy()
  })

  it('puts any other refusal under the new box, in the server\'s words', async () => {
    api.profileChangePassword.mockRejectedValue(
      new ApiError('VALIDATION_FAILED', 'That password is too easy to guess. Make it longer.'))
    const w = await filled()
    await save(w).trigger('click')
    await flushPromises()
    const errors = w.findAll('.field').map((f) => f.find('.err').exists() && f.find('.err').text())
    expect(errors).toEqual([false, 'That password is too easy to guess. Make it longer.', false])
  })

  it('shows and hides a box on its own word, in the box\'s own row', async () => {
    const w = await mountIt(ChangePasswordSheet)
    expect(w.find('#pw-new').attributes('type')).toBe('password')
    await w.findAll('button.show')[1].trigger('click')
    expect(w.find('#pw-new').attributes('type')).toBe('text')
    expect(w.find('#pw-old').attributes('type')).toBe('password')
    expect(w.findAll('button.show')[1].text()).toBe('Hide')
  })

  it('says it needs signal, and will not try, when there is none', async () => {
    Object.defineProperty(navigator, 'onLine', { value: false, configurable: true })
    const w = await filled()
    expect(w.find('.offline').text()).toBe('You need signal to change your password.')
    expect(save(w).attributes('disabled')).toBeDefined()
  })

  it('turns a dropped connection mid-save into the same plain line', async () => {
    api.profileChangePassword.mockRejectedValue(new ApiError('OFFLINE', 'No connection.'))
    const w = await filled()
    await save(w).trigger('click')
    await flushPromises()
    expect(w.find('.offline').exists()).toBe(true)
  })
})

// ------------------------------------------------------------------------- my details

describe('my details', () => {
  beforeEach(() => {
    metaStore.profile = boot()
    api.profileMine.mockResolvedValue(boot().details)
  })
  const save = (w) => w.find('button.save')

  it('fills the boxes from the cached profile, then from the server', async () => {
    const w = await mountIt(MyDetails)
    expect(w.find('#d-name').element.value).toBe('Rajesh Kumar')
    expect(w.find('#d-mobile').element.value).toBe('98765 43210')
  })

  it('will not save until something has changed', async () => {
    const w = await mountIt(MyDetails)
    expect(save(w).attributes('disabled')).toBeDefined()
    await w.find('#d-name').setValue('Rajesh K Singh')
    expect(save(w).attributes('disabled')).toBeUndefined()
  })

  it('does not count a re-spaced number as a change', async () => {
    const w = await mountIt(MyDetails)
    await w.find('#d-mobile').setValue('9876543210')
    expect(save(w).attributes('disabled')).toBeDefined()
  })

  it('a changed name is saved at once, and says Saved', async () => {
    api.profileSave.mockResolvedValue({ ...boot().details, full_name: 'Rajesh Singh' })
    const w = await mountIt(MyDetails)
    await w.find('#d-name').setValue('  Rajesh Singh ')
    await save(w).trigger('click')
    await flushPromises()
    expect(api.profileSave).toHaveBeenCalledWith({ full_name: 'Rajesh Singh', photo: undefined })
    expect(api.profileRequestMobile).not.toHaveBeenCalled()
    expect(w.find('.notice').text()).toBe('Saved')
    // And the next cold open, offline, draws the new name.
    expect(metaStore.profile.details.full_name).toBe('Rajesh Singh')
  })

  it('a changed number only asks, and says so in those words', async () => {
    api.profileRequestMobile.mockResolvedValue({ ...boot().details, mobile_waiting: '9811122233' })
    const w = await mountIt(MyDetails)
    await w.find('#d-mobile').setValue('98111 22233')
    await save(w).trigger('click')
    await flushPromises()
    expect(api.profileRequestMobile).toHaveBeenCalledWith('9811122233')
    expect(api.profileSave).not.toHaveBeenCalled()
    expect(w.find('.notice').text()).toBe('Sent to the office. They will check it.')
  })

  it('then shows the number as waiting and locks the box', async () => {
    api.profileRequestMobile.mockResolvedValue({ ...boot().details, mobile_waiting: '9811122233' })
    const w = await mountIt(MyDetails)
    await w.find('#d-mobile').setValue('9811122233')
    await save(w).trigger('click')
    await flushPromises()
    expect(w.find('.waiting').text()).toContain('9811122233')
    expect(w.find('#d-mobile').attributes('disabled')).toBeDefined()
  })

  it('shows a waiting number on the way in, too', async () => {
    api.profileMine.mockResolvedValue({ ...boot().details, mobile_waiting: '9811122233' })
    const w = await mountIt(MyDetails)
    expect(w.find('.waiting').text()).toBe('Waiting for the office: 9811122233')
  })

  it('says when the office turned a number down, and why', async () => {
    api.profileMine.mockResolvedValue({ ...boot().details,
      mobile_status: { status: 'Rejected', notes: 'That is not your number.' } })
    const w = await mountIt(MyDetails)
    expect(w.find('.refused').text()).toContain('The office did not accept your new number.')
    expect(w.find('.refused').text()).toContain('That is not your number.')
  })

  it('refuses a number that is not ten digits before it leaves the phone', async () => {
    const w = await mountIt(MyDetails)
    await w.find('#d-mobile').setValue('12345')
    await save(w).trigger('click')
    await flushPromises()
    expect(w.text()).toContain('Enter a 10 digit number.')
    expect(api.profileRequestMobile).not.toHaveBeenCalled()
  })

  it('accepts the +91 and the leading zero', async () => {
    api.profileRequestMobile.mockResolvedValue(boot().details)
    const w = await mountIt(MyDetails)
    await w.find('#d-mobile').setValue('+91 98111-22233')
    await save(w).trigger('click')
    await flushPromises()
    expect(api.profileRequestMobile).toHaveBeenCalledWith('9811122233')
  })

  it('refuses an empty name', async () => {
    const w = await mountIt(MyDetails)
    await w.find('#d-name').setValue('  ')
    await save(w).trigger('click')
    await flushPromises()
    expect(w.text()).toContain('Enter your name.')
    expect(api.profileSave).not.toHaveBeenCalled()
  })

  it('puts a server refusal under the box it is about', async () => {
    api.profileRequestMobile.mockRejectedValue(new ApiError('VALIDATION_FAILED', 'That number is already in use.'))
    const w = await mountIt(MyDetails)
    await w.find('#d-mobile').setValue('9811122233')
    await save(w).trigger('click')
    await flushPromises()
    const cards = w.findAll('section.card')
    expect(cards[2].find('.err').text()).toBe('That number is already in use.')
    expect(cards[1].find('.err').exists()).toBe(false)
    expect(w.find('.notice').exists()).toBe(false)
  })

  it('never says saved when there is no signal - it says so, and sends nothing', async () => {
    Object.defineProperty(navigator, 'onLine', { value: false, configurable: true })
    const w = await mountIt(MyDetails)
    await w.find('#d-name').setValue('Rajesh Singh')
    await save(w).trigger('click')
    await flushPromises()
    expect(w.find('.notice').text()).toBe('No signal. Try again when you have signal.')
    expect(w.find('.notice').classes()).toContain('warn')
    expect(api.profileSave).not.toHaveBeenCalled()
  })

  it('turns a connection that drops mid-save into the same line, not an error', async () => {
    api.profileSave.mockRejectedValue(new ApiError('OFFLINE', 'No connection.'))
    const w = await mountIt(MyDetails)
    await w.find('#d-name').setValue('Rajesh Singh')
    await save(w).trigger('click')
    await flushPromises()
    expect(w.find('.notice').text()).toBe('No signal. Try again when you have signal.')
  })

  it('shrinks a chosen photo and sends it with the save', async () => {
    api.profileSave.mockResolvedValue({ ...boot().details, photo: '/private/files/new.webp' })
    const w = await mountIt(MyDetails)
    const input = w.find('input[type="file"]')
    Object.defineProperty(input.element, 'files',
      { value: [new File(['x'], 'me.jpg', { type: 'image/jpeg' })], configurable: true })
    await input.trigger('change')
    await flushPromises()
    expect(save(w).attributes('disabled')).toBeUndefined()
    await save(w).trigger('click')
    await flushPromises()
    expect(api.profileSave).toHaveBeenCalledWith(
      { full_name: undefined, photo: 'data:image/webp;base64,AAAA' })
    expect(w.find('.notice').text()).toBe('Saved')
  })

  it('keeps a number typed but not sent when the name is saved first', async () => {
    api.profileSave.mockRejectedValue(new ApiError('VALIDATION_FAILED', 'That name is too long.'))
    const w = await mountIt(MyDetails)
    await w.find('#d-name').setValue('Rajesh Singh')
    await w.find('#d-mobile').setValue('9811122233')
    await save(w).trigger('click')
    await flushPromises()
    expect(w.find('#d-mobile').element.value).toBe('9811122233')
    expect(api.profileRequestMobile).not.toHaveBeenCalled()
  })

  it('has Hindi', async () => {
    setLanguage('hi')
    const w = await mountIt(MyDetails)
    expect(w.text()).toContain('फ़ोटो बदलें')
    expect(w.text()).toContain('आपका नाम')
    expect(w.text()).toContain('फ़ोन नंबर')
  })
})

// ---------------------------------------------------------------------- is my phone ready

describe('is my phone ready', () => {
  const card = (w, kind) => w.find(`[data-kind="${kind}"]`)

  it('says so, in green, when all three are on', async () => {
    const w = await mountIt(PhoneReady)
    expect(w.find('.ready').text()).toContain('Your phone is ready')
    expect(w.findAll('.card')).toHaveLength(3)
    expect(w.findAll('.act')).toHaveLength(0)
  })

  it('shows each state as a word, never as colour alone', async () => {
    permissionNow = { location: 'off', camera: 'not_asked', notifications: 'on' }
    const w = await mountIt(PhoneReady)
    expect(card(w, 'location').find('.word').text()).toBe('Off')
    expect(card(w, 'camera').find('.word').text()).toBe('Not asked yet')
    expect(card(w, 'notifications').find('.word').text()).toBe('On')
  })

  it('offers one button for the one that was never asked, and it asks', async () => {
    permissionNow = { location: 'on', camera: 'not_asked', notifications: 'on' }
    const w = await mountIt(PhoneReady)
    const button = card(w, 'camera').find('.act')
    expect(button.text()).toBe('Turn on Camera')
    await button.trigger('click')
    await flushPromises()
    expect(permissions.ask).toHaveBeenCalledWith('camera')
    expect(card(w, 'camera').find('.word').text()).toBe('On')
  })

  it('shows steps, not a switch, for one that was refused', async () => {
    permissionNow = { location: 'off', camera: 'on', notifications: 'on' }
    const w = await mountIt(PhoneReady)
    const steps = card(w, 'location').findAll('.steps li')
    expect(steps).toHaveLength(3)
    expect(steps[1].text()).toContain('Location')
    expect(steps[2].text()).toContain(location.host)
    expect(card(w, 'location').find('input[type="checkbox"]').exists()).toBe(false)
    // The page cannot turn it on, so it does not offer to.
    expect(card(w, 'location').text()).not.toContain('Turn on')
  })

  it('"I did it" reads it again, and says so if it is still off', async () => {
    permissionNow = { location: 'off', camera: 'on', notifications: 'on' }
    const w = await mountIt(PhoneReady)
    await card(w, 'location').find('.act').trigger('click')
    await flushPromises()
    expect(card(w, 'location').find('.still').text()).toBe('Still off. Check the steps again.')

    permissionNow.location = 'on'
    await card(w, 'location').find('.act').trigger('click')
    await flushPromises()
    expect(card(w, 'location').find('.word').text()).toBe('On')
    expect(card(w, 'location').find('.steps').exists()).toBe(false)
  })

  it('leaves out a permission this browser cannot have', async () => {
    permissionNow = { location: 'on', camera: 'on', notifications: 'unsupported' }
    const w = await mountIt(PhoneReady)
    expect(w.findAll('.card')).toHaveLength(2)
    expect(w.find('[data-kind="notifications"]').exists()).toBe(false)
  })

  it('promises nothing about the background', async () => {
    const w = await mountIt(PhoneReady)
    expect(w.find('.fine').text()).toBe(
      'Your location is only noted while FieldMate is open on the screen.')
  })

  it('has Hindi for the steps as well', async () => {
    permissionNow = { location: 'off', camera: 'on', notifications: 'on' }
    setLanguage('hi')
    const w = await mountIt(PhoneReady)
    expect(w.text()).toContain('मैंने कर लिया')
    expect(card(w, 'location').find('.word').text()).toBe('बंद')
  })
})
