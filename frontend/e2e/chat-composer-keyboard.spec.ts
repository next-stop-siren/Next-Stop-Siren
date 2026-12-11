import { expect, type Page, test } from '@playwright/test'
import { chooseMemberChat, openSidebarMenu } from './member-home.helpers'
import { signupWithMail } from './signup-mail.helpers'

async function openComposer(page: Page) {
  const response = await signupWithMail(
    page,
    'http://127.0.0.1:5173',
    `keyboard-${Date.now()}-${Math.random().toString(36).slice(2)}@example.com`,
    'password123!',
  )
  expect(response.status()).toBe(201)
  await page.goto('/')
  await openSidebarMenu(page)
  await expect(page.getByRole('button', { name: '로그아웃' })).toBeVisible()
  await chooseMemberChat(page)
  await expect(page.getByRole('status', { name: '실시간 연결 상태' })).toHaveText('실시간 연결됨')

  const posts: string[] = []
  page.on('request', (request) => {
    if (request.method() === 'POST' && /\/api\/conversations\/\d+\/messages$/.test(request.url())) {
      posts.push(request.postDataJSON().content)
    }
  })
  return { input: page.getByLabel('질문 입력'), posts }
}

test('데스크톱 Enter는 한 번 전송하고 Shift+Enter와 한글 조합은 전송하지 않는다', async ({ page }) => {
  const { input, posts } = await openComposer(page)
  await input.fill('  ')
  await input.press('Enter')
  await expect(input).toBeFocused()
  await expect(input).toHaveValue('  ')
  await input.fill('횡단보도')
  await input.press('Shift+Enter')
  await expect(input).toHaveValue('횡단보도\n')

  await input.dispatchEvent('compositionstart')
  await input.dispatchEvent('keydown', { key: 'Enter', isComposing: true })
  await input.dispatchEvent('compositionend', { data: '횡단보도' })
  await input.dispatchEvent('keydown', { key: 'Enter', keyCode: 229 })
  await input.dispatchEvent('keydown', { key: 'Enter', repeat: true })
  await expect(input).toHaveValue('횡단보도\n')
  expect(posts).toEqual([])

  await input.press('Enter')
  await expect(page.getByText('답변 완료 · 저장됨')).toBeVisible()
  await expect(input).toHaveValue('')
  expect(posts).toEqual(['횡단보도\n'])
})

test.describe('터치 입력', () => {
  test.use({ hasTouch: true, isMobile: true, viewport: { width: 390, height: 844 } })

  test('모바일 Enter는 줄바꿈하고 전송 버튼으로 질문을 보낸다', async ({ page }) => {
    const { input, posts } = await openComposer(page)
    // 대화를 고르면 메뉴가 닫혀 채팅 영역을 가리지 않는다(#149).
    await expect(page.getByRole('button', { name: '메뉴' })).toHaveAttribute('aria-expanded', 'false')
    await expect(page.getByRole('button', { name: '로그아웃' })).toBeHidden()
    await input.fill('횡단보도')
    await input.press('Enter')
    await expect(input).toBeFocused()
    await expect(input).toHaveValue('횡단보도\n')
    expect(posts).toEqual([])

    await page.getByRole('button', { name: '질문 보내기' }).tap()
    await expect(page.getByText('답변 완료 · 저장됨')).toBeVisible()
    expect(posts).toEqual(['횡단보도\n'])
  })
})
