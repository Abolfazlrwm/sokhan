import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { expect, test, type Page } from "@playwright/test";

// Email flows against the real API, which writes its mail as .eml files
// (MAIL_BACKEND=file, see playwright.config.ts) instead of using SMTP.

const PASSWORD = "parool-1234";
const NEW_PASSWORD = "nieuw-wachtwoord-9";

function outboxDir(): string {
  const dataDir = process.env.SOKHAN_E2E_DATA;
  if (!dataDir) throw new Error("SOKHAN_E2E_DATA is not set (see playwright.config.ts)");
  return join(dataDir, "mail-outbox");
}

/** The newest emailed link to `email` whose path ends with `page`. */
async function linkFromMail(email: string, page: string): Promise<string> {
  let found: string | null = null;
  await expect
    .poll(
      () => {
        let names: string[] = [];
        try {
          names = readdirSync(outboxDir()).filter((name) => name.endsWith(".eml"));
        } catch {
          return null;
        }
        for (const name of names.sort().reverse()) {
          // Undo quoted-printable soft line breaks and "=" escapes.
          const raw = readFileSync(join(outboxDir(), name), "utf8")
            .replace(/=\r?\n/g, "")
            .replace(/=3D/g, "=");
          if (!raw.includes(`To: ${email}`)) continue;
          const match = raw.match(
            new RegExp(`https?://[^\\s"<>]*/${page}#token=[A-Za-z0-9_-]+\\.[A-Za-z0-9_-]+`),
          );
          if (match) {
            found = match[0];
            return found;
          }
        }
        return null;
      },
      { message: `an email with a ${page} link to ${email}` },
    )
    .not.toBeNull();
  // Follow the link on the server under test, whatever WEB_BASE_URL says.
  const url = new URL(found!);
  return `${url.pathname}${url.hash}`;
}

async function signUp(page: Page, email: string) {
  await page.goto("/en/login");
  await page.getByRole("tab", { name: "Sign up" }).click();
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByRole("button", { name: /Account menu/ })).toBeVisible();
}

test("a new account confirms its email from the emailed link", async ({ page }) => {
  const email = `e2e-verify-${Date.now()}@example.com`;
  await signUp(page, email);

  await page.goto("/en/new");
  const notice = page.getByRole("region", { name: "Confirm your email" });
  await expect(notice).toContainText(email);

  await page.goto(await linkFromMail(email, "verify-email"));
  await expect(page.getByText(`${email} is confirmed. Thank you!`)).toBeVisible();
  // the token is wiped from the address bar once read
  expect(new URL(page.url()).hash).toBe("");

  await page.goto("/en/new");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await expect(page.getByRole("region", { name: "Confirm your email" })).toHaveCount(0);
  await page.goto("/en/account");
  await expect(page.getByText("Email confirmed")).toBeVisible();
});

test("a forgotten password is reset from the emailed link", async ({ page }) => {
  const email = `e2e-reset-${Date.now()}@example.com`;
  await signUp(page, email);
  await page.getByRole("button", { name: /Account menu/ }).click();
  await page.getByRole("menuitem", { name: "Sign out" }).click();

  await page.goto("/en/login");
  await page.getByRole("link", { name: "Forgot your password?" }).click();
  await expect(page).toHaveURL(/\/en\/forgot-password$/);
  await page.getByLabel("Email").fill(email);
  await page.getByRole("button", { name: "Send reset link" }).click();
  await expect(page.getByRole("status")).toContainText(`If an account with ${email} exists`);

  const link = await linkFromMail(email, "reset-password");
  await page.goto(link);
  await page.getByLabel("New password", { exact: true }).fill(NEW_PASSWORD);
  await page.getByLabel("Repeat the new password", { exact: true }).fill("something-else-1");
  await page.getByRole("button", { name: "Save new password" }).click();
  await expect(page.getByText("The two passwords don't match.")).toBeVisible();

  await page.getByLabel("Repeat the new password", { exact: true }).fill(NEW_PASSWORD);
  await page.getByRole("button", { name: "Save new password" }).click();
  await expect(page).toHaveURL(/\/en\/new$/);
  await expect(page.getByRole("button", { name: /Account menu/ })).toBeVisible();

  // The link worked once.
  await page.goto(link);
  await page.getByLabel("New password", { exact: true }).fill("third-password-1");
  await page.getByLabel("Repeat the new password", { exact: true }).fill("third-password-1");
  await page.getByRole("button", { name: "Save new password" }).click();
  await expect(page.getByText("This link is invalid, has expired or was already used.")).toBeVisible();
  await expect(page.getByRole("link", { name: "Request a new link" })).toBeVisible();
});

test("the reset page without a link explains what to do", async ({ page }) => {
  await page.goto("/en/reset-password");
  await expect(page.getByText("Open this page from the link in the email")).toBeVisible();
  await page.getByRole("link", { name: "Request a new link" }).click();
  await expect(page).toHaveURL(/\/en\/forgot-password$/);
});
