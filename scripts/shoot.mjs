// Headless Chrome over CDP (no dependencies): screenshots each view at 1920/1440/1366/390, reports console errors,
// CSP violations and horizontal overflow. SIZES=1440,390 limits widths; VIEWPORT=1 keeps the window height instead of the full page; LIVE=1 ticks the live-model box; ASK=... sets the question. usage: node scripts/shoot.mjs <baseUrl> <outDir> [theme] [views,comma]
import { spawn } from "node:child_process";
import { mkdirSync, writeFileSync } from "node:fs";

const [base, outArg, theme = "dark", onlyViews] = process.argv.slice(2);
import { resolve } from "node:path";
const out = resolve(outArg);
mkdirSync(out, { recursive: true });
const CHROME = process.env.CHROME || "C:/Program Files/Google/Chrome/Application/chrome.exe";
const port = 9344;
const chrome = spawn(CHROME, ["--headless=new", `--remote-debugging-port=${port}`, "--disable-gpu", "--hide-scrollbars", "--user-data-dir=" + out + "/.profile", "about:blank"], { stdio: "ignore" });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let targets;
for (let i = 0; i < 60; i++) { try { targets = await (await fetch(`http://127.0.0.1:${port}/json`)).json(); if (targets.length) break; } catch {} await sleep(200); }
const ws = new WebSocket(targets.find((t) => t.type === "page").webSocketDebuggerUrl);
await new Promise((r) => (ws.onopen = r));
let id = 0; const pending = new Map(); const problems = [];
ws.onmessage = (m) => {
  const d = JSON.parse(m.data);
  if (d.id && pending.has(d.id)) { pending.get(d.id)(d.result ?? d.error); pending.delete(d.id); return; }
  if (d.method === "Runtime.exceptionThrown") problems.push("exception: " + d.params.exceptionDetails.text + " " + (d.params.exceptionDetails.exception?.description ?? ""));
  if (d.method === "Runtime.consoleAPICalled" && ["error", "warning"].includes(d.params.type)) problems.push("console." + d.params.type + ": " + d.params.args.map((a) => a.value ?? a.description).join(" "));
  if (d.method === "Log.entryAdded" && ["error", "warning"].includes(d.params.entry.level)) problems.push("log." + d.params.entry.level + ": " + d.params.entry.text + " " + (d.params.entry.url ?? ""));
};
const send = (method, params = {}) => new Promise((r) => { const i = ++id; pending.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
await send("Page.enable"); await send("Runtime.enable"); await send("Log.enable");
const ev = async (expr) => { const r = await send("Runtime.evaluate", { expression: expr, awaitPromise: true, returnByValue: true }); return r?.result?.value; };
const waitFor = async (cond, ms = 90000) => { const t = Date.now(); while (Date.now() - t < ms) { if (await ev(cond)) return true; await sleep(250); } console.log("  timeout waiting for", cond.slice(0, 90)); return false; };

const setVal = (sel, v) => `(()=>{const e=document.querySelector(${JSON.stringify(sel)});const p=e.tagName==='TEXTAREA'?HTMLTextAreaElement.prototype:HTMLInputElement.prototype;Object.getOwnPropertyDescriptor(p,'value').set.call(e,${JSON.stringify(v)});e.dispatchEvent(new Event('input',{bubbles:true}));return true})()`;
const clickText = (txt, sel = "button,a") => `(()=>{const e=[...document.querySelectorAll(${JSON.stringify(sel)})].find(x=>x.textContent.trim().startsWith(${JSON.stringify(txt)})&&!x.disabled);if(!e)return false;e.click();return true})()`;

const ALL_SIZES = [[1920, 1080, "1920"], [1440, 900, "1440"], [1366, 768, "1366"], [390, 844, "390"]];
const SIZES = process.env.SIZES ? ALL_SIZES.filter((x) => process.env.SIZES.split(",").includes(x[2])) : ALL_SIZES;
const VIEWS = (onlyViews ? onlyViews.split(",") : ["playground", "evaluation", "about"]);
const ASK = process.env.ASK || "Which payment details must I include when reporting a duplicate charge?";
const report = [];

for (const [w, hgt, tag] of SIZES) {
  await send("Emulation.setDeviceMetricsOverride", { width: w, height: hgt, deviceScaleFactor: 1, mobile: w < 500 });
  for (const view of VIEWS) {
    await send("Page.navigate", { url: `${base}/#${view}` });
    await sleep(500);
    await ev(`localStorage.setItem('ns-theme','${theme}');document.documentElement.dataset.theme='${theme}';true`);
    await send("Page.navigate", { url: `${base}/?t=${Date.now()}#${view}` });
    await waitFor(`!!document.querySelector('main .card, main .grid, main .tiles, main .err')`);
    if (view === "playground") {
      await ev(setVal("#q", ASK));
      if (process.env.LIVE) await ev(`(()=>{const c=document.querySelector('#live');if(c&&!c.disabled&&!c.checked)c.click();return true})()`);
      await ev(`document.querySelector("form button[type=submit]").click()`);
      await waitFor(`!!document.querySelector('.answer-text') && !document.querySelector('[aria-busy=true]')`);
      await sleep(1200);
    } else if (view === "evaluation") { await waitFor(`!!document.querySelector('table')`); await sleep(500); }
    else if (process.env.ACTION && view === process.env.ACTION.split(":")[0]) { await ev(process.env.ACTION.split(":").slice(1).join(":")); await sleep(1500); }
    else await sleep(700);
    const overflow = await ev(`document.documentElement.scrollWidth - window.innerWidth`);
    const height = await ev(`Math.ceil(document.documentElement.scrollHeight)`);
    if (!process.env.VIEWPORT) await send("Emulation.setDeviceMetricsOverride", { width: w, height: Math.min(height, 6000), deviceScaleFactor: 1, mobile: w < 500 });
    await sleep(300);
    const shot = await send("Page.captureScreenshot", { format: "png" });
    writeFileSync(`${out}/${view}-${tag}-${theme}.png`, Buffer.from(shot.data, "base64"));
    await send("Emulation.setDeviceMetricsOverride", { width: w, height: hgt, deviceScaleFactor: 1, mobile: w < 500 });
    report.push(`${view} ${tag}: overflow ${overflow}px, height ${height}px`);
  }
}
console.log(report.join("\n"));
console.log(problems.length ? "PROBLEMS:\n" + [...new Set(problems)].join("\n") : "no console errors, warnings or CSP violations");
ws.close(); chrome.kill();
process.exit(0);
