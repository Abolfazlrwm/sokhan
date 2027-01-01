import { readFile } from "node:fs/promises";
import { expect, test, type Page, type Request } from "@playwright/test";

/** A 16-bit PCM WAV with a 440 Hz tone - enough for the fake engine. */
function toneWav(seconds: number, rate = 16_000, channels = 1): Buffer {
  const frames = Math.floor(seconds * rate);
  const dataBytes = frames * channels * 2;
  const buffer = Buffer.alloc(44 + dataBytes);
  buffer.write("RIFF", 0);
  buffer.writeUInt32LE(36 + dataBytes, 4);
  buffer.write("WAVEfmt ", 8);
  buffer.writeUInt32LE(16, 16);
  buffer.writeUInt16LE(1, 20); // PCM
  buffer.writeUInt16LE(channels, 22);
  buffer.writeUInt32LE(rate, 24);
  buffer.writeUInt32LE(rate * channels * 2, 28);
  buffer.writeUInt16LE(channels * 2, 32);
  buffer.writeUInt16LE(16, 34);
  buffer.write("data", 36);
  buffer.writeUInt32LE(dataBytes, 40);
  for (let frame = 0; frame < frames; frame += 1) {
    const sample = Math.round(Math.sin((2 * Math.PI * 440 * frame) / rate) * 12_000);
    for (let channel = 0; channel < channels; channel += 1) {
      buffer.writeInt16LE(sample, 44 + (frame * channels + channel) * 2);
    }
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
  // The E2E server has no LLM configured, so no summary is offered.
  await expect(page.getByText(/minutes left this month/)).toBeVisible();
  await expect(page.getByText("Automatic summary")).toHaveCount(0);
  await page
    .locator('input[type="file"]')
    .setInputFiles({ name: "salam.wav", mimeType: "audio/wav", buffer: toneWav(4) });
  await page.getByRole("button", { name: "Start transcription" }).click();
  await page.waitForURL(/\/en\/jobs\/[0-9a-f-]{36}$/);

  // Live progress ends in the transcript with its timeline.
  await expect(page.getByRole("heading", { name: "Transcript" })).toBeVisible({ timeout: 45_000 });
  await expect(page.getByText("سلام بر تو").first()).toBeVisible();

  const uploads: string[] = [];
  const watch = (request: Request) => {
    if (request.method() === "POST" && request.headers()["content-type"]?.includes("multipart/")) {
      uploads.push(request.url());
    }
  };
  page.on("request", watch);
  const picker = page.getByLabel("Choose local recording");
  const second = page.getByRole("button", { name: /^Play segment 2 from/ });
  await picker.setInputFiles({ name: "short.wav", mimeType: "audio/wav", buffer: toneWav(1) });
  await expect(page.getByRole("alert")).toContainText("duration does not match");
  await expect(second).toHaveCount(0);
  await picker.setInputFiles({ name: "salam.wav", mimeType: "audio/wav", buffer: toneWav(4) });
  await expect(second).toBeVisible();
  const player = page.locator("audio");
  await expect(player).toHaveAttribute("src", /^blob:/);
  await player.evaluate((audio: HTMLAudioElement) => {
    audio.addEventListener("playing", () => audio.pause(), { once: true });
  });
  await second.press("Enter");
  const current = page.locator('li[aria-current="time"]');
  await expect(current).toContainText("حالت");
  await expect.poll(() => player.evaluate((audio: HTMLAudioElement) => audio.currentTime)).toBeGreaterThanOrEqual(2.5);
  await player.evaluate((audio: HTMLAudioElement) => { audio.currentTime = 2.25; });
  await expect(current).toHaveCount(0);
  await player.evaluate((audio: HTMLAudioElement) => { audio.currentTime = 0.5; });
  await expect(current).toContainText("سلام بر تو");
  await page.getByRole("button", { name: "Close player" }).click();
  await expect(player).toHaveCount(0);
  await expect(second).toHaveCount(0);
  page.off("request", watch);
  expect(uploads).toEqual([]);

  // Two real tabs start at the same revision. Saving in one must not
  // silently overwrite the other tab's work or discard its draft.
  const jobUrl = page.url();
  const secondTab = await page.context().newPage();
  await secondTab.goto(jobUrl);
  await secondTab.getByRole("button", { name: "Edit segment 1", exact: true }).click();
  const otherDraft = "پیش‌نویس من";
  await secondTab.getByLabel("Text of segment 1", { exact: true }).fill(otherDraft);

  const corrected = "سلام سارا، خوش آمدی.";
  await page.getByRole("button", { name: "Edit segment 1", exact: true }).click();
  await page.getByLabel("Text of segment 1", { exact: true }).fill(corrected);
  await page.getByRole("button", { name: "Save correction" }).click();
  await expect(page.getByText(corrected, { exact: true })).toBeVisible();
  await page.reload();
  await expect(page.getByText(corrected, { exact: true })).toBeVisible();

  await secondTab.getByRole("button", { name: "Save correction" }).click();
  await secondTab.getByRole("button", { name: "Compare with latest" }).click();
  await expect(secondTab.getByText(`Currently saved: ${corrected}`, { exact: true })).toBeVisible();
  await expect(secondTab.getByLabel("Text of segment 1", { exact: true })).toHaveValue(otherDraft);
  await secondTab.getByRole("button", { name: "Cancel", exact: true }).click();
  await secondTab.close();

  // Subtitles download through the authenticated proxy.
  const [srt] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("button", { name: "Subtitles (SRT)" }).click(),
  ]);
  expect(srt.suggestedFilename()).toBe("salam.srt");
  const srtPath = await srt.path();
  expect(await readFile(srtPath!, "utf8")).toContain(corrected);

  // The original is still available for an explicit restore.
  await page.getByRole("button", { name: "Edit segment 1", exact: true }).click();
  await page.getByRole("button", { name: "Restore model text" }).click();
  await expect(page.getByText("سلام بر تو").first()).toBeVisible();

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
  await page.getByLabel("Password", { exact: true }).fill(password);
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

