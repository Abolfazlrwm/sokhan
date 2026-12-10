// Emailed links carry their token in the URL fragment (#token=...): a
// browser never sends the fragment to any server, so the token stays out of
// access logs and Referer headers. Once read, it is removed from the address
// bar and from this history entry.

export function takeLinkToken(): string | null {
  if (typeof window === "undefined") return null;
  const params = new URLSearchParams(window.location.hash.replace(/^#/, ""));
  const token = params.get("token")?.trim() || null;
  if (window.location.hash) {
    window.history.replaceState(
      window.history.state,
      "",
      window.location.pathname + window.location.search,
    );
  }
  return token;
}
