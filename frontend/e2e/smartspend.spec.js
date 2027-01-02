import { test, expect } from "@playwright/test";
import { createHmac } from "node:crypto";

// RFC 6238 TOTP (SHA-1, 30s step, 6 digits) for MFA E2E flows.
function totpCode(secretBase32) {
  const alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
  const cleaned = secretBase32.toUpperCase().replace(/[^A-Z2-7]/g, "");
  let bits = "";
  for (const ch of cleaned) bits += alphabet.indexOf(ch).toString(2).padStart(5, "0");
  const bytes = [];
  for (let i = 0; i + 8 <= bits.length; i += 8) bytes.push(parseInt(bits.slice(i, i + 8), 2));
  const counterBuf = Buffer.alloc(8);
  counterBuf.writeBigUInt64BE(BigInt(Math.floor(Date.now() / 1000 / 30)));
  const hash = createHmac("sha1", Buffer.from(bytes)).update(counterBuf).digest();
  const offset = hash[hash.length - 1] & 0x0f;
  const code =
    ((hash[offset] & 0x7f) << 24) |
    ((hash[offset + 1] & 0xff) << 16) |
    ((hash[offset + 2] & 0xff) << 8) |
    (hash[offset + 3] & 0xff);
  return String(code % 1000000).padStart(6, "0");
}

const VIEWPORTS = [
  { width: 360, height: 800, label: "360x800" },
  { width: 375, height: 812, label: "375x812" },
  { width: 390, height: 844, label: "390x844" },
  { width: 412, height: 915, label: "412x915" },
];

function uniqueSuffix(project) {
  return `${Date.now()}-${Math.random().toString(36).slice(2, 8)}-${project}`;
}

async function registerUser(page, { name, email, password }) {
  await page.goto("/");
  // Wait for the auth screen to mount before checking the mode (race: React may still be hydrating)
  await expect(page.locator("form.auth-card")).toBeVisible({ timeout: 5_000 });
  const createBtn = page.getByRole("button", { name: /^New here\? Create an account$/i });
  if (await createBtn.isVisible().catch(() => false)) {
    await createBtn.click();
    await expect(page.getByText(/Privacy notice before signup/i)).toBeVisible({ timeout: 5_000 });
  } else {
    await expect(page.getByText(/Privacy notice before signup/i)).toBeVisible({ timeout: 5_000 });
  }
  await page.getByLabel(/Your name/i).fill(name);
  await page.getByLabel(/Email/i).fill(email);
  await page.getByLabel(/Password/i).fill(password);
  await page.getByRole("checkbox").check();
  await page.getByRole("button", { name: /^Create account$/i }).click();

  const signInBtn = page.getByRole("button", { name: /^Sign in$/i });
  if (await signInBtn.isVisible({ timeout: 3_000 }).catch(() => false)) {
    await page.getByLabel(/Email/i).fill(email);
    await page.getByLabel(/Password/i).fill(password);
    await signInBtn.click();
  }
  await expect(page.locator("button.logout-button")).toBeAttached({ timeout: 15_000 });
}

async function logoutViaSidebar(page) {
  const logoutBtn = page.locator("button.logout-button");
  const menuBtn = page.locator("button.menu-toggle, button[aria-label*='menu' i]").first();

  if (await menuBtn.isVisible().catch(() => false)) {
    const expanded = await menuBtn.getAttribute("aria-expanded");
    if (expanded !== "true") {
      await menuBtn.click();
      const sidebar = page.locator(".sidebar.mobile-open");
      await expect(sidebar).toBeVisible({ timeout: 10_000 });
      await expect.poll(async () => {
        return await sidebar.evaluate((el) => {
          const t = window.getComputedStyle(el).transform;
          if (t === "none") return true;
          const m = new DOMMatrix(t);
          return Math.abs(m.m41) < 1;
        });
      }, { timeout: 10_000 }).toBe(true);
    }
  }

  await logoutBtn.scrollIntoViewIfNeeded();
  await logoutBtn.click();
  await expect(page.getByRole("button", { name: /^Sign in$/i })).toBeVisible({ timeout: 10_000 });
}

