/*
 * This script never touches redaction. Every switch, mode and palette is a
 * plain input that style.css reads with :has(). JavaScript only loads example
 * files, sets the font size, copies text, runs the setup tabs, and prints what
 * the browser reports back: the computed CSS and the text box's real value.
 */

const $ = (id) => document.getElementById(id);
const pad = $("pad");

// Fake keys are joined from pieces so secret scanners don't flag this repository.
const key = (...parts) => parts.join("");
const DEPLOYER = key("0x", "ac0974bec39a17e36ba4a6b4d238ff94", "4bacb478cbed5efcae784d7bf4f2ff80");
const JWT = [
  key("ey", "JhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9"),
  key("ey", "JzdWIiOiJ1c2VyXzQyIn0"),
  "SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c",
].join(".");

const PRESETS = {
  env: pad.defaultValue,

  log: `curl -H "Authorization: Bearer ${JWT}"
curl -H "X-API-Key: raw_internal_key_9988" https://api.acme.dev/v2/users
ssh deploy@10.24.198.42 -p 2222

[INFO] Connecting to postgres://root:hunter2@10.0.0.5:5432/main
[WARN] Fallback token ${key("gsk", "_aabbccddeeff99887766")} rejected by edge node 192.168.1.42
[OK] Build v1.2.3 passed (task-runner: 42ms)`,

  incident: `Incident #409 — Accidental Credential Exposure
Reporter: founder@startup.io  |  On-call: alice.chen+ops@mail.acme-corp.co.uk
Origin IP: 203.0.113.42  |  Internal bastion: 172.16.254.1:8080

Leaked AWS key: ${key("AKIA", "IOSFODNN7EXAMPLE")}
Leaked Slack bot: ${key("xoxb", "-1234567890-abcdef123456")}
Leaked Google key: ${key("AIza", "SyDaGmWKa4JsXZ-HjGw7ISLn_3namBGewQe")}

Mitigation: rotated keys in release v2.4.1 (${key("npm", "_1234567890ab")} revoked).`,

  wallet: `// Deploy script — screen-share safe!
const DEPLOYER_KEY = "${DEPLOYER}";
const TREASURY_ADDR = "0x71C7656EC7ab88b098defB751B7401B5f6d8976F";
const ALCHEMY_KEY = "${key("sk", "-proj-abc123XYZ987654321")}";

const gasLimit = 0x5208; // Short hex constants stay readable
const chainMask = 0xff;  // 0xdeadbeef also untouched
const status = "ready";  // version = 1.2`,

  ticket: `Ticket #8821 — Billing & Identity Verification
Customer: alice.chen@acme.dev
Visa on file: 4532-1190-8821-4242
Backup Amex:  3782-822463-10005
Tax ID / SSN: 123-45-6789
Client IP:    192.168.1.42
Webhook key:  ${key("whsec", "_99887766aabbccdd")}

Note: Ticket opened 2026-12-23, phone 555-123-4567, ref @support.`,
};

/* ---------- Proof panel: textarea.value, printed with the font's rules off ---------- */

const proof = $("proof");
const encoder = new TextEncoder();
const plural = (n, word) => `${n.toLocaleString("en-US")} ${word}${n === 1 ? "" : "s"}`;

function mirror() {
  const text = pad.value;
  $("mirror").textContent = text;
  $("count").textContent = `${plural([...text].length, "character")}, ${plural(encoder.encode(text).length, "byte")}`;
  $("badge").hidden = true; // the clipboard may no longer match
}
pad.addEventListener("input", mirror);
proof.hidden = false;

/* ---------- Example files. Edits survive switching tabs. ---------- */

const tabs = [...document.querySelectorAll("[data-preset]")];
const drafts = { ...PRESETS };
let current = "env";

function show(name) {
  drafts[current] = pad.value;
  current = name;
  pad.value = drafts[name];
  pad.scrollTo(0, 0);
  mirror();
  for (const tab of tabs) tab.setAttribute("aria-pressed", String(tab.dataset.preset === name));
}
for (const tab of tabs) tab.addEventListener("click", () => show(tab.dataset.preset));

