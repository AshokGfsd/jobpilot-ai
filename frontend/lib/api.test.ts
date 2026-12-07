import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api, RequestError } from "./api";

describe("api", () => {
  const fetchMock = vi.fn();
  const dispatchEventMock = vi.fn();

  beforeEach(() => {
    fetchMock.mockReset();
    dispatchEventMock.mockReset();
    vi.stubGlobal("fetch", fetchMock);
    vi.stubGlobal("document", { cookie: "theme=dark; csrf_token=tok%2B123%3D; other=1" });
    vi.stubGlobal("window", { dispatchEvent: dispatchEventMock });
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("performs GET requests without CSRF or Content-Type headers", async () => {
    fetchMock.mockResolvedValue(new Response(JSON.stringify({ ok: true }), { status: 200 }));

    const result = await api<{ ok: boolean }>("/overview");

    expect(result).toEqual({ ok: true });
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("/api/overview");
    expect(init.method).toBe("GET");
    expect(init.credentials).toBe("same-origin");
    expect(init.cache).toBe("no-store");
    const headers = init.headers as Headers;
    expect(headers.get("X-CSRF-Token")).toBeNull();
    expect(headers.get("Content-Type")).toBeNull();
  });

  it("injects decoded X-CSRF-Token and JSON Content-Type on mutations", async () => {
    fetchMock.mockResolvedValue(new Response(JSON.stringify({ version: 2 }), { status: 200 }));

    const result = await api<{ version: number }>("/profile", "PUT", { base_version: 1, data: { name: "Ada" } });

    expect(result).toEqual({ version: 2 });
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("/api/profile");
    expect(init.method).toBe("PUT");
    const headers = init.headers as Headers;
    expect(headers.get("X-CSRF-Token")).toBe("tok+123=");
    expect(headers.get("Content-Type")).toBe("application/json");
    expect(init.body).toBe(JSON.stringify({ base_version: 1, data: { name: "Ada" } }));
  });

  it("does not force Content-Type when sending FormData", async () => {
    fetchMock.mockResolvedValue(new Response(JSON.stringify({ text: "Resume" }), { status: 200 }));
    const form = new FormData();
    form.set("file", new Blob(["hello"]), "resume.pdf");

    await api("/profile/import", "POST", form);

    const [, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    const headers = init.headers as Headers;
    expect(headers.get("X-CSRF-Token")).toBe("tok+123=");
    expect(headers.get("Content-Type")).toBeNull();
    expect(init.body).toBe(form);
  });

  it("extracts string detail errors into RequestError", async () => {
    fetchMock.mockResolvedValue(new Response(JSON.stringify({ detail: "Profile changed." }), { status: 409 }));

    await expect(api("/profile", "PUT", {})).rejects.toMatchObject({
      name: "Error",
      status: 409,
      message: "Profile changed.",
    });
  });

  it("formats array validation details into a readable message", async () => {
    fetchMock.mockResolvedValue(
      new Response(
        JSON.stringify({
          detail: [
            { loc: ["body", "url"], msg: "Use an HTTPS application URL" },
            { loc: ["body", "title"], msg: "Field required" },
          ],
        }),
        { status: 422 }
      )
    );

    await expect(api("/jobs", "POST", {})).rejects.toMatchObject({
      status: 422,
      message: "url Use an HTTPS application URL. title Field required",
    });
  });

  it("formats plain object validation details such as resume unsupported claims", async () => {
    fetchMock.mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          detail: {
            valid: false,
            unsupported: ["Invented employer FakeCorp", "FakeRole"],
            errors: ["Resume includes claims not verified in your approved profile."],
          },
        }),
        { status: 422 }
      )
    );

    await expect(api("/resumes/1", "PATCH", { text: "bad", approved: true })).rejects.toMatchObject({
      status: 422,
      message:
        "Resume includes claims not verified in your approved profile. Unsupported: Invented employer FakeCorp, FakeRole",
    });

    fetchMock.mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          detail: { message: "Template mismatch", field: "resume_template" },
        }),
        { status: 422 }
      )
    );

    await expect(api("/automation/rules", "PUT", {})).rejects.toMatchObject({
      status: 422,
      message: "Template mismatch. field: resume_template",
    });

    fetchMock.mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          detail: { valid: false, unsupported: [], errors: [] },
        }),
        { status: 422 }
      )
    );

    await expect(api("/resumes/1", "PATCH", {})).rejects.toMatchObject({
      status: 422,
      message: "The request failed (422). Please retry.",
    });
  });

  it("dispatches jobpilot-session-ended on 401 except for /auth/login and /auth/me", async () => {
    fetchMock.mockResolvedValueOnce(new Response(JSON.stringify({ detail: "Sign in required" }), { status: 401 }));
    await expect(api("/jobs")).rejects.toBeInstanceOf(RequestError);
    expect(dispatchEventMock).toHaveBeenCalledTimes(1);
    expect((dispatchEventMock.mock.calls[0][0] as Event).type).toBe("jobpilot-session-ended");

    dispatchEventMock.mockClear();
    fetchMock.mockResolvedValueOnce(new Response(JSON.stringify({ detail: "Invalid credentials" }), { status: 401 }));
    await expect(api("/auth/login", "POST", { password: "bad" })).rejects.toBeInstanceOf(RequestError);
    expect(dispatchEventMock).not.toHaveBeenCalled();

    fetchMock.mockResolvedValueOnce(new Response(JSON.stringify({ detail: "Sign in required" }), { status: 401 }));
    await expect(api("/auth/me")).rejects.toBeInstanceOf(RequestError);
    expect(dispatchEventMock).not.toHaveBeenCalled();
  });

  it("handles 502 bad gateway responses with a clear message", async () => {
    fetchMock.mockResolvedValue(new Response("Bad Gateway", { status: 502 }));

    await expect(api("/overview")).rejects.toMatchObject({
      status: 502,
      message: "The backend is unavailable. Check the service and retry.",
    });
  });

  it("handles network errors and preserves caller abort rejections", async () => {
    fetchMock.mockRejectedValueOnce(new TypeError("Failed to fetch"));
    await expect(api("/overview")).rejects.toMatchObject({
      status: 0,
      message: "The workspace is unreachable. Check your connection and try again.",
    });

    const controller = new AbortController();
    const abortError = new DOMException("Aborted", "AbortError");
    controller.abort();
    fetchMock.mockRejectedValueOnce(abortError);
    await expect(api("/overview", "GET", undefined, controller.signal)).rejects.toBe(abortError);
  });
});
