// @vitest-environment jsdom
import { afterEach, expect, test, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import Sidebar, { conversationLabel, type SidebarConversations } from './Sidebar'

// 작은 화면에서 메뉴를 접고 펼치는 동작. 실제로 숨기는 것은 CSS(760px 이하)가 메뉴의 열림 상태를 보고 한다.

afterEach(() => {
  cleanup()
})

const first = { id: '501', created_at: '2026-10-21T00:01:00Z' }
const second = { id: '502', created_at: '2026-10-21T00:02:00Z' }

function renderSidebar(overrides: Partial<SidebarConversations> = {}) {
  const conversations: SidebarConversations = {
    items: [first, second],
    selectedId: '501',
    onSelect: vi.fn(),
    onNew: vi.fn(),
    disabled: false,
    loading: false,
    ...overrides,
  }
  const onHomeClick = vi.fn()
  render(
    <Sidebar
      isAuthenticated
      onHomeClick={onHomeClick}
      onLoginClick={() => {}}
      onLogoutClick={() => {}}
      conversations={conversations}
    />,
  )
  return { conversations, onHomeClick }
}

function menuButton() {
  return screen.getByRole('button', { name: '메뉴' })
}

function menu() {
  const id = menuButton().getAttribute('aria-controls')
  const element = id ? document.getElementById(id) : null
  if (!element) throw new Error('메뉴 버튼이 가리키는 메뉴가 없습니다.')
  return element
}

test('메뉴는 기본으로 접혀 있고 ☰ 버튼으로 펼치고 다시 접는다', () => {
  renderSidebar()

  expect(menuButton().textContent).toBe('☰')
  expect(menuButton().getAttribute('aria-expanded')).toBe('false')
  expect(menu().dataset.open).toBe('false')

  fireEvent.click(menuButton())
  expect(menuButton().getAttribute('aria-expanded')).toBe('true')
  expect(menu().dataset.open).toBe('true')

  fireEvent.click(menuButton())
  expect(menuButton().getAttribute('aria-expanded')).toBe('false')
  expect(menu().dataset.open).toBe('false')
})

test('메뉴에 새 대화·대화 기록·로그아웃이 들어 있다', () => {
  renderSidebar()

  expect(menu().contains(screen.getByRole('button', { name: '＋ 새 대화' }))).toBe(true)
  expect(menu().contains(screen.getByRole('navigation', { name: '대화 기록' }))).toBe(true)
  expect(menu().contains(screen.getByRole('button', { name: '로그아웃' }))).toBe(true)
})

test('메뉴에서 대화를 고르면 그 대화를 열고 메뉴를 닫는다', () => {
  const { conversations } = renderSidebar()

  fireEvent.click(menuButton())
  fireEvent.click(screen.getByRole('button', { name: conversationLabel(second) }))

  expect(conversations.onSelect).toHaveBeenCalledWith('502')
  expect(menuButton().getAttribute('aria-expanded')).toBe('false')
})

test('새 대화나 홈을 누르면 메뉴를 닫는다', () => {
  const { conversations, onHomeClick } = renderSidebar()

  fireEvent.click(menuButton())
  fireEvent.click(screen.getByRole('button', { name: '＋ 새 대화' }))
  expect(conversations.onNew).toHaveBeenCalled()
  expect(menuButton().getAttribute('aria-expanded')).toBe('false')

  fireEvent.click(menuButton())
  fireEvent.click(screen.getByRole('button', { name: '교통법 AI 홈' }))
  expect(onHomeClick).toHaveBeenCalled()
  expect(menuButton().getAttribute('aria-expanded')).toBe('false')
})
