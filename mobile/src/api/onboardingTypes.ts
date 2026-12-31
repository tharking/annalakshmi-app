import type { Id } from './types';

/** Onboarding join-family contract (backend PR #163). Every
 * mutating onboarding call returns the full state, so the wizard
 * renders whatever the server says is next and never guesses.
 * Privacy: other families carry adult first names + bubbles only;
 * minors appear only inside your own family's confirmation. */

export type OnboardingNextStep =
  | 'name' | 'confirm_context' | 'program' | 'family'
  | 'family_join_pending' | 'done';

export interface OnboardingProgram {
  id: Id; slug: string; name: string;
  brand_name?: string | null; tagline?: string | null;
  logo_url?: string | null; city?: string | null;
  region?: string | null; is_default?: boolean; joined?: boolean;
  requires_organizer_invite?: boolean;
}

export interface MemberBubble {
  first_name: string; avatar_url?: string | null;
  is_minor?: boolean; is_you?: boolean;
}

export interface OnboardingFamily {
  id: Id; name: string;
  members: MemberBubble[]; adult_members?: MemberBubble[];
}

/** Another family, privacy-safe: name + adult bubbles only. */
export interface OtherFamily {
  id: Id; name: string;
  adult_first_names: string[];
  adult_members: MemberBubble[];
  match_reason?: string; already_requested?: boolean;
}

export interface OnboardingConfirmation {
  required: boolean;
  source?: string | null;
  /** 'number' = server matched a live invite bound to the
   * signed-in number after OTP (no link/paste needed);
   * 'link' = token arrived by deep link. */
  matched_by?: 'number' | 'link' | string | null;
  program?: OnboardingProgram | null;
  family?: OnboardingFamily | null;
  signup?: {
    shift_id: Id; date: string; start_time?: string | null;
    shelters: ({ name: string; meals_needed?: number } | string)[];
    host_family_name?: string | null;
    role_intent?: string | null;
    open_roles?: string[];
    status?: string | null;
  } | null;
  role?: string | null;
  expires_at?: string | null;
}

export interface PendingJoinRequest {
  id?: Id; status?: string;
  family?: { id: Id; name: string } | null;
  family_id?: Id; family_name?: string;
  expires_at?: string | null; created_at?: string;
}

export interface OnboardingState {
  user: {
    id: Id; name?: string;
    first_name?: string; last_name?: string; phone?: string;
  };
  needs_name: boolean;
  needs_program: boolean;
  needs_family_setup: boolean;
  family_skipped: boolean;
  program_skipped: boolean;
  skipped_steps: string[];
  resumable_steps: string[];
  is_complete: boolean;
  blocking: boolean;
  reprompt_on_launch: boolean;
  home_alert: boolean;
  next_step: OnboardingNextStep;
  source?: string | null;
  family_mode?: string | null;
  family?: OnboardingFamily | null;
  programs_joined: OnboardingProgram[];
  available_programs?: OnboardingProgram[];
  program_auto_assign?: {
    available: boolean; program?: OnboardingProgram | null;
  };
  confirmation?: OnboardingConfirmation | null;
  confirmation_result?: {
    detail?: string; message?: string; status?: string;
    [key: string]: unknown;
  } | null;
  pending_join_request?: PendingJoinRequest | null;
  invite_ignored?: boolean;
  same_last_name_suggestions: OtherFamily[];
}

export interface OnboardingContextBody {
  program_slug?: string;
  family_invite_token?: string;
  signup_invite_token?: string;
  role?: string;
  source?: string;
}

export interface CreateFamilyGroupBody {
  last_name?: string;
  family_name?: string;
  members?: {
    name: string; phone?: string;
    relationship?: string; is_minor?: boolean;
  }[];
  skip_members?: boolean;
}

export interface FamilyInvite {
  token: string; url: string; deep_link: string;
  expires_at: string;
  family?: OnboardingFamily | { id: Id; name: string } | null;
  program?: OnboardingProgram | null;
}

/** Public GET onboarding/invites/<token>/ landing payload. */
export interface OnboardingInviteLanding {
  status?: string;
  invited_name?: string | null;
  expires_at?: string | null;
  program?: OnboardingProgram | null;
  family?: OnboardingFamily | null;
  signup?: OnboardingConfirmation['signup'];
  role?: string | null;
  source?: string | null;
}
