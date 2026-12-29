// A supplier's price file: only the parts the company has are changed, the
// rest is told, and the purchase price's history and the replacement stand
// on the part card. The purchase suggestions say why, when and what it costs.
import { expect, test } from '@playwright/test'
import { apiGet, signIn } from './helpers.ts'

const lines = [
  'Artikelnr;Benämning;Nettopris;Ersätts av;Utgått',
  'NF-BB-4415;Bromsbelägg;512,50;;',
  'NF-LF-710;Luftfilter;199;NF-LF-711;Ja',
  'NF-9999;Något ni inte har;10;;',
]
const file = { name: 'nordisk.csv', mimeType: 'text/csv', buffer: Buffer.from(`${lines.join('\r\n')}\r\n`, 'utf-8') }
type Part = { id: string; article_number: string; purchase_price: string | null; discontinued: boolean; replacement_number: string | null }

test('en prisfil uppdaterar bara egna artiklar och syns på artikelkortet', async ({ browser }) => {
  const { context, page } = await signIn(browser, 'lager@demo.se', { viewport: { width: 1280, height: 900 } })
  const before = await apiGet<Part[]>('lager@demo.se', '/workshop/parts')
  await page.goto('/lagg-upp')
  await page.getByLabel('Välj fil').setInputFiles(file)
  await page.getByText('Leverantörens prisfil', { exact: true }).click()
  await page.getByLabel('Vilken leverantörs prisfil?').selectOption({ label: 'Nordisk Fordonsdel AB' })
  await expect(page.getByText('1 rad gäller artiklar ni inte har. De läggs inte upp.')).toBeVisible()
  await expect(page.getByText('1 artikel har utgått hos leverantören.')).toBeVisible()
  await page.getByRole('button', { name: 'Godkänn och uppdatera 2 artiklar' }).click()
  await expect(page.getByRole('heading', { name: /Klart!/ })).toBeVisible()

  const after = await apiGet<Part[]>('lager@demo.se', '/workshop/parts')
  expect(after.length).toBe(before.length)
  const belts = after.find((part) => part.article_number === '10-4415')!
  expect(Number(belts.purchase_price)).toBe(512.5)
  const filter = after.find((part) => part.article_number === '40-0710')!
  expect([filter.discontinued, filter.replacement_number]).toEqual([true, 'NF-LF-711'])

  await page.goto(`/lager/artiklar?artikel=${belts.id}`)
  await page.getByRole('tab', { name: 'Historik' }).click()
  await expect(page.getByRole('heading', { name: 'Prishistorik' })).toBeVisible()
  await expect(page.getByText('Prisfil från Nordisk Fordonsdel AB').first()).toBeVisible()
  await page.goto(`/lager/artiklar?artikel=${filter.id}`)
  await expect(page.getByText(/Leverantören anger NF-LF-711 som ersättare \(finns inte i ert register\)/)).toBeVisible()
  await context.close()
})

test('inköpsförslaget säger varför och vad det kostar', async ({ browser }) => {
  const { context, page } = await signIn(browser, 'lager@demo.se', { viewport: { width: 1280, height: 900 } })
  await page.goto('/lager/inkop')
  const group = page.locator('.purchase-group').first()
  await expect(group.locator('.purchase-why li').first()).toBeVisible()
  await expect(group.getByText(/Beräknad kostnad/)).toBeVisible()
  await context.close()
})
