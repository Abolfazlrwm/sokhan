import { expect, request, test, type Page } from "@playwright/test";

// Sign-in regressions found by manual testing (1.11.x): every way in and
// out of an account, and what a locked-out user is told.

const PASSWORD = "parool-1234";
const WEB_ORIGIN = `http://127.0.0.1:${process.env.E2E_WEB_PORT || 3100}`;

async function apiRegister(email: string) {
  // A separate request context: registering signs that context in.
  const api = await request.newContext({ baseURL: WEB_ORIGIN });
  const response = await api.post("/api/auth/register", { data: { email, password: PASSWORD } });
  expect(response.ok()).toBeTruthy();
  const body = await response.json();
  await api.dispose();
  return body.api_token as string;
}

async function signIn(page: Page, email: string, password: string) {
  await page.goto("/en/login");
  await page.getByRole("tab", { name: "Sign in" }).click();
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
}

test("public pages load without a console error or failed request", async ({ page }) => {
  // A visitor's session probe used to answer 401, logged as an error on
  // every public page.
  const problems: string[] = [];
  page.on("console", (message) => {
    if (message.type() === "error") problems.push(`console: ${message.text()}`);
  });
  page.on("response", (response) => {
    if (response.status() >= 400) problems.push(`${response.status()} ${response.url()}`);
  });
  for (const path of ["/fa", "/en", "/fa/login", "/en/login"]) {
    await page.goto(path);
    await page.waitForLoadState("networkidle");
  }
  expect(problems).toEqual([]);
});

test("stray root paths are a clean 404, and the site has a favicon", async ({ request }) => {
  // Browsers ask for /favicon.ico on their own; it used to fall into the
  // [locale] route as a "locale" and crash the landing page in the log.
  const icon = await request.get("/favicon.ico");
  expect(icon.status()).toBe(200);
  expect(icon.headers()["content-type"]).toContain("image/");
  for (const path of ["/robots.txt", "/apple-touch-icon.png", "/fa**%D8%8C"]) {
    expect((await request.get(path)).status(), path).toBe(404);
  }
});

test("switching language loads the other locale on the same page", async ({ page }) => {
  // A full document load: swapping the root layout on the client made React
  // re-render <html> and its theme script (a console error in development).
  await page.goto("/fa/login");
  await expect(page.locator("html")).toHaveAttribute("dir", "rtl");
  await page.getByRole("button", { name: "English" }).click();
  await expect(page).toHaveURL(/\/en\/login$/);
  await expect(page.locator("html")).toHaveAttribute("dir", "ltr");
  await expect(page.locator("html")).toHaveAttribute("lang", "en");
  await page.getByRole("button", { name: "فارسی" }).click();
  await expect(page).toHaveURL(/\/fa\/login$/);
  await expect(page.locator("html")).toHaveAttribute("dir", "rtl");
});

test("wrong password, sign-in, reload and sign-out behave", async ({ page }) => {
  const email = `e2e-auth-${Date.now()}@example.com`;
  await apiRegister(email);

  await signIn(page, email, "wrong-password-1");
  await expect(page.getByText("The email or password is incorrect.")).toBeVisible();

  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByRole("button", { name: /Account menu/ })).toBeVisible();
  await page.reload();
  await expect(page.getByRole("button", { name: /Account menu/ })).toBeVisible();

  await page.getByRole("button", { name: /Account menu/ }).click();
  await page.getByRole("menuitem", { name: "Sign out" }).click();
  await expect(page.getByRole("tab", { name: "Sign in" })).toBeVisible();
  await page.goto("/en/jobs");
  await expect(page).toHaveURL(/\/en\/login/);
});

test("a connect code pasted with spaces and in upper case signs in", async ({ page }) => {
  const token = await apiRegister(`e2e-code-${Date.now()}@example.com`);
  await page.goto("/en/login");
  await page.getByRole("tab", { name: "Connect code" }).click();
  await page.getByRole("textbox", { name: "Connect code" }).fill(`  ${token.toUpperCase()} \n`);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByRole("button", { name: /Account menu/ })).toBeVisible();
});

test("a locked-out user is told to wait, not shown a generic error", async ({ page }) => {
  const email = `e2e-lock-${Date.now()}@example.com`;
  await apiRegister(email);
  const attacker = await request.newContext({ baseURL: WEB_ORIGIN });
  for (let attempt = 0; attempt < 10; attempt += 1) {
    await attacker.post("/api/auth/login", { data: { email, password: `guess-${attempt}-xx` } });
  }
  await attacker.dispose();

  await signIn(page, email, PASSWORD);
  await expect(page.getByText(/Too many unsuccessful sign-in attempts/)).toBeVisible();
  await expect(page.getByText(/try again in about \d+ min/)).toBeVisible();
  await expect(page.getByText("Something went wrong. Please try again.")).toHaveCount(0);
});

test("a user changes the password from the account page", async ({ page }) => {
  const email = `e2e-pass-${Date.now()}@example.com`;
  const newPassword = "nieuw-wachtwoord-9";
  await apiRegister(email);
  await signIn(page, email, PASSWORD);
  await expect(page.getByRole("button", { name: /Account menu/ })).toBeVisible();

  await page.goto("/en/account");
  await page.getByLabel("Current password").fill("not-my-password");
  await page.getByLabel("New password").fill(newPassword);
  await page.getByRole("button", { name: "Change password" }).click();
  await expect(page.getByText("The current password is incorrect.")).toBeVisible();

  await page.getByLabel("Current password").fill(PASSWORD);
  await page.getByRole("button", { name: "Change password" }).click();
  await expect(page.getByText("Password changed. Other sessions have been signed out.")).toBeVisible();
  // this browser stays signed in, with a working CSRF token for the next write
  await page.reload();
  await expect(page.getByRole("button", { name: /Account menu/ })).toBeVisible();

  await page.getByRole("button", { name: /Account menu/ }).click();
  await page.getByRole("menuitem", { name: "Sign out" }).click();
  await signIn(page, email, PASSWORD);
  await expect(page.getByText("The email or password is incorrect.")).toBeVisible();
  await page.getByLabel("Password", { exact: true }).fill(newPassword);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByRole("button", { name: /Account menu/ })).toBeVisible();
});
