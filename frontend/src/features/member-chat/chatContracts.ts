/** Shared member chat display/state contract for the real API, adapters and previews. */

export type ChatJobState =
  | 'queued'
  | 'running'
  | 'paused'
  | 'completed'
  | 'failed'
  | 'interrupted'
  | 'canceled'
  | 'expired'

export interface MemberChatMessage {
  id: string
  question: string
  answer?: string
  status: ChatJobState
  createdAt: string
  acceptedAt?: string
  expiresAt?: string
}

export interface MemberChatConversation {
  id: string
  title: string
  messages: MemberChatMessage[]
}
