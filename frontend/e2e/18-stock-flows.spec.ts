// The way of the goods: an order from the suggestions, a delivery that is
// short, and stock moved and taken out. The balance a place gets is shown
// before anything is saved, and what is still to come stays ordered.
import { expect, test } from '@playwright/test'
import { apiGet, signIn } from './helpers.ts'

type Stock = { article_number: string; stock_quantity: number; stock_balances: { location_code: string; quantity: number }[] }

const DESKTOP = { viewport: { width: 1280, height: 900 } }

async function stock(number: string): Promise<Stock> {
  const parts = await apiGet<Stock[]>('lager@demo.se', '/workshop/parts')
  return parts.find((part) => part.article_number === number)!
}

const text = (quantity: number) => String(quantity).replace('.', ',')

test('en delleverans tas emot och resten ligger kvar som beställd', async ({ browser }) => {
  const before = await stock('90-0001')
  const { context, page } = await signIn(browser, 'lager@demo.se', DESKTOP)
  await page.goto('/lager/inkop')
  const group = page.locator('.purchase-group', { has: page.getByRole('heading', { name: 'Nordisk Fordonsdel AB' }) })
  await group.getByRole('row', { name: /90-0001/ }).getByRole('textbox').fill('9')
  await group.getByRole('button', { name: /^Skapa inköpsorder/ }).click()
  await page.getByRole('button', { name: 'Markera som beställd' }).click()
  await page.getByRole('button', { name: 'Ta emot varor' }).click()

  const delivery = page.locator('.delivery-note')
  await delivery.getByLabel('Inköpsorder').selectOption({ index: 1 })
  const line = delivery.getByRole('row', { name: /90-0001/ })
  await expect(line).toContainText('9 st')
  await line.getByLabel('Kom 90-0001').fill('4')
  await expect(line).toContainText('5 st')
  for (const other of await delivery.getByRole('textbox', { name: /^Kom (?!90-0001)/ }).all()) await other.fill('0')
  await delivery.getByRole('button', { name: 'Ta emot 1 rad' }).click()
  await expect(delivery.getByText(/^Tog emot 1 rad/)).toBeVisible()
  expect((await stock('90-0001')).stock_quantity).toBe(before.stock_quantity + 4)
  await expect(page.getByRole('row', { name: /90-0001 Glödlampa H7.*4 st/ }).last()).toBeVisible()

  // What did not come is still expected; the count is 0 until more arrives,
  // so a second press receives nothing.
  await expect(delivery.getByLabel('Kom 90-0001')).toHaveValue('0')
  await expect(line).toContainText('9 st4 st')
  await expect(line).toContainText('5 st')
  await page.goto('/lager/inkop')
  await page.getByRole('tab', { name: /^Inköpsorder/ }).click()
  await expect(page.getByRole('row', { name: /Nordisk Fordonsdel AB/ })).toContainText('delvis mottagen0 av 2 rader')
  await context.close()
})

test('flytt och uttag visar saldot före och efter', async ({ browser }) => {
  const before = await stock('40-0610')
  const shelf = before.stock_balances.find((balance) => balance.location_code === '8D')!.quantity
  const { context, page } = await signIn(browser, 'lager@demo.se', DESKTOP)

  await page.goto('/lager/flytt')
  const move = page.getByRole('form', { name: 'Ny flytt' })
  await move.getByLabel('Sök artikel').fill('40-0610')
  await move.getByLabel('Sök artikel').press('Enter')
  const van = await move.getByLabel('Till').locator('option', { hasText: 'BIL-SARA' }).getAttribute('value')
  await move.getByLabel('Till').selectOption(van)
  await move.getByLabel(/^Antal/).fill('1')
  await expect(move.locator('.stock-change')).toContainText('Tillgängligt')
  await expect(move.locator('.stock-change li').first()).toHaveText(`8D – Hylla 8D${text(shelf)} st${text(shelf - 1)} st`)
  await move.getByRole('button', { name: 'Registrera flytt' }).dblclick()
  await expect(move.getByText(/^Flyttat: 1 st 40-0610/)).toBeVisible()
  const moved = await stock('40-0610')
  expect(moved.stock_quantity).toBe(before.stock_quantity)
  expect(moved.stock_balances.find((balance) => balance.location_code === '8D')!.quantity).toBe(shelf - 1)

  await page.goto('/lager/uttag')
  const take = page.getByRole('form', { name: 'Nytt uttag' })
  await take.getByRole('radio', { name: 'Intern verkstad' }).click()
  await take.getByLabel('Sök artikel').fill('40-0610')
  await take.getByLabel('Sök artikel').press('Enter')
  await expect(take.locator('.stock-change li')).toHaveText(`8D – Hylla 8D${text(shelf - 1)} st${text(shelf - 2)} st`)
  await take.getByRole('button', { name: 'Spara uttag' }).click()
  await expect(take.getByText(/^Registrerat: 1 st 40-0610/)).toBeVisible()
  expect((await stock('40-0610')).stock_quantity).toBe(before.stock_quantity - 1)
  await context.close()
})
