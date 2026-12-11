import { expect, type Page } from '@playwright/test'

/**
 * 작은 화면에서는 사이드바의 새 대화·대화 기록·로그인/로그아웃이 ☰ 메뉴에 접혀 있다(#149). 접혀 있으면 펼친다.
 * 큰 화면에서는 ☰ 버튼이 보이지 않으므로 아무것도 하지 않는다.
 */
export async function openSidebarMenu(page: Page) {
  const menu = page.getByRole('button', { name: '메뉴' })
  if ((await menu.isVisible()) && (await menu.getAttribute('aria-expanded')) === 'false') await menu.click()
}

/** 홈에서 사용자가 최신 기록 또는 새 대화를 명시적으로 선택하는 테스트 준비 동작. */
export async function chooseMemberChat(page: Page) {
  await openSidebarMenu(page)
  const history = page.getByRole('navigation', { name: '대화 기록' })
  await expect
    .poll(
      async () =>
        (await history.getByRole('button').count()) > 0 ||
        (await history.getByText('대화 기록이 아직 없어요.').count()) > 0,
    )
    .toBe(true)
  if (await history.getByRole('button').count()) await history.getByRole('button').first().click()
  else await page.getByRole('button', { name: '＋ 새 대화' }).click()
}
