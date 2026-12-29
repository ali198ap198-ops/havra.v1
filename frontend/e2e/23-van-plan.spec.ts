// Fyll på bilar: two jobs want the same goods. The first one planned gets
// them, the second one says what is short and where the rest lies, and
// what lies in the van without being needed can be put back.
import { expect, test } from '@playwright/test'
import { apiGet, apiWrite, signIn } from './helpers.ts'

type Location = { id: string; code: string; kind: string; technician_id: string | null; is_default: boolean }
type Part = { id: string; article_number: string }
type Order = { id: string; order_number: string; description: string | null }

test('samma vara lovas bara till ett jobb och resten hämtas från en annan hylla', async ({ browser }) => {
  const admin = 'admin@demo.se'
  const locations = await apiGet<Location[]>(admin, '/workshop/locations')
  const van = locations.find((each) => each.kind === 'vehicle' && each.technician_id)!
  const store = locations.find((each) => each.is_default)!
  for (const code of ['E2E-V1', 'E2E-V2'])
    expect(await apiWrite(admin, 'POST', '/workshop/locations', { code, name: `Hylla ${code}`, kind: 'shelf', parent_id: store.id })).toBe(201)
  const shelves = (await apiGet<Location[]>(admin, '/workshop/locations')).filter((each) => each.code.startsWith('E2E-V'))
  const [first, second] = ['E2E-V1', 'E2E-V2'].map((code) => shelves.find((each) => each.code === code)!)
  expect(await apiWrite(admin, 'POST', '/workshop/parts', {
    article_number: 'E2E-VAN-1', name: 'Drivrem', unit: 'st', default_location_id: first!.id,
  })).toBe(201)
  const part = (await apiGet<Part[]>(admin, '/workshop/parts')).find((each) => each.article_number === 'E2E-VAN-1')!
  for (const [location, quantity] of [[first!, 2], [second!, 1]] as const)
    expect(await apiWrite(admin, 'POST', '/workshop/receipts', { part_id: part.id, quantity, location_id: location.id })).toBe(201)
  for (const [day, description] of [['2027-03-01', 'E2E rem ett'], ['2027-03-02', 'E2E rem två']] as const) {
    expect(await apiWrite(admin, 'POST', '/workshop/work-orders', { description, planned_date: day, assigned_to: van.technician_id })).toBe(201)
    const order = (await apiGet<Order[]>(admin, '/workshop/work-orders')).find((each) => each.description === description)!
    expect(await apiWrite(admin, 'PUT', `/workshop/work-orders/${order.id}/planned-parts`, { lines: [{ part_id: part.id, quantity: 2 }] })).toBe(200)
  }

  const { context, page } = await signIn(browser, 'lager@demo.se', { viewport: { width: 1280, height: 900 } })
  await page.goto('/lager/pafyllning')
  await page.getByLabel('Jobb planerade').fill('2027-03-01')
  await page.getByLabel('Hur många dagar').selectOption({ label: 'Tre dagar' })
  await expect(page.getByText('Material saknas till ett jobb')).toBeVisible()
  const jobs = page.locator('.pick-job')
  await expect(jobs).toHaveCount(2)
  await expect(jobs.nth(1)).toContainText('2 st saknas.')
  await expect(jobs.nth(1)).toContainText('1 st finns i')
  await page.getByText('Allt som ska plockas till de 2 jobben').click()
  await expect(page.locator('.pick-totals')).toContainText('4 st')

  await jobs.nth(0).getByRole('button', { name: 'Lägg i bilen' }).click()
  await expect(page.getByText(/1 artiklar lagda i/)).toBeVisible()
  await expect(jobs.nth(0)).toContainText('Klart')
  await jobs.nth(1).getByRole('button', { name: 'Flytta till bilen' }).click()
  await expect(jobs.nth(1)).toContainText('Finns ingen annanstans. Beställ.')
  await context.close()
})
