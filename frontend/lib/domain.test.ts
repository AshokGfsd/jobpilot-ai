import { describe, expect, it } from "vitest";
import { allowedStatusChoices, date, filterJobs, pretty, safeUrl, type Job } from "./domain";

describe("pretty", () => {
  it("formats snake_case and kebab-case strings", () => {
    expect(pretty("manual_action_required")).toBe("Manual action required");
    expect(pretty("software-engineer")).toBe("Software engineer");
    expect(pretty("applied")).toBe("Applied");
    expect(pretty("")).toBe("");
  });
});

describe("date", () => {
  it("formats valid ISO date strings and handles missing or invalid values", () => {
    expect(date("2026-03-15T10:30:00Z")).toMatch(/2026/);
    expect(date(undefined)).toBe("—");
    expect(date("")).toBe("—");
    expect(date("not-a-date")).toBe("—");
  });
});

describe("safeUrl", () => {
  it("allows http and https URLs without credentials", () => {
    expect(safeUrl("https://boards.greenhouse.io/acme/jobs/123")).toBe("https://boards.greenhouse.io/acme/jobs/123");
    expect(safeUrl("http://localhost:8080/jobs")).toBe("http://localhost:8080/jobs");
  });

  it("rejects unsafe schemes, non-strings, invalid URLs, and credentialed URLs", () => {
    expect(safeUrl("javascript:alert(1)")).toBeUndefined();
    expect(safeUrl("data:text/html,<script>")).toBeUndefined();
    expect(safeUrl("file:///etc/passwd")).toBeUndefined();
    expect(safeUrl("https://user:secret@example.com/job")).toBeUndefined();
    expect(safeUrl("https://token@example.com/job")).toBeUndefined();
    expect(safeUrl("not a url")).toBeUndefined();
    expect(safeUrl(null)).toBeUndefined();
    expect(safeUrl(42)).toBeUndefined();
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
    expect(filterJobs(jobs, "  acme ").map(j => j.id)).toEqual([2]);
    expect(filterJobs(jobs, "bengaluru").map(j => j.id)).toEqual([3]);
    expect(filterJobs(jobs, "engineer").map(j => j.id)).toEqual([3, 1]);
  });

  it("filters recommended jobs at score >= 65 and supports custom minScore thresholds", () => {
    expect(filterJobs(jobs, "", true, "score").map(j => j.id)).toEqual([2, 3]);
    expect(filterJobs(jobs, "", true, "score", 80).map(j => j.id)).toEqual([2]);
  });

  it("sorts by newest, score, and company", () => {
    expect(filterJobs(jobs, "", false, "newest").map(j => j.id)).toEqual([4, 2, 3, 1]);
    expect(filterJobs(jobs, "", false, "score").map(j => j.id)).toEqual([2, 3, 1, 4]);
    expect(filterJobs(jobs, "", false, "company").map(j => j.id)).toEqual([2, 3, 4, 1]);
  });
});

describe("allowedStatusChoices", () => {
  it("returns no transitions for terminal statuses", () => {
    expect(allowedStatusChoices("accepted")).toEqual([]);
    expect(allowedStatusChoices("rejected")).toEqual([]);
    expect(allowedStatusChoices("withdrawn")).toEqual([]);
  });

  it("returns only withdrawn for pending_approval", () => {
    expect(allowedStatusChoices("pending_approval")).toEqual(["withdrawn"]);
  });

  it("matches pre-submission transitions for manual_action_required, submission_unverified, failed, and submitting", () => {
    expect(allowedStatusChoices("manual_action_required")).toEqual([
      "applied",
      "submission_unverified",
      "failed",
      "withdrawn",
    ]);
    expect(allowedStatusChoices("submission_unverified")).toEqual([
      "applied",
      "manual_action_required",
      "failed",
      "withdrawn",
    ]);
    expect(allowedStatusChoices("failed")).toEqual([
      "applied",
      "manual_action_required",
      "submission_unverified",
      "withdrawn",
    ]);
    expect(allowedStatusChoices("submitting")).toEqual([
      "applied",
      "manual_action_required",
      "submission_unverified",
      "failed",
      "withdrawn",
    ]);
  });

  it("allows POST_SUBMISSION transitions after applied and reserves accepted for offer_received", () => {
    const fromApplied = allowedStatusChoices("applied");
    expect(fromApplied).toContain("recruiter_contacted");
    expect(fromApplied).toContain("interview_scheduled");
    expect(fromApplied).toContain("offer_received");
    expect(fromApplied).toContain("rejected");
    expect(fromApplied).toContain("withdrawn");
    expect(fromApplied).not.toContain("accepted");
    expect(fromApplied).not.toContain("manual_action_required");

    const fromInterview = allowedStatusChoices("interview_scheduled");
    expect(fromInterview).not.toContain("interview_scheduled");
    expect(fromInterview).not.toContain("accepted");
    expect(fromInterview).toContain("offer_received");
    expect(fromInterview).toContain("withdrawn");

    const fromOffer = allowedStatusChoices("offer_received");
    expect(fromOffer).toContain("accepted");
    expect(fromOffer).toContain("rejected");
    expect(fromOffer).toContain("withdrawn");
    expect(fromOffer).not.toContain("offer_received");
  });
});
