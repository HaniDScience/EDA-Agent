import { createClient, SupabaseClient } from '@supabase/supabase-js'

/** Public values only: the project URL and the *anon* key (safe in a browser). The service-role key never appears in frontend code. */
const env = (import.meta as any).env ?? {}
export const supabaseUrl: string = env.VITE_SUPABASE_URL ?? ''
export const supabaseAnonKey: string = env.VITE_SUPABASE_ANON_KEY ?? ''
export const supabaseConfigured = Boolean(supabaseUrl && supabaseAnonKey)

const REMEMBER_KEY = 'eda.auth.remember'

/** "Remember me": on = the session survives closing the browser (localStorage); off = it ends with the tab (sessionStorage). */
export function rememberChoice(): boolean {
  try { return localStorage.getItem(REMEMBER_KEY) !== '0' } catch { return true }
}
export function setRememberChoice(v: boolean) {
  try { localStorage.setItem(REMEMBER_KEY, v ? '1' : '0') } catch { /* storage unavailable */ }
}

const stores = () => {
  try {
    const pref = rememberChoice() ? window.localStorage : window.sessionStorage
    const other = pref === window.localStorage ? window.sessionStorage : window.localStorage
    return { pref, other }
  } catch { return null }
}
const authStorage = {
  getItem: (k: string) => { const s = stores(); return s ? (s.pref.getItem(k) ?? s.other.getItem(k)) : null },
  setItem: (k: string, v: string) => { const s = stores(); if (s) { s.pref.setItem(k, v); s.other.removeItem(k) } },
  removeItem: (k: string) => { const s = stores(); if (s) { s.pref.removeItem(k); s.other.removeItem(k) } },
}

let client: SupabaseClient | null = null
export function getSupabase(): SupabaseClient {
  if (!supabaseConfigured) throw new Error('Supabase is not configured (VITE_SUPABASE_URL / VITE_SUPABASE_ANON_KEY).')
  if (!client) {
    client = createClient(supabaseUrl, supabaseAnonKey, {
      auth: { persistSession: true, autoRefreshToken: true, detectSessionInUrl: true, storage: authStorage, flowType: 'pkce' },
    })
  }
  return client
}
