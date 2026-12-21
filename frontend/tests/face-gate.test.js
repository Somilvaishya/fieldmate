/**
 * The selfie face check may ask a rep to retake a photo. It must never be the reason a day does
 * not start.
 *
 * That is the whole contract, and these tests are written around it: every way the detector can
 * fail to run - no signal and never fetched, a phone too small for it, a timeout, an exception, a
 * phone that crashed on it before - ends in `unchecked`, which lets the day begin. Only the
 * detector *running* and saying there is no single face ends in `failed`.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'

const loadFaceEngine = vi.fn()
vi.mock('../src/lib/faceEngine', () => ({ loadFaceEngine: (...a) => loadFaceEngine(...a) }))

const ON = { selfie_face_check: true }
const FILE = { type: 'image/jpeg' }

/** A fresh copy of the module, so the crash bookkeeping that runs at import sees this test's storage. */
async function gate() {
  vi.resetModules()
  return await import('../src/lib/faceGate')
}

function engine(checkFace, warmUp = async () => true) {
  loadFaceEngine.mockResolvedValue({ checkFace, warmUp })
}

beforeEach(() => {
  loadFaceEngine.mockReset()
  delete navigator.deviceMemory
})

describe('when the check does not run at all', () => {
  it('is skipped, and never fetches the detector, when the switch is off', async () => {
    const { verifySelfie } = await gate()
    const verdict = await verifySelfie(FILE, { selfie_face_check: false })
    expect(verdict.status).toBe('skipped')
    expect(loadFaceEngine).not.toHaveBeenCalled()
  })

  it('is skipped by a server that has never heard of the switch', async () => {
    // An older server sends nothing. A check nobody asked for must not start, or a rep on a
    // site that has not deployed would be downloading 14 MB for a setting that does not exist.
    const { verifySelfie } = await gate()
    expect((await verifySelfie(FILE, {})).status).toBe('skipped')
    expect((await verifySelfie(FILE, undefined)).status).toBe('skipped')
    expect(loadFaceEngine).not.toHaveBeenCalled()
  })

  it('is skipped on a phone with too little memory', async () => {
    Object.defineProperty(navigator, 'deviceMemory', { value: 1, configurable: true })
    const { verifySelfie } = await gate()
    expect((await verifySelfie(FILE, ON)).status).toBe('skipped')
    expect(loadFaceEngine).not.toHaveBeenCalled()
  })

  it('runs on a phone that reports 2 GB, the size of the handset it was tried on', async () => {
    Object.defineProperty(navigator, 'deviceMemory', { value: 2, configurable: true })
    engine(async () => ({ ok: true, code: 'ok', faces: 1 }))
    const { verifySelfie } = await gate()
    expect((await verifySelfie(FILE, ON)).status).toBe('passed')
  })
})

describe('when the detector looks', () => {
  it('passes one face', async () => {
    engine(async () => ({ ok: true, code: 'ok', faces: 1 }))
    const { verifySelfie } = await gate()
    expect(await verifySelfie(FILE, ON)).toMatchObject({ status: 'passed', faces: 1 })
  })

  it.each(['no_face', 'many_faces', 'too_small'])('fails a photo the detector rejects: %s', async (code) => {
    engine(async () => ({ ok: false, code, faces: 2 }))
    const { verifySelfie } = await gate()
    expect(await verifySelfie(FILE, ON)).toMatchObject({ status: 'failed', code })
  })
})

