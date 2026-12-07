import { expect, test, type ConsoleMessage, type Response } from "@playwright/test";

function requirePassword(): string {
  const password = process.env.E2E_PASSWORD;
  if (!password) {
    throw new Error("E2E_PASSWORD environment variable is required to run JobPilot AI E2E tests.");
  }
  return password;
}

function escapeXml(value: string): string {
  return value
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&apos;");
}

function crc32(bytes: Uint8Array): number {
  let crc = 0xffffffff;
  for (let i = 0; i < bytes.length; i++) {
    crc ^= bytes[i];
    for (let b = 0; b < 8; b++) {
      crc = (crc >>> 1) ^ (crc & 1 ? 0xedb88320 : 0);
    }
  }
  return (crc ^ 0xffffffff) >>> 0;
}

function createZipBuffer(entries: Array<{ name: string; content: string }>): Buffer {
  const localParts: Buffer[] = [];
  const centralParts: Buffer[] = [];
  let offset = 0;

  for (const entry of entries) {
    const nameBytes = Buffer.from(entry.name, "utf8");
    const dataBytes = Buffer.from(entry.content, "utf8");
    const crc = crc32(dataBytes);

    const local = Buffer.alloc(30 + nameBytes.length);
    local.writeUInt32LE(0x04034b50, 0);
    local.writeUInt16LE(20, 4);
    local.writeUInt16LE(0, 6);
    local.writeUInt16LE(0, 8);
    local.writeUInt16LE(0, 10);
    local.writeUInt16LE(0, 12);
    local.writeUInt32LE(crc, 14);
    local.writeUInt32LE(dataBytes.length, 18);
    local.writeUInt32LE(dataBytes.length, 22);
    local.writeUInt16LE(nameBytes.length, 26);
    local.writeUInt16LE(0, 28);
    nameBytes.copy(local, 30);

    localParts.push(local, dataBytes);

    const central = Buffer.alloc(46 + nameBytes.length);
    central.writeUInt32LE(0x02014b50, 0);
    central.writeUInt16LE(20, 4);
    central.writeUInt16LE(20, 6);
    central.writeUInt16LE(0, 8);
    central.writeUInt16LE(0, 10);
    central.writeUInt16LE(0, 12);
    central.writeUInt16LE(0, 14);
    central.writeUInt32LE(crc, 16);
    central.writeUInt32LE(dataBytes.length, 20);
    central.writeUInt32LE(dataBytes.length, 24);
    central.writeUInt16LE(nameBytes.length, 28);
    central.writeUInt16LE(0, 30);
    central.writeUInt16LE(0, 32);
    central.writeUInt16LE(0, 34);
    central.writeUInt16LE(0, 36);
    central.writeUInt32LE(0, 38);
    central.writeUInt32LE(offset, 42);
    nameBytes.copy(central, 46);

    centralParts.push(central);
    offset += local.length + dataBytes.length;
  }

  const centralDir = Buffer.concat(centralParts);
  const eocd = Buffer.alloc(22);
  eocd.writeUInt32LE(0x06054b50, 0);
  eocd.writeUInt16LE(0, 4);
  eocd.writeUInt16LE(0, 6);
  eocd.writeUInt16LE(entries.length, 8);
  eocd.writeUInt16LE(entries.length, 10);
  eocd.writeUInt32LE(centralDir.length, 12);
  eocd.writeUInt32LE(offset, 16);
  eocd.writeUInt16LE(0, 20);

  return Buffer.concat([...localParts, centralDir, eocd]);
}

function buildSyntheticDocx(paragraphs: string[]): Buffer {
  const contentTypes =
    '<?xml version="1.0" encoding="UTF-8"?>' +
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">' +
    '<Default Extension="xml" ContentType="application/xml"/>' +
    '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>' +
    "</Types>";
  const body = paragraphs
    .map((line) => `<w:p><w:r><w:t>${escapeXml(line)}</w:t></w:r></w:p>`)
    .join("");
  const documentXml =
    '<?xml version="1.0" encoding="UTF-8"?>' +
    '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">' +
    `<w:body>${body}</w:body>` +
    "</w:document>";

  return createZipBuffer([
    { name: "[Content_Types].xml", content: contentTypes },
    { name: "word/document.xml", content: documentXml },
  ]);
}