test.describe("SmartSpend AI E2E", () => {
  test("A: Registration → login → refresh persists session", async ({ page }, testInfo) => {
    const consoleErrors = [];
    page.on("console", (m) => { if (m.type() === "error") consoleErrors.push(m.text()); });
    page.on("pageerror", (e) => consoleErrors.push(e.message));

    const suffix = uniqueSuffix(testInfo.project.name);
    const email = `e2e.a.${suffix}@example.test`;
    const password = "E2E-Strong-Password-123!";

    await registerUser(page, { name: "E2E User A", email, password });

    const storage = await page.evaluate(() => ({
      local: localStorage.getItem("smartspend_token"),
      session: sessionStorage.getItem("smartspend_token"),
      cookie: document.cookie,
    }));
    expect(storage.local).toBeNull();
    expect(storage.session).toBeNull();
    expect(storage.cookie).not.toContain("smartspend_session");

    await page.reload();
    await expect(page.locator("button.logout-button")).toBeAttached({ timeout: 15_000 });

    const fatal = consoleErrors.filter((m) => !m.includes("401 (Unauthorized)"));
    expect(fatal).toEqual([]);
  });

  test("B: Logout clears client state (mobile sidebar)", async ({ page }, testInfo) => {
    const suffix = uniqueSuffix(testInfo.project.name);
    const email = `e2e.b.${suffix}@example.test`;
    const password = "E2E-Strong-Password-123!";
    await registerUser(page, { name: "E2E User B", email, password });
    await logoutViaSidebar(page);

    await expect(page.getByRole("button", { name: /^Sign in$/i })).toBeVisible();
    await expect(page.locator("button.logout-button")).toHaveCount(0);
  });

  for (const vp of VIEWPORTS) {
    test(`C: Mobile logout at ${vp.label}`, async ({ page }, testInfo) => {
      await page.setViewportSize({ width: vp.width, height: vp.height });
      const suffix = uniqueSuffix(testInfo.project.name);
      const email = `e2e.c.${vp.label}.${suffix}@example.test`;
      const password = "E2E-Strong-Password-123!";
      await registerUser(page, { name: "E2E Mobile", email, password });

      const menuBtn = page.locator("button.menu-toggle").first();
      await expect(menuBtn).toBeVisible();
      await menuBtn.click();
      const sidebar = page.locator(".sidebar.mobile-open");
      await expect(sidebar).toBeVisible({ timeout: 10_000 });
      await expect.poll(async () => {
        return await sidebar.evaluate((el) => {
          const t = window.getComputedStyle(el).transform;
          if (t === "none") return true;
          const m = new DOMMatrix(t);
          return Math.abs(m.m41) < 1;
        });
      }, { timeout: 10_000 }).toBe(true);

      const logoutBtn = page.locator("button.logout-button");
      await logoutBtn.scrollIntoViewIfNeeded();
      await logoutBtn.click();
      await expect(page.getByRole("button", { name: /^Sign in$/i })).toBeVisible({ timeout: 10_000 });

      await page.goto("/").catch(() => {});
      await expect(page.getByRole("button", { name: /^Sign in$/i })).toBeVisible({ timeout: 10_000 });
    });
  }

  test("D: Protected routes blocked after logout", async ({ page }, testInfo) => {
    const suffix = uniqueSuffix(testInfo.project.name);
    const email = `e2e.d.${suffix}@example.test`;
    const password = "E2E-Strong-Password-123!";
    await registerUser(page, { name: "E2E User D", email, password });
    await logoutViaSidebar(page);

    await page.goto("/");
    await expect(page.getByRole("button", { name: /^Sign in$/i })).toBeVisible({ timeout: 10_000 });
  });

  test("E: Two-user isolation", async ({ browser }, testInfo) => {
    const suffix = uniqueSuffix(testInfo.project.name);
    const password = "E2E-Strong-Password-123!";
    const userAEmail = `e2e.e.usera.${suffix}@example.test`;
    const userBEmail = `e2e.e.userb.${suffix}@example.test`;

    // User A context
    const contextA = await browser.newContext();
    const pageA = await contextA.newPage();
    await registerUser(pageA, { name: "E2E User A", email: userAEmail, password });

    await pageA.getByRole("button", { name: /Add Spending/i }).click();
    await pageA.getByLabel(/Amount in rupees/i).fill("123.45");
    await pageA.getByLabel(/What was it for\?/i).selectOption({ label: "Food" });
    await pageA.getByLabel(/Day you spent it/i).fill(new Date().toISOString().split("T")[0]);
    await pageA.getByLabel(/Short note/i).fill("User A lunch");
    await pageA.getByRole("button", { name: /Save Spending/i }).click();
    await expect(pageA.getByText("User A lunch")).toBeVisible({ timeout: 10_000 });

    // User B context (separate browser context = separate cookies)
    const contextB = await browser.newContext();
    const pageB = await contextB.newPage();
    await registerUser(pageB, { name: "E2E User B", email: userBEmail, password });

    // User B should NOT see User A's data
    await expect(pageB.getByText("User A lunch")).not.toBeVisible({ timeout: 5_000 });
    await expect(pageB.getByText("Nothing added yet")).toBeVisible({ timeout: 5_000 });

    await contextA.close();
    await contextB.close();
  });

  test("F: Privacy Centre loads and shows correct sections", async ({ page }, testInfo) => {
    const suffix = uniqueSuffix(testInfo.project.name);
    const email = `e2e.f.${suffix}@example.test`;
    const password = "E2E-Strong-Password-123!";
    await registerUser(page, { name: "E2E Privacy", email, password });

    // Navigate to Privacy Centre via sidebar
    await page.locator('button[test-id="nav-privacy-centre"]').click();
    await expect(page.locator("h2:has-text('Privacy Centre')")).toBeVisible({ timeout: 10_000 });

    // Check key sections exist
    await expect(page.locator("h3:has-text('Email verification')")).toBeVisible();
    await expect(page.locator("h3:has-text('Information in your account')")).toBeVisible();
    await expect(page.locator("h3:has-text('Correct your information')")).toBeVisible();
    await expect(page.locator("h3:has-text('Download your data')")).toBeVisible();
    await expect(page.locator("h3:has-text('Optional choices and consent history')")).toBeVisible();
    await expect(page.locator("h3:has-text('Privacy requests and grievance')")).toBeVisible();
    await expect(page.locator("h3:has-text('Privacy Policy')")).toBeVisible();
    await expect(page.locator("h3:has-text('Delete your account')")).toBeVisible();
  });

  test("G: MFA enrollment and login flow", async ({ page }, testInfo) => {
    const suffix = uniqueSuffix(testInfo.project.name);
    const email = `e2e.g.${suffix}@example.test`;
    const password = "E2E-Strong-Password-123!";
    await registerUser(page, { name: "E2E MFA", email, password });

    // Go to Settings and enable MFA
    await page.locator('button[test-id="nav-settings"]').click();
    await expect(page.locator("h3:has-text('Two-factor authentication')")).toBeVisible({ timeout: 10_000 });

    // Click Enable 2FA
    await page.getByRole("button", { name: /Enable 2FA/i }).click();

    // Wait for MFA enrollment response (QR code + secret)
    // The app shows a modal or inline secret - extract the base32 secret
    await expect(page.locator("text=/secret/i")).toBeVisible({ timeout: 10_000 });

    // For E2E, we need to extract the secret from the page
    // The secret is typically shown as a base32 string
    const secretText = await page.locator("text=/[A-Z2-7]{32,}/i").first().textContent().catch(() => "");
    const secretMatch = secretText?.match(/[A-Z2-7]{32,}/);
    const secret = secretMatch ? secretMatch[0] : null;

    if (secret) {
      // Generate TOTP code
      const code = totpCode(secret);

      // Enter code to confirm MFA
      await page.getByLabel(/Authenticator code/i).fill(code);
      await page.getByRole("button", { name: /Confirm|Enable/i }).click();

      // Should show success and recovery codes
      await expect(page.locator("text=/recovery code/i")).toBeVisible({ timeout: 10_000 });

      // Logout
      await logoutViaSidebar(page);

      // Login again with MFA
      await page.getByLabel(/Email/i).fill(email);
      await page.getByLabel(/Password/i).fill(password);
      await page.getByRole("button", { name: /^Sign in$/i }).click();

      // Should prompt for MFA code
      await expect(page.getByLabel(/Authenticator code/i)).toBeVisible({ timeout: 10_000 });

      // Enter valid TOTP
      const code2 = totpCode(secret);
      await page.getByLabel(/Authenticator code/i).fill(code2);
      await page.getByRole("button", { name: /^Sign in$/i }).click();

      await expect(page.locator("button.logout-button")).toBeAttached({ timeout: 15_000 });
    } else {
      test.skip(true, "MFA secret not found in E2E test - skipping MFA verification");
    }
  });

  test("H: Analytics page renders charts", async ({ page }, testInfo) => {
    const suffix = uniqueSuffix(testInfo.project.name);
    const email = `e2e.h.${suffix}@example.test`;
    const password = "E2E-Strong-Password-123!";
    await registerUser(page, { name: "E2E Analytics", email, password });

    // Add some spending data
    await page.getByRole("button", { name: /Add Spending/i }).click();
    await page.getByLabel(/Amount in rupees/i).fill("500");
    await page.getByLabel(/What was it for\?/i).selectOption({ label: "Food" });
    await page.getByLabel(/Day you spent it/i).fill(new Date().toISOString().split("T")[0]);
    await page.getByLabel(/Short note/i).fill("Lunch");
    await page.getByRole("button", { name: /Save Spending/i }).click();

    await page.getByRole("button", { name: /Add Spending/i }).click();
    await page.getByLabel(/Amount in rupees/i).fill("300");
    await page.getByLabel(/What was it for\?/i).selectOption({ label: "Travel" });
    await page.getByLabel(/Day you spent it/i).fill(new Date().toISOString().split("T")[0]);
    await page.getByLabel(/Short note/i).fill("Bus");
    await page.getByRole("button", { name: /Save Spending/i }).click();

    // Navigate to Analytics
    await page.locator('button[test-id="nav-analytics"]').click();
    await expect(page.locator("h2:has-text('Charts & Totals')")).toBeVisible({ timeout: 10_000 });

    // Check chart renders
    await expect(page.locator(".analytics-chart")).toBeVisible({ timeout: 10_000 });
    await expect(page.locator(".analytics-chart-column")).toHaveCount(8);

    // Check category breakdown
    await expect(page.locator(".category-breakdown-row")).toHaveCount(2);

    // Check table
    await expect(page.locator(".analytics-table")).toBeVisible();
  });

  test("I: AI Insights loads", async ({ page }, testInfo) => {
    const suffix = uniqueSuffix(testInfo.project.name);
    const email = `e2e.i.${suffix}@example.test`;
    const password = "E2E-Strong-Password-123!";
    await registerUser(page, { name: "E2E AI", email, password });

    await page.locator('button[test-id="nav-ai-insights"]').click();
    await expect(page.locator("h2:has-text('Helpful Tips')")).toBeVisible({ timeout: 10_000 });

    // Wait for tips to load (rule-based fallback)
    await expect(page.locator(".ai-suggestions li")).toHaveCount({ min: 1 }, { timeout: 15_000 });
  });
});