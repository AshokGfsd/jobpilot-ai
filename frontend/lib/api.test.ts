import { afterEach, beforeEach, describe, it } from "node:test";
import assert from "node:assert/strict";
import { api, RequestError } from "./api.ts";

describe("api", () => {
  const responses: Array<() => Promise<Response>> = [];
  const fetchCalls: Array<[string, RequestInit]> = [];
  const dispatchCalls: Event[] = [];
  const saved = new Map<string, PropertyDescriptor | undefined>();
  function install(name: string, value: unknown) {
    saved.set(name, Object.getOwnPropertyDescriptor(globalThis, name));
    Object.defineProperty(globalThis, name, { value, configurable: true, writable: true });
  }
  const respond = (response: Response) => responses.push(() => Promise.resolve(response));
  const reject = (error: unknown) => responses.push(() => Promise.reject(error));

  beforeEach(() => {
    responses.length = fetchCalls.length = dispatchCalls.length = 0;
    install("fetch", (url: string, init: RequestInit) => {
      fetchCalls.push([url, init]);
      const next = responses.shift();
      assert.ok(next, "Unexpected fetch request");
      return next();
    });
    install("document", { cookie: "theme=dark; csrf_token=tok%2B123%3D; other=1" });
    install("window", { dispatchEvent: (event: Event) => { dispatchCalls.push(event); return true; } });
  });

  afterEach(() => {
    try {
      assert.equal(responses.length, 0, "Unused mock responses");
    } finally {
      for (const [name, descriptor] of saved) {
        if (descriptor) Object.defineProperty(globalThis, name, descriptor);
        else Reflect.deleteProperty(globalThis, name);
      }
      saved.clear();
    }
  });

  it("performs GET requests without CSRF or Content-Type headers", async () => {
    respond(new Response(JSON.stringify({ ok: true }), { status: 200 }));

    const result = await api<{ ok: boolean }>("/overview");

    assert.deepEqual(result, { ok: true });
    assert.equal(fetchCalls.length, 1);
    const [url, init] = fetchCalls[0] as [string, RequestInit];
    assert.equal(url, "/api/overview");
    assert.equal(init.method, "GET");
    assert.equal(init.credentials, "same-origin");
    assert.equal(init.cache, "no-store");
    const headers = init.headers as Headers;
    assert.equal(headers.get("X-CSRF-Token"), null);
    assert.equal(headers.get("Content-Type"), null);
  });

  it("injects decoded X-CSRF-Token and JSON Content-Type on mutations", async () => {
    respond(new Response(JSON.stringify({ version: 2 }), { status: 200 }));

    const result = await api<{ version: number }>("/profile", "PUT", { base_version: 1, data: { name: "Ada" } });

    assert.deepEqual(result, { version: 2 });
    const [url, init] = fetchCalls[0] as [string, RequestInit];
    assert.equal(url, "/api/profile");
    assert.equal(init.method, "PUT");
    const headers = init.headers as Headers;
    assert.equal(headers.get("X-CSRF-Token"), "tok+123=");
    assert.equal(headers.get("Content-Type"), "application/json");
    assert.equal(init.body, JSON.stringify({ base_version: 1, data: { name: "Ada" } }));
  });

  it("does not force Content-Type when sending FormData", async () => {
    respond(new Response(JSON.stringify({ text: "Resume" }), { status: 200 }));
    const form = new FormData();
    form.set("file", new Blob(["hello"]), "resume.pdf");

    await api("/profile/import", "POST", form);

    const [, init] = fetchCalls[0] as [string, RequestInit];
    const headers = init.headers as Headers;
    assert.equal(headers.get("X-CSRF-Token"), "tok+123=");
    assert.equal(headers.get("Content-Type"), null);
    assert.equal(init.body, form);
  });

  it("extracts string detail errors into RequestError", async () => {
    respond(new Response(JSON.stringify({ detail: "Profile changed." }), { status: 409 }));

    await assert.rejects(api("/profile", "PUT", {}), {
      name: "Error",
      status: 409,
      message: "Profile changed.",
    });
  });

  it("formats array validation details into a readable message", async () => {
    respond(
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

    await assert.rejects(api("/jobs", "POST", {}), {
      status: 422,
      message: "url Use an HTTPS application URL. title Field required",
    });
  });

  it("formats plain object validation details such as resume unsupported claims", async () => {
    respond(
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

    await assert.rejects(api("/resumes/1", "PATCH", { text: "bad", approved: true }), {
      status: 422,
      message:
        "Resume includes claims not verified in your approved profile. Unsupported: Invented employer FakeCorp, FakeRole",
    });

    respond(
      new Response(
        JSON.stringify({
          detail: { message: "Template mismatch", field: "resume_template" },
        }),
        { status: 422 }
      )
    );

    await assert.rejects(api("/automation/rules", "PUT", {}), {
      status: 422,
      message: "Template mismatch. field: resume_template",
    });

    respond(
      new Response(
        JSON.stringify({
          detail: { valid: false, unsupported: [], errors: [] },
        }),
        { status: 422 }
      )
    );

    await assert.rejects(api("/resumes/1", "PATCH", {}), {
      status: 422,
      message: "The request failed (422). Please retry.",
    });
  });

  it("dispatches jobpilot-session-ended on 401 except for /auth/login and /auth/me", async () => {
    respond(new Response(JSON.stringify({ detail: "Sign in required" }), { status: 401 }));
    await assert.rejects(api("/jobs"), RequestError);
    assert.equal(dispatchCalls.length, 1);
    assert.equal((dispatchCalls[0] as Event).type, "jobpilot-session-ended");

    dispatchCalls.length = 0;
    respond(new Response(JSON.stringify({ detail: "Invalid credentials" }), { status: 401 }));
    await assert.rejects(api("/auth/login", "POST", { password: "bad" }), RequestError);
    assert.equal(dispatchCalls.length, 0);

    respond(new Response(JSON.stringify({ detail: "Sign in required" }), { status: 401 }));
    await assert.rejects(api("/auth/me"), RequestError);
    assert.equal(dispatchCalls.length, 0);
  });

  it("handles 502 bad gateway responses with a clear message", async () => {
    respond(new Response("Bad Gateway", { status: 502 }));

    await assert.rejects(api("/overview"), {
      status: 502,
      message: "The backend is unavailable. Check the service and retry.",
    });
  });

  it("handles network errors and preserves caller abort rejections", async () => {
    reject(new TypeError("Failed to fetch"));
    await assert.rejects(api("/overview"), {
      status: 0,
      message: "The workspace is unreachable. Check your connection and try again.",
    });

    const controller = new AbortController();
    const abortError = new DOMException("Aborted", "AbortError");
    controller.abort();
    reject(abortError);
    await assert.rejects(api("/overview", "GET", undefined, controller.signal), error => error === abortError);
  });
});