test("full JobPilot AI workspace acceptance workflow", async ({ page }) => {
  const password = requirePassword();
  const runTag = String(Date.now());
  const allowedConsoleStatuses = new Set<number>([401]);
  const allowedServer503 = new Set<string>(["/api/models", "/interview"]);
  const runtimeErrors: string[] = [];

  const navLink = (name: string) =>
    page.locator("aside.sidebar nav").getByRole("link", { name, exact: true });
  const alertBox = () =>
    page.locator('.feedback[role="alert"], .error-box[role="alert"], main [role="alert"]');

  page.on("pageerror", (error: Error) => {
    runtimeErrors.push(`pageerror: ${error.message}`);
  });

  page.on("console", (message: ConsoleMessage) => {
    if (message.type() !== "error") return;
    const text = message.text();
    const match = text.match(/status of (\d{3})/);
    if (match && allowedConsoleStatuses.has(Number(match[1]))) {
      return;
    }
    runtimeErrors.push(`console.error: ${text}`);
  });

  page.on("response", (response: Response) => {
    const status = response.status();
    if (status >= 500) {
      const url = response.url();
      const permitted503 = status === 503 && Array.from(allowedServer503).some((path) => url.includes(path));
      if (!permitted503) {
        runtimeErrors.push(`HTTP ${status} on ${url}`);
      }
    }
  });

  async function withExpectedStatus<T>(statuses: number[], action: () => Promise<T>): Promise<T> {
    statuses.forEach((s) => allowedConsoleStatuses.add(s));
    try {
      return await action();
    } finally {
      statuses.forEach((s) => allowedConsoleStatuses.delete(s));
    }
  }

  // a) Login & Session
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Sign in to JobPilot", exact: true })).toBeVisible();

  await page.getByLabel("Workspace password", { exact: true }).fill("invalid-e2e-password");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(alertBox()).toBeVisible();

  await page.getByLabel("Workspace password", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Career overview", exact: true })).toBeVisible();
  allowedConsoleStatuses.delete(401);
  await page.setViewportSize({ width: 1280, height: 800 });
  await expect(page.getByRole("button", { name: "Open navigation", exact: true })).not.toBeVisible();
  await expect(page.getByRole("button", { name: "Close navigation", exact: true })).not.toBeVisible();

  // b) Profile Import, Versioning & Screening Answers
  await navLink("My profile").click();
  await expect(page.getByRole("heading", { name: "My profile", exact: true })).toBeVisible();

  const versionBadge = page.locator("form.panel .pill").first();
  await expect(versionBadge).toBeVisible();
  const badgeText = (await versionBadge.textContent()) || "";
  const initialVersionMatch = badgeText.match(/Approved version (\d+)/);
  const initialVersion = initialVersionMatch ? Number(initialVersionMatch[1]) : 0;

  await withExpectedStatus([422], async () => {
    await page.getByLabel("Resume file", { exact: true }).setInputFiles({
      name: "invalid.txt",
      mimeType: "text/plain",
      buffer: Buffer.from("Plain text upload should fail validation."),
    });
    await page.getByRole("button", { name: "Extract text", exact: true }).click();
    await expect(alertBox()).toBeVisible();
  });

  const syntheticDocx = buildSyntheticDocx([
    "Ada Lovelace",
    "ada@example.invalid",
    "Software engineer experienced in Python and PostgreSQL services.",
  ]);
  await page.getByLabel("Resume file", { exact: true }).setInputFiles({
    name: "ada-resume.docx",
    mimeType: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    buffer: syntheticDocx,
  });
  await page.getByRole("button", { name: "Extract text", exact: true }).click();
  await expect(
    page.getByRole("textbox", { name: "Extracted resume text for your review", exact: true })
  ).toHaveValue(/Ada Lovelace/);
  await expect(page.getByRole("heading", { name: "Extracted profile suggestions", exact: true })).toBeVisible();

  await page.getByRole("button", { name: "Apply extracted details to draft", exact: true }).click();
  const basicGrid = page.locator("form.panel > .form-grid").first();
  await expect(basicGrid.getByRole("textbox", { name: "Name", exact: true })).toHaveValue("Ada Lovelace");
  await expect(basicGrid.getByRole("textbox", { name: "Email", exact: true })).toHaveValue("ada@example.invalid");

  await page.getByRole("textbox", { name: "Skills (comma-separated)", exact: true }).fill("Python, PostgreSQL, TypeScript");

  const projectsDisclosure = page
    .locator("details.disclosure")
    .filter({ has: page.locator("summary", { hasText: /^Projects\b/ }) });
  await projectsDisclosure.locator("summary").click();
  await projectsDisclosure.getByRole("button", { name: "Add entry", exact: true }).click();
  const lastProject = projectsDisclosure.locator("fieldset.entry").last();
  await lastProject.getByRole("textbox", { name: "Name", exact: true }).fill(`Analytics Catalog ${runTag}`);
  await lastProject
    .getByRole("textbox", { name: "Description", exact: true })
    .fill("Built a searchable Python and PostgreSQL service.");

  const screeningDisclosure = page
    .locator("details.disclosure")
    .filter({ has: page.locator("summary", { hasText: /^Screening answers\b/ }) });
  await screeningDisclosure.locator("summary").click();
  await screeningDisclosure.getByRole("button", { name: "Add entry", exact: true }).click();
  const lastScreening = screeningDisclosure.locator("fieldset.entry").last();
  await lastScreening.getByRole("textbox", { name: "Question", exact: true }).fill("Work authorization?");
  await lastScreening.getByRole("textbox", { name: "Answer", exact: true }).fill("Authorized to work without sponsorship.");
  await lastScreening.getByRole("checkbox", { name: "Approved for applications", exact: true }).check();

  await page.getByRole("button", { name: "Approve and save profile", exact: true }).click();
  const v1 = initialVersion + 1;
  await expect(page.locator("form.panel .pill", { hasText: `Approved version ${v1}` })).toBeVisible();

  // c) Job Import & Duplicate Handling
  await navLink("Job discovery").click();
  const beforeJobsRes = await page.request.get("/api/jobs");
  expect(beforeJobsRes.ok()).toBe(true);
  const beforeCount = (await beforeJobsRes.json()).length;

  const jobTitle = `Senior Python Engineer ${runTag}`;
  const jobCompany = `Northstar Labs ${runTag}`;
  const jobUrl = `https://example.invalid/jobs/${runTag}`;
  const jobDescription = "Build Python and PostgreSQL backend services. Rust knowledge is a plus.";

  await page.locator(".page-head").getByRole("link", { name: "Import a job", exact: true }).click();
  await page.getByRole("textbox", { name: "Title", exact: true }).fill(jobTitle);
  await page.getByRole("textbox", { name: "Company", exact: true }).fill(jobCompany);
  await page.getByRole("textbox", { name: "Location", exact: true }).fill("Remote");
  await page.getByRole("textbox", { name: "Posting URL (HTTPS)", exact: true }).fill(jobUrl);
  await page.getByRole("textbox", { name: "Required skills (comma-separated)", exact: true }).fill("Python, PostgreSQL, Rust");
  await page.getByRole("textbox", { name: "Job description", exact: true }).fill(jobDescription);
  await page.getByRole("button", { name: "Save job", exact: true }).click();

  await expect(page).toHaveURL(/\/jobs\/\d+$/);
  const importedJobUrl = page.url();
  await expect(page.getByRole("heading", { name: jobTitle, exact: true })).toBeVisible();

  await page.goto("/jobs/import");
  await page.getByRole("textbox", { name: "Title", exact: true }).fill(jobTitle);
  await page.getByRole("textbox", { name: "Company", exact: true }).fill(jobCompany);
  await page.getByRole("textbox", { name: "Location", exact: true }).fill("Remote");
  await page.getByRole("textbox", { name: "Posting URL (HTTPS)", exact: true }).fill(jobUrl);
  await page.getByRole("textbox", { name: "Required skills (comma-separated)", exact: true }).fill("Python, PostgreSQL, Rust");
  await page.getByRole("textbox", { name: "Job description", exact: true }).fill(jobDescription);
  await page.getByRole("button", { name: "Save job", exact: true }).click();
  await expect(page).toHaveURL(importedJobUrl);

  const afterJobsRes = await page.request.get("/api/jobs");
  expect(afterJobsRes.ok()).toBe(true);
  expect((await afterJobsRes.json()).length).toBe(beforeCount + 1);

  // d) Matching & Offline Ollama Disclosure
  await withExpectedStatus([503], async () => {
    await page.getByRole("button", { name: "Calculate match", exact: true }).click();
    const matchPanel = page.locator("section.panel", {
      has: page.getByRole("heading", { name: "Match analysis", exact: true }),
    });
    await expect(matchPanel.locator(":scope > dl.facts > div > dt", { hasText: /^Score$/ }).first()).toBeVisible();
    await expect(
      matchPanel
        .locator(":scope > dl.facts > div", { has: page.locator(":scope > dt", { hasText: /^Missing skills$/ }) })
        .locator(":scope > dd")
    ).toContainText("Rust");

    await navLink("Settings").click();
    await expect(page.getByRole("heading", { name: "Settings", exact: true })).toBeVisible();
    await page.getByRole("button", { name: "Check Ollama models", exact: true }).click();

    const modelOutcome = page
      .getByRole("heading", { name: "Installed Ollama models", exact: true })
      .or(page.getByText("Ollama is reachable, but no local models are installed yet."))
      .or(alertBox());
    await expect(modelOutcome.first()).toBeVisible();
  });

  // e) Resume Generation, Validation Guard, Approval & Export
  await page.goto(importedJobUrl);
  await page.getByRole("combobox", { name: "Resume template", exact: true }).selectOption("backend");
  await page.getByRole("combobox", { name: "Length", exact: true }).selectOption("1");
  await page.getByRole("button", { name: "Generate resume", exact: true }).click();

  await expect(page).toHaveURL(/\/resumes\/\d+$/);
  const resumeId = page.url().split("/").pop()!;
  await expect(page.locator(".panel .pill", { hasText: "Draft" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Cover letter", exact: true })).toBeVisible();

  const resumeBox = page.getByRole("textbox", { name: "Resume text", exact: true });
  const validResumeText = await resumeBox.inputValue();

  await withExpectedStatus([422], async () => {
    await resumeBox.fill(`${validResumeText}\nInvented Principal Architect at FakeCorp`);
    await page.getByRole("button", { name: "Validate and approve", exact: true }).click();
    await expect(alertBox()).toBeVisible();
    await expect(alertBox()).toContainText(/Invented employer|unsupported/i);
    await expect(page.locator(".panel .pill", { hasText: "Draft" })).toBeVisible();
  });

  await resumeBox.fill(validResumeText);
  await page.getByRole("button", { name: "Validate and approve", exact: true }).click();
  await expect(page.locator(".panel .pill", { hasText: "Approved" })).toBeVisible();

  const txtDownload = await page.request.get(`/api/resumes/${resumeId}/download?format=txt`);
  expect(txtDownload.status()).toBe(200);
  expect(await txtDownload.text()).toBe(validResumeText);

  const docxDownload = await page.request.get(`/api/resumes/${resumeId}/download?format=docx`);
  expect(docxDownload.status()).toBe(200);
  expect((await docxDownload.body()).subarray(0, 2).toString("ascii")).toBe("PK");

  const pdfDownload = await page.request.get(`/api/resumes/${resumeId}/download?format=pdf`);
  expect([200, 503]).toContain(pdfDownload.status());
  if (pdfDownload.status() === 200) {
    expect((await pdfDownload.body()).subarray(0, 5).toString("ascii")).toBe("%PDF-");
  }

  await page.getByRole("button", { name: "Prepare application", exact: true }).click();
  await expect(page).toHaveURL(/\/applications\/\d+$/);
  const applicationUrl = page.url();

  // f) Application Approval, Confirmation Evidence & Tracking
  await expect(page.locator(".page-head .pill")).toHaveText("Pending approval");
  await expect(page.locator("dl.facts").getByText("Work authorization?")).toBeVisible();

  await page.getByRole("button", { name: "Approve application", exact: true }).click();
  await expect(page.locator(".page-head .pill")).toHaveText("Manual action required");

  const updateDisclosure = page.locator("details.disclosure", { hasText: "Record an application update" });
  await updateDisclosure.locator("summary").click();
  await expect(updateDisclosure.getByRole("combobox", { name: "New status", exact: true })).toHaveValue("applied");
  await expect(
    updateDisclosure.getByRole("textbox", { name: "Submission confirmation or reference", exact: true })
  ).toHaveAttribute("required", "");

  await withExpectedStatus([422], async () => {
    await updateDisclosure
      .getByRole("textbox", { name: "Submission confirmation or reference", exact: true })
      .fill("   ");
    await updateDisclosure.getByRole("button", { name: "Save update", exact: true }).click();
    await expect(alertBox()).toContainText("Record the employer confirmation");
  });

  await updateDisclosure
    .getByRole("textbox", { name: "Submission confirmation or reference", exact: true })
    .fill(`Receipt-${runTag}`);
  await updateDisclosure
    .getByRole("textbox", { name: "Recruiter details", exact: true })
    .fill(`talent-${runTag}@example.invalid`);
  await updateDisclosure.getByRole("button", { name: "Save update", exact: true }).click();
  await expect(page.locator(".page-head .pill")).toHaveText("Applied");
  await expect(page.locator("dl.facts").getByText(`Receipt-${runTag}`)).toBeVisible();
  await expect(page.locator("dl.facts").getByText(`talent-${runTag}@example.invalid`)).toBeVisible();

  await updateDisclosure.getByRole("combobox", { name: "New status", exact: true }).selectOption("interview_scheduled");
  await updateDisclosure.getByRole("button", { name: "Save update", exact: true }).click();
  await expect(page.locator(".page-head .pill")).toHaveText("Interview scheduled");
  await expect(updateDisclosure.getByRole("combobox", { name: "New status", exact: true })).toHaveValue("");

  await navLink("Overview").click();
  await expect(page.locator(".panel-foot strong")).toBeVisible();
  const conversionText = await page.locator(".panel-foot strong").textContent();
  expect(parseFloat(conversionText || "0")).toBeGreaterThan(0);

  // g) Profile Update Isolation & Interview Prep
  await navLink("My profile").click();
  const skillsField = page.getByRole("textbox", { name: "Skills (comma-separated)", exact: true });
  const currentSkills = await skillsField.inputValue();
  await skillsField.fill(`${currentSkills}, Rust`);
  await page.getByRole("button", { name: "Approve and save profile", exact: true }).click();
  const v2 = v1 + 1;
  await expect(page.locator("form.panel .pill", { hasText: `Approved version ${v2}` })).toBeVisible();

  await page.goto(importedJobUrl);
  await page.getByRole("button", { name: "Generate resume", exact: true }).click();
  await expect(page).toHaveURL(/\/resumes\/\d+$/);
  await expect(page.getByRole("textbox", { name: "Resume text", exact: true })).toHaveValue(/Rust/);

  await page.goto(`${applicationUrl}/resume`);
  await expect(page.locator(".resume-paper")).not.toContainText("Rust");

  await withExpectedStatus([503], async () => {
    await page.goto(`${applicationUrl}/hr`);
    await page.getByRole("button", { name: "Generate practice questions", exact: true }).click();
    const interviewOutcome = page.locator("details.disclosure").first().or(alertBox());
    await expect(interviewOutcome.first()).toBeVisible();
  });

  // h) Providers, Automation, Dark Mode & Mobile Drawer
  await navLink("Job providers").click();
  await expect(page.getByRole("heading", { name: "Greenhouse", exact: true })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Lever", exact: true })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Ashby", exact: true })).toBeVisible();
  await expect(page.getByRole("heading", { name: "LinkedIn", exact: true })).toBeVisible();

  await navLink("Automation center").click();
  await expect(page.getByRole("heading", { name: "Schedule controls", exact: true })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Schedule settings", exact: true })).toBeVisible();

  const initialTheme = await page.evaluate(() => document.documentElement.dataset.theme);
  const themeButton = page.getByRole("button", {
    name: initialTheme === "dark" ? "Use light mode" : "Use dark mode",
    exact: true,
  });
  await themeButton.click();
  if (initialTheme === "dark") {
    await page.getByRole("button", { name: "Use dark mode", exact: true }).click();
  }
  await expect.poll(() => page.evaluate(() => document.documentElement.dataset.theme)).toBe("dark");

  await page.setViewportSize({ width: 390, height: 844 });
  await expect(page.locator("aside.sidebar")).not.toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await page.getByRole("button", { name: "Open navigation", exact: true }).click();
  const mobileDrawer = page.locator("aside.sidebar.open");
  await expect(mobileDrawer).toBeVisible();
  await expect(mobileDrawer).toBeInViewport();
  await expect
    .poll(async () => (await mobileDrawer.boundingBox())?.x ?? -1)
    .toBeGreaterThanOrEqual(0);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await page.getByRole("button", { name: "Close navigation", exact: true }).click();
  await expect(page.locator("aside.sidebar")).not.toBeVisible();

  // i) Reload & Persistence
  await page.setViewportSize({ width: 1280, height: 800 });
  await expect(page.getByRole("button", { name: "Open navigation", exact: true })).not.toBeVisible();
  await expect(page.getByRole("button", { name: "Close navigation", exact: true })).not.toBeVisible();
  await page.reload();
  await expect(page.getByRole("heading", { name: "Automation center", exact: true })).toBeVisible();
  await expect.poll(() => page.evaluate(() => document.documentElement.dataset.theme)).toBe("dark");

  await navLink("My profile").click();
  await expect(page.locator("form.panel .pill", { hasText: `Approved version ${v2}` })).toBeVisible();
  await expect(page.getByRole("textbox", { name: "Skills (comma-separated)", exact: true })).toHaveValue(/Rust/);

  await navLink("Applied jobs").click();
  await expect(page.locator(".list").getByText(jobTitle)).toBeVisible();

  expect(runtimeErrors).toEqual([]);
});
