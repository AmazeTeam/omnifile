/**
 * Omni balance + license activation -- same shape and same relative routes
 * on both backends (apps/api/routes/licensing.py desktop-side,
 * apps/api_cloud/routes/licensing.py cloud-side), sharing their wire types
 * via apps/api_shared/wire.py's LicenseStatusOut, so this one client works
 * unmodified in either mode via getApiBaseUrl()/getFetchCredentials() --
 * same pattern as real-settings.ts. "Balance" is desktop's single install /
 * the signed-in tenant's own database; there is no user-supplied scope.
 */
import { getApiBaseUrl, getFetchCredentials } from "./backend-mode";

export interface LicenseStatus {
  omniLimit: number;
  omnisConsumed: number;
  omnisRemaining: number;
}

async function asJson<T>(response: Response): Promise<T> {
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    const detail = body?.detail;
    throw new Error(
      typeof detail === "string" ? detail : `${response.status} ${response.statusText}`
    );
  }
  return (await response.json()) as T;
}

export async function getLicenseStatus(): Promise<LicenseStatus> {
  const response = await fetch(new URL("/license/status", getApiBaseUrl()), {
    credentials: getFetchCredentials(),
  });
  return asJson<LicenseStatus>(response);
}

/** Redeems a signed license key, topping up the balance. Idempotent
 * server-side: redeeming the same key twice tops up once (see
 * modules/licensing.PostgresLicenseStore.redeem), so a retried request
 * after a dropped response is safe to resend. */
export async function activateLicense(key: string): Promise<LicenseStatus> {
  const response = await fetch(new URL("/license/activate", getApiBaseUrl()), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    credentials: getFetchCredentials(),
    body: JSON.stringify({ key }),
  });
  return asJson<LicenseStatus>(response);
}
