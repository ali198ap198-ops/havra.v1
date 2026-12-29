// Someone new is greeted, shown around one page at a time, and not greeted
// again on another device. The tour can be taken again from the help.
import { expect, test } from '@playwright/test'

import { PHONE, signIn } from './helpers.ts'

test('a new technician is shown around once, on every device', async ({ browser }) => {
  const { context, page } = await signIn(browser, 'sara@demo.se', PHONE)
  const greeting = page.getByRole('region', { name: 'Ny till Havra' })
  await expect(greeting).toContainText('Ny till appen? Här är instruktionerna.')

  // The film first: the greeting is still there afterwards, and after a reload.
  await greeting.getByRole('button', { name: 'Se filmen' }).click()
  await expect(page.getByLabel('Film: så fungerar Havra')).toBeVisible()
  await page.getByRole('button', { name: 'Stäng hjälpen' }).click()
  await page.reload()
  await greeting.getByRole('button', { name: 'Visa mig runt' }).click()

  const tour = page.getByRole('region', { name: 'Rundtur i appen' })
  await expect(tour).toContainText('Steg 1 av 5')
  await expect(greeting).toHaveCount(0)
  for (const path of ['/jobb', '/lager', '/meddelanden', '/ai']) {
    await tour.getByRole('button', { name: 'Nästa' }).click()
    await expect(page).toHaveURL(new RegExp(`${path}$`))
    await expect(page.getByRole('heading', { name: 'Sidan finns inte' })).toHaveCount(0)
  }
  await tour.getByRole('button', { name: 'Tillbaka' }).click()
  await expect(page).toHaveURL(/\/meddelanden$/)
  await tour.getByRole('button', { name: 'Nästa' }).click()
  const told = page.waitForResponse((response) => response.url().endsWith('/auth/introduced'))
  await tour.getByRole('button', { name: 'Klar, sätt igång' }).click()
  expect((await told).ok()).toBe(true)
  await expect(tour).toHaveCount(0)
  await expect(greeting).toHaveCount(0)
  await context.close()

  // Another device: not new any more, but the tour is in the help.
  const other = await signIn(browser, 'sara@demo.se')
  await expect(other.page.getByRole('heading', { name: 'Mina jobb' })).toBeVisible()
  await expect(other.page.getByRole('region', { name: 'Ny till Havra' })).toHaveCount(0)
  await other.page.getByRole('button', { name: 'Hjälp' }).first().click()
  await other.page.getByRole('button', { name: 'Visa mig runt i appen' }).click()
  await expect(other.page.getByRole('region', { name: 'Rundtur i appen' })).toContainText('Steg 1 av 5')
  await other.page.getByRole('button', { name: 'Avsluta rundturen' }).click()
  await expect(other.page.getByRole('region', { name: 'Rundtur i appen' })).toHaveCount(0)
  await other.context.close()
})

test('someone who skips the introduction is not greeted again', async ({ browser }) => {
  const first = await signIn(browser, 'lager@demo.se')
  const told = first.page.waitForResponse((response) => response.url().endsWith('/auth/introduced'))
  await first.page.getByRole('button', { name: 'Hoppa över' }).click()
  expect((await told).ok()).toBe(true)
  await first.context.close()

  const second = await signIn(browser, 'lager@demo.se')
  await expect(second.page.getByRole('heading', { name: 'Lageröversikt' })).toBeVisible()
  await expect(second.page.getByRole('region', { name: 'Ny till Havra' })).toHaveCount(0)
  await second.context.close()
})
