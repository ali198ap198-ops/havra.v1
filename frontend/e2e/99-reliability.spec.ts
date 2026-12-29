// What must never go wrong: a technician's text that disappears, a clock
// nobody stops, an invoice made by mistake or changed behind the office's
// back, and customers or dates that are saved wrong. Last in file order,
// with orders of its own.
import { expect, test, type Page } from '@playwright/test'
import { DEMO_PASSWORD, PHONE, apiGet, apiWrite, orderByNumber, signIn, submitJob, type WorkOrder } from './helpers.ts'

const DESKTOP = { viewport: { width: 1280, height: 900 } }
const OFFICE = 'kontor@demo.se'

type Named = { id: string; email: string }
type Order = WorkOrder & {
  assigned_to: string | null
  machine_id: string | null
  customer_id: string | null
  planned_date: string | null
  timer_started_at: string | null
}

async function personId(email: string): Promise<string> {
  return (await apiGet<Named[]>('admin@demo.se', '/users')).find((each) => each.email === email)!.id
}

/** A new order of `technician`'s, not for today, so its clock stands still. */
async function newOrder(description: string, technician = 'sara@demo.se'): Promise<Order> {
  const machines = await apiGet<{ id: string; machine_number: string }[]>(OFFICE, '/workshop/machines')
  const status = await apiWrite(OFFICE, 'POST', '/workshop/work-orders', {
    machine_id: machines.find((each) => each.machine_number === 'MK-0877')!.id,
    description,
    assigned_to: await personId(technician),
    planned_date: '2099-01-15',
  })
  expect(status).toBe(201)
  return orderOf(description)
}

async function orderOf(description: string): Promise<Order> {
  const orders = await apiGet<(Order & { description: string | null })[]>(OFFICE, '/workshop/work-orders')
  return orders.find((each) => each.description === description)!
}

const workText = (page: Page) => page.locator('textarea.work-text')

test('texten finns kvar när teknikern går tillbaka direkt, eller stänger appen mitt i', async ({ browser }) => {
  const order = await newOrder('Text som inte får försvinna')
  const { context, page } = await signIn(browser, 'sara@demo.se', PHONE)
  await page.goto(`/jobb/${order.id}`)
  await workText(page).fill('Skriven och tillbaka i samma sekund.')
  await page.getByRole('button', { name: 'Mina jobb' }).first().click()
  await expect(page.getByRole('heading', { name: 'Mina jobb' })).toBeVisible()
  await expect.poll(async () => (await orderByNumber(order.order_number)).work_order.work_text).toBe('Skriven och tillbaka i samma sekund.')

  // The app is closed without a connection to the server, before anything
  // was sent; the text is on the phone.
  await page.goto(`/jobb/${order.id}`)
  await expect(workText(page)).toHaveValue('Skriven och tillbaka i samma sekund.')
  await page.route('**/api/workshop/work-orders/*', (route) => (route.request().method() === 'PATCH' ? route.abort() : route.continue()))
  await workText(page).fill('Skriven precis när appen stängdes.')
  await page.close()

  const again = await context.newPage()
  await again.goto(`/jobb/${order.id}`)
  await expect(workText(again)).toHaveValue('Skriven precis när appen stängdes.')
  await expect.poll(async () => (await orderByNumber(order.order_number)).work_order.work_text).toBe('Skriven precis när appen stängdes.')
  await context.close()
})

test('en text som servern nekar visas och går att spara undan', async ({ browser }) => {
  const order = await newOrder('Jobbet flyttas medan teknikern skriver')
  const { context, page } = await signIn(browser, 'sara@demo.se', PHONE)
  await page.goto(`/jobb/${order.id}`)
  await expect(workText(page)).toBeVisible()
  // The office gives the job to someone else while Sara writes.
  expect(await apiWrite(OFFICE, 'PATCH', `/workshop/work-orders/${order.id}`, { assigned_to: await personId('patrik@demo.se') })).toBe(200)
  await workText(page).fill('Oljan är tappad, filtret sitter kvar.')
  const unsaved = page.getByRole('alert', { name: 'Text som inte är sparad' })
  await expect(unsaved).toContainText(`Texten på order ${order.order_number} är inte sparad`)
  await expect(unsaved).toContainText('Oljan är tappad, filtret sitter kvar.')
  // Still there after a restart, until Sara says otherwise.
  await page.goto('/jobb')
  await expect(unsaved).toContainText('Oljan är tappad, filtret sitter kvar.')
  await unsaved.getByRole('button', { name: 'Ta bort texten' }).click()
  await expect(unsaved).toBeHidden()
  await context.close()
})

