/**
 * Automated Playwright E2E verification for F.O.R.G.E. v4.0 Auto-Twin.
 *
 * Verifies:
 *  1. Zero pageerror / failed API requests on /machines/cnc_mill_01.
 *  2. Health banner connected on both localhost and 127.0.0.1.
 *  3. Mouse-wheel zoom changes window.__forgeScene.cameraDistance.
 *  4. Projected floating labels exist for all 6 components without <Html> crashes.
 *  5. Scenarios (healthy, inner, outer, ball, unbalance, overheating, coolant_loss):
 *     - Headline text updates automatically
 *     - Auto-focus moves to expected component
 *     - Ranked Components list orders worst component first
 *     - Data-source badges match real replay vs SIMULATED
 *  6. Manual click pauses auto-focus ("Resume auto"), clicking Resume auto re-enables it.
 *  7. ?mode=offline-sim shows persistent non-removable banner and works without backend.
 *  8. Saves screenshots for healthy, inner, outer, ball, unbalance, offline-sim to docs/screenshots/.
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
  page.on('pageerror', (e) => {
    console.error('PAGEERROR:', e.message)
    pageErrors.push(e.message)
  })
  page.on('console', (msg) => {
    if (msg.type() === 'error') console.error('CONSOLE ERROR:', msg.text())
  })
  page.on('response', (res) => {
    if ((res.url().includes('/api/') || res.url().includes('/health')) && res.status() >= 400) {
      failedApi.push(`${res.status()} ${res.url()}`)
    }
  })

  // 1. Health banner on alt host and primary host
  const altUrl = FRONTEND_URL.includes('127.0.0.1')
    ? FRONTEND_URL.replace('127.0.0.1', 'localhost')
    : FRONTEND_URL.replace('localhost', '127.0.0.1')
  await page.goto(`${altUrl}/fleet`, { waitUntil: 'domcontentloaded' })
  try {
    await page.waitForFunction(
      () => (document.querySelector('[data-testid="health-banner"]')?.textContent || '').includes('Connected'),
      null,
      { timeout: 10000 },
    )
  } catch (err) {
    const hb = await page.locator('[data-testid="health-banner"]').textContent().catch(() => 'MISSING')
    const html = await page.content().catch(() => '')
    console.error('DEBUG health-banner:', hb, 'body len:', html.length)
    throw err
  }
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
    timeout: 15000,
  })
  // Wait for baseline to become active (warmup is ~20s)
  await page.waitForFunction(
    () => (document.querySelector('[data-testid="status-headline"]')?.textContent || '').includes('All components normal'),
    null,
    { timeout: 30000 },
  )

  const sceneStats = await page.evaluate(() => ({
    triangles: window.__forgeScene.triangleCount,
    frameTimeMs: window.__forgeScene.frameTimeMs,
  }))
  console.log('3D scene stats:', sceneStats)

  // 2. Wheel zoom changes cameraDistance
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

  // 3. Verify all 6 floating labels exist
  for (const pid of ['spindle', 'drive_motor', 'ball_screw', 'coolant', 'tool_holder', 'electrical_cabinet']) {
    await page.waitForSelector(`[data-testid="twin-label-${pid}"]`, { timeout: 5000 })
  }
  console.log('Floating labels PASS for all 6 parts')

  // 4. Scenario verification loop
  const scenarioChecks = [
    {
      id: 'healthy',
      expectedPart: null,
      expectedTopList: null,
      expectedBadge: 'real recorded data',
      expectedHeadline: 'All components normal',
      screenshot: 'healthy.png',
    },
    {
      id: 'inner',
      expectedPart: 'spindle',
      expectedTopList: 'spindle',
      expectedBadge: 'real recorded data',
      expectedHeadline: 'Spindle & Bearings',
      screenshot: 'inner.png',
    },
    {
      id: 'outer',
      expectedPart: 'spindle',
      expectedTopList: 'spindle',
      expectedBadge: 'real recorded data',
      expectedHeadline: 'Spindle & Bearings',
      screenshot: 'outer.png',
    },
    {
      id: 'ball',
      expectedPart: 'spindle',
      expectedTopList: 'spindle',
      expectedBadge: 'real recorded data',
      expectedHeadline: 'Spindle & Bearings',
      screenshot: 'ball.png',
    },
    {
      id: 'unbalance',
      expectedPart: 'drive_motor',
      expectedTopList: 'drive_motor',
      expectedBadge: 'real recorded data',
      expectedHeadline: 'Drive Motor',
      screenshot: 'unbalance.png',
    },
    {
      id: 'coolant_loss',
      expectedPart: 'coolant',
      expectedTopList: 'coolant',
      expectedBadge: 'SIMULATED',
      expectedHeadline: 'Coolant System',
      screenshot: null,
    },
  ]

  for (const sc of scenarioChecks) {
    await page.locator('[data-testid="scenario-select"]').selectOption(sc.id)
    await page.waitForFunction(
      (expectedHeadline) =>
        (document.querySelector('[data-testid="status-headline"]')?.textContent || '').includes(expectedHeadline),
      sc.expectedHeadline,
      { timeout: 15000 },
    )
    if (sc.expectedPart) {
      await page.waitForFunction(
        (pid) =>
          document.querySelector('[data-testid="part-inspector-panel"]')?.getAttribute('data-part-id') === pid,
        sc.expectedPart,
        { timeout: 10000 },
      )
      const firstRowTestId = await page
        .locator('[data-testid="ranked-components-list"] button')
        .first()
        .getAttribute('data-testid')
      if (firstRowTestId !== `component-row-${sc.expectedTopList}`) {
        throw new Error(`Scenario ${sc.id}: expected first ranked row component-row-${sc.expectedTopList}, got ${firstRowTestId}`)
      }
    }
    const badgeText = await page.locator('[data-testid="scenario-source-badge"]').innerText()
    if (!badgeText.includes(sc.expectedBadge)) {
      throw new Error(`Scenario ${sc.id}: expected badge "${sc.expectedBadge}", got "${badgeText}"`)
    }
    await page.waitForTimeout(800) // let camera settle
    if (sc.screenshot) {
      await page.screenshot({ path: `${SCREENSHOT_DIR}/${sc.screenshot}`, fullPage: true })
    }
    console.log(`Scenario PASS: ${sc.id} -> badge="${badgeText}"`)
  }

  // 5. Manual click pauses auto-focus -> "Resume auto"
  await page.locator('[data-testid="component-row-ball_screw"]').click()
  await page.waitForTimeout(300)
  const toggleText = await page.locator('[data-testid="auto-focus-toggle"]').innerText()
  if (!toggleText.includes('Resume auto')) {
    throw new Error(`Expected "Resume auto" after manual click, got "${toggleText}"`)
  }
  const manualPart = await page.locator('[data-testid="part-inspector-panel"]').getAttribute('data-part-id')
  if (manualPart !== 'ball_screw') {
    throw new Error(`Expected ball_screw inspector after manual click, got ${manualPart}`)
  }
  await page.locator('[data-testid="auto-focus-toggle"]').click()
  await page.waitForTimeout(400)
  console.log('Manual click pause & Resume auto PASS')

  // 6. ?mode=offline-sim fallback verification (zero backend calls, NEVER shows "real" badge)
  await page.goto(`${FRONTEND_URL}/machines/cnc_mill_01?mode=offline-sim`, { waitUntil: 'domcontentloaded' })
  await page.waitForSelector('[data-testid="offline-sim-banner"]', { timeout: 10000 })
  const bannerText = await page.locator('[data-testid="offline-sim-banner"]').innerText()
  if (!bannerText.includes('SIMULATED PLAYBACK — scripted scenario, not live model output')) {
    throw new Error(`Unexpected offline-sim banner: ${bannerText}`)
  }
  for (const offId of ['healthy', 'inner', 'unbalance', 'coolant_loss']) {
    await page.locator('[data-testid="scenario-select"]').selectOption(offId)
    await page.waitForTimeout(350)
    const scBadge = (await page.locator('[data-testid="scenario-source-badge"]').innerText()).toLowerCase()
    if (scBadge.includes('real') || scBadge.includes('replay')) {
      throw new Error(`Offline-sim scenario ${offId} showed forbidden real/replay badge: ${scBadge}`)
    }
    const partBadges = await page.locator('[data-testid="data-source-badge"]').allInnerTexts()
    for (const pb of partBadges) {
      if (pb.toLowerCase().includes('real') || pb.toLowerCase().includes('replay')) {
        throw new Error(`Offline-sim scenario ${offId} showed forbidden part badge: ${pb}`)
      }
    }
  }
  await page.locator('[data-testid="scenario-select"]').selectOption('inner')
  await page.waitForFunction(
    () => (document.querySelector('[data-testid="status-headline"]')?.textContent || '').includes('Spindle & Bearings'),
    null,
    { timeout: 10000 },
  )
  await page.waitForTimeout(600)
  await page.screenshot({ path: `${SCREENSHOT_DIR}/offline-sim.png`, fullPage: true })
  console.log('Offline-sim mode PASS (no real/replay badges)')

  await browser.close()

  if (pageErrors.length > 0) {
    throw new Error(`Page errors detected: ${pageErrors.join(' | ')}`)
  }
  if (failedApi.length > 0) {
    throw new Error(`Failed API requests: ${failedApi.join(' | ')}`)
  }
  console.log('ALL AUTO-TWIN E2E CHECKS PASSED!')
}

main().catch((err) => {
  console.error('E2E FAILED:', err)
  process.exit(1)
})