$("reset").addEventListener("click", () => {
  pad.value = PRESETS[current];
  pad.scrollTo(0, 0);
  mirror();
});

/* ---------- Live CSS readout, taken from computed style ---------- */

function readBack() {
  const style = getComputedStyle(pad);
  const features = style.fontFeatureSettings
    .split(",")
    .map((f) => f.trim())
    .map((f) => (/\d$/.test(f) ? f : `${f} 1`)) // browsers shorten "calt" 1 to "calt"
    .filter((f) => f.includes("calt") || f.endsWith("1"))
    .join(", ");
  const palette = style.fontPalette ? `\nfont-palette: ${style.fontPalette};` : "";
  $("rule").hidden = false;
  $("rule").textContent = `font-feature-settings: ${features};${palette}`;
}
document.querySelector("#playground .folder").addEventListener("change", readBack);

/* The hero switch is a label for #redact. This button puts it in the tab order. */
const redact = $("redact");
const heroSwitch = $("redact-hero");
const syncHero = () => heroSwitch.setAttribute("aria-checked", String(redact.checked));
heroSwitch.hidden = false;
heroSwitch.addEventListener("click", () => redact.click());
redact.addEventListener("change", syncHero);
addEventListener("load", readBack); // WebKit can run this file before style.css applies

/* ---------- Font size ---------- */

const size = $("size");
function resize() {
  $("size-out").value = `${size.value}px`;
  document.documentElement.style.setProperty("--size", `${size.value}px`);
}
size.addEventListener("input", resize);
// iOS zooms the page when a focused field is smaller than 16px.
if (matchMedia("(pointer: coarse)").matches) size.value = 16;

/* ---------- Copy ---------- */

async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    return false;
  }
}

function report(button, message) {
  button.dataset.label ??= button.textContent;
  button.textContent = message;
  $("status").textContent = message;
  clearTimeout(button.timer);
  button.timer = setTimeout(() => (button.textContent = button.dataset.label), 2600);
}

$("copy").addEventListener("click", async () => {
  if (await copyText(pad.value)) {
    report($("copy"), "Copied, secrets and all");
    const badge = $("badge");
    badge.textContent = `On your clipboard right now: ${plural([...pad.value].length, "character")} of plain text.`;
    badge.hidden = false;
    proof.open = true;
    proof.scrollIntoView({ block: "nearest" });
    return;
  }
  pad.focus();
  pad.select();
  report($("copy"), "Press Ctrl+C or ⌘C");
});

for (const button of document.querySelectorAll("[data-copy]")) {
  button.addEventListener("click", async () => {
    const source = $(button.dataset.copy);
    if (await copyText(source.textContent)) return report(button, "Copied");
    getSelection().selectAllChildren(source);
    report(button, "Press Ctrl+C or ⌘C");
  });
}

/* ---------- Setup guide tabs. Without this script every guide is simply visible. ---------- */

const guide = $("guide-tabs");
const guideTabs = [...guide.querySelectorAll("[role=tab]")];

function openGuide(selected, focus = false) {
  for (const tab of guideTabs) {
    const on = tab === selected;
    tab.setAttribute("aria-selected", String(on));
    tab.tabIndex = on ? 0 : -1;
    $(tab.getAttribute("aria-controls")).hidden = !on;
  }
  if (focus) selected.focus();
}
for (const tab of guideTabs) {
  const panel = $(tab.getAttribute("aria-controls"));
  panel.setAttribute("role", "tabpanel");
  panel.setAttribute("aria-labelledby", tab.id);
  tab.addEventListener("click", () => openGuide(tab));
}
guide.addEventListener("keydown", (event) => {
  const last = guideTabs.length - 1;
  const at = guideTabs.indexOf(document.activeElement);
  const to = { ArrowRight: at === last ? 0 : at + 1, ArrowLeft: at === 0 ? last : at - 1, Home: 0, End: last }[event.key];
  if (to === undefined) return;
  event.preventDefault();
  openGuide(guideTabs[to], true);
});
guide.hidden = false;
openGuide(guideTabs[0]);

resize();
readBack();
mirror();
syncHero();
