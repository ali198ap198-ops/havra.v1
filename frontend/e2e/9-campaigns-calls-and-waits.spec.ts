// What a workshop does around the job itself: a campaign in one press, the
// service van's fee once a day, parts ordered home, a supplier's invoice to
// wait for, and a customer who calls in the middle of a job.
import { expect, test, type Page } from '@playwright/test'
import { PHONE, apiGet, apiWrite, orderByNumber, signIn, submitJob, type WorkOrder } from './helpers.ts'

test.describe.configure({ mode: 'serial' })

const card = (page: Page, heading: string | RegExp) =>
  page.locator('section.job-card', { has: page.getByRole('heading', { name: heading }) })

let order: WorkOrder

test('teknikern: servicebil en gång per dag, del hem och legofaktura', async ({ browser }) => {
  const machines = await apiGet<{ id: string; machine_number: string }[]>('kontor@demo.se', '/workshop/machines')
  const users = await apiGet<{ id: string; email: string }[]>('kontor@demo.se', '/workshop/technicians')
  expect(
    await apiWrite('kontor@demo.se', 'POST', '/workshop/work-orders', {
      machine_id: machines.find((machine) => machine.machine_number === 'MK-0951')!.id,
      assigned_to: users.find((user) => user.email === 'patrik@demo.se')!.id,
      description: 'Drivaxel svarvas och monteras.',
    }),
  ).toBe(201)

  const { context, page } = await signIn(browser, 'patrik@demo.se', PHONE)
  await page.locator('.job-list-item', { hasText: 'Drivaxel svarvas' }).click()
  await expect(page.getByRole('button', { name: 'Pausa', exact: true })).toBeVisible()

  // The first trip asks for the distance, the second one does not, and the
  // day's fee is on the order once.
  const travel = card(page, 'Restid och resor')
  await travel.getByRole('button', { name: 'Servicebil' }).click()
  await travel.getByLabel(/Hur långt är det till kunden/).fill('35')
  await travel.getByRole('button', { name: 'Lägg till servicebil' }).click()
  await expect(page.getByText('Servicebilen är tillagd med fast avgift för dagen.')).toBeVisible()
  await travel.getByRole('button', { name: 'Servicebil (35 km bort)' }).click()
  await expect(page.getByText('Dagens avgift för servicebilen finns redan. Inget mer läggs på.')).toBeVisible()
  await expect(travel.locator('.charges > li')).toHaveCount(1)

  const waits = card(page, 'Orderlagt och lego')
  await waits.getByRole('button', { name: 'Beställ hem en del' }).click()
  await waits.getByLabel('Sök artikel').fill('7350012440107')
  await waits.getByLabel('Sök artikel').press('Enter')
  await expect(waits.locator('.wait-list > li', { hasText: 'Bromsskiva fram' })).toContainText('Ska beställas')

  await waits.getByRole('button', { name: 'Vänta på legofaktura' }).click()
  await waits.getByLabel('Vem ska skicka fakturan?').fill('Enköpings Svets')
  await waits.getByRole('button', { name: 'Håll inne fakturan' }).click()
  await expect(waits.locator('.wait-list > li', { hasText: 'Enköpings Svets' })).toContainText('Väntar')

  const orders = await apiGet<(WorkOrder & { description: string })[]>('kontor@demo.se', '/workshop/work-orders')
  order = orders.find((each) => each.description === 'Drivaxel svarvas och monteras.')!
  await context.close()
})

test('kunden ringer: numret känns igen, jobbet pausas och fortsätter efteråt', async ({ browser }) => {
  const { context, page } = await signIn(browser, 'patrik@demo.se', PHONE)
  await page.goto('/samtal?nummer=%2B46701740627')
  await page.locator('.part-hits button', { hasText: 'Lindqvist Lantbruk' }).click()
  await expect(page.getByRole('heading', { name: 'Lindqvist Lantbruk' })).toBeVisible()
  expect((await orderByNumber(order.order_number)).work_order.status).toBe('paused')

  await page.getByRole('button', { name: `Lägg på och fortsätt med ${order.order_number}` }).click()
  await expect(page.getByText(`Arbetsorder ${order.order_number}`)).toBeVisible()
  await expect(page.getByRole('button', { name: 'Pausa', exact: true })).toBeVisible()

  const orders = await apiGet<(WorkOrder & { kind: string })[]>('kontor@demo.se', '/workshop/work-orders')
  expect(orders.filter((each) => each.kind === 'phone_support').map((each) => each.status)).toEqual(['no_charge'])

  await submitJob(page)
  await context.close()
})

test('kontoret: kampanj med ett tryck, och fakturan väntar tills allt har kommit', async ({ browser }) => {
  const { context, page } = await signIn(browser, 'kontor@demo.se', { viewport: { width: 1280, height: 900 } })
  await expect(page.getByRole('heading', { name: /Klara för granskning/ })).toBeVisible()
  await page.goto(`/arbetsordrar/${order.id}`)

  await page.getByRole('button', { name: /^Lägg på Vinterkampanj, 10 %/ }).click()
  await expect(page.getByText('10 % rabatt på arbete och artiklar')).toBeVisible()
  const invoice = page.getByRole('button', { name: 'Markera fakturerad' })
  await expect(invoice).toBeDisabled()

  // The turner's invoice: 2000 kr and the company's 25 % on top.
  const waits = card(page, 'Orderlagt och lego')
  await waits.getByRole('button', { name: 'Fakturan har kommit' }).click()
  await waits.getByLabel('Vad kostade det er? (kr)').fill('2000')
  await expect(waits.getByLabel('Pris till kunden (kr)')).toHaveValue('2500')
  await waits.getByRole('button', { name: 'Bocka av' }).click()
  await expect(page.locator('.basis-group.external')).toContainText('2 500 kr')
  await expect(invoice).toBeDisabled()

  // The part is received for the order: priced, on the order, nothing waits.
  const parts = await apiGet<{ id: string; article_number: string }[]>('kontor@demo.se', '/workshop/parts')
  const part = parts.find((each) => each.article_number === '10-4410')!
  const suggestions = await apiGet<{ part_id: string; for_orders: number }[]>('lager@demo.se', '/workshop/purchase-suggestions')
  expect(suggestions.find((each) => each.part_id === part.id)?.for_orders).toBe(1)
  expect(await apiWrite('lager@demo.se', 'POST', '/workshop/receipts', { part_id: part.id, quantity: 1 })).toBeLessThan(300)
  await page.reload()
  await expect(page.locator('.basis-group.material')).toContainText('Bromsskiva fram')
  // What came in after the approval would need a new one: approve last.
  await page.getByRole('button', { name: 'Godkänn för fakturering' }).click()
  await invoice.click()
  await page.getByRole('button', { name: 'Ja, markera fakturerad' }).click()
  await expect(page.getByText('Markerad som fakturerad. Underlaget är låst.')).toBeVisible()
  await context.close()
})
