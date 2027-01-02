
/**
 * Resolve the API base URL from the environment.
 *
 * VITE_API_BASE_URL must be explicitly configured for every environment:
 *   - development: http://127.0.0.1:8011  (frontend/.env.development.local)
 *   - staging:     https://smartspend-api-staging.onrender.com  (Netlify env var)
 *   - production:  https://api.smartspend.ai                        (Netlify env var)
 *
 * The function never falls back to localhost or staging: when
 * VITE_API_BASE_URL is unset it returns an empty string, and
 * apiRequest/getCsrfToken then fail fast with a clear error instead of
 * silently connecting to the wrong origin.
 */
export function getApiBaseUrl(env) {
  const raw = env.VITE_API_BASE_URL?.trim();
  return raw ? raw.replace(/\/+$/, '') : '';
}

export const API_ROOT = getApiBaseUrl(import.meta.env);

export function clearCsrfToken() {
  // CSRF tokens are fetched fresh for each unsafe request.
}

// fetch() rejects with an opaque "Failed to fetch" TypeError when the network
// is unreachable. Surface a message the user can act on instead.
const NETWORK_ERROR_MESSAGE =
  "SmartSpend could not reach the server. Please check your connection and try again.";

async function fetchOrNetworkError(url, options) {
  try {
    return await fetch(url, options);
  } catch (error) {
    if (error instanceof TypeError) {
      throw new Error(NETWORK_ERROR_MESSAGE);
    }
    throw error;
  }
}

async function getCsrfToken() {
  if (!API_ROOT) {
    throw new Error("SmartSpend API is not configured.");
  }

  const response = await fetchOrNetworkError(`${API_ROOT}/auth/csrf`, {
    method: "GET",
    credentials: "include",
    cache: "no-store",
  });

  if (!response.ok) {
    throw new Error(
      `Secure session setup failed (HTTP ${response.status}). Please refresh and try again.`
    );
  }

  const result = await response.json();

  if (
    typeof result.csrf_token !== "string" ||
    !result.csrf_token.trim()
  ) {
    throw new Error("The API did not provide a valid security token.");
  }

  return result.csrf_token;
}

export async function apiRequest(path, options = {}) {
  if (!API_ROOT) {
    throw new Error(
      "SmartSpend is not connected yet. Set VITE_API_BASE_URL to the secure API address."
    );
  }

  const isFormData =
    typeof FormData !== "undefined" && options.body instanceof FormData;

  const method = (options.method || "GET").toUpperCase();
  const requiresCsrf = ["POST", "PUT", "PATCH", "DELETE"].includes(method);

  const headers = {
    ...(options.body && !isFormData
      ? { "Content-Type": "application/json" }
      : {}),
    ...options.headers,
  };

  const send = () =>
    fetchOrNetworkError(`${API_ROOT}${path}`, {
      ...options,
      method,
      credentials: "include",
      cache: "no-store",
      headers: { ...headers },
    });

  if (requiresCsrf) {
    headers["X-CSRF-Token"] = await getCsrfToken();
  }

  let response = await send();

  if (requiresCsrf && response.status === 403) {
    const error = await response.clone().json().catch(() => ({}));

    if (error.detail === "CSRF validation failed") {
      headers["X-CSRF-Token"] = await getCsrfToken();
      response = await send();
    }
  }

  if (response.status === 204) return null;

  const payload = await response.json().catch(() => ({}));

  if (!response.ok) {
    const detail = Array.isArray(payload.detail)
      ? payload.detail.map((issue) => issue.msg).join(" ")
      : payload.detail;

    if (
      response.status === 401 &&
      !path.startsWith("/auth/login") &&
      !path.startsWith("/auth/register")
    ) {
      window.dispatchEvent(
        new CustomEvent("smartspend:session-expired")
      );
    }

    throw new Error(
      detail || "SmartSpend could not complete that request."
    );
  }

  return payload;
}

export function login(email, password, mfaCode) {
  const body = new URLSearchParams({
    username: email,
    password,
  });

  return apiRequest("/auth/login", {
    method: "POST",
    body,
    headers: {
      "Content-Type": "application/x-www-form-urlencoded",
      // Backend requires this header when MFA is enabled (403 otherwise).
      ...(mfaCode ? { "X-MFA-Code": String(mfaCode).trim() } : {}),
    },
  });
}

export function register(
  name,
  email,
  password,
  privacyNoticeVersion = "2026-12-06-v1"
) {
  return apiRequest("/auth/register", {
    method: "POST",
    body: JSON.stringify({
      name,
      email,
      password,
      privacy_notice_version: privacyNoticeVersion,
    }),
  });
}

export async function downloadDataExport(format = "json") {
  if (!API_ROOT) {
    throw new Error("SmartSpend is not connected to its API.");
  }

  const response = await fetchOrNetworkError(
    `${API_ROOT}/privacy/export?format=${encodeURIComponent(format)}`,
    {
      credentials: "include",
      cache: "no-store",
    }
  );

  if (!response.ok) {
    const payload = await response.json().catch(() => ({}));
    throw new Error(
      payload.detail || "Your data export could not be prepared."
    );
  }

  return response.blob();
}

export async function fetchAIInsights(data) {
  const response = await apiRequest("/ai/insights", {
    method: "POST",
    body: JSON.stringify(data),
  });
  return response;
}