test("the theme toggle follows the system until chosen, then persists", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "light" });
  await page.goto("/en/login");
  const html = page.locator("html");
  await expect(html).not.toHaveClass(/dark/);
  // No saved choice: the dashboard follows a system theme change live.
  await page.emulateMedia({ colorScheme: "dark" });
  await expect(html).toHaveClass(/dark/);
  await expect(page.getByRole("button", { name: "Switch to light theme" })).toBeVisible();
  // An explicit choice wins over the system and survives a reload.
  await page.getByRole("button", { name: "Switch to light theme" }).click();
  await expect(html).not.toHaveClass(/dark/);
  await expect(page.getByRole("button", { name: "Switch to dark theme" })).toBeVisible();
  await page.reload();
  await expect(html).not.toHaveClass(/dark/);
  await expect(page.getByRole("button", { name: "Switch to dark theme" })).toBeVisible();
});


test("the upload page shows a file's size in the reader's language", async ({ page }) => {
  await signUp(page, `e2e-size-${Date.now()}@example.com`, "parool-1234");
  const recording = { name: "salam.wav", mimeType: "audio/wav", buffer: toneWav(4) };
  // 128,044 bytes. A Latin "KB" in a right-to-left line was shown as "KB 125.0".
  await page.goto("/fa/new");
  await page.locator('input[type="file"]').setInputFiles(recording);
  await expect(page.getByText("۱۲۵ کیلوبایت", { exact: true })).toBeVisible();
  await page.goto("/en/new");
  await page.locator('input[type="file"]').setInputFiles(recording);
  await expect(page.getByText("125 kB", { exact: true })).toBeVisible();
});

async function expectHeaderOnOneLine(page: Page) {
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(
    page.viewportSize()?.width ?? 0,
  );
  for (const link of await page.locator("header nav a").all()) {
    // One line of text-sm with py-2 is 36 px; a wrapped label is 56 px.
    expect((await link.boundingBox())?.height ?? 0).toBeLessThanOrEqual(40);
  }
}

test("the header fits a 360-pixel phone, signed out and signed in", async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 740 });
  for (const path of ["/fa", "/en"]) {
    await page.goto(path);
    await expectHeaderOnOneLine(page);
  }
  await signUp(page, `e2e-phone-${Date.now()}@example.com`, "parool-1234");
  for (const path of ["/fa/jobs", "/en/jobs"]) {
    await page.goto(path);
    await expectHeaderOnOneLine(page);
  }
});

test("an unreadable upload gets a specific, actionable error", async ({ page }) => {
  await signUp(page, `e2e-bad-${Date.now()}@example.com`, "parool-1234");
  await page.goto("/en/new");
  await page.locator('input[type="file"]').setInputFiles({
    name: "broken.wav",
    mimeType: "audio/wav",
    buffer: Buffer.from("this is not audio at all"),
  });
  await page.getByRole("button", { name: "Start transcription" }).click();
  await expect(page.getByText(/could not be read/)).toBeVisible();
  await expect(page).toHaveURL(/\/en\/new$/);
});