test('klockan stoppas när jobbet går till en annan tekniker, och kontoret får veta det', async ({ browser }) => {
  const order = await newOrder('Klockan går när jobbet flyttas')
  expect(await apiWrite('sara@demo.se', 'POST', `/workshop/work-orders/${order.id}/start`, {})).toBe(200)
  const { context, page } = await signIn(browser, OFFICE, DESKTOP)
  await page.goto(`/arbetsordrar/${order.id}`)
  await expect(page.getByRole('button', { name: 'Pausa', exact: true })).toBeVisible()
  await page.getByRole('combobox', { name: 'Tekniker' }).selectOption({ label: 'Patrik' })
  await expect(page.getByText('Klockan var igång och stoppades.')).toBeVisible()
  const detail = await orderByNumber(order.order_number)
  expect(detail.sessions).toHaveLength(1)
  expect(detail.sessions[0]!.ended_at).not.toBeNull()
  await context.close()
})

test('en glömd klocka måste rättas eller bekräftas innan ordern godkänns', async ({ browser }) => {
  // Someone new: a clock never starts before the person's last one ended.
  const forgetful = 'glomsk@demo.se'
  const password = `${DEMO_PASSWORD}-lang`
  expect(await apiWrite('admin@demo.se', 'POST', '/users', { email: forgetful, password, role: 'technician' })).toBe(200)
  const clock = async (order: Order, from: number, to: number) => {
    const path = `/workshop/work-orders/${order.id}`
    expect(await apiWrite(forgetful, 'POST', `${path}/start`, { at: hours(from) }, password)).toBe(200)
    expect(await apiWrite(forgetful, 'POST', `${path}/complete`, { at: hours(to) }, password)).toBe(200)
  }
  const hours = (count: number) => new Date(Date.now() - count * 3_600_000).toISOString()
  const order = await newOrder('Klockan glömdes på', forgetful)
  // More than a day is always a mistake; thirteen hours is possible, but
  // the office has to say so.
  const weekend = await newOrder('Klockan glömdes över helgen', forgetful)
  await clock(weekend, 90, 50)
  await clock(order, 40, 27)

  const { context, page } = await signIn(browser, OFFICE, DESKTOP)
  const approve = page.getByRole('button', { name: 'Godkänn för fakturering' })
  await page.goto(`/arbetsordrar/${order.id}`)
  await expect(page.getByText('Stämmer det här?')).toBeVisible()
  await expect(approve).toBeDisabled()
  expect(await apiWrite(OFFICE, 'POST', `/workshop/work-orders/${order.id}/approve`, {})).toBe(409)
  await page.getByLabel('Jag har kontrollerat det här och det stämmer').check()
  await expect(approve).toBeEnabled()

  await page.goto(`/arbetsordrar/${weekend.id}`)
  await expect(page.getByText('Måste rättas först')).toBeVisible()
  await expect(approve).toBeDisabled()
  await page.getByRole('button', { name: 'Ändra Arbete' }).click()
  await page.getByLabel('Debiterade timmar (h)').fill('2')
  await page.getByRole('button', { name: 'Spara', exact: true }).click()
  await expect(page.getByText('Måste rättas först')).toBeHidden()
  await expect(approve).toBeEnabled()
  await context.close()
})

