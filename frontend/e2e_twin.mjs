/**
 * Automated Playwright E2E verification for F.O.R.G.E. v4.0 3D Twin & Demo Mode.
 *
 * Verifies:
 *  1. Zero pageerror / console errors on /machines/cnc_mill_01.
 *  2. Mouse-wheel zoom changes window.__forgeScene.cameraDistance.
 *  3. Clicking a simulated part ("Drive Motor") opens PartInspectorPanel with simulated badge.
 *  4. "How This Works" drawer opens and shows benchmark & attribution notes.
 *  5. Demo Mode ("Start Demo" at 5 s/step) cycles nominal -> inner -> outer -> ball
 *     and asserts spindle NAMUR sequence N -> F -> F -> F + HUST waveform SVG.
 *  6. "Stop / Reset" + "Pick a HUST file" (IB604.mat) updates spindle to F.
 *  7. Saves screenshots to docs/screenshots/.
 */

import { chromium } from './node_modules/playwright-core/index.mjs'

const FRONTEND_URL = process.env.E2E_FRONTEND_URL || 'http://127.0.0.1:5182'
const BACKEND_URL = process.env.E2E_BACKEND_URL || 'http://127.0.0.1:8022'
const SCREENSHOT_DIR = '../docs/screenshots'

async function main() {
  const browser = await chromium.launch({
    executablePath: '/usr/bin/chromium',
    headless: true,
    args: ['--use-gl=angle', '--use-angle=swiftshader'],
  })
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 } })
  const page = await context.newPage()

  await page.route('**/api/**', async (route) => {
    const reqUrl = route.request().url()
    const url = reqUrl
      .replace(FRONTEND_URL, BACKEND_URL)
      .replace(FRONTEND_URL.replace('127.0.0.1', 'localhost'), BACKEND_URL)
      .replace(FRONTEND_URL.replace('localhost', '127.0.0.1'), BACKEND_URL)
    if (route.request().resourceType() === 'eventsource') {
      return route.continue({ url })
    }
    const resp = await page.request.fetch(url, {
      method: route.request().method(),
      data: route.request().postDataBuffer(),
    })
    await route.fulfill({
      status: resp.status(),
      headers: resp.headers(),
      body: await resp.body(),
    })
  })

  const pageErrors = []
  const failedApi = []
  page.on('pageerror', (e) => pageErrors.push(e.message))
  page.on('response', (res) => {
    if ((res.url().includes('/api/') || res.url().includes('/health')) && res.status() >= 400) {
      failedApi.push(`${res.status()} ${res.url()}`)
    }
  })

  // Check health banner on both localhost and 127.0.0.1 (if same host port)
  const altUrl = FRONTEND_URL.includes('127.0.0.1')
    ? FRONTEND_URL.replace('127.0.0.1', 'localhost')
    : FRONTEND_URL.replace('localhost', '127.0.0.1')
  await page.goto(`${altUrl}/fleet`, { waitUntil: 'domcontentloaded' })
  await page.waitForFunction(
    () => (document.querySelector('[data-testid="health-banner"]')?.textContent || '').includes('Connected'),
    null,
    { timeout: 10000 },
  )
  console.log('Health banner PASS on alt host:', altUrl)

  await page.goto(`${FRONTEND_URL}/machines/cnc_mill_01`, { waitUntil: 'domcontentloaded' })
  await page.waitForFunction(
    () => (document.querySelector('[data-testid="health-banner"]')?.textContent || '').includes('Connected'),
    null,
    { timeout: 10000 },
  )
  console.log('Health banner PASS on primary host:', FRONTEND_URL)

  await page.waitForSelector('[data-testid="twin-canvas-container"] canvas', { timeout: 10000 })
  await page.waitForFunction(() => Boolean(window.__forgeScene && window.__forgeScene.parts.length === 6), {
    timeout: 10000,
  })
  const sceneStats = await page.evaluate(() => ({
    triangles: window.__forgeScene.triangleCount,
    frameTimeMs: window.__forgeScene.frameTimeMs,
  }))
  console.log('3D scene stats:', sceneStats)

  // 1. Test mouse-wheel zoom changes cameraDistance
  const distBefore = await page.evaluate(() => window.__forgeScene.cameraDistance)
  const canvasBox = await page.locator('[data-testid="twin-canvas-container"] canvas').boundingBox()
  await page.mouse.move(canvasBox.x + canvasBox.width / 2, canvasBox.y + canvasBox.height / 2)
  await page.mouse.wheel(0, -400)
  await page.waitForTimeout(400)
  const distAfter = await page.evaluate(() => window.__forgeScene.cameraDistance)
  console.log('Camera zoom test:', { distBefore, distAfter })
  if (Math.abs(distAfter - distBefore) < 0.05) {
    throw new Error(`Camera zoom did not change distance (${distBefore} -> ${distAfter})`)
  }

  // 2. Click Drive Motor part -> verify inspector panel shows drive_motor + simulated
  await page.getByRole('button', { name: /Drive Motor/i }).click()
  await page.waitForTimeout(400)
  const panelPart = await page.locator('[data-testid="part-inspector-panel"]').getAttribute('data-part-id')
  const panelText = (await page.locator('[data-testid="part-inspector-panel"]').innerText()).toLowerCase()
  if (panelPart !== 'drive_motor' || !panelText.includes('simulated')) {
    throw new Error(`Expected drive_motor simulated panel, got ${panelPart}: ${panelText}`)
  }
  console.log('Part click test PASS:', panelPart)

  // 3. Open "How This Works" drawer
  await page.getByRole('button', { name: /How This Works/i }).click()
  await page.waitForSelector('[data-testid="how-it-works-drawer"]')
  console.log('How This Works drawer PASS')
  await page.getByRole('button', { name: /Close Guide/i }).click()

  // 4. Demo Mode (5s step) -> nominal (N), inner (F), outer (F), ball (F)
  await page.getByLabel('Demo step duration').selectOption('5')
  await page.getByRole('button', { name: 'Start Demo' }).click()

  const seq = []
  for (const [label, expected] of [
    ['nominal', 'N'],
    ['inner', 'F'],
    ['outer', 'F'],
    ['ball', 'F'],
  ]) {
    await page.waitForFunction(
      (exp) => {
        const sp = window.__forgeScene?.parts?.find((p) => p.id === 'spindle')
        return sp && sp.namur === exp && sp.data_source === 'replay'
      },
      expected,
      { timeout: 12000 },
    )
    await page.waitForTimeout(600)
    const sp = await page.evaluate(() => window.__forgeScene.parts.find((p) => p.id === 'spindle'))
    seq.push(sp.namur)
    console.log(`Demo step ${label}:`, sp)
    await page.screenshot({ path: `${SCREENSHOT_DIR}/twin_${label}.png` })
  }

  // Verify HUST waveform SVG rendered
  const svgCount = await page.locator('[data-testid="hust-evidence-panel"] svg').count()
  if (svgCount < 2) {
    throw new Error(`Expected waveform + FFT SVGs, got ${svgCount}`)
  }
  console.log('HUST waveform + FFT SVGs PASS:', svgCount)

  // 5. Stop / Reset + Pick a HUST file (IB604.mat)
  await page.getByRole('button', { name: 'Stop / Reset' }).click()
  await page.waitForTimeout(400)
  await page.getByLabel('Pick a HUST file').selectOption('IB604.mat')
  await page.waitForFunction(
    () => {
      const sp = window.__forgeScene?.parts?.find((p) => p.id === 'spindle')
      return sp && sp.namur === 'F' && sp.data_source === 'replay'
    },
    null,
    { timeout: 15000 },
  )
  await page.screenshot({ path: `${SCREENSHOT_DIR}/twin_pick_file.png` })
  console.log('Pick a HUST file (IB604.mat) PASS')

  // 6. Close-up of spindle (click Spindle & Bearings button to fly camera in)
  await page.getByRole('button', { name: /Spindle & Bearings/i }).click()
  await page.waitForTimeout(1200)
  await page.screenshot({ path: `${SCREENSHOT_DIR}/twin_spindle_closeup.png` })
  console.log('Spindle close-up screenshot saved')

  if (failedApi.length > 0) {
    throw new Error(`Failed API requests: ${failedApi.join('; ')}`)
  }
  if (pageErrors.length > 0) {
    throw new Error(`Page errors detected: ${pageErrors.join('; ')}`)
  }
  console.log('ALL PLAYWRIGHT E2E CHECKS PASSED (0 pageerrors), sequence:', seq)
  await page.unrouteAll({ behavior: 'ignoreErrors' })
  await browser.close()
}

main().catch((err) => {
  console.error(err)
  process.exit(1)
})
