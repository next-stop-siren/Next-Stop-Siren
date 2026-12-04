import { useEffect, useRef, useState } from 'react'
import styles from './AuthModal.module.css'
import { AuthApiError, googleLoginStartUrl, requestSignupEmail } from './authApi'
import { useAuth } from './AuthContext'
import { validateEmail, validatePassword } from './authValidation'
import { type GoogleLoginFailureKind, googleLoginFailureCopy } from './googleLoginFailure'

type AuthModalProps = {
  onClose: () => void
  // 실제 Google callback 실패 복귀에서 읽은 안내. 있으면 실패 화면부터 보여준다.
  googleFailure?: GoogleLoginFailureKind | null
  // 사용자가 실패 안내를 지나 이메일 로그인으로 넘어갔음을 알린다.
  onGoogleFailureDismiss?: () => void
}

type FormStatus = 'idle' | 'submitting' | 'resending' | 'error'

const FOCUSABLE_SELECTOR =
  'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'

function AuthModal({ onClose, googleFailure = null, onGoogleFailureDismiss }: AuthModalProps) {
  const { login, register } = useAuth()
  const [mode, setMode] = useState<'login' | 'signup'>('login')
  const [challengeEmail, setChallengeEmail] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [formStatus, setFormStatus] = useState<FormStatus>('idle')
  const [errorMessage, setErrorMessage] = useState<string | null>(null)
  // 개발용 미리보기는 실제 callback 복귀와 구분해 표시하며 연동 완료의 근거가 아니다.
  const [showGoogleFailurePreview, setShowGoogleFailurePreview] = useState(false)

  const isLogin = mode === 'login'
  const isSubmitting = formStatus === 'submitting'
  const isBusy = isSubmitting || formStatus === 'resending'
  const isGoogleFailurePreview = googleFailure === null && showGoogleFailurePreview
  const failureKind: GoogleLoginFailureKind | null = googleFailure ?? (showGoogleFailurePreview ? 'unknown' : null)
  const failureCopy = failureKind ? googleLoginFailureCopy(failureKind) : null

  const modalRef = useRef<HTMLElement>(null)
  const emailInputRef = useRef<HTMLInputElement>(null)
  // 실패 안내에서 이메일 로그인으로 넘어갈 때, 사라진 버튼 대신 이메일 입력으로 초점을 옮긴다.
  const focusEmailAfterFailureRef = useRef(false)
  const focusChangedEmailRef = useRef(false)
  const previouslyFocusedRef = useRef<HTMLElement | null>(null)
  const onCloseRef = useRef(onClose)
  // 제출·모드 전환·닫기마다 바뀌는 요청 세대. 늦게 끝난 이전 요청의 성공·실패는
  // 세대가 다르면 이 모달의 상태와 초점, onClose에 손대지 않는다.
  const requestGenerationRef = useRef(0)

  useEffect(() => {
    onCloseRef.current = onClose
  }, [onClose])

  useEffect(() => {
    return () => {
      requestGenerationRef.current += 1
    }
  }, [])

  useEffect(() => {
    previouslyFocusedRef.current = document.activeElement as HTMLElement | null

    const modalNode = modalRef.current
    const getFocusable = () =>
      modalNode ? Array.from(modalNode.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR)) : []

    const focusables = getFocusable()
    const preferred = modalNode?.querySelector<HTMLElement>('[data-autofocus]')
    ;(preferred ?? focusables[0] ?? modalNode)?.focus()

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault()
        onCloseRef.current()
        return
      }

      if (event.key !== 'Tab') return

      const items = getFocusable()
      if (items.length === 0) return

      const first = items[0]
      const last = items[items.length - 1]
      const active = document.activeElement

      if (event.shiftKey) {
        if (active === first || !modalNode?.contains(active)) {
          event.preventDefault()
          last.focus()
        }
      } else if (active === last || !modalNode?.contains(active)) {
        event.preventDefault()
        first.focus()
      }
    }

    document.addEventListener('keydown', handleKeyDown)

    return () => {
      document.removeEventListener('keydown', handleKeyDown)
      previouslyFocusedRef.current?.focus()
    }
  }, [])

  const switchMode = (nextMode: 'login' | 'signup') => {
    requestGenerationRef.current += 1
    setMode(nextMode)
    setChallengeEmail(null)
    setNotice(null)
    setFormStatus('idle')
    setErrorMessage(null)
  }

  useEffect(() => {
    if (failureKind !== null || !focusEmailAfterFailureRef.current) return
    focusEmailAfterFailureRef.current = false
    emailInputRef.current?.focus()
  }, [failureKind])

  useEffect(() => {
    if (challengeEmail !== null || !focusChangedEmailRef.current) return
    focusChangedEmailRef.current = false
    emailInputRef.current?.focus()
  }, [challengeEmail])

  const changeEmail = () => {
    focusChangedEmailRef.current = true
    switchMode('signup')
  }

  const resendEmail = async () => {
    if (!challengeEmail || isBusy) return

    const generation = ++requestGenerationRef.current
    setFormStatus('resending')
    setNotice(null)
    setErrorMessage(null)

    try {
      await requestSignupEmail(challengeEmail)
      if (generation !== requestGenerationRef.current) return
      setNotice('다시 보내기를 요청했습니다. 가입 가능한 주소라면 받은편지함에서 확인 코드를 확인해 주세요.')
      setFormStatus('idle')
    } catch (error) {
      if (generation !== requestGenerationRef.current) return
      setErrorMessage(error instanceof AuthApiError ? error.message : '메일을 보내지 못했습니다. 다시 시도해 주세요.')
      setFormStatus('error')
    }
  }

  const continueWithEmail = () => {
    focusEmailAfterFailureRef.current = true
    setShowGoogleFailurePreview(false)
    if (googleFailure !== null) onGoogleFailureDismiss?.()
    switchMode('login')
  }

  const handleSubmit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (isBusy) return

    const formData = new FormData(event.currentTarget)
    const email = String(formData.get('email') ?? '')
    const password = String(formData.get('password') ?? '')

    const emailError = validateEmail(email)
    const passwordError = isLogin || challengeEmail !== null ? validatePassword(password) : null
    const clientError = emailError ?? passwordError

    if (clientError) {
      setFormStatus('error')
      setErrorMessage(clientError)
      return
    }

    requestGenerationRef.current += 1
    const generation = requestGenerationRef.current
    const isCurrent = () => requestGenerationRef.current === generation

    setFormStatus('submitting')
    setErrorMessage(null)

    try {
      if (isLogin) {
        await login(email.trim(), password)
      } else if (challengeEmail === null) {
        const result = await requestSignupEmail(email.trim())
        if (!isCurrent()) return
        setChallengeEmail(email.trim())
        setNotice(result.message)
        setFormStatus('idle')
        return
      } else {
        await register(challengeEmail, password, String(formData.get('verification_token') ?? '').trim())
      }
      if (!isCurrent()) return
      onCloseRef.current()
    } catch (error) {
      if (!isCurrent()) return
      setFormStatus('error')
      setErrorMessage(error instanceof AuthApiError ? error.message : '요청을 처리하지 못했습니다. 다시 시도해 주세요.')
    }
  }

  return (
    <div className={styles.modalBackdrop}>
      <button type="button" className={styles.modalBackdropDismiss} onClick={onClose} aria-label="모달 닫기" />

      <section
        ref={modalRef}
        className={styles.authModal}
        role="dialog"
        aria-modal="true"
        aria-labelledby={failureCopy ? 'google-failure-title' : 'auth-title'}
        aria-describedby={failureCopy ? 'google-failure-description' : undefined}
        tabIndex={-1}
        onMouseDown={(event) => event.stopPropagation()}
      >
        <button type="button" className={styles.modalClose} onClick={onClose} aria-label="모달 닫기">
          ×
        </button>

        {failureCopy ? (
          <>
            <p className="eyebrow">NEXT-STOP-SIREN</p>

            {isGoogleFailurePreview && (
              <p className={styles.googleFailurePreviewNotice}>[개발용 미리보기] 실제 Google 로그인 복귀가 아닙니다.</p>
            )}

            <div className={styles.googleFailureIcon} aria-hidden="true">
              !
            </div>

            <h2 id="google-failure-title">{failureCopy.title}</h2>

            <p id="google-failure-description" className={styles.authDescription}>
              {failureCopy.description}
            </p>

            <div className={styles.googleFailureActions}>
              {/* 이전 callback의 code·state를 재사용하지 않도록 항상 start부터 전체 페이지 이동한다. */}
              <a href={googleLoginStartUrl} className={styles.googleRetryLink} data-autofocus>
                Google로 다시 시도하기
              </a>

              <button type="button" className={styles.googleFailureSecondary} onClick={continueWithEmail}>
                이메일로 로그인
              </button>
            </div>
          </>
        ) : (
          <>
            <p className="eyebrow">NEXT-STOP-SIREN</p>

            <h2 id="auth-title">{isLogin ? '다시 만나서 반가워요' : '회원가입'}</h2>

            <p className={styles.authDescription}>
              {isLogin ? '로그인하고 교통법 질문을 시작해 보세요.' : '계정을 만들고 교통법 정보를 확인해 보세요.'}
            </p>

            <a href={googleLoginStartUrl} className={styles.googleButton}>
              Google로 계속하기
            </a>

            {import.meta.env.DEV && (
              <button
                type="button"
                className={styles.googleFailurePreviewButton}
                onClick={() => setShowGoogleFailurePreview(true)}
              >
                [개발용] Google 로그인 실패 화면 보기
              </button>
            )}

            <div className={styles.divider}>
              <span>또는</span>
            </div>

            <div className={styles.authTabs}>
              <button
                type="button"
                className={isLogin ? styles.active : ''}
                onClick={() => switchMode('login')}
                aria-pressed={isLogin}
              >
                로그인
              </button>

              <button
                type="button"
                className={!isLogin ? styles.active : ''}
                onClick={() => switchMode('signup')}
                aria-pressed={!isLogin}
              >
                회원가입
              </button>
            </div>

            <form onSubmit={handleSubmit}>
              <label>
                이메일
                <input
                  ref={emailInputRef}
                  type="text"
                  inputMode="email"
                  name="email"
                  placeholder="name@example.com"
                  autoComplete="email"
                  required
                  readOnly={!isLogin && challengeEmail !== null}
                />
              </label>

              {!isLogin && challengeEmail !== null && (
                <label>
                  이메일 확인 코드
                  <input name="verification_token" autoComplete="one-time-code" required />
                </label>
              )}

              {(isLogin || challengeEmail !== null) && (
                <label>
                  비밀번호
                  <input
                    type="password"
                    name="password"
                    placeholder="비밀번호를 입력하세요"
                    autoComplete={isLogin ? 'current-password' : 'new-password'}
                    required
                  />
                </label>
              )}

              {!isLogin && challengeEmail !== null && (
                <>
                  <div className={styles.verificationActions}>
                    <button type="button" onClick={changeEmail} disabled={isBusy}>
                      이메일 변경
                    </button>
                    <button type="button" onClick={resendEmail} aria-disabled={isBusy}>
                      확인 메일 다시 보내기
                    </button>
                  </div>
                  <p className={styles.verificationNotice} role="status">
                    {formStatus === 'resending' ? '다시 보내기를 요청하는 중입니다.' : notice}
                  </p>
                </>
              )}

              {errorMessage && (
                <p className={styles.formError} role="alert">
                  {errorMessage}
                </p>
              )}

              <button type="submit" className={styles.authSubmit} disabled={isBusy}>
                {isSubmitting
                  ? '처리 중...'
                  : isLogin
                    ? '로그인'
                    : challengeEmail === null
                      ? '확인 메일 보내기'
                      : '확인하고 가입'}
              </button>
            </form>
          </>
        )}
      </section>
    </div>
  )
}

export default AuthModal
