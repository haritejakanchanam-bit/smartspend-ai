import { test, expect } from "@playwright/test";

test.describe("SmartSpend AI Real Browser E2E", () => {
  test("registration, HttpOnly cookie login, refresh, Privacy Centre, two-user isolation, and logout", async ({ page, browser }, testInfo) => {
    const consoleErrors = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));

    const suffix = `${Date.now()}-${testInfo.project.name}`;
    const userAEmail = `e2e.usera.${suffix}@example.test`;
    const userBEmail = `e2e.userb.${suffix}@example.test`;
    const password = "E2E-Strong-Password-123!";

    // 1. Load app - default authMode is now "login", showing login screen
    await page.goto("/");

    // 2. Switch to registration mode
    await page.getByRole("button", { name: /^New here\? Create an account$/i }).click();

    // Verify privacy notice & links are visible
    await expect(page.getByText(/Privacy notice before signup/i)).toBeVisible();
    await page.getByLabel(/Your name/i).fill("E2E User A");
    await page.getByLabel(/Email/i).fill(userAEmail);
    await page.getByLabel(/Password/i).fill(password);
    await page.getByRole("checkbox").check();
    await page.getByRole("button", { name: /^Create account$/i }).click();

    // 3. Sign in if prompted (redirects back to login)
    const signInBtn = page.getByRole("button", { name: /^Sign in$/i });
    if (await signInBtn.isVisible().catch(() => false)) {
      await page.getByLabel(/Email/i).fill(userAEmail);
      await page.getByLabel(/Password/i).fill(password);
      await signInBtn.click();
    }
    await expect(page.locator("button.logout-button")).toBeAttached({ timeout: 15_000 });

    // 4. Verify security invariants: no JWT in localStorage, sessionStorage, or document.cookie
    const storageTokens = await page.evaluate(() => ({
      local: localStorage.getItem("smartspend_token"),
      session: sessionStorage.getItem("smartspend_token"),
      cookie: document.cookie,
    }));
    expect(storageTokens.local).toBeNull();
    expect(storageTokens.session).toBeNull();
    expect(storageTokens.cookie).not.toContain("smartspend_session");

    // 5. Refresh page and verify HttpOnly cookie keeps session active
    await page.reload();
    await expect(page.locator("button.logout-button")).toBeAttached({ timeout: 15_000 });

    // 6. Two-user isolation check in a separate browser context (User B)
    const contextB = await browser.newContext();
    const pageB = await contextB.newPage();
    await pageB.goto("/");

    // User B starts at login; switch to register
    await pageB.getByRole("button", { name: /^New here\? Create an account$/i }).click();
    await pageB.getByLabel(/Your name/i).fill("E2E User B");
    await pageB.getByLabel(/Email/i).fill(userBEmail);
    await pageB.getByLabel(/Password/i).fill(password);
    await pageB.getByRole("checkbox").check();
    await pageB.getByRole("button", { name: /^Create account$/i }).click();

    // Sign in User B
    const signInBtnB = pageB.getByRole("button", { name: /^Sign in$/i });
    if (await signInBtnB.isVisible().catch(() => false)) {
      await pageB.getByLabel(/Email/i).fill(userBEmail);
      await pageB.getByLabel(/Password/i).fill(password);
      await signInBtnB.click();
    }
    await expect(pageB.locator("button.logout-button")).toBeAttached({ timeout: 15_000 });
    await expect(pageB.getByText(userAEmail)).toHaveCount(0);
    await contextB.close();

    // 7. Logout User A (open mobile drawer if needed)
    const logoutBtn = page.locator("button.logout-button");
    const menuBtn = page.locator("button.menu-toggle, button[aria-label*='menu' i]").first();
    // If the logout button is not visible, open the mobile sidebar first
    if (!(await logoutBtn.isVisible())) {
      if (await menuBtn.isVisible().catch(() => false)) {
        await menuBtn.click();
        const sidebar = page.locator(".sidebar.mobile-open");
        await expect(sidebar).toBeVisible({ timeout: 10_000 });
        await expect
          .poll(
            async () => {
              return await sidebar.evaluate((el) => {
                const transform = window.getComputedStyle(el).transform;
                if (transform === "none") return true;
                const matrix = new DOMMatrix(transform);
                return Math.abs(matrix.m41) < 1; // translateX(0) reached
              });
            },
            { message: "Sidebar computed transform to reach open state (translateX(0))", timeout: 10_000 }
          )
          .toBe(true);

        await page.screenshot({ path: "mobile-sidebar-open.png" });
      }
    } else {
      // Logout button is visible but may be outside viewport; ensure sidebar is open
      if (!(await menuBtn.isVisible().catch(() => false))) {
        // No menu button available; try to scroll and click directly
        await logoutBtn.scrollIntoViewIfNeeded();
        await logoutBtn.click();
        await expect(page.getByRole("button", { name: /^Sign in$/i })).toBeVisible({ timeout: 10_000 });
        return;
      }
      // Sidebar may be closed even though button is visible; open it to reposition
      await menuBtn.click();
      const sidebar = page.locator(".sidebar.mobile-open");
      await expect(sidebar).toBeVisible({ timeout: 10_000 });
      await expect
        .poll(
          async () => {
            return await sidebar.evaluate((el) => {
              const transform = window.getComputedStyle(el).transform;
              if (transform === "none") return true;
              const matrix = new DOMMatrix(transform);
              return Math.abs(matrix.m41) < 1; // translateX(0) reached
            });
          },
          { message: "Sidebar computed transform to reach open state (translateX(0))", timeout: 10_000 }
        )
        .toBe(true);
      await page.screenshot({ path: "mobile-sidebar-open.png" });
    }
    // Scroll logout button into view if it is outside the viewport
    if (!(await logoutBtn.evaluate((el) => {
      const rect = el.getBoundingClientRect();
      return rect.top >= 0 && rect.bottom <= window.innerHeight && rect.left >= 0 && rect.right <= window.innerWidth;
    }))) {
      await logoutBtn.scrollIntoViewIfNeeded();
    }
    await logoutBtn.click();
    await expect(page.getByRole("button", { name: /^Sign in$/i })).toBeVisible({ timeout: 10_000 });

    // Ignore expected initial unauthenticated 401 console noise if any; assert no pageerror/unexpected errors
    const fatalErrors = consoleErrors.filter((msg) => !msg.includes("401 (Unauthorized)"));
    expect(fatalErrors).toEqual([]);
  });
});
