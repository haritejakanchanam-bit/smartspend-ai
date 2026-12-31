import { test, expect } from "@playwright/test";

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
});