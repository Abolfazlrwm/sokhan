// Browser client for the Sokhan REST API. The dashboard authenticates with
// the httpOnly session cookie the API sets at sign-in: script never sees the
// token, every request goes out with credentials, and writes carry the
// session's CSRF token. A 401 marks the session signed out and bounces the
// user back to the login screen.

// Same-origin by default: next.config.mjs proxies /api/* to the backend, so
// the session cookie is first-party wherever the dashboard is served from.
// Set NEXT_PUBLIC_API_BASE only for an API on its own host.
const API_BASE = (process.env.NEXT_PUBLIC_API_BASE || "/api").replace(/\/$/, "");

/** Fired on this tab whenever the session state changes. */
export const SESSION_CHANGE_EVENT = "sokhan:session-change";
// Earlier versions kept the token in localStorage; it is wiped on load.
const LEGACY_STORAGE_KEYS = ["sokhan_token", "sokhan_email"];
const SAFE_METHODS = new Set(["GET", "HEAD"]);

export type JobStatus = "queued" | "processing" | "completed" | "failed";
export type TranscriptFormat = "txt" | "srt" | "vtt" | "json" | "docx";

export interface AuthResponse {
  id: string;
  email: string;
  api_token: string;
  csrf_token: string | null;
}

export interface SessionState {
  /** "unknown" until GET /auth/status has answered once. */
  status: "unknown" | "signedIn" | "signedOut";
  email: string | null;
  csrfToken: string | null;
  /** Whether the address is confirmed; null when unknown or a Telegram account. */
  emailVerified: boolean | null;
  /** Whether the server sends email (password reset, verification links). */
  emailEnabled: boolean;
  /** Whether uploads wait for a confirmed address (REQUIRE_VERIFIED_EMAIL). */
  verificationRequired: boolean;
}

export interface QuotaInfo {
  plan: string;
  plan_expires_at: string | null;
  max_file_minutes: number;
  limit_minutes: number;
  used_minutes: number;
  /** Minutes held by queued/processing jobs; already excluded from remaining. */
  reserved_minutes?: number;
  remaining_minutes: number;
  month: string;
  /** Whether the server can summarize (SUMMARY_ENABLED and an LLM); absent before 1.14. */
  summary_available?: boolean;
}

export interface UploadResult {
  id: string;
  status: string;
}

export interface JobListItem {
  id: string;
  filename: string;
  status: JobStatus;
  progress: number;
  duration_seconds: number;
  created_at: string;
  has_summary: boolean;
}

export interface JobListResponse {
  items: JobListItem[];
  total: number;
  /** Pass as `before` for the next (older) page; null on the last page. */
  next_cursor?: string | null;
}

export interface TranscriptSegment {
  position: number;
  start: number;
  end: number;
  speaker: string | null;
  /** Model confidence in (0, 1]: the mean probability of the segment's words; null when unavailable. */
  confidence: number | null;
  text: string;
  original_text?: string | null;
}

export interface JobDetail {
  /** Absent on servers that predate transcript review. */
  transcript_revision?: number;
  review_threshold?: number;
  summary_outdated?: boolean;
  id: string;
  filename: string;
  status: JobStatus;
  progress: number;
  error: string | null;
  duration_seconds: number;
  language: string;
  created_at: string;
  completed_at: string | null;
  has_summary: boolean;
  summary: string | null;
  text: string | null;
  segments?: TranscriptSegment[];
  /** False once the retention policy removed the recording. */
  audio_available?: boolean;
}

export class ApiError extends Error {
  readonly status: number;
  /** Machine-readable code from a structured FastAPI `detail` (e.g. "file_too_long"). */
  readonly code: string | null;
  /** The full structured detail object when the API sent one. */
  readonly detail: Record<string, unknown> | null;
  /** Seconds from a `Retry-After` header (429 lockouts, 503), if any. */
  readonly retryAfterSeconds: number | null;

  constructor(
    status: number,
    message?: string,
    code: string | null = null,
    detail: Record<string, unknown> | null = null,
    retryAfterSeconds: number | null = null,
  ) {
    super(message ?? `API request failed with status ${status}`);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.detail = detail;
    this.retryAfterSeconds = retryAfterSeconds;
  }
}

