import { expect, test } from '@playwright/test'

test.describe('로그인 모달 키보드 동작', () => {
  test('열릴 때 모달 내부로 초점이 이동한다', async ({ page }) => {
    await page.goto('/')

    await page.getByRole('button', { name: '로그인', exact: true }).click()

    const dialog = page.getByRole('dialog')
    await expect(dialog).toBeVisible()
    await expect(dialog.locator(':focus')).toBeVisible()
  })

  test('Tab과 Shift+Tab이 모달 밖으로 빠져나가지 않는다', async ({ page }) => {
    await page.goto('/')
    await page.getByRole('button', { name: '로그인', exact: true }).click()

    const dialog = page.getByRole('dialog')
    const focusableCount = await dialog.locator('button, input').count()

    // Tab을 모달 안 요소 수보다 한 번 더 눌러도 여전히 모달 안에 머물러야 한다.
    for (let i = 0; i < focusableCount + 1; i += 1) {
      await page.keyboard.press('Tab')
      const activeInDialog = await dialog.evaluate((node) => node.contains(document.activeElement))
      expect(activeInDialog).toBe(true)
    }

    // Shift+Tab으로 반대 방향도 동일하게 모달 안에 머물러야 한다.
    for (let i = 0; i < focusableCount + 1; i += 1) {
      await page.keyboard.press('Shift+Tab')
      const activeInDialog = await dialog.evaluate((node) => node.contains(document.activeElement))
      expect(activeInDialog).toBe(true)
    }
  })

  test('Escape로 닫히고, 모달을 연 로그인 버튼으로 초점이 복원된다', async ({ page }) => {
    await page.goto('/')

    const loginButton = page.getByRole('button', { name: '로그인', exact: true })
    await loginButton.click()
    await expect(page.getByRole('dialog')).toBeVisible()

    await page.keyboard.press('Escape')

    await expect(page.getByRole('dialog')).not.toBeVisible()
    await expect(loginButton).toBeFocused()
  })

  test('질문 입력창에서 연 모달을 닫으면 초점이 입력창으로 복원되지만 모달이 다시 열리지 않는다', async ({ page }) => {
    await page.goto('/')

    const promptInput = page.getByRole('textbox', { name: '질문하려면 로그인 또는 회원가입이 필요합니다' })
    await promptInput.click()

    const dialog = page.getByRole('dialog')
    await expect(dialog).toBeVisible()

    await page.keyboard.press('Escape')
    await expect(dialog).not.toBeVisible()

    // 포커스가 입력창으로 돌아오지만, 이 복원 자체가 onFocus를 다시 트리거해
    // 모달을 즉시 재오픈해서는 안 된다.
    await expect(promptInput).toBeFocused()
    await page.waitForTimeout(100)
    await expect(dialog).not.toBeVisible()
  })

  test('Tab으로 질문 입력창을 지나가기만 하면 모달이 열리지 않고 입력 영역에 초점이 보인다', async ({ page }) => {
    await page.goto('/')

    const promptInput = page.getByRole('textbox', { name: '질문하려면 로그인 또는 회원가입이 필요합니다' })
    await expect(promptInput).toBeVisible()

    for (let i = 0; i < 20; i += 1) {
      await page.keyboard.press('Tab')
      if (await promptInput.evaluate((node) => node === document.activeElement)) break
    }
    await expect(promptInput).toBeFocused()
    await expect(page.getByRole('dialog')).toHaveCount(0)

    // 입력창 외곽선을 지운 대신 감싼 입력 영역이 키보드 초점을 보여준다.
    const outlineStyle = await promptInput.evaluate(
      (node) => getComputedStyle(node.parentElement as HTMLElement).outlineStyle,
    )
    expect(outlineStyle).toBe('solid')

    await page.keyboard.press('Tab')
    await expect(page.getByRole('dialog')).toHaveCount(0)
  })

  for (const key of ['Enter', 'Space']) {
    test(`질문 입력창에서 ${key}로 열고, Escape 뒤 초점 복귀와 재진입이 동작한다`, async ({ page }) => {
      await page.goto('/')

      const promptInput = page.getByRole('textbox', { name: '질문하려면 로그인 또는 회원가입이 필요합니다' })
      await promptInput.focus()
      await expect(page.getByRole('dialog')).toHaveCount(0)

      const dialog = page.getByRole('dialog')
      await page.keyboard.press(key)
      await expect(dialog).toBeVisible()
      // 여는 키 입력이 모달 안 첫 버튼(닫기)을 함께 누르지 않는다.
      await page.waitForTimeout(100)
      await expect(dialog).toBeVisible()
      await expect(dialog.locator(':focus')).toBeVisible()

      await page.keyboard.press('Escape')
      await expect(dialog).toHaveCount(0)
      await expect(promptInput).toBeFocused()
      await page.waitForTimeout(100)
      await expect(dialog).toHaveCount(0)

      await page.keyboard.press(key)
      await expect(dialog).toBeVisible()
    })
  }

  test('느린 로그인 실패는 닫았다 다시 연 모달의 상태와 초점을 바꾸지 않는다', async ({ page }) => {
    let releaseLogin: () => void = () => {}
    const loginReleased = new Promise<void>((resolve) => {
      releaseLogin = resolve
    })
    await page.route('**/api/auth/login', async (route) => {
      await loginReleased
      await route.fulfill({
        status: 401,
        contentType: 'application/json',
        body: JSON.stringify({
          error: { code: 'unauthenticated', message: '늦은 실패', fields: {}, trace_id: 'e2e' },
        }),
      })
    })

    await page.goto('/')
    const loginButton = page.getByRole('button', { name: '로그인', exact: true })
    await loginButton.click()
    const dialog = page.getByRole('dialog')
    await dialog.getByLabel('이메일').fill('slow@test.com')
    await dialog.getByLabel('비밀번호').fill('password123456')
    await dialog.getByLabel('비밀번호').press('Enter')
    await expect(dialog.getByRole('button', { name: '처리 중...' })).toBeVisible()

    await page.keyboard.press('Escape')
    await expect(dialog).toHaveCount(0)
    await expect(loginButton).toBeFocused()

    await loginButton.press('Enter')
    await expect(dialog).toBeVisible()
    await dialog.getByRole('button', { name: '회원가입' }).click()
    const emailInput = dialog.getByLabel('이메일')
    await emailInput.focus()

    releaseLogin()
    await page.waitForTimeout(300)

    await expect(dialog.getByRole('heading', { name: '회원가입' })).toBeVisible()
    await expect(dialog.getByRole('alert')).toHaveCount(0)
    await expect(dialog.getByRole('button', { name: '회원가입', exact: true }).last()).toBeEnabled()
    await expect(emailInput).toBeFocused()
  })

  test('느린 로그인 실패는 같은 모달에서 바꾼 회원가입 모드에 오류를 남기지 않는다', async ({ page }) => {
    let releaseLogin: () => void = () => {}
    const loginReleased = new Promise<void>((resolve) => {
      releaseLogin = resolve
    })
    await page.route('**/api/auth/login', async (route) => {
      await loginReleased
      await route.fulfill({
        status: 401,
        contentType: 'application/json',
        body: JSON.stringify({
          error: { code: 'unauthenticated', message: '늦은 실패', fields: {}, trace_id: 'e2e' },
        }),
      })
    })

    await page.goto('/')
    await page.getByRole('button', { name: '로그인', exact: true }).click()
    const dialog = page.getByRole('dialog')
    await dialog.getByLabel('이메일').fill('slow@test.com')
    await dialog.getByLabel('비밀번호').fill('password123456')
    await dialog.getByLabel('비밀번호').press('Enter')
    await expect(dialog.getByRole('button', { name: '처리 중...' })).toBeVisible()

    await dialog.getByRole('button', { name: '회원가입' }).first().press('Enter')
    await expect(dialog.getByRole('heading', { name: '회원가입' })).toBeVisible()
    const emailInput = dialog.getByLabel('이메일')
    await emailInput.focus()

    releaseLogin()
    await page.waitForTimeout(300)

    await expect(dialog.getByRole('alert')).toHaveCount(0)
    await expect(emailInput).toBeFocused()
  })

  test('회원가입 첫 단계는 이름·비밀번호 없이 이메일 확인부터 요구한다', async ({ page }) => {
    await page.goto('/')
    await page.getByRole('button', { name: '로그인', exact: true }).click()
    const dialog = page.getByRole('dialog')
    await dialog.getByRole('button', { name: '회원가입' }).click()

    await expect(dialog.getByLabel('이름')).toHaveCount(0)
    await expect(dialog.locator('input[required]')).toHaveCount(1)
    await expect(dialog.getByLabel('비밀번호')).toHaveCount(0)
    await expect(dialog.getByRole('button', { name: '확인 메일 보내기' })).toBeVisible()
  })
})

