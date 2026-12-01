import { expect, test } from '@playwright/test'
import { signupCode } from './signup-mail.helpers'

test('SMTP 확인 코드가 있어야 가입하고 새 비밀번호로 로그인한다', async ({ page }) => {
  const email = `ownership-${Date.now()}@example.test`
  await page.goto('/')
  await page.getByRole('button', { name: '로그인', exact: true }).click()
  await page.getByRole('button', { name: '회원가입', exact: true }).click()
  await page.getByLabel('이메일', { exact: true }).fill(email)
  await expect(page.getByLabel('비밀번호', { exact: true })).toHaveCount(0)
  await page.getByRole('button', { name: '확인 메일 보내기' }).click()
  await expect(page.getByLabel('이메일 확인 코드')).toBeVisible()
  await page.getByLabel('이메일 확인 코드').fill('wrong-code')
  await page.getByLabel('비밀번호', { exact: true }).fill('owners-new-password')
  await page.getByRole('button', { name: '확인하고 가입' }).click()
  await expect(page.getByRole('alert')).toContainText('이메일 확인 코드')
  await page.getByLabel('이메일 확인 코드').fill(signupCode(email))
  await page.getByRole('button', { name: '확인하고 가입' }).click()
  await expect(page.getByRole('button', { name: '로그아웃' })).toBeVisible()
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await page.getByRole('button', { name: '로그아웃' }).click()
  await page.getByRole('button', { name: '로그인', exact: true }).click()
  await page.getByLabel('이메일', { exact: true }).fill(email)
  await page.getByLabel('비밀번호', { exact: true }).fill('owners-new-password')
  await page.getByRole('dialog').getByRole('button', { name: '로그인', exact: true }).last().click()
  await expect(page.getByRole('button', { name: '로그아웃' })).toBeVisible()
})
