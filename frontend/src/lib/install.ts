/**
 * "Install app" (Progressive Web App) support.
 *
 * Chrome, Edge and Android browsers fire `beforeinstallprompt` once the page meets their install criteria (the manifest
 * in index.html). The event can arrive before React mounts, so initInstallPrompt() is called from main.tsx and keeps it;
 * the button later calls install() to show the browser's own install dialog. Safari on iPhone/iPad never fires the
 * event: there the button explains Share > Add to Home Screen instead. Inside the installed app nothing is shown.
 */
import { useSyncExternalStore } from 'react'

export type InstallState =
  /** The browser offered installation; install() opens its dialog. */
  | 'available'
  /** iPhone/iPad Safari: installation is manual (Share > Add to Home Screen). */
  | 'ios'
  /** Already running as the installed app, or the user just installed it. */
  | 'installed'
  /** No in-page install possible here (the browser menu may still offer it). */
  | 'unavailable'

interface BeforeInstallPromptEvent extends Event {
  prompt: () => Promise<void>
  userChoice: Promise<{ outcome: 'accepted' | 'dismissed' }>
}

let deferred: BeforeInstallPromptEvent | null = null
let installed = false
let started = false
const listeners = new Set<() => void>()
const emit = () => listeners.forEach((l) => l())

function isStandalone(): boolean {
  try {
    if (typeof window.matchMedia === 'function' && window.matchMedia('(display-mode: standalone)').matches) return true
  } catch { /* no matchMedia */ }
  return (navigator as Navigator & { standalone?: boolean }).standalone === true
}

function isIosSafari(): boolean {
  const ua = navigator.userAgent
  // iPadOS 13+ reports itself as a Mac; touch support tells them apart.
  const ios = /iPhone|iPad|iPod/.test(ua) || (/Macintosh/.test(ua) && navigator.maxTouchPoints > 1)
  // Chrome/Firefox/Edge on iOS cannot add to the home screen from the page either; only point Safari users at it.
  return ios && /Safari/.test(ua) && !/CriOS|FxiOS|EdgiOS|OPiOS/.test(ua)
}

export function getInstallState(): InstallState {
  if (installed || isStandalone()) return 'installed'
  if (deferred) return 'available'
  if (isIosSafari()) return 'ios'
  return 'unavailable'
}

/** Start listening for the browser's install offer. Call once, before the app renders. */
export function initInstallPrompt(): void {
  if (started || typeof window === 'undefined') return
  started = true
  window.addEventListener('beforeinstallprompt', (e) => {
    e.preventDefault() // keep it for our button instead of the browser's mini-infobar
    deferred = e as BeforeInstallPromptEvent
    emit()
  })
  window.addEventListener('appinstalled', () => { installed = true; deferred = null; emit() })
}

/** Open the browser's install dialog. Resolves to the user's choice; the offer can only be used once. */
export async function install(): Promise<'accepted' | 'dismissed' | 'unavailable'> {
  const e = deferred
  if (!e) return 'unavailable'
  deferred = null
  emit()
  await e.prompt()
  const { outcome } = await e.userChoice
  if (outcome === 'accepted') installed = true
  emit()
  return outcome
}

const subscribe = (l: () => void) => { listeners.add(l); return () => { listeners.delete(l) } }

export function useInstallState(): InstallState {
  return useSyncExternalStore(subscribe, getInstallState, () => 'unavailable')
}

/** Test helper: forget the captured offer and installed flag. */
export function _resetInstallForTests(): void {
  deferred = null
  installed = false
  emit()
}