test('모바일에서 재전송과 이메일 변경을 키보드로 구분하고 주소 입력으로 돌아간다', async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 640 })
  const emails: string[] = []
  let registration: unknown
  await page.route('**/api/auth/register', (route) => {
    registration = route.request().postDataJSON()
    return route.fulfill({
      status: 201,
      json: {
        user: { id: 'synthetic', email: 'corrected@example.test', created_at: '2026-01-01T00:00:00Z' },
        access_token: 'synthetic',
        token_type: 'Bearer',
        expires_in: 900,
        csrf_token: 'synthetic',
      },
    })
  })
  await page.route('**/api/auth/register/email', (route) => {
    emails.push(route.request().postDataJSON().email)
    return route.fulfill({ status: 202, json: { message: '가입 가능한 주소라면 메일을 보냈습니다.' } })
  })
  await page.route('**/api/auth/csrf', (route) => route.fulfill({ status: 401, json: {} }))
  await page.goto('/')
  // 작은 화면에서는 로그인 버튼이 ☰ 메뉴 안에 접혀 있다(#149).
  await page.getByRole('button', { name: '메뉴' }).click()
  await page.getByRole('button', { name: '로그인', exact: true }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByRole('button', { name: '회원가입' }).click()

  const email = dialog.getByLabel('이메일', { exact: true })
  await email.fill('first@example.test')
  await dialog.getByRole('button', { name: '확인 메일 보내기' }).press('Enter')
  await expect(email).toHaveAttribute('readonly', '')

  const change = dialog.getByRole('button', { name: '이메일 변경' })
  const resend = dialog.getByRole('button', { name: '확인 메일 다시 보내기' })
  const submit = dialog.getByRole('button', { name: '확인하고 가입' })
  await expect(change).toHaveAttribute('type', 'button')
  await expect(resend).toHaveAttribute('type', 'button')
  await expect(submit).toHaveAttribute('type', 'submit')
  await expect(resend).not.toHaveCSS(
    'background-color',
    await submit.evaluate((node) => getComputedStyle(node).backgroundColor),
  )
  expect(await dialog.evaluate((node) => node.scrollWidth <= node.clientWidth)).toBe(true)

  await dialog.getByLabel('비밀번호').focus()
  await page.keyboard.press('Tab')
  await expect(change).toBeFocused()
  await page.keyboard.press('Tab')
  await expect(resend).toBeFocused()
  await page.keyboard.press('Enter')
  await expect(dialog.getByRole('status')).toContainText('다시 보내기를 요청했습니다.')
  await expect(resend).toBeFocused()
  expect(emails).toEqual(['first@example.test', 'first@example.test'])

  await page.keyboard.press('Tab')
  await expect(submit).toBeFocused()
  await page.keyboard.press('Shift+Tab')
  await page.keyboard.press('Shift+Tab')
  await expect(change).toBeFocused()
  await page.keyboard.press('Enter')
  await expect(email).toBeEditable()
  await expect(email).toBeFocused()
  await expect(dialog.getByLabel('이메일 확인 코드')).toHaveCount(0)
  await email.fill('corrected@example.test')
  await dialog.getByRole('button', { name: '확인 메일 보내기' }).press('Enter')
  await expect(email).toHaveAttribute('readonly', '')
  expect(emails).toEqual(['first@example.test', 'first@example.test', 'corrected@example.test'])
  await dialog.getByLabel('이메일 확인 코드').fill('synthetic-proof')
  await dialog.getByLabel('비밀번호').fill('fixture-password-123')
  await dialog.getByRole('button', { name: '확인하고 가입' }).press('Enter')
  await expect(dialog).toHaveCount(0)
  expect(registration).toEqual({
    email: 'corrected@example.test',
    password: 'fixture-password-123',
    verification_token: 'synthetic-proof',
  })
})
