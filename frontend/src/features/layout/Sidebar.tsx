import { useId, useState } from 'react'
import styles from './Sidebar.module.css'

export type SidebarConversation = {
  id: string
  created_at: string
}

/** 회원의 대화 목록. 본문과 같은 상태(useMemberChat)를 가리킨다. */
export type SidebarConversations = {
  items: SidebarConversation[]
  selectedId: string | null
  onSelect: (id: string) => void
  onNew: () => void
  /** 질문을 보내는 동안처럼 대화를 바꿀 수 없을 때 */
  disabled: boolean
  loading: boolean
  hasMore?: boolean
  error?: string
  onLoadMore?: () => void
}

type SidebarProps = {
  isAuthenticated: boolean
  onHomeClick: () => void
  onLoginClick: () => void
  onLogoutClick: () => void
  conversations?: SidebarConversations
}

const conversationTime = new Intl.DateTimeFormat('ko-KR', {
  timeZone: 'Asia/Seoul',
  month: 'long',
  day: 'numeric',
  hour: 'numeric',
  minute: '2-digit',
})

/** 사이드바에 보일 대화 이름. 목록 API에는 제목이 없어 만든 시각(KST)으로 구분한다. */
export function conversationLabel(conversation: SidebarConversation): string {
  return `대화 · ${conversationTime.format(new Date(conversation.created_at))}`
}

/**
 * 작은 화면(760px 이하)에서는 새 대화·대화 기록·로그인/로그아웃을 메뉴로 접어 두어 채팅 영역을 가리지 않는다.
 * 왼쪽 위 ☰ 버튼으로 펼치고, 대화를 고르거나 새 대화·홈으로 가면 다시 접는다. 숨기는 일은 CSS가 `data-open`을 보고 하며,
 * 큰 화면에서는 ☰ 버튼을 숨기고 메뉴를 늘 보여 준다.
 */
function Sidebar({ isAuthenticated, onHomeClick, onLoginClick, onLogoutClick, conversations }: SidebarProps) {
  const member = isAuthenticated ? conversations : undefined
  const [menuOpen, setMenuOpen] = useState(false)
  const menuId = useId()
  const closeMenu = () => setMenuOpen(false)

  return (
    <aside className={styles.sidebar} aria-label="사이드바">
      <div className={styles.sidebarHeader}>
        <button
          type="button"
          className={styles.menuButton}
          aria-label="메뉴"
          aria-expanded={menuOpen}
          aria-controls={menuId}
          onClick={() => setMenuOpen((open) => !open)}
        >
          ☰
        </button>
        <h2>
          <button
            type="button"
            className={styles.homeButton}
            onClick={() => {
              closeMenu()
              onHomeClick()
            }}
            aria-label="교통법 AI 홈"
          >
            교통법 AI
          </button>
        </h2>
      </div>

      <div id={menuId} className={styles.menu} data-open={menuOpen}>
        <button
          type="button"
          className={styles.newChatButton}
          disabled={!member || member.disabled}
          onClick={() => {
            closeMenu()
            member?.onNew()
          }}
        >
          <span>＋ 새 대화</span>
          {!isAuthenticated && <span className={styles.loginRequired}>로그인 필요</span>}
        </button>

        <nav className={styles.conversationList} aria-label="대화 기록">
          <p>대화 기록</p>
          {!isAuthenticated ? (
            <p>로그인하면 대화 기록을 확인할 수 있어요.</p>
          ) : !member || member.items.length === 0 ? (
            <p>{member?.loading ? '대화 기록을 불러오는 중이에요.' : '대화 기록이 아직 없어요.'}</p>
          ) : (
            <ul>
              {member.items.map((conversation) => {
                const selected = conversation.id === member.selectedId

                return (
                  <li key={conversation.id}>
                    <button
                      type="button"
                      className={styles.conversationButton}
                      aria-current={selected ? 'page' : undefined}
                      disabled={member.disabled && !selected}
                      onClick={() => {
                        closeMenu()
                        if (!selected) member.onSelect(conversation.id)
                      }}
                    >
                      {conversationLabel(conversation)}
                    </button>
                  </li>
                )
              })}
            </ul>
          )}
          {member?.error && <p role="alert">{member.error}</p>}
          {member && (member.hasMore || member.error) && (
            <button type="button" disabled={member.loading} onClick={member.onLoadMore}>
              {member.loading ? '기록 불러오는 중...' : member.error ? '기록 다시 불러오기' : '기록 더 불러오기'}
            </button>
          )}
        </nav>

        <div className={styles.sidebarFooter}>
          {isAuthenticated ? (
            <button type="button" className={styles.loginButton} onClick={onLogoutClick}>
              로그아웃
            </button>
          ) : (
            <button type="button" className={styles.loginButton} onClick={onLoginClick}>
              로그인
            </button>
          )}
        </div>
      </div>
    </aside>
  )
}

export default Sidebar
