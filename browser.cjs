const { chromium, firefox, webkit } = require("playwright");
const { pathToFileURL } = require("node:url");
const { resolve, join } = require("node:path");
const { tmpdir } = require("node:os");
const { spawnSync } = require("node:child_process");
const assert = require("node:assert/strict");
const { readFileSync, writeFileSync, rmSync, mkdtempSync } = require("node:fs");

function makeReport(dir, kind) {
  const archive = join(dir, kind + ".jsonl"),
    page = join(dir, kind + ".html");
  const row = JSON.parse(readFileSync("sample.jsonl", "utf8").split("\n")[0]);
  const rows = Array.from({ length: 85 }, (_, i) => {
    row.custom_id = "private-id-" + i;
    if (kind === "excluded") row.error = { code: "fake-error" };
    return JSON.stringify(row);
  });
  writeFileSync(archive, rows.join("\n"));
  const proc = spawnSync(process.env.PYTHON || "python", [
    "replay_cli.py",
    archive,
    "before.json",
    "after.json",
    "--html",
    "--hide-paths",
  ]);
  assert.equal(proc.status, kind === "excluded" ? 1 : 0);
  assert.ok(!proc.stdout.toString().includes("private-id-"));
  writeFileSync(page, proc.stdout);
  return pathToFileURL(page).href;
}
async function test(engine, large, empty) {
  const browser = await engine.launch(
    engine === chromium && process.env.CHROME_CHANNEL
      ? { channel: process.env.CHROME_CHANNEL }
      : {},
  );
  try {
    console.log(engine.name(), browser.version());
    const p = await browser.newPage({
      acceptDownloads: true,
      viewport: { width: 1220, height: 1018 },
    });
    p.setDefaultTimeout(5000);
    const errors = [],
      requests = [];
    p.on("pageerror", (e) => errors.push(e.message));
    p.on("request", (r) => {
      if (/^https?:/.test(r.url())) requests.push(r.url());
    });
    const $ = (sel) => p.locator(sel);
    const click = (sel) => $(sel).click();
    const text = (sel) => $(sel).textContent();
    await p.goto(pathToFileURL(resolve("index.html")).href);
    assert.equal(await $("#body tr").count(), 4);
    assert.equal(await text("#coverage"), "4 / 4 rules covered");
    if (engine === chromium && process.env.SAVE_PREVIEW)
      await p.screenshot({ path: "preview.png" });
    await click('[aria-label="Remove line 5"]');
    assert.equal(await $("#rulelist .missing").count(), 3);
    await click('[data-id="1"]');
    assert.equal(await $("#body tr").count(), 2);
    await click('[aria-label="Pick line 2"]');
    assert.match(await text("#coverage"), /^2 /);
    await click("#fill");
    assert.equal(await text("#coverage"), "4 / 4 rules covered");
    console.log("PASS picking alternate rows, filtering rules and filling gaps");
    await click("#reset");
    const [download] = await Promise.all([p.waitForEvent("download"), click("#download")]);
    const payload = JSON.parse(readFileSync(await download.path()));
    assert.deepEqual(payload, { lines: [5, 6], rules: [1, 2, 3, 4], total_rules: 4 });
    console.log("PASS value-free review list download");
    await click('[data-key="excluded"]');
    assert.equal(await $("#body tr").count(), 2);
    assert.match(await text("#body"), /Truncated/);
    assert.match(await text("#body"), /Refusal/);
    await click("#all");
    await $("#line").fill("3");
    assert.equal(await $("#body tr").count(), 1);
    assert.match(await text("#body"), /Recovered/);
    await click("#all");
    assert.equal(await $("#body tr").count(), 9);
    console.log("PASS exclusions, exact line lookup and recovery filter");
    for (const width of [320, 355, 400, 652, 900, 960, 1220]) {
      await p.setViewportSize({ width, height: 750 });
      assert.ok(
        await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
        "overflow " + width,
      );
    }
    console.log("PASS responsive layout");
    await p.goto(large);
    assert.equal(await $("#body tr").count(), 40);
    assert.ok(await $("#download").isDisabled());
    await click("#next");
    await click("#next");
    assert.equal(await $("#body tr").count(), 5);
    assert.equal(await text("#page"), "3 / 3");
    await p.goto(empty);
    assert.equal(await text("#heading"), "No comparable output");
    assert.ok(await $("#fill").isDisabled());
    assert.deepEqual(errors, []);
    assert.deepEqual(requests, []);
    console.log("PASS CLI-rendered archives, pagination, no comparable rows, no HTTP");
  } finally {
    await browser.close();
  }
}
(async () => {
  const dir = mkdtempSync(join(tmpdir(), "batch-replay-"));
  try {
    const large = makeReport(dir, "large"),
      empty = makeReport(dir, "excluded");
    for (const engine of [chromium, firefox, webkit]) await test(engine, large, empty);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
