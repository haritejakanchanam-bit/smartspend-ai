
const configuredApiRoot = import.meta.env.VITE_API_BASE_URL?.trim();
const API_ROOT = (
  configuredApiRoot ||
  (import.meta.env.DEV ? "http://localhost:8000" : "")
).replace(/\/+$/, "");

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

export function login(email, password) {
  const body = new URLSearchParams({
    username: email,
    password,
  });

  return apiRequest("/auth/login", {
    method: "POST",
    body,
    headers: {
      "Content-Type": "application/x-www-form-urlencoded",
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