/** `Retry-After` in seconds (the API sends delta-seconds), or null. */
export function retryAfter(response: Response): number | null {
  const raw = response.headers.get("Retry-After");
  if (!raw || !/^\d+$/.test(raw.trim())) return null;
  return Number.parseInt(raw.trim(), 10);
}

const UNKNOWN_SESSION: SessionState = {
  status: "unknown",
  email: null,
  csrfToken: null,
  emailVerified: null,
  emailEnabled: false,
  verificationRequired: false,
};
const SIGNED_OUT: SessionState = { ...UNKNOWN_SESSION, status: "signedOut" };

let session: SessionState = UNKNOWN_SESSION;
let sessionRequest: Promise<void> | null = null;
let otherTabs: BroadcastChannel | null = null;

/** Signed out, keeping what is known about the server's email support. */
function signedOutState(): SessionState {
  return {
    ...SIGNED_OUT,
    emailEnabled: session.emailEnabled,
    verificationRequired: session.verificationRequired,
  };
}

function setSession(next: SessionState, broadcast = true): void {
  session = next;
  if (typeof window === "undefined") return;
  window.dispatchEvent(new Event(SESSION_CHANGE_EVENT));
  if (broadcast) otherTabs?.postMessage("changed");
}

/** The current session snapshot; a new object only when it changes. */
export function getSessionState(): SessionState {
  return session;
}

/** The server snapshot: nothing is known before hydration. */
export function getUnknownSessionState(): SessionState {
  return UNKNOWN_SESSION;
}

/** Ask the API who is signed in (deduplicated while a request is in flight). */
export function loadSession(): Promise<void> {
  if (typeof window === "undefined") return Promise.resolve();
  if (!otherTabs && "BroadcastChannel" in window) {
    otherTabs = new BroadcastChannel("sokhan-session");
    otherTabs.onmessage = () => {
      sessionRequest = null;
      void loadSession();
    };
    for (const key of LEGACY_STORAGE_KEYS) {
      try {
        window.localStorage.removeItem(key);
      } catch {
        // Storage disabled: nothing to clean up.
      }
    }
  }
  sessionRequest ??= (async () => {
    try {
      // /auth/status answers a visitor with signed_in: false, where
      // /auth/session's 401 would log an error in every visitor's console.
      let response = await fetch(`${API_BASE}/auth/status`, { credentials: "include" });
      if (response.status === 404) {
        // An API older than the dashboard (before 1.14) has no /auth/status.
        response = await fetch(`${API_BASE}/auth/session`, { credentials: "include" });
      }
      if (!response.ok) {
        setSession(signedOutState(), false);
        return;
      }
      const body = (await response.json()) as {
        signed_in?: boolean;
        email?: string | null;
        csrf_token?: string | null;
        email_verified?: boolean | null;
        email_enabled?: boolean;
        email_verification_required?: boolean;
      };
      const server = {
        emailEnabled: body.email_enabled === true,
        verificationRequired: body.email_verification_required === true,
      };
      if (body.signed_in === false || !body.email || !body.csrf_token) {
        setSession({ ...SIGNED_OUT, ...server }, false);
        return;
      }
      setSession(
        {
          status: "signedIn",
          email: body.email,
          csrfToken: body.csrf_token,
          emailVerified: typeof body.email_verified === "boolean" ? body.email_verified : null,
          ...server,
        },
        false,
      );
    } catch {
      setSession(signedOutState(), false);
    } finally {
      sessionRequest = null;
    }
  })();
  return sessionRequest;
}

/**
 * Record a successful sign-in; the API has already set the cookie. The
 * verification state is not part of the sign-in answer, so it is fetched
 * right after.
 */
export function startSession(auth: AuthResponse): void {
  setSession({
    ...session,
    status: "signedIn",
    email: auth.email,
    csrfToken: auth.csrf_token,
    emailVerified: null,
  });
  void loadSession();
}

function csrfHeaders(method: string, headers: Headers): Headers {
  if (!SAFE_METHODS.has(method) && session.csrfToken) {
    headers.set("X-CSRF-Token", session.csrfToken);
  }
  return headers;
}

