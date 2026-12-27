// A customer called in the middle of a job and the clock was wrong: the
// technician corrects the finished call, the job's time gives way, and the
// office sees it. A technician of the test's own, whose day is empty.
import { expect, test } from '@playwright/test'
import { PHONE, apiGet, apiWrite, orderByNumber, signIn, type WorkOrder } from './helpers.ts'

const TECHNICIAN = 'tidstest@demo.se'
const PASSWORD = 'Hammare-2026-x'
const minutesAgo = (minutes: number) => new Date(Date.now() - minutes * 60_000)

test('teknikern rättar tiderna efter samtalet, även när ordern är klar', async ({ browser }) => {
  expect(
    await apiWrite('admin@demo.se', 'POST', '/users', { email: TECHNICIAN, password: PASSWORD, role: 'technician' }),
  ).toBe(200)
  const users = await apiGet<{ id: string; email: string }[]>('kontor@demo.se', '/workshop/technicians')
  const technician = users.find((user) => user.email === TECHNICIAN)!.id
  for (const description of ['Byt hydraulslang.', 'Kunden ringde om larm.']) {
    expect(await apiWrite('kontor@demo.se', 'POST', '/workshop/work-orders', { description, assigned_to: technician })).toBe(201)
  }
  const orders = await apiGet<(WorkOrder & { description: string })[]>('kontor@demo.se', '/workshop/work-orders')
  const job = orders.find((each) => each.description === 'Byt hydraulslang.')!
  const call = orders.find((each) => each.description === 'Kunden ringde om larm.')!
  const press = async (order: WorkOrder, button: string, minutes: number) =>
    expect(
      await apiWrite(TECHNICIAN, 'POST', `/workshop/work-orders/${order.id}/${button}`, {
        at: minutesAgo(minutes).toISOString(),
      }, PASSWORD),
    ).toBe(200)
  // The job from two hours ago, the call from one hour ago, for half an hour.
  await press(job, 'start', 120)
  await press(call, 'start', 60)
  await press(call, 'complete', 30)

  const { context, page } = await signIn(browser, TECHNICIAN, PHONE, PASSWORD)
  await page.locator('.job-list-item', { hasText: 'Kunden ringde om larm.' }).click()
  await page.getByText('Arbetspass (1)').click()
  await page.getByRole('button', { name: /^Ändra passet/ }).click()

  // The call really started 20 minutes earlier: in the middle of the job.
  const began = page.getByLabel('Började')
  await began.fill(await page.evaluate((at) => {
    const local = new Date(at - new Date(at).getTimezoneOffset() * 60_000)
    return local.toISOString().slice(0, 16)
  }, minutesAgo(80).getTime()))
  // A corrected time needs a reason.
  await expect(page.getByRole('button', { name: 'Spara' })).toBeDisabled()
  await page.getByRole('button', { name: 'Glömde starta klockan' }).click()
  await page.getByRole('button', { name: 'Spara' }).click()
  await expect(page.getByRole('alert')).toContainText(`Tiden krockar med passet på order ${job.order_number}`)
  await page.getByRole('button', { name: 'Flytta det passet också' }).click()
  await expect(page.getByText('Tiden är ändrad. Kontoret ser vad klockan visade från början.')).toBeVisible()
  await expect(page.getByText(/Ändrat av dig\. Klockan visade/)).toBeVisible()
  await context.close()

  // 50 minutes are four started quarters; the job stops where the call starts.
  expect(await orderByNumber(call.order_number)).toMatchObject({ work_order: { status: 'completed', billed_hours: '1.00' } })
  const sessions = async (order: WorkOrder) =>
    (await apiGet<{ sessions: { started_at: string; ended_at: string }[] }>('kontor@demo.se', `/workshop/work-orders/${order.id}`)).sessions
  expect((await sessions(job))[0]!.ended_at).toBe((await sessions(call))[0]!.started_at)

  const office = await signIn(browser, 'kontor@demo.se', { viewport: { width: 1280, height: 900 } })
  await office.page.goto(`/arbetsordrar/${call.id}`)
  await expect(office.page.getByText('Arbetstiden är ändrad i efterhand.')).toBeVisible()
  await office.context.close()
  // The other tests count on the demo's own technicians.
  expect(await apiWrite('admin@demo.se', 'PATCH', `/users/${technician}/status`, { is_active: false })).toBe(200)
})
