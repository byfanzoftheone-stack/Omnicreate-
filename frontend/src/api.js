const API = import.meta.env.VITE_API_URL || "";

async function request(path, options = {}) {
  const res = await fetch(`${API}${path}`, options);
  let body = null;
  try {
    body = await res.json();
  } catch {
    /* non-JSON error body */
  }
  if (!res.ok) {
    throw new Error((body && body.detail) || `API failed with status ${res.status}`);
  }
  return body;
}

export function generateMusic(payload, apiKey) {
  const headers = { "Content-Type": "application/json" };
  if (apiKey) headers["X-API-Key"] = apiKey;
  return request("/api/generate-music", {
    method: "POST",
    headers,
    body: JSON.stringify(payload)
  });
}

export const getPricing = () => request("/api/pricing");

export const joinWaitlist = (email) =>
  request("/api/waitlist", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, source: "pricing" })
  });

export const startCheckout = (tier) =>
  request("/api/checkout", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      tier,
      success_url: `${window.location.origin}/?paid=1`,
      cancel_url: window.location.origin
    })
  });
