// Verksamhetsinsikter and Värdet av Havra: possible, confirmed, invoiced and
// paid money stand apart, and time is only estimated from the user's figure.
import { expect, test } from '@playwright/test'
import { signIn } from './helpers.ts'

test('nyckeltalen och rapporten skiljer på möjligt och bekräftat', async ({ browser }) => {
  const { context, page } = await signIn(browser, 'admin@demo.se', { viewport: { width: 1280, height: 900 } })
  await page.goto('/lager')
  const insights = page.getByRole('region', { name: 'Verksamhetsinsikter' })
  await expect(insights.getByText('Möjlig missad debitering')).toBeVisible()
  await expect(insights.getByText('Återvunnet och fakturerat')).toBeVisible()
  await insights.getByRole('link', { name: 'Värdet av Havra' }).click()
  const report = page.locator('.wh-report.wide')
  await expect(report.getByText('kan appen inte räkna ut')).toBeVisible()
  await expect(report.getByText('kräver ett anslutet ekonomisystem').or(report.getByText('enligt ekonomisystemet'))).toBeVisible()
  await report.getByText('Uppskatta sparad tid').click()
  await expect(report.getByRole('status')).toBeHidden()
  await report.getByLabel('Minuter: Fakturaunderlag som räknades ihop').fill('30')
  await expect(report.getByRole('status')).toContainText('Uppskattning')
  await context.close()
})

test('lagret ser inga debiteringsbelopp och teknikern inga nyckeltal', async ({ browser }) => {
  const store = await signIn(browser, 'lager@demo.se', { viewport: { width: 1280, height: 900 } })
  await store.page.goto('/lager')
  const insights = store.page.getByRole('region', { name: 'Verksamhetsinsikter' })
  await expect(insights.getByText('Totalt lagervärde')).toBeVisible()
  await expect(insights.getByText('debitering', { exact: false }).nth(1)).toBeHidden()
  await expect(insights.getByRole('link', { name: 'Värdet av Havra' })).toBeHidden()
  await store.context.close()
})
