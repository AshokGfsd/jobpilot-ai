import { expect, test } from "@playwright/test";

test("workspace routes stay usable and visually consistent in light and dark on desktop and mobile", async ({ page }, testInfo) => {
  test.setTimeout(240_000);
  const password = process.env.E2E_PASSWORD;
  if (!password) throw new Error("E2E_PASSWORD is required");
  await page.goto("/");
  await page.getByLabel("Workspace password").fill(password);
  await page.getByRole("button", {name:"Sign in", exact:true}).click();
  await expect(page.locator("main#main")).toBeVisible();
  const routes = ["/", "/profile", "/memory", "/jobs", "/recommended", "/queue", "/applications",
                  "/resumes", "/interviews", "/mock", "/gaps", "/providers", "/automation",
                  "/activity", "/notifications", "/settings", "/jobs/import"];
  const errors:string[] = [];
  page.on("pageerror", error => errors.push(error.message));
  for (const theme of ["light","dark"]) {
    await page.evaluate(value => localStorage.setItem("jobpilot-theme", value), theme);
    for (const width of [1280,390]) {
      await page.setViewportSize({width,height:844});
      for (const route of routes) {
        await page.goto(route);
        await expect(page.locator("main#main")).toBeVisible();
        await expect(page.locator("main#main .loading")).toHaveCount(0);
        await expect.poll(() => page.evaluate(() => document.documentElement.dataset.theme)).toBe(theme);
        const layout = await page.evaluate(() => ({
          overflow: document.documentElement.scrollWidth > innerWidth + 1,
          inconsistent: Array.from(document.querySelectorAll<HTMLElement>("main#main .button"))
            .filter(el=>el.getClientRects().length && getComputedStyle(el).visibility!=="hidden")
            .map(el=>({ radius:getComputedStyle(el).borderTopLeftRadius,height:el.getBoundingClientRect().height }))
            .filter(b=>b.radius!=="8px" || b.height < 35)
        }));
        expect(layout.overflow, route+" "+theme+" "+width).toBe(false);
        expect(layout.inconsistent, route+" "+theme+" "+width).toEqual([]);
        await page.screenshot({path:testInfo.outputPath("ui-"+theme+"-"+width+"-"+(route.slice(1).replaceAll("/","-")||"overview")+".png")});
      }
    }
  }
  expect(errors).toEqual([]);
});
