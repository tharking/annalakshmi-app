export function formatDate(value?: string): string {
  if (!value) return 'Date to be confirmed';
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? value
    : d.toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric', year: 'numeric' });
}
export function formatTime(value?: string): string {
  if (!value) return '';
  // Accept "17:30:00" or a full ISO datetime.
  const d = value.includes('T') ? new Date(value) : new Date(`1970-01-01T${value}`);
  return Number.isNaN(d.getTime()) ? value
    : d.toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' });
}
/** Loose phone check; the backend is the authority and sends the WhatsApp code. */
export function looksLikePhone(phone: string): boolean {
  return phone.replace(/[^\d]/g, '').length >= 10;
}
