/** Typed client of the adrobot backend API (described in README.md). IDs are Keitaro IDs. */

export interface AppConfig {
  keitaro_configured: boolean;
  keitaro_admin_url: string | null;
}

export interface Offer {
  id: number;
  name: string;
}

/** "<id> <name>", without repeating the id when the Keitaro name already starts with it. */
export function offerLabel({ id, name }: Offer): string {
  return name.startsWith(`${id} `) ? name : `${id} ${name}`;
}

export interface CampaignSummary {
  id: number;
  name: string;
  alias: string;
}

export interface OfferState {
  id: number;
  name: string;
  share: number;
  pinned: boolean;
  status: "active" | "removed";
  /** Link state in Keitaro, sent back unchanged on Push; "disabled" is marked in the row. */
  state: "active" | "disabled";
}

export interface StreamState {
  id: number;
  name: string;
  type: string;
  position: number;
  has_offers: boolean;
  dirty: boolean;
  offers: OfferState[];
}

export interface CampaignState {
  id: number;
  name: string;
  alias: string;
  keitaro_admin_url: string | null;
  streams: StreamState[];
}

export interface CreateCampaignRequest {
  name: string;
  geo: string;
  offer_id: number;
}

export interface CreatedCampaign {
  id: number;
  name: string;
  alias: string;
  url: string | null;
  streams: StreamState[];
}

export interface ValidationIssue {
  loc: (string | number)[];
  msg: string;
}

/** An error response: `{"detail": str}`, or FastAPI's 422 `{"detail": [{"loc", "msg"}]}` in `issues`. */
export class ApiError extends Error {
  readonly status: number;
  readonly issues: ValidationIssue[];

  constructor(status: number, message: string, issues: ValidationIssue[] = []) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.issues = issues;
  }
}

export function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

async function request<T>(method: "GET" | "POST", path: string, body?: unknown): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, {
      method,
      // Every POST says JSON, body or not: the backend rejects other non-GET requests (CSRF).
      headers: method === "GET" ? undefined : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch (error) {
    throw new ApiError(0, `Cannot reach the backend: ${errorMessage(error)}`);
  }
  let data: unknown;
  try {
    data = await response.json();
  } catch {
    data = undefined;
  }
  if (!response.ok) {
    throw errorFromBody(response.status, data);
  }
  return data as T;
}

function errorFromBody(status: number, data: unknown): ApiError {
  const detail =
    typeof data === "object" && data !== null && "detail" in data ? data.detail : undefined;
  if (typeof detail === "string") {
    return new ApiError(status, detail);
  }
  if (Array.isArray(detail)) {
    const issues: ValidationIssue[] = detail.map((item) => ({
      loc: Array.isArray(item?.loc) ? item.loc : [],
      msg: typeof item?.msg === "string" ? item.msg : String(item?.msg),
    }));
    return new ApiError(status, issues.map((issue) => issue.msg).join("; "), issues);
  }
  return new ApiError(status, `Request failed: HTTP ${status}`);
}

export const getHealth = () => request<{ status: string }>("GET", "/api/health");

export const getConfig = () => request<AppConfig>("GET", "/api/config");

export const searchOffers = (q: string) =>
  request<Offer[]>("GET", `/api/offers?q=${encodeURIComponent(q)}`);

export const listCampaigns = () => request<CampaignSummary[]>("GET", "/api/campaigns");

export const createCampaign = (body: CreateCampaignRequest) =>
  request<CreatedCampaign>("POST", "/api/campaigns", body);

export const getCampaign = (id: number) => request<CampaignState>("GET", `/api/campaigns/${id}`);

export const fetchCampaign = (id: number) =>
  request<CampaignState>("POST", `/api/campaigns/${id}/fetch`);

export const addOffer = (streamId: number, offerId: number) =>
  request<StreamState>("POST", `/api/streams/${streamId}/offers`, { offer_id: offerId });

export const removeOffer = (streamId: number, offerId: number) =>
  request<StreamState>("POST", `/api/streams/${streamId}/offers/${offerId}/remove`);

export const restoreOffer = (streamId: number, offerId: number) =>
  request<StreamState>("POST", `/api/streams/${streamId}/offers/${offerId}/restore`);

export const pinOffer = (streamId: number, offerId: number, pinned: boolean) =>
  request<StreamState>("POST", `/api/streams/${streamId}/offers/${offerId}/pin`, { pinned });

export const pushStream = (streamId: number) =>
  request<StreamState>("POST", `/api/streams/${streamId}/push`);

export const cancelStream = (streamId: number) =>
  request<StreamState>("POST", `/api/streams/${streamId}/cancel`);
