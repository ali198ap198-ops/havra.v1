// Forgotten material: a service template plans the job, the technician is
// asked about what is not on the order, the office adds it before the
// invoice, and the deviation follows along on its own page.
import { expect, test, type Page } from '@playwright/test'
import { PHONE, apiGet, signIn, type WorkOrder } from './helpers.ts'

test.describe.configure({ mode: 'serial' })

const card = (page: Page, heading: string | RegExp) =>
  page.locator('section.job-card', { has: page.getByRole('heading', { name: heading }) })

type Deviations = { items: { kind: string; order_number: string; status: string }[]; money: Record<string, string> }
const DESCRIPTION = 'Byta olja och filter på gården.'
let order: WorkOrder & { description: string }

async function addPart(page: Page, barcode: string, name: string, amount: string) {
  const search = page.getByLabel('Sök artikel').last()
  await search.fill(barcode)
  await page.locator('.part-picker-option', { hasText: name }).click()
  await expect(page.locator('.template-parts li', { hasText: name })).toBeVisible()
  await page.locator('.template-parts li', { hasText: name }).getByRole('textbox').first().fill(amount)
}

test('kontoret gör en servicemall och en order efter den', async ({ browser }) => {
  const { context, page } = await signIn(browser, 'kontor@demo.se')
  await page.goto('/installningar')
  await page.getByRole('link', { name: /Servicemallar/ }).click()
  await page.getByRole('button', { name: 'Oljebyte', exact: true }).click()
  await addPart(page, '7350012406103', 'Oljefilter', '1')
  await addPart(page, '7350012405991', 'Motorolja 15W-40 lös', '12,5')
  await page.getByRole('button', { name: 'Spara mallen' }).click()
  await expect(page.getByText('Mallen är sparad.')).toBeVisible()

  await page.goto('/arbetsordrar/ny')
  await page.getByLabel('Uppdrag').fill(DESCRIPTION)
  await page.getByLabel('Uppdrag').blur()
  await page.getByRole('button', { name: 'Använd Oljebyte' }).click()
  await page.getByLabel('Sök kund att välja').fill('Lindqvist')
  await page.getByLabel('Tekniker').selectOption({ label: 'Sara' })
  await page.getByRole('button', { name: 'Skapa arbetsorder' }).click()
  await expect(page.getByText(/^Arbetsorder \d+ är skapad\.$/)).toBeVisible()
  const orders = await apiGet<(WorkOrder & { description: string })[]>('kontor@demo.se', '/workshop/work-orders')
  order = orders.find((each) => each.description === DESCRIPTION)!

  await page.goto(`/arbetsordrar/${order.id}`)
  await expect(page.locator('.planned-parts .planned-list li')).toHaveCount(2)
  await context.close()
})

test('teknikern får veta vad som saknas, utan priser', async ({ browser }) => {
  const { context, page } = await signIn(browser, 'sara@demo.se', PHONE)
  await page.goto(`/jobb/${order.id}`)
  if (await page.getByRole('button', { name: 'Påbörja' }).isVisible()) await page.getByRole('button', { name: 'Påbörja' }).click()
  const checks = card(page, 'Oljebyte')
  await checks.getByRole('checkbox').first().click()
  await expect(checks.getByText('1 av 2 kontrollpunkter är klara.')).toBeVisible()
  await page.getByPlaceholder(/Skanna|Artikel/).first().fill('7350012406103')
  await page.locator('.part-hits button', { hasText: 'Oljefilter' }).first().click()
  await expect(page.locator('.lines > li', { hasText: 'Oljefilter' })).toBeVisible()
  await page.locator('textarea.work-text').fill('Bytt motorolja och oljefilter.')

  await page.getByRole('button', { name: 'Klar – granska och skicka' }).click()
  const missing = page.locator('.submit-missing')
  await expect(missing).toContainText('Motorolja 15W-40 lös')
  await expect(missing).toContainText('Kontrollpunkter som inte är avbockade')
  await expect(missing).not.toContainText(/\d\s*kr/)
  await page.getByRole('button', { name: 'Skicka ändå till kontoret' }).click()
  await expect(page.getByText('Klart! Ordern ligger nu hos kontoret för granskning.')).toBeVisible()
  await context.close()
})

