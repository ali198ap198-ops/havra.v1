// Import och integrationer: a file with errors is corrected and partly
// skipped in the page, the same file is not read in twice by mistake, and
// the import is undone from the history. Fortnox never says it is connected
// on a server where it is not set up.
import { expect, test } from '@playwright/test'
import { apiGet, signIn } from './helpers.ts'

const lines = [
  'Artikelnummer;Benämning;Enhet;Utpris;Inpris;Lagersaldo;Hylla;Leverantör',
  'E2E-IC-1;Oljefilter lång;st;tolv;80;4;E2E-H1;E2E Filter AB',
  'E2E-IC-2;Luftfilter;st;200;100;2;E2E-H1;E2E Filter AB',
  'E2E-IC-3;Bränslefilter;st;300;150;mycket;E2E-H1;E2E Filter AB',
]
const file = { name: 'filter.csv', mimeType: 'text/csv', buffer: Buffer.from(`${lines.join('\r\n')}\r\n`, 'utf-8') }
type Part = { article_number: string; unit_price: string | null }

test('en fil rättas på sidan, läses in, stoppas andra gången och ångras', async ({ browser }) => {
  const { context, page } = await signIn(browser, 'admin@demo.se', { viewport: { width: 1280, height: 900 } })
  await page.goto('/lagg-upp')
  await page.getByLabel('Välj fil').setInputFiles(file)
  await expect(page.getByText('2 rader behöver rättas.')).toBeVisible()
  const report = page.waitForEvent('download')
  await page.getByRole('button', { name: 'Ladda ner felrapport' }).click()
  expect((await report).suggestedFilename()).toBe('felrapport.csv')

  await page.getByLabel('Nytt värde på rad 2, Pris (utpris)').fill('120')
  await page.getByRole('button', { name: 'Använd rättelserna' }).click()
  await expect(page.getByText('1 rad behöver rättas.')).toBeVisible()
  await page.getByRole('button', { name: 'Hoppa över 1 rad med fel' }).click()
  await expect(page.getByText('Ny lagerplats läggs upp på huvudlagret: E2E-H1.')).toBeVisible()
  await expect(page.getByText('Ny leverantör läggs upp: E2E Filter AB.')).toBeVisible()
  await page.getByRole('button', { name: 'Lägg in 2 artiklar' }).click()
  await expect(page.getByRole('heading', { name: /Klart! 2 nya artiklar/ })).toBeVisible()
  const read = (await apiGet<Part[]>('admin@demo.se', '/workshop/parts')).filter((part) => part.article_number.startsWith('E2E-IC'))
  expect(read.map((part) => [part.article_number, Number(part.unit_price)]).sort()).toEqual([['E2E-IC-1', 120], ['E2E-IC-2', 200]])

  // The same file again needs a yes.
  await page.getByLabel('Välj fil').setInputFiles(file)
  await expect(page.getByText(/Filen lästes in/)).toBeVisible()
  await page.getByRole('button', { name: /Hoppa över 2 rader/ }).click()
  await expect(page.getByText(/behöver rättas/)).toBeHidden()
  await expect(page.getByRole('button', { name: /Lägg in 1 artikel|Inget att lägga in/ })).toBeDisabled()

  await page.getByRole('link', { name: 'Historik', exact: true }).click()
  await page.getByRole('button', { name: /filter\.csv/ }).click()
  const skipped = page.waitForEvent('download')
  await page.getByRole('button', { name: 'Ladda ner överhoppade rader' }).click()
  await skipped
  await page.getByRole('button', { name: 'Ångra importen' }).click()
  await expect(page.getByText(/2 artiklar blir kvar med saldo 0/)).toBeVisible()
  await page.getByRole('button', { name: 'Ja, ångra importen' }).click()
  await expect(page.getByText(/2 artiklar blev kvar med saldo 0/)).toBeVisible()
  await context.close()
})

test('systemen, exporten och Fortnox säger vad som är klart', async ({ browser }) => {
  const { context, page } = await signIn(browser, 'admin@demo.se', { viewport: { width: 1280, height: 900 } })
  await page.goto('/lagg-upp/system')
  await expect(page.getByRole('row', { name: /Servicehistorik och materialrader/ })).toContainText('Nej')
  await expect(page.getByText('Ej ansluten')).toBeVisible()
  await page.getByRole('link', { name: 'Öppna Fortnox' }).click()
  await expect(page.getByRole('heading', { name: /Fortnox Ej ansluten/ })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Anslut till Fortnox' })).toHaveCount(0)
  await page.getByRole('link', { name: 'Export', exact: true }).click()
  const list = page.waitForEvent('download')
  await page.getByRole('listitem').filter({ hasText: 'Kunder' }).getByRole('button', { name: 'CSV' }).click()
  expect((await list).suggestedFilename()).toMatch(/\.csv$/)
  await context.close()
})

test('lagret ser inte Fortnox', async ({ browser }) => {
  const { context, page } = await signIn(browser, 'lager@demo.se')
  await page.goto('/lagg-upp')
  await expect(page.getByRole('link', { name: 'Historik', exact: true })).toBeVisible()
  await expect(page.getByRole('link', { name: 'Fortnox', exact: true })).toHaveCount(0)
  await context.close()
})
