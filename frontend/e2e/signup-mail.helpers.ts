import { createHash } from 'node:crypto'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { expect, type Page } from '@playwright/test'

export function signupCode(email: string) {
  const directory = process.env.E2E_SIGNUP_MAILBOX
  if (!directory) throw new Error('Owned local SMTP mailbox required for synthetic signup')
  return readFileSync(join(directory, `${createHash('sha256').update(email.toLowerCase()).digest('hex')}.code`), 'utf8')
}

export async function signupWithMail(page: Page, origin: string, email: string, password: string) {
  const sent = await page.request.post(`${origin}/api/auth/register/email`, {
    headers: { Origin: origin },
    data: { email },
  })
  expect(sent.status()).toBe(202)
  return page.request.post(`${origin}/api/auth/register`, {
    headers: { Origin: origin },
    data: { email, password, verification_token: signupCode(email) },
  })
}
