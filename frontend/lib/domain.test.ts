import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { allowedStatusChoices, date, filterJobs, pretty, safeUrl, type Job } from "./domain.ts";

describe("pretty", () => {
  it("formats snake_case and kebab-case strings", () => {
    assert.equal(pretty("manual_action_required"), "Manual action required");
    assert.equal(pretty("software-engineer"), "Software engineer");
    assert.equal(pretty("applied"), "Applied");
    assert.equal(pretty(""), "");
  });
});

describe("date", () => {
  it("formats valid ISO date strings and handles missing or invalid values", () => {
    assert.match(date("2026-03-15T10:30:00Z"), /2026/);
    assert.equal(date(undefined), "—");
    assert.equal(date(""), "—");
    assert.equal(date("not-a-date"), "—");
  });
});

describe("safeUrl", () => {
  it("allows http and https URLs without credentials", () => {
    assert.equal(safeUrl("https://boards.greenhouse.io/acme/jobs/123"), "https://boards.greenhouse.io/acme/jobs/123");
    assert.equal(safeUrl("http://localhost:8080/jobs"), "http://localhost:8080/jobs");
  });

  it("rejects unsafe schemes, non-strings, invalid URLs, and credentialed URLs", () => {
    assert.equal(safeUrl("javascript:alert(1)"), undefined);
    assert.equal(safeUrl("data:text/html,<script>"), undefined);
    assert.equal(safeUrl("file:///etc/passwd"), undefined);
    assert.equal(safeUrl("https://user:secret@example.com/job"), undefined);
    assert.equal(safeUrl("https://token@example.com/job"), undefined);
    assert.equal(safeUrl("not a url"), undefined);
    assert.equal(safeUrl(null), undefined);
    assert.equal(safeUrl(42), undefined);
  });
});

describe("filterJobs", () => {
  const jobs: Job[] = [
    {
      id: 1,
      title: "Backend Engineer",
      company: "Zeta Systems",
      location: "Remote",
      description: "Python APIs",
      match: { score: 64, label: "Skip" },
      created_at: "2026-01-05T12:00:00Z",
    },
    {
      id: 2,
      title: "Frontend Developer",
      company: "Acme Corp",
      location: "Chennai",
      description: "React UI",
      match: { score: 82, label: "Strong match" },
      created_at: "2026-01-10T12:00:00Z",
    },
    {
      id: 3,
      title: "Platform Engineer",
      company: "Beacon Labs",
      location: "Bengaluru",
      description: "Kubernetes",
      match: { score: 65, label: "Review required" },
      created_at: "2026-01-08T12:00:00Z",
    },
    {
      id: 4,
      title: "QA Analyst",
      company: "Delta Works",
      location: "Hyderabad",
      description: "Playwright",
      created_at: "2026-01-12T12:00:00Z",
    },
  ];

  it("filters by query across title, company, and location", () => {
    assert.deepEqual(filterJobs(jobs, "  acme ").map(j => j.id), [2]);
    assert.deepEqual(filterJobs(jobs, "bengaluru").map(j => j.id), [3]);
    assert.deepEqual(filterJobs(jobs, "engineer").map(j => j.id), [3, 1]);
  });

  it("filters recommended jobs at score >= 65 and supports custom minScore thresholds", () => {
    assert.deepEqual(filterJobs(jobs, "", true, "score").map(j => j.id), [2, 3]);
    assert.deepEqual(filterJobs(jobs, "", true, "score", 80).map(j => j.id), [2]);
  });

  it("sorts by newest, score, and company", () => {
    assert.deepEqual(filterJobs(jobs, "", false, "newest").map(j => j.id), [4, 2, 3, 1]);
    assert.deepEqual(filterJobs(jobs, "", false, "score").map(j => j.id), [2, 3, 1, 4]);
    assert.deepEqual(filterJobs(jobs, "", false, "company").map(j => j.id), [2, 3, 4, 1]);
  });
});

describe("allowedStatusChoices", () => {
  it("returns no transitions for terminal statuses", () => {
    assert.deepEqual(allowedStatusChoices("accepted"), []);
    assert.deepEqual(allowedStatusChoices("rejected"), []);
    assert.deepEqual(allowedStatusChoices("withdrawn"), []);
  });

  it("returns only withdrawn for pending_approval", () => {
    assert.deepEqual(allowedStatusChoices("pending_approval"), ["withdrawn"]);
  });

  it("matches pre-submission transitions for manual_action_required, submission_unverified, failed, and submitting", () => {
    assert.deepEqual(allowedStatusChoices("manual_action_required"), [
      "applied",
      "submission_unverified",
      "failed",
      "withdrawn",
    ]);
    assert.deepEqual(allowedStatusChoices("submission_unverified"), [
      "applied",
      "manual_action_required",
      "failed",
      "withdrawn",
    ]);
    assert.deepEqual(allowedStatusChoices("failed"), [
      "applied",
      "manual_action_required",
      "submission_unverified",
      "withdrawn",
    ]);
    assert.deepEqual(allowedStatusChoices("submitting"), [
      "applied",
      "manual_action_required",
      "submission_unverified",
      "failed",
      "withdrawn",
    ]);
  });

  it("allows POST_SUBMISSION transitions after applied and reserves accepted for offer_received", () => {
    const fromApplied = allowedStatusChoices("applied");
    assert.ok(fromApplied.includes("recruiter_contacted"));
    assert.ok(fromApplied.includes("interview_scheduled"));
    assert.ok(fromApplied.includes("offer_received"));
    assert.ok(fromApplied.includes("rejected"));
    assert.ok(fromApplied.includes("withdrawn"));
    assert.ok(!fromApplied.includes("accepted"));
    assert.ok(!fromApplied.includes("manual_action_required"));

    const fromInterview = allowedStatusChoices("interview_scheduled");
    assert.ok(!fromInterview.includes("interview_scheduled"));
    assert.ok(!fromInterview.includes("accepted"));
    assert.ok(fromInterview.includes("offer_received"));
    assert.ok(fromInterview.includes("withdrawn"));

    const fromOffer = allowedStatusChoices("offer_received");
    assert.ok(fromOffer.includes("accepted"));
    assert.ok(fromOffer.includes("rejected"));
    assert.ok(fromOffer.includes("withdrawn"));
    assert.ok(!fromOffer.includes("offer_received"));
  });
});