/**
 * Revoke the session on the server (which also clears the cookie), then
 * mark it signed out locally. The local sign-out happens even when the API
 * is unreachable, so signing out always works from the user's point of view.
 */
export async function logout(): Promise<void> {
  try {
    await fetch(`${API_BASE}/auth/logout`, {
      method: "POST",
      credentials: "include",
      headers: csrfHeaders("POST", new Headers()),
    });
  } catch {
    // Offline or API down: the local sign-out below still happens.
  }
  setSession(signedOutState());
}

function redirectToLogin(): void {
  if (typeof window === "undefined") return;
  const firstSegment = window.location.pathname.split("/")[1];
  const locale = firstSegment === "en" ? "en" : "fa";
  // A full navigation on purpose: this runs outside React (any API call can
  // hit an expired session) and must drop every cached query and in-memory
  // state of the signed-out user, which a client-side push would keep.
  // eslint-disable-next-line @next/next/no-location-assign-relative-destination
  window.location.assign(`/${locale}/login`);
}

function handleAuthFailure(response: Response): void {
  if (response.status === 401) {
    setSession(signedOutState());
    redirectToLogin();
  }
}

interface RequestOptions {
  method?: string;
  body?: BodyInit;
  headers?: Record<string, string>;
  authenticated?: boolean;
}

async function requestJson<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { method = "GET", body, headers: extraHeaders, authenticated = false } = options;

  const headers = csrfHeaders(method, new Headers(extraHeaders));

  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, {
      method,
      headers,
      body,
      credentials: "include",
    });
  } catch {
    throw new ApiError(0, "network error");
  }

  if (authenticated) handleAuthFailure(response);
  if (!response.ok) {
    // FastAPI errors carry either a plain-string detail or a structured
    // object ({ code, ... }); surface both so callers can react to codes
    // like "quota_exceeded" and "file_too_long".
    let message: string | undefined;
    let code: string | null = null;
    let detail: Record<string, unknown> | null = null;
    try {
      const body = (await response.json()) as { detail?: unknown };
      if (body && typeof body === "object" && "detail" in body) {
        const raw = body.detail;
        if (typeof raw === "string") {
          message = raw;
        } else if (raw && typeof raw === "object") {
          detail = raw as Record<string, unknown>;
          if (typeof detail.code === "string") code = detail.code;
        }
      }
    } catch {
      // Body was not JSON; fall back to the generic status message.
    }
    throw new ApiError(response.status, message, code, detail, retryAfter(response));
  }

  return (await response.json()) as T;
}

export type MailLocale = "fa" | "en";

/** Create an account; `locale` is the language of the verification email. */
export async function register(
  email: string,
  password: string,
  locale: MailLocale,
): Promise<AuthResponse> {
  return requestJson("/auth/register", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, password, locale }),
  });
}

/**
 * Ask for a password-reset email. The server answers the same way whether
 * or not the address has an account, so this never says which it was.
 */
export async function requestPasswordReset(email: string, locale: MailLocale): Promise<void> {
  await requestJson("/auth/password/forgot", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, locale }),
  });
}

/** Set a new password from an emailed link; signs this browser in. */
export async function resetPassword(
  token: string,
  newPassword: string,
  locale: MailLocale,
): Promise<void> {
  const result = await requestJson<AuthResponse>("/auth/password/reset", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ token, new_password: newPassword, locale }),
  });
  startSession(result);
}

/** Confirm the account's address from an emailed link (no session needed). */
export async function verifyEmail(token: string): Promise<{ email: string }> {
  const result = await requestJson<{ email: string; email_verified: boolean }>(
    "/auth/email/verify",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ token }),
    },
  );
  if (session.status === "signedIn" && session.email === result.email) {
    setSession({ ...session, emailVerified: true });
  }
  return { email: result.email };
}

/** Send a fresh verification link to the signed-in account's address. */
export async function resendVerification(locale: MailLocale): Promise<void> {
  await requestJson("/auth/email/verify/resend", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ locale }),
    authenticated: true,
  });
}

export async function login(email: string, password: string): Promise<AuthResponse> {
  return requestJson("/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, password }),
  });
}

