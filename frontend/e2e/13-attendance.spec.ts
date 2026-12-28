// Clocking in, a break and out on the phone, with the job's clock and the
// schedule following; the office's week; and the work report. People of the
// test's own, whose days are empty.
import { expect, test } from '@playwright/test'
import { PHONE, apiGet, apiWrite, goOffline, goOnline, signIn, type WorkOrder } from './helpers.ts'

const TECHNICIAN = 'stamplare@demo.se'
const PASSWORD = 'Hammare-2026-x'

test('teknikern stämplar med rast, schemat och chefen ser det', async ({ browser }) => {
  expect(await apiWrite('admin@demo.se', 'POST', '/users', { email: TECHNICIAN, password: PASSWORD, role: 'technician' })).toBe(200)
  const users = await apiGet<{ id: string; email: string }[]>('kontor@demo.se', '/workshop/technicians')
  const technician = users.find((user) => user.email === TECHNICIAN)!.id
  expect(await apiWrite('kontor@demo.se', 'POST', '/workshop/work-orders', { description: 'Smörj ledbulten.', assigned_to: technician })).toBe(201)
  const job = (await apiGet<(WorkOrder & { description: string })[]>('kontor@demo.se', '/workshop/work-orders')).find(
    (each) => each.description === 'Smörj ledbulten.',
  )!
  const hoursAgo = (hours: number) => new Date(Date.now() - hours * 3_600_000).toISOString()
  const status = async () => (await apiGet<{ work_order: WorkOrder }>('kontor@demo.se', `/workshop/work-orders/${job.id}`)).work_order.status

  const { context, page } = await signIn(browser, TECHNICIAN, PHONE, PASSWORD)
  const card = page.getByRole('region', { name: 'Stämpelklocka' })
  await expect(card).toContainText('Du är inte instämplad')
  await card.getByRole('button', { name: 'Stämpla in' }).click()
  await expect(card).toContainText('Inne sedan')
  expect(await apiWrite(TECHNICIAN, 'POST', `/workshop/work-orders/${job.id}/start`, {}, PASSWORD)).toBe(200)

  // The break is pressed without a connection, and reaches the server after.
  await goOffline(context, page)
  await card.getByRole('button', { name: 'Rast' }).click()
  await expect(card).toContainText('Rast sedan')
  await expect(card).toContainText('Väntar på täckning')
  await goOnline(context, page)
  await expect(card).not.toContainText('Väntar på täckning')
  expect(await status()).toBe('paused')

  const office = await signIn(browser, 'admin@demo.se', { viewport: { width: 1360, height: 850 } })
  await office.page.goto('/schema')
  const row = office.page.getByRole('row', { name: /^Stamplare/ })
  await expect(row).toContainText('Rast sedan')
  if (process.env.SHOTS) {
    await page.screenshot({ path: `${process.env.SHOTS}/1-tekniker-rast.png` })
    await office.page.screenshot({ path: `${process.env.SHOTS}/2-schema.png` })
  }

  await card.getByRole('button', { name: 'Avsluta rast' }).click()
  await expect(card).toContainText('Inne sedan')
  expect(await status()).toBe('in_progress')
  await card.getByRole('button', { name: 'Stämpla ut' }).click()
  await expect(card).toContainText('Du är inte instämplad')
  expect(await status()).toBe('paused')

  // A day of nine hours yesterday that nobody clocked, written in by the office.
  const day = { started_at: hoursAgo(33), ended_at: hoursAgo(24), breaks: [{ started_at: hoursAgo(29), ended_at: hoursAgo(28.5) }], user_id: technician, reason: 'Glömde stämpla' }
  expect(await apiWrite('kontor@demo.se', 'POST', '/workshop/attendance/days', day)).toBe(201)

  await office.page.getByRole('link', { name: 'Tidrapport' }).click()
  // On a Monday the day before is in last week.
  const weekday = (at: string) => new Date(at).toLocaleDateString('sv-SE', { weekday: 'short', timeZone: 'Europe/Stockholm' })
  const lastWeek = weekday(new Date().toISOString()) === 'mån' || (weekday(new Date().toISOString()) === 'tis' && weekday(day.started_at) === 'sön')
  if (lastWeek) await office.page.getByRole('button', { name: 'Förra veckan' }).click()
  await expect(office.page.getByRole('row', { name: /^Stamplare/ })).toContainText('8 h 30 min')
  if (process.env.SHOTS) await office.page.screenshot({ path: `${process.env.SHOTS}/3-tidrapport.png` })
  const file = office.page.waitForEvent('download')
  await office.page.getByRole('button', { name: 'Excel till lönen' }).click()
  expect((await file).suggestedFilename()).toMatch(/^tider-.*\.xlsx$/)

  await office.page.getByRole('button', { name: 'Arbetsrapport' }).click()
  const turnOn = office.page.getByRole('button', { name: 'Slå på arbetsrapporten' })
  await expect(turnOn).toBeDisabled()
  if (process.env.SHOTS) await office.page.screenshot({ path: `${process.env.SHOTS}/4-rapport-avstangd.png` })
  await office.page.getByLabel('Personalen är informerad').check()
  await turnOn.click()
  await expect(office.page.getByRole('row', { name: /^Stamplare/ })).toContainText('Stäm av')
  if (process.env.SHOTS) await office.page.screenshot({ path: `${process.env.SHOTS}/5-arbetsrapport.png` })
  await office.context.close()

  // The technician reads the same about themselves, and corrects a time.
  await card.getByRole('link', { name: 'Mina tider' }).click()
  await expect(page.getByText('Det här är samma siffror som din chef ser om dig.')).toBeVisible()
  await page.getByRole('button', { name: /^Ändra / }).last().click()
  await page.getByRole('button', { name: 'Lägg till rast' }).scrollIntoViewIfNeeded()
  if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/6-mina-tider.png`, fullPage: true })
  await context.close()

  // The other tests count on the demo's own technicians.
  expect(await apiWrite('admin@demo.se', 'PATCH', `/users/${technician}/status`, { is_active: false })).toBe(200)
})