test('kontoret lägger till oljan och kan sedan godkänna', async ({ browser }) => {
  const { context, page } = await signIn(browser, 'kontor@demo.se')
  await page.goto('/avvikelser?grupp=billing')
  const row = page.locator('.deviation-list li', { hasText: order.order_number })
  await expect(row).toContainText('Motorolja 15W-40 lös')
  await row.getByRole('link').click()
  await expect(page.getByRole('heading', { name: 'Möjlig saknad materialrad' })).toBeVisible()

  await page.goto(`/arbetsordrar/${order.id}`)
  const review = card(page, 'Granskning')
  await expect(review).toContainText('Motorolja 15W-40 lös')
  await review.getByRole('button', { name: 'Lägg till materialet' }).click()
  await expect(review.getByLabel('Antal (l)')).toHaveValue('12,5')
  await review.getByRole('button', { name: 'Lägg till på ordern' }).click()
  await expect(page.getByText('Materialet är tillagt på ordern och på underlaget.')).toBeVisible()
  await expect(page.locator('.basis-group.material')).toContainText('Motorolja 15W-40 lös')
  await expect(review).not.toContainText('Motorolja 15W-40 lös')

  // Possible, added and invoiced are three different amounts.
  await page.goto('/avvikelser?visa=avslutade&grupp=billing')
  await expect(page.locator('.deviation-list li', { hasText: order.order_number })).toContainText('Materialet lades till')
  const all = await apiGet<Deviations>('kontor@demo.se', '/workshop/deviations')
  // 12.5 l at 79 kr, less the farm's own discount if it has one.
  expect(Number(all.money.added_amount)).toBeGreaterThan(0)
  expect(Number(all.money.invoiced_amount)).toBe(0)
  expect(all.items.filter((each) => each.order_number === order.order_number && each.kind === 'missing_material')).toEqual([])
  await context.close()
})

test('lagret hanterar en avvikelse men ser inga av fakturans', async ({ browser }) => {
  const { context, page } = await signIn(browser, 'lager@demo.se')
  await page.getByRole('link', { name: 'Avvikelser', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Avvikelser' })).toBeVisible()
  await expect(page.getByText('Möjlig missad debitering')).toHaveCount(0)

  // The number on the button is the number of rows it opens.
  const group = page.getByRole('group', { name: 'Typ av avvikelse' }).getByRole('button').nth(1)
  const count = Number(await group.locator('b').textContent())
  await group.click()
  await expect(page.locator('.deviation-list li')).toHaveCount(count)

  await page.getByRole('button', { name: 'Rapportera avvikelse' }).click()
  await page.getByLabel('Vad har du sett?').fill('Hyllan är tom fast saldot säger 12.')
  await page.getByLabel('Sök artikel').fill('7350012406103')
  await page.locator('.part-picker-option', { hasText: 'Oljefilter' }).click()
  await page.getByRole('button', { name: 'Skicka rapporten' }).click()
  const view = page.locator('.deviation-view')
  await expect(view).toContainText('Hyllan är tom fast saldot säger 12.')
  await view.getByRole('button', { name: 'Begär omräkning' }).click()
  await expect(view.getByText(/Artikeln är markerad för räkning/)).toBeVisible()
  await view.getByLabel('Kommentar').fill('Låg på fel hylla.')
  await view.getByRole('button', { name: 'Markera åtgärdad' }).click()
  await expect(view.getByText('Avvikelsen är avslutad.')).toBeVisible()
  await expect(view.locator('.review-log')).toContainText('Låg på fel hylla.')
  await context.close()

  const technician = await signIn(browser, 'sara@demo.se', PHONE)
  await technician.page.goto('/avvikelser')
  await expect(technician.page.getByRole('heading', { name: 'Sidan finns inte' })).toBeVisible()
  await technician.context.close()
})
