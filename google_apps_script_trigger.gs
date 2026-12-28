/**
 * 100% Free, Reliable 4x-Daily Trigger for GitHub Actions (Google Apps Script)
 *
 * Why: GitHub Actions' built-in `schedule` cron frequently drops daytime runs,
 * whereas `workflow_dispatch` starts within seconds every time.
 *
 * Setup (takes ~2 minutes, no credit card, uses your existing Google account):
 * 1. Create a GitHub fine-grained token at https://github.com/settings/personal-access-tokens/new
 *    - Repository access: Only select `istanbul-apartments-autoposter`
 *    - Repository permissions -> Actions: Read and write
 * 2. Open https://script.google.com -> New project -> paste this file.
 * 3. Replace PASTE_YOUR_GITHUB_TOKEN_HERE below with your token and press Ctrl+S.
 * 4. In the top toolbar, select `setupDailyTriggers` and click Run (approve permissions once).
 *    Done! Google will trigger your 4 daily posts automatically forever.
 */

const GITHUB_OWNER = "MoayadShalish";
const GITHUB_REPO = "istanbul-apartments-autoposter";
const WORKFLOW_FILE = "autopost.yml";
const GITHUB_TOKEN = "PASTE_YOUR_GITHUB_TOKEN_HERE";

function triggerAutopost() {
  const url =
    `https://api.github.com/repos/${GITHUB_OWNER}/${GITHUB_REPO}` +
    `/actions/workflows/${WORKFLOW_FILE}/dispatches`;

  const response = UrlFetchApp.fetch(url, {
    method: "post",
    contentType: "application/json",
    headers: {
      Accept: "application/vnd.github+json",
      Authorization: `Bearer ${GITHUB_TOKEN}`,
      "X-GitHub-Api-Version": "2022-11-28",
    },
    payload: JSON.stringify({
      ref: "main",
      inputs: { dry_run: "false" },
    }),
    muteHttpExceptions: true,
  });

  const code = response.getResponseCode();
  if (code !== 204) {
    throw new Error(`GitHub dispatch failed (HTTP ${code}): ${response.getContentText()}`);
  }
  Logger.log("Dispatched autopost workflow successfully.");
}

/**
 * Run this function ONCE to install all 4 daily triggers (Türkiye Time, UTC+3).
 */
function setupDailyTriggers() {
  // Remove any old triggers first so you never get duplicates
  for (const trigger of ScriptApp.getProjectTriggers()) {
    if (trigger.getHandlerFunction() === "triggerAutopost") {
      ScriptApp.deleteTrigger(trigger);
    }
  }

  // Target hours in Europe/Istanbul (Apps Script fires within that hour):
  // 09:00-10:00, 13:00-14:00, 18:00-19:00, 22:00-23:00 TRT
  const targetHoursTRT = [9, 13, 18, 22];
  for (const hour of targetHoursTRT) {
    ScriptApp.newTrigger("triggerAutopost")
      .timeBased()
      .inTimezone("Europe/Istanbul")
      .atHour(hour)
      .everyDays(1)
      .create();
  }

  Logger.log("Installed 4 daily triggers in Europe/Istanbul timezone: 09:00, 13:00, 18:00, 22:00.");
}
