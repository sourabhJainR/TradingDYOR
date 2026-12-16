const { test, expect } = require("@playwright/test");
const fs = require("node:fs");
const path = require("node:path");

const snapshot = JSON.parse(fs.readFileSync(path.resolve(__dirname, "../fixtures/snapshot.json"), "utf8"));
const liveScript = fs.readFileSync(path.resolve(__dirname, "../target/dashboard/assets/control-center-live.js"), "utf8");
const hostileTitle = '<img src=x onerror=alert(1)>';

async function setup(page, { failSnapshot = false } = {}) {
  const apiCalls = [];
  const externalRequests = [];
  page.on("request", request => {
    if (!request.url().startsWith("http://127.0.0.1:4174/")) externalRequests.push(request.url());
  });
  await page.route("**/assets/control-center-live.js", route =>
    route.fulfill({ status: 200, contentType: "application/javascript", body: liveScript })
  );
  await page.route("**/api/**", async route => {
    const request = route.request();
    const pathname = new URL(request.url()).pathname;
    apiCalls.push({ method: request.method(), pathname });
    if (request.method() !== "GET") {
      return route.fulfill({ status: 403, contentType: "application/json", body: '{"error":"experiment fixture is read-only"}' });
    }
    if (pathname === "/api/control-center") {
      if (failSnapshot) return route.fulfill({ status: 503, body: "synthetic outage" });
      return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(snapshot) });
    }
    if (pathname === "/api/sessions") {
      return route.fulfill({ status: 200, contentType: "application/json", body: '{"counts":{"active":1,"running":1},"sessions":[],"tasks":[],"plan_runs":[]}' });
    }
    if (pathname === "/api/observability") {
      return route.fulfill({ status: 200, contentType: "application/json", body: '{"trace_count":0,"status_counts":{}}' });
    }
    if (pathname === "/api/health") {
      return route.fulfill({ status: 200, contentType: "application/json", body: '{"status":"ok","readiness":"ready"}' });
    }
    if (pathname === "/api/approvals") {
      return route.fulfill({ status: 200, contentType: "application/json", body: '{"status":"available","approvals":[]}' });
    }
    if (pathname === "/api/tasks") {
      return route.fulfill({ status: 200, contentType: "application/json", body: '{"status":"available","trigger_tasks":[],"controller_tasks":[]}' });
    }
    return route.fulfill({ status: 404, contentType: "application/json", body: '{"error":"unmapped fixture route"}' });
  });
  return { apiCalls, externalRequests };
}

test("pinned control center accepts a read-only synthetic snapshot", async ({ page }) => {
  const { apiCalls, externalRequests } = await setup(page);
  await page.goto("/control-center.html");
  await expect(page.locator("#connection")).toContainText("Connected · read-only snapshot");
  await expect(page.locator("#sessions article")).toHaveCount(2);
  await expect(page.locator("#sessions h3").nth(0)).toHaveText("Acceptance fixture session");
  await expect(page.locator("#sessions h3").nth(1)).toHaveText(hostileTitle);
  await expect(page.locator("#sessions img")).toHaveCount(0);
  await expect(page.locator("#auren-live-ops")).toBeVisible();
  await expect(page.locator("#auren-ops-approvals")).toContainText("No pending approval requests");
  expect(apiCalls.every(call => call.method === "GET")).toBe(true);
  expect(externalRequests).toEqual([]);
});

test("navigation, mobile layout and named controls remain usable", async ({ page }) => {
  const { apiCalls, externalRequests } = await setup(page);
  await page.goto("/control-center.html");
  const sessions = page.locator('nav button[data-view="sessions"]');
  await sessions.focus();
  await page.keyboard.press("Enter");
  await expect(page.locator("#viewtitle")).toHaveText("Sessions");
  await expect(page.locator("#view-sessions")).toBeVisible();
  await page.locator("#allSessions button[data-session]").first().focus();
  await page.keyboard.press("Enter");
  await expect(page.locator("#allSessions .session").first().locator(".sessiondetail")).toBeVisible();
  const duplicateIds = await page.locator("[id]").evaluateAll(elements => {
    const counts = new Map();
    elements.forEach(element => counts.set(element.id, (counts.get(element.id) || 0) + 1));
    return [...counts.entries()].filter(([id, count]) => id && count > 1).map(([id]) => id);
  });
  expect(duplicateIds).toEqual([]);
  const unnamed = await page.locator("button").evaluateAll(buttons =>
    buttons.filter(button => !button.textContent.trim() && !button.getAttribute("aria-label")).length
  );
  expect(unnamed).toBe(0);
  await page.setViewportSize({ width: 375, height: 812 });
  await expect(page.locator(".side")).toHaveCSS("display", "none");
  expect(apiCalls.every(call => call.method === "GET")).toBe(true);
  expect(externalRequests).toEqual([]);
});

test("outage does not convert unavailable runtime data into success", async ({ page }) => {
  await setup(page, { failSnapshot: true });
  await page.goto("/control-center.html");
  await expect(page.locator("#connection")).toContainText("Disconnected · last known view retained");
  await expect(page.locator("#sessions article")).toHaveCount(3);
  await expect(page.locator("#connectionnote")).toContainText("observation");
});
