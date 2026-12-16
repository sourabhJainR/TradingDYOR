const { defineConfig, devices } = require("@playwright/test");
const path = require("node:path");

module.exports = defineConfig({
  testDir: "./tests",
  forbidOnly: !!process.env.CI,
  retries: 0,
  workers: 1,
  timeout: 30000,
  reporter: [["list"], ["json", { outputFile: path.resolve(__dirname, "report.json") }]],
  outputDir: path.resolve(__dirname, "artifacts"),
  use: {
    baseURL: "http://127.0.0.1:4174",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    video: "retain-on-failure",
    ...devices["Desktop Chrome"],
  },
  webServer: {
    command: `python3 -m http.server 4174 --directory ${path.resolve(__dirname, "target/site")}`,
    url: "http://127.0.0.1:4174/control-center.html",
    timeout: 30000,
    reuseExistingServer: !process.env.CI,
  },
});