test('godkänt pris är låst, en faktura bekräftas och rättas utan att historiken raderas', async ({ browser }) => {
  const order = await newOrder('Från godkännande till rättad faktura')
  const parts = await apiGet<{ id: string; article_number: string; name: string; unit_price: string }[]>(OFFICE, '/workshop/parts')
  const part = parts.find((each) => each.name === 'Bromsbelägg sats fram')!
  expect(await apiWrite('sara@demo.se', 'POST', '/workshop/withdrawals', { part_id: part.id, work_order_id: order.id, quantity: 1 })).toBe(201)
  expect(await apiWrite('sara@demo.se', 'POST', `/workshop/work-orders/${order.id}/start`, { at: new Date(Date.now() - 3_600_000).toISOString() })).toBe(200)
  expect(await apiWrite('sara@demo.se', 'POST', `/workshop/work-orders/${order.id}/complete`, {})).toBe(200)

  const { context, page } = await signIn(browser, OFFICE, DESKTOP)
  await page.goto(`/arbetsordrar/${order.id}`)
  await page.getByRole('button', { name: 'Godkänn för fakturering' }).click()
  await expect(page.getByText('Priserna är låsta sedan godkännandet.')).toBeVisible()
  const approved = (await orderByNumber(order.order_number)).basis.total_amount

  // A new list price does not reach the approved order.
  expect(await apiWrite('admin@demo.se', 'PATCH', `/workshop/parts/${part.id}`, { unit_price: '9999.00' })).toBe(200)
  await page.reload()
  await expect(page.getByText('Priserna är låsta sedan godkännandet.')).toBeVisible()
  expect((await orderByNumber(order.order_number)).basis.total_amount).toBe(approved)
  expect(await apiWrite('admin@demo.se', 'PATCH', `/workshop/parts/${part.id}`, { unit_price: part.unit_price })).toBe(200)

  // A new cost does change it, so the office looks at it again.
  expect(await apiWrite(OFFICE, 'POST', `/workshop/work-orders/${order.id}/charges`, { kind: 'mileage', quantity: 10 })).toBe(201)
  await page.reload()
  await expect(page.getByText('Klar för granskning', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Godkänn för fakturering' }).click()
  await expect(page.getByText('Priserna är låsta sedan godkännandet.')).toBeVisible()
  await page.getByRole('button', { name: 'Ändra Arbete' }).click()
  await page.getByLabel('Debiterade timmar (h)').fill('2')
  await page.getByRole('button', { name: 'Spara', exact: true }).click()
  await expect(page.getByText('Godkännandet är borttaget. Granska ordern och godkänn den igen.')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Markera fakturerad' })).toBeDisabled()
  await page.getByRole('button', { name: 'Godkänn för fakturering' }).click()

  await page.getByRole('button', { name: 'Markera fakturerad' }).click()
  const question = page.getByRole('alertdialog', { name: 'Bekräfta fakturan' })
  await expect(question).toContainText('kr inkl. moms till')
  await question.getByRole('button', { name: 'Avbryt' }).click()
  expect((await orderByNumber(order.order_number)).work_order.status).toBe('completed')
  await page.getByRole('button', { name: 'Markera fakturerad' }).click()
  await question.getByRole('button', { name: 'Ja, markera fakturerad' }).click()
  await expect(page.getByText('Markerad som fakturerad. Underlaget är låst.')).toBeVisible()

  await page.getByRole('button', { name: 'Rätta fakturan' }).click()
  const correct = page.getByRole('button', { name: /öppna ordern$/ })
  await page.getByLabel('Vad är fel på fakturan?').fill('Fel antal timmar')
  await expect(correct).toBeDisabled()
  await page.getByLabel('Ja, då krediteras den').check()
  await correct.click()
  await expect(page.getByText('Fakturan är krediterad.')).toBeVisible()
  // The history of prices is a list of its own below it.
  const history = page.locator('.invoice-history').filter({ hasText: 'av faktura' })
  await expect(history.getByRole('listitem')).toHaveCount(2)
  await expect(history).toContainText('Kredit 2 av faktura 1')
  await expect(history).toContainText('Fel antal timmar')
  await expect(page.getByRole('button', { name: 'Godkänn för fakturering' })).toBeEnabled()
  await context.close()
})

test('en planerad dag sparas först när den är helt inskriven', async ({ browser }) => {
  const order = await newOrder('Datumet skrivs för hand')
  const { context, page } = await signIn(browser, OFFICE, DESKTOP)
  const saved: string[] = []
  page.on('request', (request) => {
    const body = request.method() === 'PATCH' ? (request.postDataJSON() as { planned_date?: string }) : {}
    if (body.planned_date !== undefined) saved.push(body.planned_date)
  })
  await page.goto(`/arbetsordrar/${order.id}`)
  // Typed as Chromium's own calendar shows it: month, day, year.
  const day = page.getByLabel('Planerad dag')
  await day.click({ position: { x: 14, y: 12 } })
  await page.keyboard.type('03152027', { delay: 40 })
  await page.waitForTimeout(1000)
  expect(saved).toEqual([])
  await page.keyboard.press('Enter')
  await expect(page.getByText('Dagen är ändrad till 2027-03-15.')).toBeVisible()
  expect(saved).toEqual(['2027-03-15'])
  // Half a date is not saved, and the user is told.
  await day.click({ position: { x: 14, y: 12 } })
  await page.keyboard.press('Backspace')
  await page.getByRole('heading', { level: 1 }).click()
  await expect(page.getByText('Datumet var inte helt ifyllt. Den gamla dagen står kvar.')).toBeVisible()
  await expect(day).toHaveValue('2027-03-15')
  expect(saved).toEqual(['2027-03-15'])
  await context.close()
})

test('en order utan maskin får sin kund, och en tom order skapas inte', async ({ browser }) => {
  const { context, page } = await signIn(browser, OFFICE, DESKTOP)
  await page.goto('/arbetsordrar/ny')
  await page.getByRole('button', { name: 'Skapa arbetsorder' }).click()
  await expect(page.getByText('Välj en maskin eller en kund, eller skriv vad som ska göras.')).toBeVisible()
  await page.getByLabel('Uppdrag').fill('Löst arbete utan maskin')
  await page.getByRole('button', { name: 'Skapa arbetsorder' }).click()
  await expect(page.getByText(/^Arbetsorder \d+ är skapad\.$/)).toBeVisible()

  const order = await orderOf('Löst arbete utan maskin')
  expect(order.customer_id).toBeNull()
  await page.goto(`/arbetsordrar/${order.id}`)
  await expect(page.getByText('Ordern kan inte faktureras utan kund.')).toBeVisible()
  await page.getByLabel('Kund', { exact: true }).selectOption({ index: 1 })
  await page.locator('.order-edit').getByRole('button', { name: 'Spara' }).click()
  await expect(page.getByText('Arbetsordern är ändrad.')).toBeVisible()
  expect((await orderOf('Löst arbete utan maskin')).customer_id).not.toBeNull()
  await context.close()
})

test('samma kund läggs inte till två gånger, men två olika kunder får heta samma sak', async ({ browser }) => {
  const { context, page } = await signIn(browser, OFFICE, DESKTOP)
  const add = async (name: string, org: string) => {
    await page.goto('/kunder')
    await page.getByRole('button', { name: 'Ny kund' }).click()
    await page.getByLabel('Namn', { exact: true }).fill(name)
    await page.getByLabel('Organisationsnummer').fill(org)
    await page.getByRole('button', { name: 'Spara kund' }).click()
  }
  const count = async (part: string) =>
    (await apiGet<{ name: string }[]>(OFFICE, '/workshop/customers')).filter((each) => each.name.toLowerCase().includes(part)).length
  await add('Norrsken Åkeri AB', '556677-8899')
  await expect(page.getByText('Norrsken Åkeri AB är tillagd.')).toBeVisible()
  await add('NORRSKEN ÅKERI', '5566778899')
  await expect(page.getByText(/^Kunden finns redan: Norrsken Åkeri AB/)).toBeVisible()
  await add('Norrsken Åkeri', '')
  const question = page.getByRole('alertdialog', { name: 'Kunden kan finnas redan' })
  await expect(question).toContainText('Det kan vara samma kund som Norrsken Åkeri AB')
  await question.getByRole('button', { name: 'Spara inte' }).click()
  expect(await count('norrsken')).toBe(1)
  // Another company with the same name.
  await add('Norrsken Åkeri AB', '559988-7766')
  await expect(page.getByText('Norrsken Åkeri AB är tillagd.')).toBeVisible()
  expect(await count('norrsken')).toBe(2)
  await context.close()
})

test('en avstängd teknikers jobb blir lediga och namnet syns i historiken', async ({ browser }) => {
  const admin = await signIn(browser, 'admin@demo.se', DESKTOP)
  await admin.page.goto('/anvandare')
  await admin.page.getByRole('button', { name: 'Lägg till' }).click()
  await admin.page.getByLabel('E-postadress').fill('tillfallig@demo.se')
  await admin.page.getByLabel(/^Roll/).selectOption({ label: 'Tekniker' })
  await admin.page.getByLabel(/^(Tillfälligt l|L)ösenord/).fill(`${DEMO_PASSWORD}-lang`)
  await admin.page.getByRole('button', { name: /^(Skapa|Lägg till|Spara)/ }).last().click()
  await expect(admin.page.getByText('Tillfallig är tillagd som tekniker')).toBeVisible()

  const order = await newOrder('Teknikern slutar', 'tillfallig@demo.se')
  expect(await apiWrite('tillfallig@demo.se', 'POST', `/workshop/work-orders/${order.id}/start`, {}, `${DEMO_PASSWORD}-lang`)).toBe(200)
  await admin.page.getByRole('button', { name: 'Inaktivera tillfallig@demo.se' }).click()
  await expect(admin.page.getByText('Jobb som inte är klara blir lediga för någon annan')).toBeVisible()
  await admin.page.getByRole('button', { name: 'Ja, inaktivera' }).click()
  await expect(admin.page.getByText(/är inaktiverad och utloggad/)).toBeVisible()

  const after = await orderOf('Teknikern slutar')
  expect(after.assigned_to).toBeNull()
  expect(after.timer_started_at).toBeNull()
  await admin.page.goto(`/arbetsordrar/${order.id}`)
  await admin.page.getByText('Arbetspass (1)').click()
  await expect(admin.page.locator('.sessions')).toContainText('Tillfallig (avstängd)')
  await admin.context.close()
})

test('ett jobb utan tid debiterar ingen tid, och kontoret får frågan', async ({ browser }) => {
  const order = await newOrder('Klart utan klocka')
  const technician = await signIn(browser, 'sara@demo.se', PHONE)
  await technician.page.goto(`/jobb/${order.id}`)
  await expect(technician.page.getByText('Debiteras 0 h')).toBeVisible()
  await workText(technician.page).fill('Tittade bara till maskinen.')
  await submitJob(technician.page)
  await technician.context.close()
  expect(Number((await orderByNumber(order.order_number)).work_order.billed_hours)).toBe(0)

  const office = await signIn(browser, OFFICE, DESKTOP)
  await office.page.goto(`/arbetsordrar/${order.id}`)
  await expect(office.page.getByText(/Ingen arbetstid är registrerad/)).toBeVisible()
  await expect(office.page.getByRole('button', { name: 'Godkänn för fakturering' })).toBeDisabled()
  await office.context.close()
})

test('siffran i menyn och avstämningen får plats på skärmen', async ({ browser }) => {
  const technician = await signIn(browser, 'sara@demo.se', PHONE)
  // As many problems as it takes for two digits.
  const sent = await technician.page.evaluate(async (password) => {
    const login = await fetch('/api/auth/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email: 'sara@demo.se', password }),
    })
    const { access_token: token } = (await login.json()) as { access_token: string }
    const answers: number[] = []
    for (let index = 0; index < 10; index++) {
      const form = new FormData()
      form.append('kind', 'problem')
      form.append('message', `Provproblem ${index}`)
      form.append('page', '/jobb')
      const headers = { Authorization: `Bearer ${token}`, 'Idempotency-Key': crypto.randomUUID() }
      answers.push((await fetch('/api/feedback', { method: 'POST', headers, body: form })).status)
    }
    return answers
  }, DEMO_PASSWORD)
  expect(new Set(sent)).toEqual(new Set([201]))
  await technician.context.close()
  const parts = await apiGet<{ id: string; article_number: string }[]>('admin@demo.se', '/workshop/parts')
  const counted = parts.find((part) => part.article_number === '10-4410')!.id
  expect([201, 409]).toContain(
    await apiWrite('lager@demo.se', 'POST', '/workshop/reconciliations', { part_id: counted, actual_quantity: 1 }),
  )

  for (const device of [DESKTOP, PHONE]) {
    const { context, page } = await signIn(browser, 'admin@demo.se', device)
    if (device === PHONE) await page.getByRole('button', { name: 'Visa menyn' }).click()
    const item = page.locator('a.nav-item', { hasText: 'Rapporterade problem' })
    await expect(item.locator('.nav-badge')).toHaveText(/^\d\d+$/)
    await expect
      .poll(() =>
        item.evaluate((link) => {
          const edge = link.closest('.sidebar')!.getBoundingClientRect().right
          const icon = link.querySelector('svg')!.getBoundingClientRect()
          return icon.width >= 16 && link.querySelector('.nav-badge')!.getBoundingClientRect().right <= edge
        }),
      )
      .toBe(true)
    await page.goto('/lager/avstamning')
    await expect(page.getByRole('heading', { name: 'Registrera lageravstämning' })).toBeVisible()
    const width = device.viewport.width
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width)
    await context.close()
  }
})
