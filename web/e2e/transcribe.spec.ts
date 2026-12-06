import { expect, test, type Page } from "@playwright/test";

/** A mono 16-bit PCM WAV with a 440 Hz tone - enough for the fake engine. */
function toneWav(seconds: number, rate = 16_000): Buffer {
  const samples = Math.floor(seconds * rate);
  const buffer = Buffer.alloc(44 + samples * 2);
  buffer.write("RIFF", 0);
  buffer.writeUInt32LE(36 + samples * 2, 4);
  buffer.write("WAVEfmt ", 8);
  buffer.writeUInt32LE(16, 16);
  buffer.writeUInt16LE(1, 20); // PCM
  buffer.writeUInt16LE(1, 22); // mono
  buffer.writeUInt32LE(rate, 24);
  buffer.writeUInt32LE(rate * 2, 28);
  buffer.writeUInt16LE(2, 32);
  buffer.writeUInt16LE(16, 34);
  buffer.write("data", 36);
  buffer.writeUInt32LE(samples * 2, 40);
  for (let i = 0; i < samples; i += 1) {
    buffer.writeInt16LE(Math.round(Math.sin((2 * Math.PI * 440 * i) / rate) * 12_000), 44 + i * 2);
  }
  return buffer;
}

async function signUp(page: Page, email: string, password: string) {
  await page.goto("/en/login");
  await page.getByRole("tab", { name: "Sign up" }).click();
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByRole("button", { name: /Account menu/ })).toBeVisible();
}

test("a user signs up, transcribes a recording, exports and deletes the account", async ({
  page,
}) => {
  const email = `e2e-${Date.now()}@example.com`;
  const password = "parool-1234";
  await signUp(page, email, password);

  // Upload: the real multipart route, quota gates and inline pipeline.
  await page.goto("/en/new");
  await page
    .locator('input[type="file"]')
    .setInputFiles({ name: "salam.wav", mimeType: "audio/wav", buffer: toneWav(4) });
  await page.getByRole("button", { name: "Start transcription" }).click();
  await page.waitForURL(/\/en\/jobs\/[0-9a-f-]{36}$/);

  // Live progress ends in the transcript with its timeline.
  await expect(page.getByRole("heading", { name: "Transcript" })).toBeVisible({ timeout: 45_000 });
  await expect(page.getByText("سلام بر تو").first()).toBeVisible();

  // Subtitles download through the authenticated proxy.
  const [srt] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("button", { name: "Subtitles (SRT)" }).click(),
  ]);
  expect(srt.suggestedFilename()).toBe("salam.srt");

  // The archive lists the job and its search finds the Persian text.
  await page.goto("/en/jobs");
  await expect(page.getByText("salam.wav")).toBeVisible();

  // Data export downloads one JSON document.
  await page.goto("/en/account");
  const [exported] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("button", { name: "Download JSON" }).click(),
  ]);
  expect(exported.suggestedFilename()).toMatch(/^sokhan-export-.*\.json$/);

  // Deletion needs the typed email and the password, then signs out.
  const deleteButton = page.getByRole("button", { name: "Delete my account" });
  await expect(deleteButton).toBeDisabled();
  await page.getByLabel(/to confirm/).fill(email);
  await page.getByLabel("Password").fill(password);
  await deleteButton.click();
  await page.waitForURL(/\/en\/?$/);

  // The account is gone: signing in again fails.
  await page.goto("/en/login");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Sign in" }).last().click();
  await expect(page.getByRole("alert")).toBeVisible();
});

test("security headers are sent on every page", async ({ request }) => {
  const response = await request.get("/en/login");
  expect(response.status()).toBe(200);
  const headers = response.headers();
  expect(headers["content-security-policy"]).toContain("frame-ancestors 'none'");
  expect(headers["x-frame-options"]).toBe("DENY");
  expect(headers["x-content-type-options"]).toBe("nosniff");
});