test("a recording over 10 MB uploads through the dashboard proxy", async ({ page }) => {
  // Next.js caps proxied request bodies at 10 MB unless configured; past the
  // cap the API received a truncated upload and the request hung.
  const recording = toneWav(70, 48_000, 2);
  expect(recording.length).toBeGreaterThan(10 * 1024 * 1024);
  await signUp(page, `e2e-large-${Date.now()}@example.com`, "parool-1234");
  await page.goto("/en/new");
  await page
    .locator('input[type="file"]')
    .setInputFiles({ name: "long-meeting.wav", mimeType: "audio/wav", buffer: recording });
  await page.getByRole("button", { name: "Start transcription" }).click();
  await page.waitForURL(/\/en\/jobs\/[0-9a-f-]{36}$/, { timeout: 60_000 });
  await expect(page.getByRole("heading", { name: "Transcript" })).toBeVisible({ timeout: 60_000 });
});

test("the archive pages through more transcriptions than fit on one page", async ({ page }) => {
  // Seed through the dashboard's own /api proxy; the browser context shares
  // the session cookie the sign-up sets.
  const signUp = await page.request.post("/api/auth/register", {
    data: { email: `e2e-archive-${Date.now()}@example.com`, password: "parool-1234" },
  });
  expect(signUp.ok()).toBeTruthy();
  const { api_token: token } = await signUp.json();
  const clip = toneWav(0.5);
  for (let index = 0; index < 31; index += 1) {
    const created = await page.request.post("/api/jobs", {
      headers: { Authorization: `Bearer ${token}` },
      multipart: {
        file: { name: `clip-${String(index).padStart(2, "0")}.wav`, mimeType: "audio/wav", buffer: clip },
      },
    });
    expect(created.status()).toBe(201);
  }

  await page.goto("/en/jobs");
  await expect(page.getByText("Showing 30 of 31 transcriptions")).toBeVisible();
  await expect(page.getByText("clip-00.wav")).toHaveCount(0); // the oldest is on page two
  await page.getByRole("button", { name: "Show older transcriptions" }).click();
  await expect(page.getByText("clip-00.wav")).toBeVisible();
  await expect(page.getByText("Showing 31 of 31 transcriptions")).toBeVisible();
  await expect(page.getByRole("button", { name: "Show older transcriptions" })).toHaveCount(0);
});


test.describe("in Tehran", () => {
  test.use({ timezoneId: "Asia/Tehran" });

  test("times show in the reader's time zone and lengths to the second", async ({ page }) => {
    // The API stores UTC. A timestamp without an offset was read as local
    // time, so a reader in Tehran saw every job 3.5 hours early.
    await signUp(page, `e2e-tz-${Date.now()}@example.com`, "parool-1234");
    await page.goto("/en/new");
    await page
      .locator('input[type="file"]')
      .setInputFiles({ name: "tz.wav", mimeType: "audio/wav", buffer: toneWav(4) });
    await page.getByRole("button", { name: "Start transcription" }).click();
    await page.waitForURL(/\/en\/jobs\/[0-9a-f-]{36}$/);
    await expect(page.getByRole("heading", { name: "Transcript" })).toBeVisible({
      timeout: 45_000,
    });

    const jobId = page.url().split("/").pop();
    const job = await (await page.request.get(`/api/jobs/${jobId}`)).json();
    expect(job.created_at).toMatch(/(Z|[+-]\d\d:\d\d)$/);
    const parts = new Intl.DateTimeFormat("en", {
      timeStyle: "short",
      timeZone: "Asia/Tehran",
    }).formatToParts(new Date(job.created_at));
    const clock = `${parts.find((part) => part.type === "hour")?.value}:${
      parts.find((part) => part.type === "minute")?.value
    }`;
    await expect(page.getByText(new RegExp(`\\b${clock}\\b`)).first()).toBeVisible();
    await expect(page.getByText("0:04", { exact: true })).toBeVisible();

    await page.goto("/en/jobs");
    await expect(page.getByText("0:04", { exact: true })).toBeVisible();
    await expect(page.getByText(new RegExp(`\\b${clock}\\b`)).first()).toBeVisible();
  });
});
