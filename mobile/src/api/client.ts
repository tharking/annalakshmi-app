import * as SecureStore from 'expo-secure-store';
import type {
  Award, DeliveryRun, Family, FamilyMember, Menu, Offer, OtpVerifyResponse,
  Party, Recognition, Shelter, Shift, User, WaitlistEntry,
} from './types';

export const API_BASE_URL =
  process.env.EXPO_PUBLIC_API_BASE_URL ?? 'http://localhost:8000/api/v1';

const TOKEN_KEY = 'annalakshmi.authToken';
export const tokenStore = {
  get: () => SecureStore.getItemAsync(TOKEN_KEY),
  set: (token: string) => SecureStore.setItemAsync(TOKEN_KEY, token),
  clear: () => SecureStore.deleteItemAsync(TOKEN_KEY),
};

/** Error with a message safe to show to the user. Never fake success. */
export class ApiError extends Error {
  constructor(message: string, public status?: number) { super(message); }
}

function friendlyMessage(status: number, body: unknown): string {
  if (body && typeof body === 'object') {
    const b = body as Record<string, unknown>;
    for (const key of ['detail', 'message', 'error']) {
      if (typeof b[key] === 'string') return b[key] as string;
    }
    // DRF field errors: { phone: ["..."] }
    const first = Object.entries(b)[0];
    if (first) {
      const [field, value] = first;
      const text = Array.isArray(value) ? String(value[0]) : String(value);
      return `${field}: ${text}`;
    }
  }
  if (status === 401) return 'Your session has expired. Please sign in again.';
  if (status >= 500) return 'The server had a problem. Please try again shortly.';
  return `Request failed (${status}).`;
}

async function request<T>(path: string, options: { method?: string; body?: unknown; auth?: boolean } = {}): Promise<T> {
  const headers: Record<string, string> = { 'Content-Type': 'application/json', Accept: 'application/json' };
  if (options.auth !== false) {
    const token = await tokenStore.get();
    if (token) headers.Authorization = `Token ${token}`; // DRF token auth
  }
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 20000);
  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}/${path.replace(/^\//, '')}`, {
      method: options.method ?? 'GET', headers,
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
      signal: controller.signal,
    });
  } catch {
    throw new ApiError(
      `Could not reach the Annalakshmi server (${API_BASE_URL}). ` +
      'Check your connection and that the backend is running, then try again.');
  } finally { clearTimeout(timer); }
  const text = await response.text();
  let data: unknown = undefined;
  try { data = text ? JSON.parse(text) : undefined; } catch { /* non-JSON body */ }
  if (!response.ok) throw new ApiError(friendlyMessage(response.status, data), response.status);
  return data as T;
}

/** DRF list endpoints may return an array or a paginated {results: []}. */
function asList<T>(data: T[] | { results?: T[] }): T[] {
  if (Array.isArray(data)) return data;
  return data?.results ?? [];
}
const list = async <T>(path: string): Promise<T[]> => asList(await request<T[] | { results?: T[] }>(path));

// One function per contract endpoint. Keep paths exactly as agreed.
export const api = {
  requestOtp: (phone: string) =>
    request<{ detail?: string; dev_code?: string }>('auth/otp/request/', { method: 'POST', body: { phone }, auth: false }),
  verifyOtp: (phone: string, code: string) =>
    request<OtpVerifyResponse>('auth/otp/verify/', { method: 'POST', body: { phone, code }, auth: false }),
  me: () => request<User>('auth/me/'),
  createFamily: (body: Partial<Family>) => request<Family>('families/', { method: 'POST', body }),
  myFamily: () => request<Family>('families/me/'),
  updateMyFamily: (body: Partial<Family>) => request<Family>('families/me/', { method: 'PATCH', body }),
  addMember: (body: FamilyMember) => request<FamilyMember>('families/me/members/', { method: 'POST', body }),
  shelters: () => list<Shelter>('shelters/'),
  createShelter: (body: Partial<Shelter>) => request<Shelter>('shelters/', { method: 'POST', body }),
  updateMemberConsents: (memberId: FamilyMember['id'], body: Record<string, boolean>) =>
    request<unknown>(`families/me/members/${memberId}/consents/`, { method: 'POST', body }),
  shifts: () => list<Shift>('shifts/'),
  myOffers: () => list<Offer>('offers/mine/'),
  acceptOffer: (id: Offer['id']) => request<Offer>(`offers/${id}/accept/`, { method: 'POST', body: {} }),
  declineOffer: (id: Offer['id']) =>
    request<{ offer: Offer; alternates: Shift[]; detail: string }>(`offers/${id}/decline/`, { method: 'POST', body: {} }),
  chooseAlternate: (id: Offer['id'], shiftId: Shift['id']) =>
    request<Offer>(`offers/${id}/choose-alternate/`, { method: 'POST', body: { shift_id: shiftId } }),
  waitlist: () => list<WaitlistEntry>('waitlist/'),
  joinWaitlist: (shelter: Shelter['id']) =>
    request<WaitlistEntry>('waitlist/', { method: 'POST', body: { shelter } }),
  parties: () => list<Party>('parties/'),
  requestToJoinParty: (id: Party['id']) =>
    request<unknown>(`parties/${id}/join-requests/`, { method: 'POST', body: {} }),
  menus: () => list<Menu>('menus/'),
  myDeliveryRuns: () => list<DeliveryRun>('delivery-runs/mine/'),
  updateDeliveryStatus: (id: DeliveryRun['id'], status: string) =>
    request<DeliveryRun>(`delivery-runs/${id}/status/`, { method: 'PATCH', body: { status } }),
  recognition: () => list<Recognition>('recognition/'),
  awards: async (shelterId?: Shelter['id']): Promise<Award[]> => {
    const data = await request<{ awards?: Award[] } | Award[]>(
      shelterId === undefined ? 'awards/' : `awards/?shelter=${encodeURIComponent(String(shelterId))}`);
    return Array.isArray(data) ? data : (data.awards ?? []);
  },
};