describe('every way the detector cannot run lets the day start', () => {
  it.each(['load_failed', 'unsupported', 'unreadable', 'not_image'])(
    'is unchecked, not failed, when the engine answers %s', async (code) => {
      engine(async () => ({ ok: false, code }))
      const { verifySelfie } = await gate()
      expect(await verifySelfie(FILE, ON)).toMatchObject({ status: 'unchecked', code })
    })

  it('is unchecked with no signal and no kept copy of the detector', async () => {
    // The offline case. The import fails at once; nothing waits, nothing blocks.
    loadFaceEngine.mockRejectedValue(new TypeError('Failed to fetch dynamically imported module'))
    const { verifySelfie } = await gate()
    expect((await verifySelfie(FILE, ON)).status).toBe('unchecked')
  })

  it('is unchecked when the detector throws', async () => {
    engine(async () => { throw new Error('out of memory') })
    const { verifySelfie } = await gate()
    expect(await verifySelfie(FILE, ON)).toMatchObject({ status: 'unchecked', code: 'error' })
  })

  it('is unchecked, not stuck, when the detector never answers', async () => {
    vi.useFakeTimers()
    engine(() => new Promise(() => {}))
    const { verifySelfie, LOOK_MS } = await gate()
    const pending = verifySelfie(FILE, ON)
    await vi.advanceTimersByTimeAsync(LOOK_MS + 1)
    expect(await pending).toMatchObject({ status: 'unchecked', code: 'timeout' })
  })

  it('is unchecked, not stuck, when the detector will not even download', async () => {
    vi.useFakeTimers()
    loadFaceEngine.mockReturnValue(new Promise(() => {}))
    const { verifySelfie, LOAD_MS } = await gate()
    const pending = verifySelfie(FILE, ON)
    await vi.advanceTimersByTimeAsync(LOAD_MS + 1)
    expect(await pending).toMatchObject({ status: 'unchecked', code: 'timeout' })
  })
})

describe('a phone the detector has taken down', () => {
  it('is asked again after one death, which may only have been the rep closing the app', async () => {
    localStorage.setItem('fm_face_running', '1')
    engine(async () => ({ ok: true, code: 'ok', faces: 1 }))
    const { verifySelfie, deviceCanRun } = await gate()
    expect(deviceCanRun()).toBe(true)
    expect((await verifySelfie(FILE, ON)).status).toBe('passed')
  })

  it('is left alone after two, and the day starts without it', async () => {
    localStorage.setItem('fm_face_running', '1')
    localStorage.setItem('fm_face_deaths', '1')
    const { verifySelfie, deviceCanRun } = await gate()
    expect(deviceCanRun()).toBe(false)
    expect((await verifySelfie(FILE, ON)).status).toBe('skipped')
    expect(loadFaceEngine).not.toHaveBeenCalled()
  })

  it('leaves a mark while the detector runs and clears it when it has finished', async () => {
    let seenDuring = null
    engine(async () => {
      seenDuring = localStorage.getItem('fm_face_running')
      return { ok: true, code: 'ok', faces: 1 }
    })
    const { verifySelfie } = await gate()
    await verifySelfie(FILE, ON)
    expect(seenDuring).not.toBeNull()
    expect(localStorage.getItem('fm_face_running')).toBeNull()
  })

  it('forgets earlier deaths once the detector has run properly', async () => {
    localStorage.setItem('fm_face_deaths', '1')
    engine(async () => ({ ok: true, code: 'ok', faces: 1 }))
    const { verifySelfie } = await gate()
    await verifySelfie(FILE, ON)
    expect(localStorage.getItem('fm_face_deaths')).toBeNull()
  })
})

describe('warming the detector up', () => {
  it('does nothing, and fetches nothing, when the check is off', async () => {
    const { warmUp } = await gate()
    expect(await warmUp({ selfie_face_check: false })).toBe(false)
    expect(loadFaceEngine).not.toHaveBeenCalled()
  })

  it('answers true when the detector is ready', async () => {
    engine(async () => ({}), async () => true)
    const { warmUp } = await gate()
    expect(await warmUp(ON)).toBe(true)
  })

  it('never rejects, however the load goes', async () => {
    loadFaceEngine.mockRejectedValue(new Error('offline'))
    const { warmUp } = await gate()
    await expect(warmUp(ON)).resolves.toBe(false)
  })
})

describe('what the server is told', () => {
  it.each([
    ['passed', {}, 'Passed'],
    ['unchecked', {}, 'Unchecked'],
    ['skipped', {}, undefined],
    ['failed', {}, undefined],
    ['failed', { overridden: true }, 'Overridden'],
  ])('%s %j is %s', async (status, options, note) => {
    const { noteFor } = await gate()
    expect(noteFor(status, options)).toBe(note)
  })
})
