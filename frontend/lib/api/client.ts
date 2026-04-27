/* eslint-disable @typescript-eslint/no-explicit-any */
import type { ApiResult } from "./types";
import { toast } from "sonner";

/**
 * Backend origin for API/WebSocket calls. Uses `NEXT_PUBLIC_API_URL` when set.
 * In local `next dev`, if that is missing (e.g. env not picked up), defaults to
 * FastAPI on port 8000 so requests do not fall through to Next.js (which 404s on /api/v1/...).
 */
/**
 * Browsers treat `localhost` and `127.0.0.1` as different sites for cookies + SameSite.
 * The `access_token` cookie is set by whichever host the frontend calls. If the app runs on
 * `http://localhost:3000` but the API is `http://127.0.0.1:8000`, the session cookie is not
 * sent on API requests (401 everywhere). So we align the API host with the page host.
 */
function resolveApiBaseUrl(): string {
  const raw = process.env.NEXT_PUBLIC_API_URL?.trim();
  if (raw) {
    return raw.replace(/\/$/, "");
  }
  if (typeof window !== "undefined") {
    const { protocol, hostname } = window.location;
    if (hostname === "localhost" || hostname === "127.0.0.1") {
      return `${protocol}//${hostname}:8000`;
    }
    if (hostname === "::1") {
      return `${protocol}//[::1]:8000`;
    }
  }
  if (process.env.NODE_ENV === "development") {
    return "http://localhost:8000";
  }
  return "";
}

export function getApiBaseUrl(): string {
  return resolveApiBaseUrl();
}

export async function apiFetch<T>(
  path: string,
  options: RequestInit = {}
): Promise<ApiResult<T>> {
  const base = resolveApiBaseUrl();
  const url = path.startsWith("http") ? path : `${base}${path}`;
  
  try {
    const response = await fetch(url, {
      ...options,
      credentials: "include",
      headers: {
        "Content-Type": "application/json",
        ...options.headers,
      },
    });

    if (!response.ok) {
      const errorText = await response.text();
      let errorMessage = `Error ${response.status}`;
      try {
        const errorJson = JSON.parse(errorText);
        errorMessage = errorJson.detail || errorJson.message || errorMessage;
        
        // Handle specific case where detail is an object (like my recent backend fix)
        if (typeof errorMessage === "object" && errorMessage !== null) {
          errorMessage = (errorMessage as any).message || JSON.stringify(errorMessage);
        }
      } catch {
        // Fallback to generic status error
      }

      if (response.status === 401) {
        toast.error("Session expired. Please log in again.", { id: "auth-error" });
      } else {
        toast.error(errorMessage);
      }

      return { success: false, error: errorMessage };
    }

    const data = (await response.json()) as T;
    return { success: true, data };
  } catch (error) {
    const errorMessage = error instanceof Error ? error.message : String(error);
    toast.error(errorMessage);
    return { success: false, error: errorMessage };
  }
}
