// The assistant in the daily work, without a language model: what to bring,
// who else needs a part, and what to plan. The demo's order 1002 (Patrik,
// tomorrow) has three metres of hose planned.
import { expect, test } from '@playwright/test'

import { PHONE, orderByNumber, signIn } from './helpers.ts'

test('the technician is told what to bring and who needs a part', async ({ browser }) => {
  const { context, page } = await signIn(browser, 'patrik@demo.se', PHONE)
  const suggestions = page.getByRole('region', { name: 'Förslag', exact: true })
  const pack = suggestions.getByRole('listitem').filter({ hasText: 'Ta med till order 1002 (imorgon)' })
  await expect(pack).toContainText('3 m Hydraulslang')
  // Put away for the day, also after a reload.
  await pack.getByRole('button', { name: /^Dölj idag/ }).click()
  await expect(pack).toBeHidden()
  await page.reload()
  await expect(page.getByRole('heading', { name: 'Mina jobb' })).toBeVisible()
  await expect(pack).toBeHidden()
  await context.close()

  // Sara looks for hose on a free job (her own would start its clock, which
  // 3-offline.spec.ts counts on doing): Patrik needs some of it.
  const sara = await signIn(browser, 'sara@demo.se', PHONE)
  const { work_order: job } = await orderByNumber('1004')
  await sara.page.goto(`/jobb/${job.id}`)
  await sara.page.getByLabel('Sök artikel').fill('hydraulslang')
  await expect(sara.page.getByText('Reserverat: 3 m till order 1002 (Patrik, imorgon)')).toBeVisible()
  await sara.context.close()
})

test('the assistant answers whether a part is free', async ({ browser }) => {
  const { context, page } = await signIn(browser, 'sara@demo.se', PHONE)
  await page.goto('/ai')
  await page.getByLabel('Din fråga').fill('Finns det hydraulslang, eller ska någon använda den?')
  await page.getByRole('button', { name: 'Skicka fråga' }).click()
  const answer = page.locator('.assistant-answer')
  await expect(answer).toContainText('Ja, Hydraulslang 1/2 tum (50-1212) finns')
  await expect(answer).toContainText('Reserverat: 3 m till order 1002 (Patrik, imorgon)')
  await context.close()
})

test('the office is told which job needs material', async ({ browser }) => {
  const { context, page } = await signIn(browser, 'kontor@demo.se')
  const suggestions = page.getByRole('region', { name: 'Förslag', exact: true })
  const plan = suggestions.getByRole('listitem').filter({ hasText: 'Order 1007 behöver troligen material' })
  await plan.getByRole('link', { name: 'Öppna ordern' }).click()
  await expect(page.getByRole('heading', { name: 'Förslag på servicesats' })).toBeVisible()
  await context.close()
})
