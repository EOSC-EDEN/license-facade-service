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
      const timer = setTimeout(() => {
        pending.delete(requestId);
        reject(new Error(`DevTools ${method} timed out`));
      }, 10000);
      pending.set(requestId, {
        resolve: value => { clearTimeout(timer); resolve(value); },
        reject: error => { clearTimeout(timer); reject(error); },
      });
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
  async function waitFor(expression, timeout = 10000) {
    let lastError;
    const deadline = Date.now() + timeout;
    do {
      try {
        if (await evaluate(expression)) return;
      } catch (error) {
        lastError = error;
      }
      await delay(50);
    } while (Date.now() < deadline);
    let state;
    try {
      state = await evaluate(`({
        url: location.href,
        readyState: document.readyState,
        contentType: document.contentType,
        status: document.querySelector("#status")?.textContent,
        results: document.querySelectorAll("#results li").length,
        previous: document.querySelector("#previous")?.outerHTML ?? null,
        next: document.querySelector("#next")?.outerHTML ?? null
      })`);
    } catch (error) {
      state = `unavailable: ${error.message}`;
    }
    throw new Error(`Timed out waiting for ${expression}\nPage: ${JSON.stringify(state)}${lastError ? `\nLast error: ${lastError.message}` : ""}`);
  }
  function pageReady(path, expression) {
    return `location.href === ${JSON.stringify(new URL(path, origin).href)} &&
      document.readyState === "complete" && document.body !== null && (${expression})`;
  }
  function enabledLink(selector) {
    return `(() => {
      const link = document.querySelector(${JSON.stringify(selector)});
      return !!link && !link.hidden && !link.closest("[hidden]") &&
        link.hasAttribute("href") && link.getAttribute("aria-disabled") !== "true";
    })()`;
  }
  function rendered(total, count) {
    return `document.querySelector("#status")?.textContent === ${JSON.stringify(`${total} matching licence${total === 1 ? "" : "s"} found.`)} &&
      document.querySelectorAll("#results li").length === ${count}`;
  }
  async function waitForPage(path, expression) {
    await waitFor(pageReady(path, expression));
  }
  async function navigate(path, expression) {
    const navigation = await call("Page.navigate", { url: new URL(path, origin).href });
    if (navigation.errorText) throw new Error(`Navigation to ${path} failed: ${navigation.errorText}`);
    await waitForPage(path, expression);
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

  const formReady = `document.querySelector("#query") && !document.querySelector("#query").disabled &&
    document.querySelector('#search-form button[type="submit"]') && !document.querySelector('#search-form button[type="submit"]').disabled`;
  await navigate("/license-search", `${formReady} && document.querySelector("#status")?.textContent.includes("Enter a search term")`);
  assert.equal(await evaluate(`document.querySelector('label[for="query"]').textContent`), "Licence name, identifier, or alias");
  await evaluate(`document.querySelector("#query").value = "MIT"; document.querySelector("#search-form").requestSubmit()`);
  await waitForPage("/license-search?q=MIT", `${formReady} && ${rendered(2, 2)}`);
  assert.equal(await evaluate(`location.search`), "?q=MIT");
  assert.equal(await evaluate(`document.querySelectorAll("#results li")[0].textContent.includes("Local custom")`), true);
  await navigate("/license-search?q=Apache", `${rendered(1, 1)} && ${enabledLink("#results li a")}`);
  const spdxHref = await evaluate(`Array.from(document.querySelectorAll("#results li")).find(li => li.textContent.includes("Source: SPDX")).querySelector("a").getAttribute("href")`);
  assert.equal(spdxHref, "/api/v1/spdx/licenses/Apache-2.0/html");
  await evaluate(`Array.from(document.querySelectorAll("#results li")).find(li => li.textContent.includes("Source: SPDX")).querySelector("a").click()`);
  await waitForPage(spdxHref, `document.contentType === "text/html" && document.body.textContent.includes("Apache License 2.0")`);
  assert.equal(await evaluate(`document.contentType`), "text/html");
  assert.equal(await evaluate(`document.body.textContent.includes("Apache License 2.0")`), true);
  await navigate("/license-search?q=Search", `${rendered(4, 4)} && ${enabledLink("#results li a")}`);
  assert.equal(await evaluate(`document.querySelector("#results li a").textContent`), "View licence JSON");
  const customHref = await evaluate(`document.querySelector("#results li a").getAttribute("href")`);
  await evaluate(`document.querySelector("#results li a").click()`);
  await waitForPage(customHref, `document.contentType === "application/json"`);
  assert.equal(await evaluate(`JSON.parse(document.body.textContent).canonicalId`), "https://example.test/custom/Local-1.0");
  await navigate("/license-search?q=not-found", `document.querySelector("#status")?.textContent.includes("No matching")`);
  await navigate("/license-search?q=MIT&limit=0", `document.querySelector("#status")?.textContent.includes("Invalid search")`);
  await navigate("/license-search?q=offline", `document.querySelector("#status")?.textContent.includes("temporarily unavailable")`);
  await navigate("/license-search?q=slow", `document.querySelector("#status")?.textContent.includes("Searching")`);
  await navigate("/license-search?q=hostile", rendered(6, 6));
  assert.equal(await evaluate(`document.querySelector("#source-notice").textContent.includes("SPDX only")`), true);
  assert.equal(await evaluate(`document.querySelectorAll("#results img, #results script, #results a").length`), 0);
  assert.equal(await evaluate(`document.querySelector("#results li h2").textContent`), "<img src=x onerror=alert(1)>");
  const firstPage = "/license-search?q=pages&limit=20";
  const secondPage = "/license-search?q=pages&limit=20&offset=20";
  const pageResults = rendered(10050, 0);
  const firstPageReady = `${pageResults} && ${enabledLink("#next")} &&
    new URL(document.querySelector("#next").href).searchParams.get("offset") === "20"`;
  const secondPageReady = `${pageResults} && ${enabledLink("#previous")} && ${enabledLink("#next")} &&
    new URL(document.querySelector("#next").href).searchParams.get("offset") === "40"`;
  await navigate(firstPage, firstPageReady);
  await evaluate(`document.querySelector("#next").click()`);
  await waitForPage(secondPage, secondPageReady);
  await evaluate(`history.back()`);
  await waitForPage(firstPage, `${firstPageReady} && document.querySelector("#previous")?.hidden === true`);
  await evaluate(`history.forward()`);
  await waitForPage(secondPage, secondPageReady);
  await waitForPage(secondPage, `${secondPageReady} && ${formReady}`);
  await evaluate(`document.querySelector("#query").value = "MIT"; document.querySelector("#search-form").requestSubmit()`);
  await waitForPage("/license-search?q=MIT&limit=20", `${rendered(2, 2)} && ${formReady}`);
  assert.equal(await evaluate(`new URLSearchParams(location.search).has("offset")`), false);
  await navigate("/license-search?q=pages&limit=20&offset=10000", `${pageResults} && ${enabledLink("#previous")} &&
    document.querySelector("#next")?.hidden === true`);
  assert.equal(await evaluate(`document.querySelector("#next").hidden`), true);
  socket.close();
}

main().catch(error => { console.error(error); process.exitCode = 1; }).finally(() => chrome.kill("SIGTERM"));
