// Someone new asks the assistant how the app works, without a language
// model: example questions, numbered steps, the page and the next question.
import { expect, test } from '@playwright/test'

import { PHONE, signIn } from './helpers.ts'

test('a new technician asks how things are done', async ({ browser }) => {
  const { context, page } = await signIn(browser, 'sara@demo.se', PHONE)
  await page.getByRole('button', { name: 'Hjälp' }).first().click()

  // The film in the help: shown to everyone, served as a video.
  const film = page.getByLabel('Film: så fungerar Havra')
  await expect(film).toBeVisible()
  const source = await film.getAttribute('src')
  const answer = await page.request.get(source!, { headers: { Range: 'bytes=0-99' } })
  expect(answer.headers()['content-type']).toBe('video/mp4')

  // In Swedish first; English is kept the next time the help is opened.
  const language = page.getByRole('radiogroup', { name: 'Filmens språk' })
  await expect(language.getByRole('radio', { name: 'Svenska' })).toBeChecked()
  await language.getByText('English').click()
  await expect(film).not.toHaveAttribute('src', source!)
  const english = await page.request.get((await film.getAttribute('src'))!, { headers: { Range: 'bytes=0-99' } })
  expect(english.headers()['content-type']).toBe('video/mp4')
  await page.getByRole('button', { name: 'Stäng hjälpen' }).click()
  await page.getByRole('button', { name: 'Hjälp' }).first().click()
  await expect(language.getByRole('radio', { name: 'English' })).toBeChecked()

  await page.getByRole('link', { name: 'Fråga assistenten hur du gör' }).click()

  const questions = page.getByRole('region', { name: 'Frågor om appen' })
  await questions.getByRole('button', { name: 'Hur gör jag klart ett jobb?' }).first().click()
  const answers = page.locator('.assistant-answer')
  await expect(answers.first().locator('ol li').first()).toContainText('Klar – granska och skicka')
  await expect(answers.first().getByRole('link', { name: 'Öppna Mina jobb' })).toHaveAttribute('href', '/jobb')

  await answers.first().getByRole('button', { name: 'Varför har jag fått tillbaka ett jobb?' }).click()
  await expect(answers.nth(1)).toContainText('Varför har jag fått tillbaka ett jobb?')

  // In their own words, something their role does not do, and an unknown.
  const ask = async (text: string) => {
    await page.getByLabel('Din fråga').fill(text)
    await page.getByRole('button', { name: 'Skicka fråga' }).click()
  }
  await ask('hur lägger jag in en ny anställd')
  await expect(answers.nth(2)).toContainText('Din roll, tekniker, gör inte det här')
  await ask('hur bakar jag bröd')
  await expect(answers.nth(3)).toContainText('jag vill inte gissa')
  await context.close()
})

test('the office asks how to create an order and nothing is created', async ({ browser }) => {
  const { context, page } = await signIn(browser, 'kontor@demo.se')
  await page.goto('/ai')
  await page.getByText('Alla frågor om appen').click()
  await page.getByRole('region', { name: 'Frågor om appen' }).getByRole('button', { name: 'Hur skapar jag en arbetsorder?' }).last().click()
  const answer = page.locator('.assistant-answer')
  await expect(answer.getByRole('link', { name: 'Öppna Ny arbetsorder' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Godkänn och utför' })).toHaveCount(0)
  await context.close()
})