export async function tokenLogin(apiToken: string): Promise<AuthResponse> {
  return requestJson("/auth/token-login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ api_token: apiToken }),
  });
}

/**
 * Change the password of a signed-in web account. The server rotates the
 * session too (other browsers and scripts are signed out); this browser
 * continues with the returned session and its new CSRF token.
 */
export async function changePassword(
  currentPassword: string,
  newPassword: string,
  locale: MailLocale,
): Promise<void> {
  const result = await requestJson<AuthResponse>("/auth/password", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ current_password: currentPassword, new_password: newPassword, locale }),
    authenticated: true,
  });
  startSession(result);
}

export async function getQuota(): Promise<QuotaInfo> {
  return requestJson("/quota", { authenticated: true });
}

export async function uploadJob(
  file: File,
  options: { language: string; wantSummary: boolean },
): Promise<UploadResult> {
  const form = new FormData();
  form.append("file", file);
  form.append("language", options.language);
  form.append("want_summary", options.wantSummary ? "true" : "false");

  return requestJson("/jobs", {
    method: "POST",
    body: form,
    authenticated: true,
  });
}

export async function listJobs(
  options: { limit?: number; before?: string | null } = {},
): Promise<JobListResponse> {
  const params = new URLSearchParams();
  if (options.limit) params.set("limit", String(options.limit));
  if (options.before) params.set("before", options.before);
  const query = params.toString();
  return requestJson(query ? `/jobs?${query}` : "/jobs", { authenticated: true });
}

export async function correctSegment(
  jobId: string, position: number, expectedRevision: number, text: string | null,
): Promise<JobDetail> {
  return requestJson(`/jobs/${encodeURIComponent(jobId)}/segments/${position}`, {
    method: "PATCH",
    authenticated: true,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ expected_revision: expectedRevision, text }),
  });
}

export async function getJob(id: string): Promise<JobDetail> {
  return requestJson(`/jobs/${encodeURIComponent(id)}`, { authenticated: true });
}

/** Download every job, transcript and usage record of the account as JSON. */
export async function exportAccount(): Promise<Blob> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE}/account/export`, { credentials: "include" });
  } catch {
    throw new ApiError(0, "network error");
  }
  handleAuthFailure(response);
  if (!response.ok) throw new ApiError(response.status);
  return await response.blob();
}

/**
 * Permanently delete the account and all of its data. Web accounts confirm
 * with their email and password; Telegram accounts with the word "DELETE".
 */
export async function deleteAccount(confirm: string, password: string | null): Promise<void> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE}/account`, {
      method: "DELETE",
      credentials: "include",
      headers: csrfHeaders("DELETE", new Headers({ "Content-Type": "application/json" })),
      body: JSON.stringify({ confirm, password }),
    });
  } catch {
    throw new ApiError(0, "network error");
  }
  if (!response.ok) throw new ApiError(response.status, undefined, null, null, retryAfter(response));
  setSession(signedOutState());
}

/** Queue a failed job again on its stored audio (no re-upload). */
export async function retryJob(id: string): Promise<UploadResult> {
  return requestJson(`/jobs/${encodeURIComponent(id)}/retry`, {
    method: "POST",
    authenticated: true,
  });
}

export async function searchJobs(query: string): Promise<JobListResponse> {
  return requestJson(`/search?q=${encodeURIComponent(query)}`, { authenticated: true });
}

export async function deleteJob(id: string): Promise<void> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE}/jobs/${encodeURIComponent(id)}`, {
      method: "DELETE",
      headers: csrfHeaders("DELETE", new Headers()),
      credentials: "include",
    });
  } catch {
    throw new ApiError(0, "network error");
  }

  handleAuthFailure(response);
  if (!response.ok) throw new ApiError(response.status);
}

export async function downloadTranscript(id: string, format: TranscriptFormat): Promise<Blob> {
  let response: Response;
  try {
    response = await fetch(
      `${API_BASE}/jobs/${encodeURIComponent(id)}/transcript?format=${format}`,
      { credentials: "include" },
    );
  } catch {
    throw new ApiError(0, "network error");
  }

  handleAuthFailure(response);
  if (!response.ok) throw new ApiError(response.status);

  return await response.blob();
}
