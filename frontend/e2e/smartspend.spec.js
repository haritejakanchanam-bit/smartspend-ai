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
    await registerUser(page, { name: "E2E D", email, password });
    await logoutViaSidebar(page);

    await page.reload();
    await expect(page.getByRole("button", { name: /^Sign in$/i })).toBeVisible({ timeout: 10_000 });
    await expect(page.locator("button.logout-button")).toHaveCount(0);

    // Navigate directly to dashboard to verify protected route blocking
    await page.goto("/dashboard").catch(() => {});
    await page.waitForURL(/\/(login)?$/, { timeout: 10_000 }).catch(() => {});
    await expect(page.getByRole("button", { name: /^Sign in$/i })).toBeVisible({ timeout: 10_000 });
  });

  test("E: Re-login after logout works", async ({ page }, testInfo) => {
    const suffix = uniqueSuffix(testInfo.project.name);
    const email = `e2e.e.${suffix}@example.test`;
    const password = "E2E-Strong-Password-123!";
    await registerUser(page, { name: "E2E E", email, password });
    await logoutViaSidebar(page);

    // Wait for auth screen to be ready before attempting re-login
    await expect(page.locator("form.auth-card")).toBeVisible({ timeout: 5_000 });
    await page.getByLabel(/Email/i).fill(email);
    await page.getByLabel(/Password/i).fill(password);
    await page.getByRole("button", { name: /^Sign in$/i }).click();
    await expect(page.locator("button.logout-button")).toBeAttached({ timeout: 15_000 });
  });

  test("F: User isolation - logout one user, another unaffected", async ({ browser }, testInfo) => {
    const suffix = uniqueSuffix(testInfo.project.name);
    const password = "E2E-Strong-Password-123!";
    const emailA = `e2e.f.a.${suffix}@example.test`;
    const emailB = `e2e.f.b.${suffix}@example.test`;

    const ctxA = await browser.newContext();
    const pageA = await ctxA.newPage();
    await registerUser(pageA, { name: "User A", email: emailA, password });

    const ctxB = await browser.newContext();
    const pageB = await ctxB.newPage();
    await registerUser(pageB, { name: "User B", email: emailB, password });

    await logoutViaSidebar(pageA);
    await expect(pageA.getByRole("button", { name: /^Sign in$/i })).toBeVisible();

    await expect(pageB.locator("button.logout-button")).toBeAttached({ timeout: 10_000 });
    await expect(pageB.getByText(emailA)).toHaveCount(0);

    await ctxA.close();
    await ctxB.close();
  });

  test("G: Desktop logout (no mobile drawer)", async ({ page }, testInfo) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    const suffix = uniqueSuffix(testInfo.project.name);
    const email = `e2e.g.${suffix}@example.test`;
    const password = "E2E-Strong-Password-123!";
    await registerUser(page, { name: "E2E Desktop", email, password });

    const logoutBtn = page.locator("button.logout-button");
    await expect(logoutBtn).toBeVisible();
    await logoutBtn.click();
    await expect(page.getByRole("button", { name: /^Sign in$/i })).toBeVisible({ timeout: 10_000 });
  });

  test("H: Desktop navigation between pages", async ({ page }, testInfo) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    const suffix = uniqueSuffix(testInfo.project.name);
    const email = `e2e.h.${suffix}@example.test`;
    const password = "E2E-Strong-Password-123!";
    await registerUser(page, { name: "E2E Nav", email, password });

    for (const nav of ["My Spending", "Charts & Totals", "Settings"]) {
      const link = page.getByRole("button", { name: new RegExp(nav, "i") }).first();
      if (await link.isVisible().catch(() => false)) {
        await link.click();
        await page.waitForTimeout(300);
      }
    }
    await expect(page.locator("button.logout-button")).toBeAttached();
  });

  test("Financial workflow: create, edit, persist, delete, calculate, and isolate expenses", async ({ page, browser }, testInfo) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    const suffix = uniqueSuffix(testInfo.project.name);
    const email = `e2e.financial.${suffix}@example.test`;
    const password = "E2E-Strong-Password-123!";
    const initialNote = `Audit lunch ${suffix}`;
    const updatedNote = `Audit groceries ${suffix}`;

    await registerUser(page, { name: "E2E Finance Owner", email, password });
    await expect(page.locator(".main-content h1")).toContainText("Dashboard");
    await page.getByRole("button", { name: /My Spending/i }).first().click();
    await expect(page.locator(".summary-strip")).toContainText("₹0");

    await page.locator(".page-heading").getByRole("button", { name: /Add Spending/i }).click();
    await page.getByLabel("Amount in rupees").fill("123.45");
    await page.getByLabel("What was it for?").selectOption({ label: "Food" });
    await page.getByLabel("Short note").fill(initialNote);
    await page.getByRole("button", { name: "Save Spending" }).click();

    let expenseRow = page.locator(".expense-row").filter({ hasText: initialNote });
    await expect(expenseRow).toBeVisible();
    await expect(expenseRow).toContainText("₹123.45");
    await expect(page.locator(".summary-strip")).toContainText("₹123.45");

    const otherContext = await browser.newContext();
    const otherPage = await otherContext.newPage();
    // Isolation check does not need the mobile viewport: at mobile widths
    // the sidebar (and its "My Spending" nav button) is off-canvas until
    // the drawer is opened, which is covered by the dedicated mobile tests.
    await otherPage.setViewportSize({ width: 1280, height: 800 });
    await registerUser(otherPage, {
      name: "E2E Finance Other",
      email: `e2e.financial.other.${suffix}@example.test`,
      password,
    });
    await otherPage.getByRole("button", { name: /My Spending/i }).first().click();
    await expect(otherPage.locator(".expense-row")).toHaveCount(0);
    await expect(otherPage.locator(".summary-strip")).toContainText("₹0");
    await otherContext.close();

    await expenseRow.getByTitle("Edit").click();
    await page.getByLabel("Amount in rupees").fill("147.85");
    await page.getByLabel("Short note").fill(updatedNote);
    await page.getByRole("button", { name: "Save Change" }).click();
    expenseRow = page.locator(".expense-row").filter({ hasText: updatedNote });
    await expect(expenseRow).toBeVisible();
    await expect(expenseRow).toContainText("₹147.85");
    await expect(page.locator(".summary-strip")).toContainText("₹147.85");

    await page.reload();
    await page.getByRole("button", { name: /My Spending/i }).first().click();
    expenseRow = page.locator(".expense-row").filter({ hasText: updatedNote });
    await expect(expenseRow).toBeVisible();
    await expect(page.locator(".summary-strip")).toContainText("₹147.85");

    page.once("dialog", (dialog) => dialog.accept());
    await expenseRow.getByTitle("Delete").click();
    await expect(page.locator(".expense-row")).toHaveCount(0);
    await expect(page.locator(".summary-strip")).toContainText("₹0");
  });

  test("I: Repeated logout clicks / drawer open-close", async ({ page }, testInfo) => {
    const suffix = uniqueSuffix(testInfo.project.name);
    const email = `e2e.i.${suffix}@example.test`;
    const password = "E2E-Strong-Password-123!";
    await registerUser(page, { name: "E2E Repeat", email, password });

    const menuBtn = page.locator("button.menu-toggle").first();
    const logoutBtn = page.locator("button.logout-button");

    // Drawer open-close cycle on mobile, then logout
    if (await menuBtn.isVisible().catch(() => false)) {
      const expanded = await menuBtn.getAttribute("aria-expanded");
      if (expanded !== "true") {
        await menuBtn.click();
        const sidebar = page.locator(".sidebar.mobile-open");
        await expect(sidebar).toBeVisible({ timeout: 10_000 });
        // Close drawer again (force: sidebar overlay intercepts normal click)
        await menuBtn.click({ force: true });
        await expect(menuBtn).toHaveAttribute("aria-expanded", "false", { timeout: 5_000 });
      }
      // Re-open drawer to access logout
      const expanded2 = await menuBtn.getAttribute("aria-expanded");
      if (expanded2 !== "true") {
        await menuBtn.click();
        const sidebar = page.locator(".sidebar.mobile-open");
        await expect(sidebar).toBeVisible({ timeout: 10_000 });
      }
    }

    await logoutBtn.scrollIntoViewIfNeeded();
    await logoutBtn.click();
    await expect(page.getByRole("button", { name: /^Sign in$/i })).toBeVisible({ timeout: 10_000 });
  });

  test("J: Logout network failure handling", async ({ page, context }, testInfo) => {
    const suffix = uniqueSuffix(testInfo.project.name);
    const email = `e2e.j.${suffix}@example.test`;
    const password = "E2E-Strong-Password-123!";
    await registerUser(page, { name: "E2E NetFail", email, password });

    await context.route("**/auth/logout", (route) => route.abort());
    const logoutBtn = page.locator("button.logout-button");
    const menuBtn = page.locator("button.menu-toggle").first();
    if (await menuBtn.isVisible().catch(() => false)) {
      const expanded = await menuBtn.getAttribute("aria-expanded");
      if (expanded !== "true") await menuBtn.click();
    }
    await logoutBtn.scrollIntoViewIfNeeded();
    await logoutBtn.click().catch(() => {});

    await expect(page.getByRole("button", { name: /^Sign in$/i })).toBeVisible({ timeout: 10_000 });
    await context.unroute("**/auth/logout");
  });

  test("K: Logout server error handling", async ({ page, context }, testInfo) => {
    const suffix = uniqueSuffix(testInfo.project.name);
    const email = `e2e.k.${suffix}@example.test`;
    const password = "E2E-Strong-Password-123!";
    await registerUser(page, { name: "E2E SrvErr", email, password });

    await context.route("**/auth/logout", (route) =>
      route.fulfill({ status: 500, body: JSON.stringify({ detail: "boom" }) })
    );
    const logoutBtn = page.locator("button.logout-button");
    const menuBtn = page.locator("button.menu-toggle").first();
    if (await menuBtn.isVisible().catch(() => false)) {
      const expanded = await menuBtn.getAttribute("aria-expanded");
      if (expanded !== "true") await menuBtn.click();
    }
    await logoutBtn.scrollIntoViewIfNeeded();
    await logoutBtn.click().catch(() => {});

    await expect(page.getByRole("button", { name: /^Sign in$/i })).toBeVisible({ timeout: 10_000 });
    await context.unroute("**/auth/logout");
  });

  test("L: Privacy Centre inventory, consent, profile, export and request", async ({ page }, testInfo) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    const suffix = uniqueSuffix(testInfo.project.name);
    const email = `e2e.privacy.${suffix}@example.test`;
    const password = "E2E-Strong-Password-123!";
    await registerUser(page, { name: "E2E Privacy Owner", email, password });

    await page.getByTestId("nav-privacy-centre").click();
    await expect(page.getByRole("heading", { name: "Privacy Centre", level: 2 })).toBeVisible({ timeout: 10_000 });
    await expect(page.locator(".privacy-profile").getByText(email)).toBeVisible({ timeout: 10_000 });
    await expect(page.getByText(/Information in your account/i)).toBeVisible();

    const analyticsToggle = page.getByLabel(/Allow optional product analytics/i);
    // Controlled checkbox: state updates only after the PUT + reload
    // round-trip, so click and await the confirmation notice instead
    // of expecting an instant checked state.
    await analyticsToggle.click();
    await expect(page.getByText(/analytics choice was recorded/i)).toBeVisible({ timeout: 10_000 });

    await page.reload();
    await page.getByTestId("nav-privacy-centre").click();
    await expect(page.getByLabel(/Allow optional product analytics/i)).toBeChecked({ timeout: 10_000 });

    await page.getByLabel(/Monthly income setting/i).fill("75000");
    await page.getByRole("button", { name: /^Save changes$/i }).click();
    await expect(page.getByText(/profile details were updated/i)).toBeVisible({ timeout: 10_000 });

    const downloadPromise = page.waitForEvent("download");
    await page.getByRole("button", { name: /Download JSON/i }).click();
    const download = await downloadPromise;
    expect(download.suggestedFilename()).toBe("smartspend-personal-data.json");

    await page.getByLabel(/Details/i).fill(`Correction request from E2E ${suffix} please review`);
    await page.getByRole("button", { name: /Submit privacy request/i }).click();
    await expect(page.getByText(/was recorded with status/i)).toBeVisible({ timeout: 10_000 });
  });

  test("M: Privacy Centre account deletion removes access", async ({ page }, testInfo) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    const suffix = uniqueSuffix(testInfo.project.name);
    const email = `e2e.delete.${suffix}@example.test`;
    const password = "E2E-Strong-Password-123!";
    await registerUser(page, { name: "E2E Delete Owner", email, password });

    await page.getByTestId("nav-privacy-centre").click();
    await page.getByRole("button", { name: /Delete my account/i }).click();
    await page.getByLabel(/Current password/i).fill(password);
    await page.getByLabel(/I understand this permanently deletes/).check();
    await page.getByRole("button", { name: /Confirm permanent deletion/i }).click();
    await expect(page.getByRole("button", { name: /^Sign in$/i })).toBeVisible({ timeout: 15_000 });

    await page.getByLabel(/Email/i).fill(email);
    await page.getByLabel(/Password/i).fill(password);
    await page.getByRole("button", { name: /^Sign in$/i }).click();
    await expect(page.getByText(/Invalid email or password/i)).toBeVisible({ timeout: 10_000 });
    await expect(page.locator("button.logout-button")).toHaveCount(0);
  });

  test("N: MFA enroll, login challenge and disable", async ({ page }, testInfo) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    const suffix = uniqueSuffix(testInfo.project.name);
    const email = `e2e.mfa.${suffix}@example.test`;
    const password = "E2E-Strong-Password-123!";
    await registerUser(page, { name: "E2E MFA Owner", email, password });

    await page.getByTestId("nav-settings").click();
    await page.getByRole("button", { name: /Set up two-factor authentication/i }).click();
    const secret = (await page.getByTestId("mfa-secret").innerText({ timeout: 10_000 })).trim();
    expect(secret.replace(/[^A-Z2-7]/gi, "").length).toBeGreaterThanOrEqual(16);
    await page.getByLabel(/Authenticator code/i).fill(totpCode(secret));
    await page.getByRole("button", { name: /^Confirm code$/i }).click();
    await expect(page.getByTestId("mfa-recovery-codes").locator("li")).toHaveCount(8, { timeout: 10_000 });

    await logoutViaSidebar(page);
    await page.getByLabel(/Email/i).fill(email);
    await page.getByLabel(/Password/i).fill(password);
    await page.getByRole("button", { name: /^Sign in$/i }).click();
    await expect(page.getByLabel(/Authenticator code/i)).toBeVisible({ timeout: 10_000 });
    const loginCode = totpCode(secret);
    await page.getByLabel(/Authenticator code/i).fill(loginCode);
    await page.getByRole("button", { name: /^Sign in$/i }).click();
    await expect(page.locator("button.logout-button")).toBeAttached({ timeout: 15_000 });

    await page.getByTestId("nav-settings").click();
    await page.getByLabel(/Current password/i).fill(password);
    // Replay protection: disable needs a code from the next 30s step.
    await page.waitForTimeout(30_000 - (Date.now() % 30_000) + 250);
    await page.getByLabel(/Authenticator or recovery code/i).fill(totpCode(secret));
    await page.getByRole("button", { name: /Disable two-factor authentication/i }).click();
    await expect(page.getByRole("button", { name: /^Sign in$/i })).toBeVisible({ timeout: 15_000 });

    await page.getByLabel(/Email/i).fill(email);
    await page.getByLabel(/Password/i).fill(password);
    await page.getByRole("button", { name: /^Sign in$/i }).click();
    await expect(page.locator("button.logout-button")).toBeAttached({ timeout: 15_000 });
  });

  test("O: Category rename and deactivate/reactivate from Settings", async ({ page }, testInfo) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    const suffix = uniqueSuffix(testInfo.project.name);
    const email = `e2e.cat.${suffix}@example.test`;
    const password = "E2E-Strong-Password-123!";
    const originalName = `Pets ${suffix}`;
    const renamedName = `Pets Daily ${suffix}`;
    await registerUser(page, { name: "E2E Category Owner", email, password });

    await page.getByRole("button", { name: /My Spending/i }).first().click();
    await page.getByRole("button", { name: /^Add group$/i }).first().click();
    await page.getByLabel(/Group name/i).fill(originalName);
    await page.locator("form.modal-form").getByRole("button", { name: /^Add group$/i }).click();
    await expect(page.locator(".category-tile", { hasText: originalName })).toBeVisible({ timeout: 10_000 });

    await page.getByTestId("nav-settings").click();
    await expect(page.locator(`button[aria-label="Edit Food"]`)).toHaveCount(0);
    await page.locator(`button[aria-label="Edit ${originalName}"]`).click();
    await page.getByLabel(/Group name/i).fill(renamedName);
    await page.getByRole("button", { name: /^Save changes$/i }).click();
    await expect(page.getByText(renamedName)).toBeVisible({ timeout: 10_000 });

    await page.locator(`button[aria-label="Deactivate ${renamedName}"]`).click();
    await page.getByTestId("nav-expenses").click();
    await expect(page.locator(".category-tile", { hasText: renamedName })).toHaveCount(0);

    await page.getByTestId("nav-settings").click();
    await page.locator(`button[aria-label="Activate ${renamedName}"]`).click();
    await page.getByTestId("nav-expenses").click();
    await expect(page.locator(".category-tile", { hasText: renamedName })).toBeVisible({ timeout: 10_000 });
  });

  test("Q: Analytics empty state and budget overspend indicator", async ({ page }, testInfo) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    const suffix = uniqueSuffix(testInfo.project.name);
    const email = `e2e.budget.${suffix}@example.test`;
    const password = "E2E-Strong-Password-123!";
    await registerUser(page, { name: "E2E Budget Owner", email, password });

    await page.getByTestId("nav-analytics").click();
    await expect(page.getByText(/Nothing added yet/i)).toBeVisible({ timeout: 10_000 });

    await page.getByTestId("nav-budget").click();
    await page.getByRole("button", { name: /Choose a Spending Limit/i }).click();
    await page.getByLabel(/Spending limit in rupees/i).fill("10");
    await page.getByRole("button", { name: /^Save Limit$/i }).click();
    await expect(page.getByLabel(/Spending limit in rupees/i)).toHaveCount(0, { timeout: 10_000 });

    await page.getByRole("button", { name: /My Spending/i }).first().click();
    await page.locator(".page-heading").getByRole("button", { name: /Add Spending/i }).click();
    await page.getByLabel("Amount in rupees").fill("25");
    await page.getByLabel("Short note").fill(`Overspend lunch ${suffix}`);
    await page.getByRole("button", { name: "Save Spending" }).click();
    await expect(page.locator(".expense-row", { hasText: `Overspend lunch ${suffix}` })).toBeVisible({ timeout: 10_000 });

    await page.getByTestId("nav-budget").click();
    await expect(page.getByText(/Limit reached/i)).toBeVisible({ timeout: 10_000 });
    // Displayed percent is capped at 100 by design; "Limit reached" is the overspend signal.
    await expect(page.locator(".budget-circle-inner").getByText(/100%/)).toBeVisible({ timeout: 10_000 });
  });

  test("R: Invalid amount, wrong password and duplicate registration handling", async ({ page }, testInfo) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    const suffix = uniqueSuffix(testInfo.project.name);
    const email = `e2e.invalid.${suffix}@example.test`;
    const password = "E2E-Strong-Password-123!";
    await registerUser(page, { name: "E2E Invalid Owner", email, password });

    await page.getByRole("button", { name: /My Spending/i }).first().click();
    await page.locator(".page-heading").getByRole("button", { name: /Add Spending/i }).click();
    // Empty amount reaches the app's own validation message; "0" is
    // stopped by native number-input validation (min) before submit,
    // so assert no transaction is created rather than the custom text.
    await page.getByLabel("Amount in rupees").fill("");
    await page.getByLabel("Short note").fill(`Bad amount ${suffix}`);
    await page.getByRole("button", { name: "Save Spending" }).click();
    await expect(page.getByText(/amount above zero/i)).toBeVisible({ timeout: 10_000 });
    await page.getByLabel("Amount in rupees").fill("0");
    await page.getByRole("button", { name: "Save Spending" }).click();
    await expect(page.locator(".expense-row", { hasText: `Bad amount ${suffix}` })).toHaveCount(0);
    await expect(page.getByLabel("Amount in rupees")).toBeVisible();
    await page.getByLabel("Amount in rupees").fill("12.34");
    await page.getByRole("button", { name: "Save Spending" }).click();
    await expect(page.locator(".expense-row", { hasText: `Bad amount ${suffix}` })).toBeVisible({ timeout: 10_000 });

    await logoutViaSidebar(page);
    await page.getByLabel(/Email/i).fill(email);
    await page.getByLabel(/Password/i).fill("Wrong-Password-123!");
    await page.getByRole("button", { name: /^Sign in$/i }).click();
    await expect(page.getByText(/Invalid email or password/i)).toBeVisible({ timeout: 10_000 });

    await page.getByRole("button", { name: /^New here\? Create an account$/i }).click();
    await page.getByLabel(/Your name/i).fill("E2E Duplicate");
    await page.getByLabel(/Email/i).fill(email);
    await page.getByLabel(/Password/i).fill("Another-Strong-123!");
    await page.getByRole("checkbox").check();
    await page.getByRole("button", { name: /^Create account$/i }).click();
    await expect(page.locator("form.auth-card")).toBeVisible({ timeout: 10_000 });
    await expect(page.getByText(/Invalid email or password/i)).toBeVisible({ timeout: 10_000 });
  });
});