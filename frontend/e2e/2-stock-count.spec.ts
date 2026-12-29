// A stock count: the warehouse worker counts zone A on the phone and sends
// it for review; the administrator, who did not count, approves it, and
// the stock follows the count.
import { expect, test } from '@playwright/test'
import { PHONE, apiGet, signIn } from './helpers.ts'

type Count = { id: string; name: string; status: string; line_count: number; counted_count: number }

test('lagret inventerar zon A och administratören godkänner', async ({ browser }) => {
  const before = await apiGet<Count[]>('admin@demo.se', '/workshop/stock-counts')
  const warehouse = await signIn(browser, 'lager@demo.se', PHONE)
  const page = warehouse.page

  await page.goto('/lager/inventering')
  await page.getByRole('button', { name: 'Starta inventering' }).first().click()
  const form = page.getByRole('form', { name: 'Ny inventering' })
  await form.getByText('Hel inventering').click()
  const zoneA = await form.locator('select option', { hasText: 'Zon A' }).first().getAttribute('value')
  await form.locator('select').first().selectOption(zoneA!)
  // How much there is to count is known before it starts.
  await expect(form.getByText(/^\d+ rad(er)? att räkna$/)).toBeVisible()
  await form.getByRole('button', { name: 'Starta och räkna' }).click()

  const panel = page.locator('.count-panel')
  await expect(panel).toBeVisible()
  // Every line in the zone, shelf by shelf, in the order you walk them.
  await expect(panel.locator('.count-place').first()).toBeVisible()
  const rows = panel.locator('.count-row')
  const count = await rows.count()
  expect(count).toBeGreaterThan(1)
  await expect(rows.first()).toContainText('Ej räknad')

  // Three of the first article are found: typed, and Enter saves the line,
  // shows the receipt and brings up the next one. Every other bin is
  // empty: one tap each.
  const card = panel.locator('.count-focus')
  await card.locator('input.count-amount').fill('3')
  await card.locator('input.count-amount').press('Enter')
  await expect(panel.getByText(/^Sparat: .*, 3 st$/)).toBeVisible()
  await expect(rows.first()).toContainText('Räknad: 3 st')
  await expect(card.locator('input.count-amount')).toBeFocused()
  for (let counted = 2; counted <= count; counted++) {
    await card.getByRole('button', { name: 'Tom hylla (0)' }).click()
    await expect(page.getByText(`Räknade ${counted} av ${count}`)).toBeVisible()
  }
  await expect(panel.getByText('Allt är räknat', { exact: true })).toBeVisible()

  await page.getByRole('button', { name: 'Skicka till granskning' }).click()
  await expect(page.locator('.count-status.review').first()).toBeVisible()
  await warehouse.context.close()

  const counts = await apiGet<Count[]>('admin@demo.se', '/workshop/stock-counts')
  const created = counts.find((count) => !before.some((old) => old.id === count.id))
  expect(created?.status).toBe('review')
  expect(created?.counted_count).toBe(created?.line_count)

  const admin = await signIn(browser, 'admin@demo.se', { viewport: { width: 1280, height: 900 } })
  await admin.page.goto('/lager/inventering')
  await admin.page.locator('.count-card', { hasText: created!.name }).filter({ hasText: 'Granskas' }).getByRole('button', { name: 'Granska' }).click()
  // Stock worth much is gone: the approval waits for a reason.
  await expect(admin.page.getByRole('button', { name: 'Godkänn inventeringen' })).toBeDisabled()
  await admin.page.getByLabel('Samma orsak på alla rader som saknar orsak').selectOption({ label: 'Svinn' })
  await admin.page.getByRole('button', { name: 'Godkänn inventeringen' }).click()
  await admin.page.getByRole('button', { name: 'Bekräfta godkännande' }).click()
  await expect(admin.page.locator('.count-header .count-status')).toHaveText('Godkänd')
  await expect(admin.page.getByText('Inventeringen är klar')).toBeVisible()
  await admin.context.close()

  const after = await apiGet<Count>('admin@demo.se', `/workshop/stock-counts/${created!.id}`)
  expect(after.status).toBe('approved')
})

