/**
 * Sunday actions are a strict function of lifecycle stage + date.
 * A future Sunday can only offer future actions (ask, assign, menu,
 * invite, join, substitute, unlink). Past actions (upload pics,
 * host confirm / ready for post, thank-you post, delivered) exist
 * only once the Sunday date has arrived and the stage matches —
 * even if stored data carries a past stage on a future date.
 */
export type SundayStage =
  | 'unassigned' | 'confirmed' | 'waiting_for_pics'
  | 'ready_for_post' | 'completed' | 'cancelled';

const PAST_STAGES: SundayStage[] = ['waiting_for_pics', 'ready_for_post', 'completed'];

/** Stage as the user should see it for this date. */
export function effectiveStage(
  stage: string, date: string, today: string, hasHost: boolean,
): SundayStage {
  const s = stage as SundayStage;
  if (date > today && PAST_STAGES.includes(s)) {
    return hasHost ? 'confirmed' : 'unassigned';
  }
  return s;
}

export interface SundayActions {
  isFuture: boolean; isPast: boolean; stage: SundayStage;
  /** Future-only */
  ask: boolean; assign: boolean; menu: boolean; invite: boolean;
  joinParty: boolean; substitute: boolean; unlink: boolean;
  /** Day-of / past-only */
  delivery: boolean; uploadPics: boolean; hostSubmit: boolean;
  readyForPost: boolean;
}

export function sundayActions(
  rawStage: string, date: string, today: string, hasHost: boolean,
): SundayActions {
  const stage = effectiveStage(rawStage, date, today, hasHost);
  const isFuture = date > today;
  const isPast = date < today;
  const open = stage === 'unassigned' || stage === 'confirmed';
  return {
    isFuture, isPast, stage,
    ask: !isPast && open,
    assign: !isPast && open,
    menu: !isPast && stage === 'confirmed',
    invite: !isPast && stage === 'confirmed',
    joinParty: !isPast && open,
    substitute: !isPast && stage === 'confirmed',
    unlink: !isPast && stage === 'confirmed',
    delivery: !isFuture && stage === 'confirmed',
    uploadPics: !isFuture
      && (stage === 'waiting_for_pics' || stage === 'ready_for_post'),
    hostSubmit: !isFuture && stage === 'waiting_for_pics',
    readyForPost: !isFuture && stage === 'ready_for_post',
  };
}
