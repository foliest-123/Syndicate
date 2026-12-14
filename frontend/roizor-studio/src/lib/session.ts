/*
 * Who's signed in. The prototype signs in with an email address only: no password, no server. The address is
 * remembered in this browser until Log out, and names the account (priya.sharma@acme.com → Priya Sharma).
 */
import { useSyncExternalStore } from "react";

export type Session = { email: string; name: string; /** Signed in through Entra ID on the server: fixed, not editable */ managed?: boolean };

const KEY = "roizor-session";
const listeners = new Set<() => void>();

/** A plausible email address: something@domain.tld */
export const isEmail = (v: string) => /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(v.trim());

/** "priya.sharma@acme.com" → "Priya Sharma" */
export function nameFromEmail(email: string) {
  return email
    .split("@")[0]
    .split(/[._+-]+/)
    .filter(Boolean)
    .map((w) => w[0].toUpperCase() + w.slice(1).toLowerCase())
    .join(" ");
}

let cache: { raw: string | null; session: Session | null } = { raw: null, session: null };

/* Deployed behind Entra ID (Azure VM), the server knows who is signed in; that identity wins over the
   browser-only sign-in. Locally /me answers { email: null } and the prototype sign-in is used. */
let managed: Session | null = null;
/** False until the server has said whether someone is signed in; the app waits for it. */
let checked = false;
/** Deployed behind Entra ID but not signed in yet: the email page hands off to Microsoft. */
let sso = false;
fetch("/api/syndicate/me", { redirect: "manual" })
  .then((r) => {
    if (r.status === 401) sso = true;
    return r.ok ? r.json() : null;
  })
  .then((v: { email?: unknown } | null) => {
    if (v && typeof v.email === "string" && v.email) {
      managed = { email: v.email, name: nameFromEmail(v.email) || v.email, managed: true };
      // A browser-only sign-in from before must not linger behind the real one.
      localStorage.removeItem(KEY);
    }
  })
  .catch(() => undefined)
  .finally(() => {
    checked = true;
    notify();
  });

function read(): Session | null {
  if (managed) return managed;
  const raw = localStorage.getItem(KEY);
  if (raw === cache.raw) return cache.session;
  let session: Session | null = null;
  try {
    const v = raw ? (JSON.parse(raw) as { email?: unknown }) : null;
    if (v && typeof v.email === "string" && isEmail(v.email)) session = { email: v.email, name: nameFromEmail(v.email) || v.email };
  } catch {
    session = null;
  }
  cache = { raw, session };
  return session;
}

const notify = () => listeners.forEach((l) => l());

/** True when sign-in goes through Microsoft (Entra ID) rather than this browser. */
export const usesMicrosoftSignIn = () => sso;

/** Continue to Microsoft sign-in with the typed email pre-filled; the account Microsoft
 *  signs in is the identity used, whatever was typed here. */
export function signInWithMicrosoft(email: string) {
  const hint = encodeURIComponent(email.trim().toLowerCase());
  window.location.href = `/oauth2/start?rd=%2F&login_hint=${hint}`;
}

export function signIn(email: string) {
  if (managed) return; // Signed in through Entra ID: the account can't be swapped here
  localStorage.setItem(KEY, JSON.stringify({ email: email.trim().toLowerCase() }));
  notify();
}

export function signOut() {
  if (managed) {
    window.location.href = "/oauth2/sign_out?rd=%2F";
    return;
  }
  localStorage.removeItem(KEY);
  notify();
}

export function useSession(): Session | null {
  return useSyncExternalStore((l) => {
    listeners.add(l);
    // Signing in or out in another tab counts too
    const storage = (e: StorageEvent) => e.key === KEY && l();
    window.addEventListener("storage", storage);
    return () => {
      listeners.delete(l);
      window.removeEventListener("storage", storage);
    };
  }, read);
}

/** Whether the server's sign-in check has finished (show nothing until it has). */
export function useSessionChecked(): boolean {
  return useSyncExternalStore((l) => {
    listeners.add(l);
    return () => listeners.delete(l);
  }, () => checked);
}
