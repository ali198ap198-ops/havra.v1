// A forgotten password and a new sign-in address, each with a code by
// e-mail. The e2e backend has no mail server: the mail is only written to
// its log, where the test reads the code.
import { readFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { expect, test } from '@playwright/test'
import { DEMO_PASSWORD, PHONE, apiWrite, signIn } from './helpers.ts'

const LOG = process.env.E2E_BACKEND_LOG ?? join(process.env.TMPDIR ?? tmpdir(), 'faltkoll-e2e-backend.log')

/** The newest code mailed to `email`, once there are `count` of them. */
async function mailedCode(email: string, count: number): Promise<string> {
  const codes = () =>
    readFileSync(LOG, 'utf8')
      .split('\n')
      .filter((line) => line.includes(`to ${email},`))
      .map((line) => /'(\d{6}) är din kod/.exec(line)?.[1])
      .filter((code) => code !== undefined)
  await expect.poll(() => codes().length).toBe(count)
  return codes().at(-1) as string
}

test('glömt lösenord och ny e-postadress med kod', async ({ browser }) => {
  // An account of its own, so the other tests' accounts stay as they are.
  const first = 'glomsk@demo.se'
  const second = 'nyadress@demo.se'
  const password = 'Skiftnyckel-2027'
  expect(await apiWrite('admin@demo.se', 'POST', '/users', { email: first, password: 'Hammare-2026-x', role: 'technician' })).toBe(200)

  const context = await browser.newContext(PHONE)
  const page = await context.newPage()
  await page.goto('/')
  await page.getByLabel('E-postadress').fill(first)
  await page.getByRole('button', { name: 'Glömt lösenordet?' }).click()
  await expect(page.getByLabel('E-postadress')).toHaveValue(first)
  await page.getByRole('button', { name: 'Skicka kod' }).click()
  const code = await mailedCode(first, 1)

  await page.getByLabel('Kod från mejlet').fill(code === '000000' ? '111111' : '000000')
  await page.getByLabel('Nytt lösenord').fill(password)
  await page.getByRole('button', { name: 'Spara nytt lösenord' }).click()
  await expect(page.getByRole('alert')).toContainText('Koden stämmer inte')
  await page.getByLabel('Kod från mejlet').fill(code)
  await page.getByRole('button', { name: 'Spara nytt lösenord' }).click()
  await expect(page.locator('.topbar')).toBeVisible()

  // A technician on a phone reaches Konto too.
  await page.goto('/installningar')
  await expect(page).toHaveURL(/\/installningar\/konto$/)
  await page.getByRole('button', { name: 'Byt e-postadress' }).click()
  await page.getByLabel('Ny e-postadress').fill('patrik@demo.se')
  await page.getByLabel('Ditt lösenord').fill(password)
  await page.getByRole('button', { name: 'Skicka kod' }).click()
  await expect(page.getByRole('alert')).toContainText('används redan')
  await page.getByLabel('Ny e-postadress').fill(second)
  await page.getByRole('button', { name: 'Skicka kod' }).click()
  await page.getByLabel('Kod från mejlet').fill(await mailedCode(second, 1))
  await page.getByRole('button', { name: 'Byt e-postadress' }).click()
  await expect(page.getByText(`Klart. Du loggar nu in med ${second}.`)).toBeVisible()
  await expect(page.locator('.account-row strong')).toHaveText(second)

  // The password can be changed while signed in, without the old one.
  await page.getByRole('button', { name: 'Byt lösenord' }).click()
  await page.getByRole('button', { name: 'Skicka kod' }).click()
  await page.getByLabel('Kod från mejlet').fill(await mailedCode(second, 2))
  await page.getByLabel('Nytt lösenord').fill(DEMO_PASSWORD + 'xyz')
  await page.getByRole('button', { name: 'Spara nytt lösenord' }).click()
  await expect(page.getByText('Klart. Ditt lösenord är bytt')).toBeVisible()
  await page.reload()
  await expect(page.locator('.account-row strong')).toHaveText(second)
  await context.close()
})

test('kontoret ser Konto bredvid Företaget', async ({ browser }) => {
  const { context, page } = await signIn(browser, 'kontor@demo.se', { viewport: { width: 1280, height: 900 } })
  await page.getByRole('link', { name: 'Inställningar' }).click()
  await page.getByRole('navigation', { name: 'Inställningar' }).getByRole('link', { name: 'Konto' }).click()
  await expect(page.locator('.account-row strong')).toHaveText('kontor@demo.se')
  await context.close()
})
