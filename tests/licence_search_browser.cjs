const { spawn } = require("node:child_process");
const { setTimeout: delay } = require("node:timers/promises");
const assert = require("node:assert/strict");

const [chromePath, origin, profile] = process.argv.slice(2);
const chrome = spawn(chromePath, [
  "--headless=new", "--disable-gpu", "--no-sandbox", "--no-first-run",
  "--remote-debugging-port=0", `--user-data-dir=${profile}`, "about:blank",
], { stdio: ["ignore", "ignore", "pipe"] });

async function main() {
  let endpoint = "";
  chrome.stderr.on("data", data => { endpoint += data.toString(); });
  for (let i = 0; i < 200 && !endpoint.includes("DevTools listening on"); i++) await delay(50);
  const match = endpoint.match(/DevTools listening on ws:\/\/127\.0\.0\.1:(\d+)\//);
  assert.ok(match, `Chrome did not start: ${endpoint}`);
  const target = await fetch(`http://127.0.0.1:${match[1]}/json/new?about:blank`, { method: "PUT" }).then(r => r.json());
  const socket = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((resolve, reject) => {
    socket.addEventListener("open", resolve, { once: true });
    socket.addEventListener("error", reject, { once: true });
  });
  let id = 0;
  const pending = new Map();
  socket.addEventListener("message", event => {
    const message = JSON.parse(event.data);
    if (!message.id || !pending.has(message.id)) return;
    const { resolve, reject } = pending.get(message.id);
    pending.delete(message.id);
    if (message.error) reject(new Error(message.error.message));
    else resolve(message.result);
  });
  function call(method, params = {}) {
    return new Promise((resolve, reject) => {
      const requestId = ++id;
      pending.set(requestId, { resolve, reject });
      socket.send(JSON.stringify({ id: requestId, method, params }));
    });
  }
  async function evaluate(expression) {
    const result = await call("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true });
    if (result.exceptionDetails) {
      const details = result.exceptionDetails;
      throw new Error(`Evaluation failed: ${expression}\n${details.exception?.description || details.text}`);
    }
    return result.result.value;
  }
  async function waitFor(expression) {
    let lastError;
    for (let i = 0; i < 200; i++) {
      try {
        if (await evaluate(expression)) return;
      } catch (error) {
        lastError = error;
      }
      await delay(50);
    }
    throw new Error(`Timed out waiting for ${expression}: ${lastError || ""}`);
  }
  async function navigate(path, expression) {
    await call("Page.navigate", { url: origin + path });
    await waitFor(expression);
  }
  await call("Page.enable");
  await call("Runtime.enable");
  await call("Page.addScriptToEvaluateOnNewDocument", { source: `
    const originalFetch = window.fetch;
    window.fetch = function(url, options) {
      const q = new URL(url, location.origin).searchParams.get("q");
      if (q === "slow") return new Promise(() => {});
      if (q === "offline") return Promise.resolve(new Response("", {status: 503}));
      if (q === "hostile") return Promise.resolve(new Response(JSON.stringify({
        query: q, limit: 20, offset: 0, total: 6, sources: {spdx: "available", localCustom: "disabled"},
        results: [
          {name: "<img src=x onerror=alert(1)>", identifier: "<script>bad</script>", source: "spdx", isDeprecated: false, href: "//evil.example/x"},
          {name: "bad path", identifier: "bad", source: "local-custom", isDeprecated: true, href: "/api/v1/licenses/%2e%2e%2Fadmin"},
          {name: "bad scheme", identifier: "bad2", source: "spdx", isDeprecated: false, href: "javascript:alert(1)"},
          {name: "unexpected route", identifier: "bad3", source: "spdx", isDeprecated: false, href: "/api/v1/spdx/licenses/MIT/json"},
          {name: "normalized traversal", identifier: "bad4", source: "spdx", isDeprecated: false, href: "/api/v1/spdx/licenses/%2e%2e/html"},
          {name: "encoded traversal", identifier: "bad5", source: "spdx", isDeprecated: false, href: "/api/v1/spdx/licenses/%2e%2e%2Fadmin/html"}
        ]
      }), {status: 200, headers: {"Content-Type": "application/json"}}));
      if (q === "pages") {
        const offset = Number(new URL(url, location.origin).searchParams.get("offset") || 0);
        return Promise.resolve(new Response(JSON.stringify({
          query: q, limit: 20, offset, total: 10050, sources: {spdx: "available", localCustom: "available"}, results: []
        }), {status: 200, headers: {"Content-Type": "application/json"}}));
      }
      return originalFetch.call(this, url, options);
    };
  ` });

  await navigate("/license-search", `document.querySelector("#status")?.textContent.includes("Enter a search term")`);
  assert.equal(await evaluate(`document.querySelector('label[for="query"]').textContent`), "Licence name, identifier, or alias");
  await evaluate(`document.querySelector("#query").value = "MIT"; document.querySelector("#search-form").requestSubmit()`);
  await waitFor(`document.querySelectorAll("#results li").length === 2`);
  assert.equal(await evaluate(`location.search`), "?q=MIT");
  assert.equal(await evaluate(`document.querySelectorAll("#results li")[0].textContent.includes("Local custom")`), true);
  await navigate("/license-search?q=Apache", `document.querySelectorAll("#results li").length === 1`);
  const spdxHref = await evaluate(`Array.from(document.querySelectorAll("#results li")).find(li => li.textContent.includes("Source: SPDX")).querySelector("a").getAttribute("href")`);
  assert.equal(spdxHref, "/api/v1/spdx/licenses/Apache-2.0/html");
  await evaluate(`Array.from(document.querySelectorAll("#results li")).find(li => li.textContent.includes("Source: SPDX")).querySelector("a").click()`);
  await waitFor(`location.pathname === ${JSON.stringify(spdxHref)}`);
  assert.equal(await evaluate(`document.contentType`), "text/html");
  assert.equal(await evaluate(`document.body.textContent.includes("Apache License 2.0")`), true);
  await navigate("/license-search?q=Search", `document.querySelector("#results li a")`);
  assert.equal(await evaluate(`document.querySelector("#results li a").textContent`), "View licence JSON");
  await evaluate(`document.querySelector("#results li a").click()`);
  await waitFor(`document.contentType === "application/json" && document.readyState === "complete" && document.body !== null`);
  assert.equal(await evaluate(`JSON.parse(document.body.textContent).canonicalId`), "https://example.test/custom/Local-1.0");
  await navigate("/license-search?q=not-found", `document.querySelector("#status")?.textContent.includes("No matching")`);
  await navigate("/license-search?q=MIT&limit=0", `document.querySelector("#status")?.textContent.includes("Invalid search")`);
  await navigate("/license-search?q=offline", `document.querySelector("#status")?.textContent.includes("temporarily unavailable")`);
  await navigate("/license-search?q=slow", `document.querySelector("#status")?.textContent.includes("Searching")`);
  await navigate("/license-search?q=hostile", `document.querySelectorAll("#results li").length === 6`);
  assert.equal(await evaluate(`document.querySelector("#source-notice").textContent.includes("SPDX only")`), true);
  assert.equal(await evaluate(`document.querySelectorAll("#results img, #results script, #results a").length`), 0);
  assert.equal(await evaluate(`document.querySelector("#results li h2").textContent`), "<img src=x onerror=alert(1)>");
  await navigate("/license-search?q=pages&limit=20", `!document.querySelector("#next")?.hidden`);
  await evaluate(`document.querySelector("#next").click()`);
  await waitFor(`new URLSearchParams(location.search).get("offset") === "20" && !document.querySelector("#previous").hidden`);
  await evaluate(`history.back()`);
  await waitFor(`!new URLSearchParams(location.search).has("offset") && document.querySelector("#previous").hidden`);
  await evaluate(`history.forward()`);
  await waitFor(`new URLSearchParams(location.search).get("offset") === "20" && !document.querySelector("#previous").hidden`);
  await evaluate(`document.querySelector("#query").value = "MIT"; document.querySelector("#search-form").requestSubmit()`);
  await waitFor(`new URLSearchParams(location.search).get("q") === "MIT" && document.querySelectorAll("#results li").length === 2`);
  assert.equal(await evaluate(`new URLSearchParams(location.search).has("offset")`), false);
  await navigate("/license-search?q=pages&limit=20&offset=10000", `!document.querySelector("#previous")?.hidden`);
  assert.equal(await evaluate(`document.querySelector("#next").hidden`), true);
  socket.close();
}

main().catch(error => { console.error(error); process.exitCode = 1; }).finally(() => chrome.kill("SIGTERM"));
