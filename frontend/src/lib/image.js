/** Shrink a photo before it ever touches the network.
 *
 * The budget is 120 KB at 1280 px. A modern phone camera produces 4 MB files, and a day of
 * those would take longer to upload than the day took to work.
 *
 * **WebP where the device can make one, JPEG where it cannot.** WebP holds the same picture in
 * roughly a third less space, which on a market uplink is the difference between a photo arriving
 * and a rep giving up on it. The server has accepted `image/webp` since the file service was
 * written, so nothing there has to change.
 */

/**
 * Which format this browser can actually encode.
 *
 * **The trap this exists for:** a canvas asked for a type it cannot encode does not fail. It
 * quietly returns a **PNG** instead. A PNG of a shop photo is several times larger than the JPEG
 * we have today, so a naive switch to WebP would have made every photo bigger on exactly the
 * older handsets that can least afford it — and nothing would have said so.
 *
 * So the answer is read back from a one-pixel canvas rather than assumed, and cached: it cannot
 * change while the app is open.
 */
let encodes = null

export function pickFormat(probe) {
  try {
    return probe().startsWith('data:image/webp') ? 'image/webp' : 'image/jpeg'
  } catch {
    // A browser that refuses the call at all, or a canvas with no 2d context behind it.
    return 'image/jpeg'
  }
}

function bestFormat() {
  if (encodes !== null) return encodes
  encodes = pickFormat(() => {
    const canvas = document.createElement('canvas')
    canvas.width = 1
    canvas.height = 1
    return canvas.toDataURL('image/webp')
  })
  return encodes
}

export async function compress(file, { maxKb = 120, maxPx = 1280, quality = 0.75, stamp = null } = {}) {
  const bitmap = await createImageBitmap(file)
  const scale = Math.min(1, maxPx / Math.max(bitmap.width, bitmap.height))
  const canvas = document.createElement('canvas')
  canvas.width = Math.round(bitmap.width * scale)
  canvas.height = Math.round(bitmap.height * scale)
  const ctx = canvas.getContext('2d')
  ctx.drawImage(bitmap, 0, 0, canvas.width, canvas.height)
  drawStamp(ctx, canvas.width, canvas.height, stamp)

  const type = bestFormat()

  let q = quality
  let dataUrl = canvas.toDataURL(type, q)
  // Step the quality down rather than refusing: a slightly softer photo of a real shop beats
  // no photo at all. WebP usually gets under the budget a step or two earlier, so the picture
  // that arrives is better than the JPEG one was at the same size.
  while (sizeKb(dataUrl) > maxKb && q > 0.3) {
    q -= 0.1
    dataUrl = canvas.toDataURL(type, q)
  }

  return {
    dataUrl,
    kb: Math.round(sizeKb(dataUrl)),
    width: canvas.width,
    height: canvas.height,
    // What it actually came out as, not what was asked for.
    type: dataUrl.slice(5, dataUrl.indexOf(';')),
  }
}

/** Burn lines of text into the bottom of a photo: where and when it was taken.
 *
 * In the picture itself rather than beside it, so the evidence travels with the image - a
 * manager approving a shop, or anybody it is forwarded to, reads the location off the photo.
 */
export function drawStamp(ctx, width, height, lines) {
  const rows = (lines || []).filter(Boolean)
  if (!rows.length) return 0
  const size = Math.max(14, Math.round(width / 38))
  const pad = Math.round(size * 0.6)
  const lineHeight = Math.round(size * 1.3)
  const band = pad * 2 + lineHeight * rows.length
  ctx.fillStyle = 'rgba(0, 0, 0, 0.55)'
  ctx.fillRect(0, height - band, width, band)
  ctx.fillStyle = '#ffffff'
  ctx.font = `600 ${size}px sans-serif`
  ctx.textBaseline = 'top'
  rows.forEach((line, i) => {
    ctx.fillText(line, pad, height - band + pad + i * lineHeight, width - pad * 2)
  })
  return band
}

function sizeKb(dataUrl) {
  return (dataUrl.length * 3) / 4 / 1024
}
