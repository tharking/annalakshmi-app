// Types mirror the Django REST API serializers (see docs/api.md).
export type Id = number | string;
export interface User { id: Id; phone?: string; name?: string; is_coordinator?: boolean; is_admin?: boolean; is_staff?: boolean; role?: string; }
export interface Shelter {
  id: Id; name: string; slug?: string; address?: string; city?: string; area?: string;
  meals_needed?: number; notes?: string; is_active?: boolean;
}
export interface Consent { id?: Id; kind: string; granted: boolean; }
export interface FamilyMember {
  id?: Id; name: string; relationship?: string; phone?: string;
  date_of_birth?: string; facebook_id?: string; instagram_id?: string;
  whatsapp_id?: string; is_minor?: boolean; is_minor_override?: boolean | null;
  is_primary?: boolean; phone_verified?: boolean; profile_complete?: boolean;
  consents?: Consent[];
}
export interface Family {
  id?: Id; name?: string; home_address?: string; city?: string; area?: string;
  preferred_shelter?: Id | null; target_services_per_year?: number;
  members?: FamilyMember[];
}
export interface Shift {
  id: Id; shelter?: Shelter; shelter_name?: string; date?: string;
  start_time?: string; meals_needed?: number; status?: string; notes?: string;
  assigned_family?: { id: Id; name: string } | null;
}
export interface Offer {
  id: Id; shift?: Shift; status?: string; role?: string;
  alternates?: Shift[]; alternate_shifts?: Shift[];
}
export interface WaitlistEntry { id: Id; shelter?: Id; status?: string; position?: number | null; created_at?: string; }
export interface Party {
  id: Id; title?: string;
  host_family?: { id: Id; name: string; area?: string };
  date?: string; start_time?: string; capacity_guests?: number;
  accepted_guest_count?: number; status?: string; my_join_status?: string | null;
  // Address is only sent by the API to host / accepted guests / coordinator.
  address?: string; city?: string; area?: string; notes?: string;
}
export interface Menu {
  id: Id; name?: string; description?: string; category?: string;
  allergens?: string; is_vegetarian?: boolean; serves?: number; recipe_notes?: string;
}
export interface DeliveryRun {
  id: Id; shift?: Shift; status?: string; driver_name?: string;
  pickup_time?: string; delivered_at?: string; meals_delivered?: number; notes?: string;
}
export interface Recognition {
  id?: Id; title?: string; body?: string; family_name?: string; shelter_name?: string;
  award_tier?: string; signup_url?: string; status?: string;
}
export interface Award {
  rank?: number; family_id?: Id; family_name?: string; tier?: string;
  services_last_12m?: number; meals_served?: number; last_served?: string;
}
export interface OtpVerifyResponse { token: string; user: User; is_new_user: boolean; }
