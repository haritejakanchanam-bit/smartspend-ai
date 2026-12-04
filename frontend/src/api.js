const configuredApiRoot = import.meta.env.VITE_API_BASE_URL?.trim();
const API_ROOT = (configuredApiRoot || (import.meta.env.DEV ? "http://127.0.0.1:18000" : "")).replace(/\/+$/, "");

export async function apiRequest(path, { token, ...options } = {}) {
  if (!API_ROOT) {
    throw new Error("SmartSpend is not connected yet. Set VITE_API_BASE_URL to the secure API address.");
  }
  const isFormData = typeof FormData !== "undefined" && options.body instanceof FormData;
  const response = await fetch(`${API_ROOT}${path}`, {
    ...options,
    headers: {
      ...(options.body && !isFormData ? { "Content-Type": "application/json" } : {}),
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...options.headers,
    },
  });
  if (response.status === 204) return null;
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = Array.isArray(payload.detail)
      ? payload.detail.map((issue) => issue.msg).join(" ")
      : payload.detail;
    throw new Error(detail || "SmartSpend could not complete that request.");
  }
  return payload;
}

export function login(email, password) {
  const body = new URLSearchParams({ username: email, password });
  return apiRequest("/auth/login", { method: "POST", body, headers: { "Content-Type": "application/x-www-form-urlencoded" } });
}

export function register(name, email, password) {
  return apiRequest("/auth/register", { method: "POST", body: JSON.stringify({ name, email, password }) });
}
