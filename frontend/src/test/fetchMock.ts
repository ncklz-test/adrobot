import { vi } from "vitest";

export interface RecordedRequest {
  method: string;
  url: string;
  contentType: string | null;
  body: unknown;
}

export interface MockResponse {
  status?: number;
  body: unknown;
}

type Handler = (request: RecordedRequest) => MockResponse | Promise<MockResponse> | undefined;

/** Replaces global fetch with a JSON responder; returns the list of requests it received. */
export function mockFetch(handler: Handler): RecordedRequest[] {
  const requests: RecordedRequest[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const request: RecordedRequest = {
        method: init?.method ?? "GET",
        url: String(input),
        contentType: new Headers(init?.headers).get("Content-Type"),
        body: init?.body === undefined ? undefined : JSON.parse(String(init.body)),
      };
      requests.push(request);
      const response = await handler(request);
      if (response === undefined) {
        return jsonResponse(500, {
          detail: `Unexpected request: ${request.method} ${request.url}`,
        });
      }
      return jsonResponse(response.status ?? 200, response.body);
    }),
  );
  return requests;
}

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}