type CountDetail = Count & {
  lines: { id: string; article_number: string; tracking: string; counted: number | null; location_code: string }[]
}

test('snabbläge sparar varje skanning direkt och varnar när någon annan redan räknat', async ({ browser }) => {
  const before = await apiGet<Count[]>('admin@demo.se', '/workshop/stock-counts')
  const warehouse = await signIn(browser, 'lager@demo.se', PHONE)
  const page = warehouse.page
  await page.goto('/lager/inventering')
  await page.getByRole('button', { name: 'Starta inventering' }).first().click()
  const form = page.getByRole('form', { name: 'Ny inventering' })
  await form.getByText('Hel inventering').click()
  const zoneA = await form.locator('select option', { hasText: 'Zon A' }).first().getAttribute('value')
  await form.locator('select').first().selectOption(zoneA!)
  // How much there is to count is known before it starts.
  await expect(form.getByText(/^\d+ rad(er)? att räkna$/)).toBeVisible()
  await form.getByRole('button', { name: 'Starta och räkna' }).click()
  const panel = page.locator('.count-panel')
  await expect(panel).toBeVisible()

  const counts = await apiGet<Count[]>('admin@demo.se', '/workshop/stock-counts')
  const created = counts.find((count) => !before.some((old) => old.id === count.id))!
  const detail = await apiGet<CountDetail>('admin@demo.se', `/workshop/stock-counts/${created.id}`)
  const target = detail.lines.find((line) => line.tracking === 'none')!
  // Only this line: another line with the same article elsewhere would ask where.
  const scan = panel.getByLabel('Skanna hylla eller artikel')

  await panel.getByText('Inställningar för räkningen').click()
  await panel.getByLabel('Snabbläge: varje skanning är +1 och sparas direkt').check()
  await scan.fill(target.location_code)
  await scan.press('Enter')
  for (let index = 0; index < 2; index++) {
    await scan.fill(target.article_number)
    await scan.press('Enter')
  }
  await expect(panel.getByText(new RegExp(`^\\+1 ${target.article_number}.*totalt 2`))).toBeVisible()
  await expect
    .poll(async () => (await apiGet<CountDetail>('admin@demo.se', `/workshop/stock-counts/${created.id}`)).lines.find((line) => line.id === target.id)?.counted)
    .toBe(2)
  // The choice stays on the device.
  await page.reload()
  await page.locator('.count-card', { hasText: created.name }).getByRole('button', { name: 'Fortsätt räkna' }).click()
  await page.getByText('Inställningar för räkningen').click()
  await expect(page.locator('.count-panel').getByLabel('Snabbläge: varje skanning är +1 och sparas direkt')).toBeChecked()
  await warehouse.context.close()

  // The administrator scans the same article: warned, nothing saved.
  const admin = await signIn(browser, 'admin@demo.se', PHONE)
  await admin.page.goto('/lager/inventering')
  await admin.page.locator('.count-card', { hasText: created.name }).filter({ hasText: 'Räknas' }).getByRole('button', { name: 'Fortsätt räkna' }).click()
  const adminPanel = admin.page.locator('.count-panel')
  const adminScan = adminPanel.getByLabel('Skanna hylla eller artikel')
  await adminScan.fill(target.location_code)
  await adminScan.press('Enter')
  await adminScan.fill(target.article_number)
  await adminScan.press('Enter')
  await expect(adminPanel.getByText(/Obs: Lager har redan räknat raden/)).toBeVisible()
  await admin.context.close()
  const after = await apiGet<CountDetail>('admin@demo.se', `/workshop/stock-counts/${created.id}`)
  expect(after.lines.find((line) => line.id === target.id)?.counted).toBe(2)
})
