// Inställningar as one page in groups, each role with its own, and
// Användare: adding, changing and deactivating people. On a computer and on
// a phone (390 x 844) without sideways scrolling.
import { expect, test, type Page } from '@playwright/test'
import { PHONE, apiGet, apiWrite, signIn } from './helpers.ts'

const DESKTOP = { viewport: { width: 1280, height: 900 } }

const EVERYONE = ['Mitt konto', 'Utseende och app']
const LAST = ['Om Havra och juridik']
const GROUPS = {
  'admin@demo.se': [...EVERYONE, 'Företaget', 'Användare och roller', 'Lager och inventering', 'Fakturering och kopplingar', 'AI och kunskapsbas', 'Säkerhet och system', ...LAST],
  'kontor@demo.se': [...EVERYONE, 'Fakturering och kopplingar', 'Hjälp', ...LAST],
  'lager@demo.se': [...EVERYONE, 'Lager och inventering', 'Hjälp', ...LAST],
  'patrik@demo.se': [...EVERYONE, 'Hjälp', ...LAST],
  'revisor@demo.se': [...EVERYONE, 'Hjälp', ...LAST],
}

async function fitsWidth(page: Page): Promise<void> {
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
  expect(overflow, `sidledsscroll på ${page.url()}`).toBeLessThanOrEqual(0)
}

for (const [email, groups] of Object.entries(GROUPS)) {
  test(`${email} ser bara sina egna inställningar, även i telefonen`, async ({ browser }) => {
    const { context, page } = await signIn(browser, email, PHONE)
    await page.goto('/installningar')
    await expect(page.locator('.settings-group > h2')).toHaveText(groups)
    await expect(page.locator('#system').getByRole('link', { name: 'Ändringslogg' })).toHaveCount(email === 'admin@demo.se' ? 1 : 0)
    await fitsWidth(page)
    // Every row is easy to hit with a thumb.
    const heights = await page.locator('a.settings-row, button.settings-row, label.settings-row').evaluateAll((rows) => rows.map((row) => row.getBoundingClientRect().height))
    expect(Math.min(...heights)).toBeGreaterThanOrEqual(44)
    // An address typed in by hand opens nothing more.
    for (const [path, title] of [['/installningar/foretaget', 'Företaget'], ['/installningar/priser', 'Fakturering och kopplingar'], ['/anvandare', 'Användare och roller']] as const) {
      await page.goto(path)
      await expect(page.getByRole('heading', { name: 'Sidan finns inte' })).toHaveCount(groups.includes(title) ? 0 : 1)
      await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
      await fitsWidth(page)
    }
    await context.close()
  })
}

test('listan på datorn leder till varje grupp, och valen sparas på enheten', async ({ browser }) => {
  const { context, page } = await signIn(browser, 'admin@demo.se', DESKTOP)
  await page.getByRole('link', { name: 'Inställningar' }).click()
  const list = page.getByRole('navigation', { name: 'Inställningar' })
  await list.getByRole('link', { name: 'Lager och inventering' }).click()
  await expect(page).toHaveURL(/#lager$/)
  await expect(page.locator('#lager')).toBeInViewport()
  const marked = list.locator('[aria-current]')
  await expect(marked).toHaveText('Lager och inventering')
  // The mark follows the scrolling.
  await page.mouse.move(700, 400)
  await page.mouse.wheel(0, 5000)
  await expect(marked).toHaveText('Om Havra och juridik')
  await page.mouse.wheel(0, -5000)
  await expect(marked).toHaveText('Mitt konto')

  await page.getByRole('switch', { name: /Blindräkning som standard/ }).check()
  await page.getByLabel('Startsida').selectOption({ label: 'Schema' })
  await page.goto('/lager/inventering?starta=full')
  await expect(page.getByRole('checkbox', { name: /^Blindräkning/ })).toBeChecked()
  await page.goto('/')
  await expect(page).toHaveURL(/\/schema$/)

  // Emptying what is kept leaves the user signed in.
  await page.goto('/installningar')
  await page.getByRole('button', { name: 'Töm' }).click()
  await expect(page.getByText(/Tömt\./)).toBeVisible()
  await page.reload()
  await expect(page.locator('.account-email')).toHaveText('admin@demo.se')

  // Signing out the other devices keeps this one.
  await page.getByRole('button', { name: /Mina enheter/ }).click()
  await page.getByRole('button', { name: 'Logga ut andra enheter' }).click()
  await expect(page.getByText('Klart. Du är bara inloggad här.', { exact: false })).toBeVisible()
  await page.reload()
  await expect(page.locator('.account-email')).toHaveText('admin@demo.se')
  await fitsWidth(page)
  await context.close()
})

test('administratören lägger till, byter roll på och inaktiverar en användare i telefonen', async ({ browser }) => {
  const { context, page } = await signIn(browser, 'admin@demo.se', PHONE)
  await page.goto('/anvandare')
  // Yourself, the only administrator: nothing to press.
  const me = page.locator('.user-item', { hasText: 'admin@demo.se' })
  await expect(me.getByRole('button')).toHaveCount(0)
  await expect(page.locator('.user-item', { hasText: 'patrik@demo.se' })).toContainText('Servicebil')

  await page.getByRole('button', { name: 'Lägg till' }).click()
  await page.getByRole('button', { name: 'Lägg till', exact: true }).click()
  await expect(page.getByText('Skriv personens e-postadress.')).toBeVisible()
  await page.getByLabel('E-postadress').fill('patrik@demo.se')
  await page.getByLabel('Tillfälligt lösenord').fill('Hammare-2026-x')
  await page.getByRole('button', { name: 'Lägg till', exact: true }).click()
  await expect(page.getByText('finns redan i listan')).toBeVisible()
  await page.getByLabel('E-postadress').fill('olle.ny@demo.se')
  await fitsWidth(page)
  await page.getByRole('button', { name: 'Lägg till', exact: true }).click()
  await expect(page.getByText('Olle Ny är tillagd som tekniker', { exact: false })).toBeVisible()

  await page.getByRole('button', { name: 'Byt roll för olle.ny@demo.se' }).click()
  await page.getByLabel('Ny roll för Olle Ny').selectOption('warehouse')
  await page.getByRole('button', { name: 'Spara roll' }).click()
  await expect(page.getByText('Olle Ny är nu lagermedarbetare.')).toBeVisible()

  await page.getByRole('button', { name: 'Inaktivera olle.ny@demo.se' }).click()
  await expect(page.getByText('finns kvar under samma namn', { exact: false })).toBeVisible()
  await page.getByRole('button', { name: 'Ja, inaktivera' }).click()
  await expect(page.locator('.user-item', { hasText: 'olle.ny@demo.se' })).toHaveCount(0)
  await page.getByRole('button', { name: /^Inaktiverade/ }).click()
  await expect(page.locator('.user-item', { hasText: 'olle.ny@demo.se' })).toContainText('Inaktiverad')
  await fitsWidth(page)
  await context.close()

  // The server refuses it too: the only administrator stays.
  const users = await apiGet<{ id: string; email: string }[]>('admin@demo.se', '/users')
  const admin = users.find((user) => user.email === 'admin@demo.se')!
  expect(await apiWrite('admin@demo.se', 'PATCH', `/users/${admin.id}/status`, { is_active: false })).toBe(403)
  expect(await apiWrite('admin@demo.se', 'PATCH', `/users/${admin.id}/role`, { role: 'viewer' })).toBe(403)
})
