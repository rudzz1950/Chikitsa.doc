import { test, expect } from "@playwright/test";

test("a failed registration cannot open a sample profile", async ({ page }) => {
  await page.route("**/v1/register", route => route.fulfill({ status: 503 }));
  await page.goto("/login");
  await page.locator("form input").first().fill("Synthetic account");
  await page.locator("form input").nth(1).fill("+12025550123");
  await page.locator("button[type=submit]").click();
  await expect(page.locator("form [role=alert]")).toContainText("Registration unavailable");
  await expect(page).toHaveURL(/login$/);
});

test("failed brief stays scoped to the authenticated API", async ({ page }) => {
  const requests: string[] = [];
  await page.route("**/v1/**", async route => {
    const url = route.request().url();
    requests.push(url);
    if (url.endsWith("/register")) return route.fulfill({ json: { patient_id: "fixture-one", access_token: "fixture-token" } });
    if (url.includes("/timeline")) return route.fulfill({ json: [] });
    if (url.endsWith("/ips")) return route.fulfill({ json: { ips_markdown: "Fixture summary" } });
    return route.fulfill({ status: 403 });
  });
  await page.goto("/login");
  await page.locator("form input").first().fill("Synthetic account");
  await page.locator("form input").nth(1).fill("+12025550123");
  await page.locator("button[type=submit]").click();
  await expect(page.getByText("Fixture summary")).toBeVisible();
  await page.locator('a[href="/assistant"]').first().click();
  const input = page.getByPlaceholder("Ask about your clinical history...");
  await input.fill("Show history");
  await input.press("Enter");
  await expect(page.getByText(/brief unavailable/i)).toBeVisible();
  expect(requests.some(url => url.endsWith("/fixture-one/briefs"))).toBeTruthy();
  expect(requests.some(url => url.includes("demo-session") || url.includes("PAT-IN-001"))).toBeFalsy();
});

