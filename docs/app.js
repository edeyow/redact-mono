/*
 * This script never redacts anything and never edits a secret. The switches are
 * plain inputs that style.css reads with :has(), and the font does the rest.
 * JavaScript copies the window into a second, unredacted layer, moves the
 * scanner across it, and prints what is really in the page.
 */

const $ = (id) => document.getElementById(id);
const all = (selector, root = document) => [...root.querySelectorAll(selector)];
const root = document.documentElement;
const calm = matchMedia("(prefers-reduced-motion: reduce)");
const coarse = matchMedia("(pointer: coarse)");
// Fake keys are joined from pieces so secret scanners don't flag this repository.
const join = (...parts) => parts.join("");
const plural = (n, word) => `${n.toLocaleString("en-US")} ${word}${n === 1 ? "" : "s"}`;

function make(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

/* ================================================================ Two layers, one text */

const stage = $("screen");
const mac = $("mac");
const win = $("win");
const film = make("div", "win win-off");
film.setAttribute("aria-hidden", "true");
film.inert = true;
mac.append(film);

const pads = Object.fromEntries(all(".pad", win).map((pad) => [pad.closest(".doc").dataset.doc, pad]));
let scene = "env";

/* A span may wrap a whole comment or a prompt, never part of a secret: WebKit
   shapes each element separately, so a tag inside KEY=value would stop the match. */
const PROMPT = /^(?:~\/\S+ % |deploy % |main=# )/;
function paint(pre, text, placeholder) {
  const out = document.createDocumentFragment();
  let plain = "";
  const flush = () => {
    if (plain) out.append(plain);
    plain = "";
  };
  if (!text && placeholder) out.append(make("span", "dim ghost", placeholder));
  text.split("\n").forEach((line, i, lines) => {
    const mark = line.startsWith("#") ? line : (PROMPT.exec(line)?.[0] ?? "");
    if (mark) {
      flush();
      out.append(make("span", "dim", mark));
    }
    plain += line.slice(mark.length) + (i < lines.length - 1 ? "\n" : "");
  });
  flush();
  out.append(make("br")); // gives a trailing newline its own line, adds no character
  pre.replaceChildren(out);
}

function paintDoc(name) {
  const text = pads[name].value;
  const numbers = text.split("\n").map((_, i) => i + 1).join("\n");
  for (const doc of all(`[data-doc="${name}"]`, mac)) {
    paint(doc.querySelector(".text"), text, pads[name].placeholder);
    const ln = doc.querySelector(".ln");
    if (ln) ln.textContent = numbers;
  }
}

/* Copy the live window into the film. The markup is identical, so every glyph lands on the same pixel. */
function develop() {
  const copy = win.cloneNode(true);
  for (const node of all("[id], [aria-controls], [aria-labelledby], [for]", copy)) {
    for (const name of ["id", "aria-controls", "aria-labelledby", "for"]) node.removeAttribute(name);
  }
  for (const pad of all(".pad", copy)) pad.remove();
  film.replaceChildren(...copy.childNodes);
  follow();
}

/* The real textarea (or scroller) is the only thing that scrolls. Both layers follow it. */
function follow() {
  const pad = pads[scene];
  const k = coarse.matches ? Math.min(1, $("size").value / 16) : 1; // see "iOS zooms" in style.css
  mac.style.setProperty("--sx", pad ? pad.scrollLeft * k : 0);
  mac.style.setProperty("--sy", pad ? pad.scrollTop * k : 0);
  const [from, to] = [win, film].map((w) => w.querySelector(".scene:not([hidden]) .scroller"));
  if (from && to) to.scrollTo(from.scrollLeft, from.scrollTop);
}

for (const [name, pad] of Object.entries(pads)) {
  pad.addEventListener("input", () => {
    paintDoc(name);
    follow();
    report();
  });
  pad.addEventListener("scroll", follow, { passive: true });
  paintDoc(name);
}
for (const box of all(".scroller", win)) box.addEventListener("scroll", follow, { passive: true });

/* ================================================================ Workspace tabs */

const MENUS = {
  env: ["Code", "File", "Edit", "Selection", "View", "Go"],
  zsh: ["Terminal", "Shell", "Edit", "View", "Window"],
  cloud: ["Safari", "File", "Edit", "View", "History"],
  slack: ["Slack", "File", "Edit", "View", "Go"],
  own: ["Code", "File", "Edit", "Selection", "View", "Go"],
};

/* Arrow keys, Home and End for any tablist. */
function tablist(list, open) {
  const tabs = all("[role=tab]", list);
  for (const tab of tabs) tab.addEventListener("click", () => open(tab));
  list.addEventListener("keydown", (event) => {
    const at = tabs.indexOf(document.activeElement);
    const last = tabs.length - 1;
    const to = { ArrowRight: at === last ? 0 : at + 1, ArrowLeft: at <= 0 ? last : at - 1, Home: 0, End: last }[event.key];
    if (at < 0 || to === undefined) return;
    event.preventDefault();
    open(tabs[to]);
    tabs[to].focus();
  });
  return (selected) => {
    for (const tab of tabs) {
      const on = tab === selected;
      tab.setAttribute("aria-selected", String(on));
      tab.tabIndex = on ? 0 : -1;
      $(tab.getAttribute("aria-controls")).hidden = !on;
    }
  };
}

const markScene = tablist(win.querySelector(".tabs"), openScene);
function openScene(tab) {
  markScene(tab);
  scene = tab.id.slice(2);
  $("menus").replaceChildren(...MENUS[scene].map((text, i) => make(i ? "span" : "b", "", text)));
  develop();
  report();
  readBack(); // Slack is set in Redact Sans
  const strip = tab.parentElement;
  strip.scrollTo({ left: tab.offsetLeft - strip.offsetLeft - (strip.clientWidth - tab.offsetWidth) / 2, behavior: calm.matches ? "auto" : "smooth" });
  if (redact.checked) glide(rest(), 420);
}
/* Park the scanner on a character, not a percentage: this many columns into the first line,
   which is past the readable prefix and part of the way through the bars. */
const SEAM = { env: 28, zsh: 33, cloud: 18, slack: 25, own: 24 };
function rest() {
  const text = win.querySelector(".scene:not([hidden]) .live");
  const box = mac.getBoundingClientRect();
  const start = text.getBoundingClientRect().left + parseFloat(getComputedStyle(text).paddingLeft) - box.left;
  const seam = ((start + SEAM[scene] * size.value * 0.6) / box.width) * 100;
  return Math.min(seam, box.width > 640 ? 76 : 64);
}
$("t-own").addEventListener("click", () => pads.own.focus());

/* ================================================================ Slack: send something */

const msgs = $("msgs");
let sent = 0;
function post(who, text) {
  const item = make("li", who === "You" ? "me" : "");
  const clock = new Date().toLocaleTimeString("en-US", { hour: "2-digit", minute: "2-digit", hour12: false });
  item.append(make("b", "", who), " ", make("small", "", clock));
  for (const line of text.split("\n")) item.append(make("p", "rm live", line || " "));
  msgs.append(item);
  const box = msgs.closest(".scroller");
  box.scrollTop = box.scrollHeight;
  if (scene === "slack") develop();
  report();
}
$("composer").addEventListener("submit", (event) => {
  event.preventDefault();
  const text = pads.slack.value.trim();
  if (!text) return pads.slack.focus();
  pads.slack.value = "";
  paintDoc("slack");
  post("You", text);
  if (sent++ === 0) setTimeout(() => post("Sam", "fyi nothing is redacted on my end. i can read all of that"), 1500);
});
pads.slack.addEventListener("keydown", (event) => {
  if (event.key !== "Enter" || event.shiftKey || event.isComposing) return;
  event.preventDefault();
  $("composer").requestSubmit();
});

/* ================================================================ The scanner */

const grip = $("grip");
const scanner = $("scanner");
let x = 100;
let gliding;

function scan(value) {
  x = Math.min(100, Math.max(0, value));
  stage.style.setProperty("--x", x.toFixed(2));
  grip.setAttribute("aria-valuenow", String(Math.round(x)));
  grip.setAttribute("aria-valuetext", x < 1 ? "Everything exposed" : x > 99 ? "Everything redacted" : `${Math.round(x)}% redacted, the rest exposed`);
}
function glide(value, ms = 300) {
  clearTimeout(gliding);
  if (calm.matches) return scan(value);
  stage.style.setProperty("--glide", `${ms}ms`);
  stage.classList.add("glide");
  scan(value);
  gliding = setTimeout(() => stage.classList.remove("glide"), ms + 80);
}
function halt() {
  clearTimeout(gliding);
  stage.classList.remove("glide");
}

scanner.addEventListener("pointerdown", (event) => {
  if (event.button) return;
  event.preventDefault();
  halt();
  const box = mac.getBoundingClientRect();
  // Dragging the grip or the beam keeps the point you grabbed under the pointer.
  const offset = event.clientX - (box.left + (box.width * x) / 100);
  const move = (e) => scan(((e.clientX - offset - box.left) / box.width) * 100);
  const stop = () => {
    root.classList.remove("dragging");
    scanner.removeEventListener("pointermove", move);
    scanner.removeEventListener("pointerup", stop);
    scanner.removeEventListener("pointercancel", stop);
  };
  root.classList.add("dragging");
  scanner.setPointerCapture(event.pointerId);
  scanner.addEventListener("pointermove", move);
  scanner.addEventListener("pointerup", stop);
  scanner.addEventListener("pointercancel", stop);
  grip.focus({ preventScroll: true });
});
grip.addEventListener("keydown", (event) => {
  const step = event.shiftKey ? 10 : 2;
  const to = {
    ArrowLeft: x - step, ArrowDown: x - step, ArrowRight: x + step, ArrowUp: x + step,
    PageDown: x - 10, PageUp: x + 10, Home: 0, End: 100,
  }[event.key];
  if (to === undefined || event.altKey || event.ctrlKey || event.metaKey) return;
  event.preventDefault();
  halt();
  scan(to);
});

/* ================================================================ The guarded switch, and everything that follows it */

const redact = $("redact");
const title = document.title;
const theme = document.querySelector('meta[name="theme-color"]');

function readBack() {
  const exposed = !redact.checked || $("f-geist").checked;
  document.title = exposed ? "STOP SHARING YOUR SCREEN" : title;
  theme.content = exposed ? "#c8102e" : "#007a33";
  $("caps").setAttribute("aria-pressed", String(redact.checked));

  // The display prints what the browser computed, not what the buttons claim.
  const style = getComputedStyle(win.querySelector(".scene:not([hidden]) .live"));
  const features = style.fontFeatureSettings
    .split(",")
    .map((f) => f.trim())
    .map((f) => (/\d$/.test(f) ? f : `${f} 1`)) // browsers shorten "calt" 1 to "calt"
    .filter((f) => f.includes("calt") || f.endsWith("1"));
  const palette = style.fontPalette ? `\nfont-palette: ${style.fontPalette};` : "";
  $("lcd").textContent = `font-feature-settings:\n  ${features.join(", ")};${palette}\nfont-family: ${style.fontFamily.split(",")[0]};`;
}

redact.addEventListener("change", () => {
  glide(redact.checked ? 100 : 0, 220);
  if (navigator.vibrate) navigator.vibrate(redact.checked ? 18 : [8, 40, 8]);
  $("status").textContent = redact.checked ? "Redaction on. Cleared for screen share." : "Redaction off. Every secret on this page is readable.";
});
$("deck").addEventListener("change", readBack);
$("deck").addEventListener("submit", (event) => event.preventDefault());

/* Alt+Shift+R. Matched on the physical key: on a Mac, Option+Shift+R types a symbol. */
const caps = all(".kc");
const capFor = (event) => caps.find((cap) => (cap.dataset.key === "R" ? event.code === "KeyR" : cap.dataset.key === event.key));
addEventListener("keydown", (event) => {
  capFor(event)?.classList.add("down");
  if (event.code !== "KeyR" || !event.altKey || !event.shiftKey || event.ctrlKey || event.metaKey) return;
  event.preventDefault();
  if (!event.repeat) redact.click();
});
const lift = () => caps.forEach((cap) => cap.classList.remove("down"));
addEventListener("keyup", (event) => {
  capFor(event)?.classList.remove("down");
  if (event.key === "Alt" || event.key === "Shift") caps.at(-1).classList.remove("down"); // some systems drop the letter's own keyup
});
addEventListener("blur", lift);
$("caps").addEventListener("click", () => redact.click());

/* ---------- The speaker. Off until you ask for it. ---------- */

let audio;
$("sound").hidden = !window.AudioContext;
function clack(weight = 1) {
  if ($("sound").getAttribute("aria-pressed") !== "true") return;
  audio ??= new AudioContext();
  const now = audio.currentTime;
  // A burst of filtered noise for the contact, a short low thump for the body behind it.
  const noise = audio.createBufferSource();
  noise.buffer = audio.createBuffer(1, audio.sampleRate * 0.05, audio.sampleRate);
  const data = noise.buffer.getChannelData(0);
  for (let i = 0; i < data.length; i += 1) data[i] = (Math.random() * 2 - 1) * (1 - i / data.length) ** 6;
  const band = new BiquadFilterNode(audio, { type: "bandpass", frequency: 2600 / weight, Q: 0.9 });
  const body = new OscillatorNode(audio, { frequency: 170 / weight });
  body.frequency.exponentialRampToValueAtTime(48, now + 0.09);
  const level = new GainNode(audio, { gain: 0.32 * weight });
  level.gain.exponentialRampToValueAtTime(0.001, now + 0.13);
  noise.connect(band).connect(level).connect(audio.destination);
  body.connect(level);
  noise.start(now);
  body.start(now);
  body.stop(now + 0.14);
}
$("sound").addEventListener("click", () => {
  const on = $("sound").getAttribute("aria-pressed") !== "true";
  $("sound").setAttribute("aria-pressed", String(on));
  $("sound-state").textContent = on ? "on" : "off";
  clack(0.8);
});
redact.addEventListener("change", () => {
  clack(1.7);
  if (!redact.checked) setTimeout(clack, 90, 1);
});
$("deck").addEventListener("change", (event) => event.target !== redact && clack(0.7));

/* ---------- Dial, fader, recorder ---------- */

const inks = all('input[name="palette"]');
document.querySelector(".palette").addEventListener("click", (event) => {
  if (event.target.closest("label, input")) return;
  inks[(inks.findIndex((ink) => ink.checked) + 1) % inks.length].click();
});

const size = $("size");
size.addEventListener("input", () => {
  $("size-out").value = `${size.value} px`;
  root.style.setProperty("--n", size.value);
  follow();
});
/* Start with the largest size that fits a 60-column file in the window. */
function fit() {
  size.value = Math.min(18, Math.max(13, Math.floor((pads.env.clientWidth - 40) / 36)));
  size.dispatchEvent(new Event("input"));
}

let seconds = 0;
const two = (n) => String(n).padStart(2, "0");
function tick() {
  if ($("rec").getAttribute("aria-pressed") === "false") seconds += 1;
  $("rec-time").textContent = `${two(Math.floor(seconds / 60))}:${two(seconds % 60)}`;
  $("clock").textContent = new Date().toLocaleString("en-US", { weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }).replaceAll(",", "");
}
setInterval(tick, 1000);
$("rec").addEventListener("click", () => {
  const paused = $("rec").getAttribute("aria-pressed") === "false";
  $("rec").setAttribute("aria-pressed", String(paused));
  $("rec").title = paused ? "Start the timer again" : "Pause the timer";
  $("rec-label").textContent = paused ? "PAUSED · STILL SHARING" : "REC · SHARING SCREEN";
});

/* ================================================================ Proof */

const encoder = new TextEncoder();

/* What a screen reader, a script or the clipboard would get from the open window. */
function rawText(from = win) {
  if (pads[scene] && scene !== "slack") return from === win ? pads[scene].value : textOf(from.querySelector(".scene:not([hidden]) .text"));
  if (scene === "slack") return all(".msgs p", from).map((p) => p.textContent).join("\n");
  return all(".sheet .grid", from)
    .flatMap((grid) => all("span", grid).map((label) => `${label.textContent}: ${label.nextElementSibling.textContent}`))
    .join("\n");
}
const textOf = (pre) => (pre.querySelector(".ghost") ? "" : pre.textContent);

function report() {
  const text = rawText();
  const same = rawText(film) === text && (!pads[scene] || scene === "slack" || textOf(win.querySelector(".scene:not([hidden]) .text")) === text);
  $("match").textContent = !text
    ? "Both layers are empty. Type something."
    : same
      ? `Same ${plural([...text].length, "character")} on both sides of the scanner.`
      : "The two layers don't match. Please report this.";
  if (!$("printout").hidden) printBytes();
}

function printBytes(head) {
  const text = rawText();
  const bytes = encoder.encode(text);
  const wide = $("printout").clientWidth > 700 ? 16 : 8;
  const rows = [];
  for (let at = 0; at < Math.min(bytes.length, 8192); at += wide) {
    const row = [...bytes.slice(at, at + wide)];
    const hex = row.map((b) => b.toString(16).padStart(2, "0"));
    if (wide === 16 && hex.length > 8) hex.splice(8, 0, "");
    const shown = row.map((b) => (b > 31 && b < 127 ? String.fromCharCode(b) : ".")).join("");
    rows.push(`${at.toString(16).padStart(4, "0")}  ${hex.join(" ").padEnd(wide * 3 + (wide === 16 ? 1 : 0))} ${shown}`);
  }
  $("hex").textContent = rows.join("\n") || "0000  (nothing here yet)";
  $("paper-head").textContent = head ?? `What's really in the page: ${plural([...text].length, "character")}, ${plural(bytes.length, "byte")}. The bars are ink on top.`;
}
function openPrintout(open, head) {
  $("printout").hidden = !open;
  $("print").setAttribute("aria-expanded", String(open));
  $("print").textContent = open ? "Tear it off" : "Print the bytes";
  if (open) printBytes(head);
}
$("print").addEventListener("click", () => openPrintout($("printout").hidden));

async function toClipboard(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    return false;
  }
}
function flash(button, message) {
  button.dataset.label ??= button.textContent;
  button.textContent = message;
  $("status").textContent = message;
  clearTimeout(button.timer);
  button.timer = setTimeout(() => (button.textContent = button.dataset.label), 2600);
}
$("copy").addEventListener("click", async () => {
  const text = rawText();
  if (!text) return flash($("copy"), "Nothing to copy yet");
  if (await toClipboard(text)) {
    flash($("copy"), "Copied, secrets and all");
    return openPrintout(true, `On your clipboard right now: ${plural([...text].length, "character")} of plain text. Paste it somewhere and look.`);
  }
  openPrintout(true, "Your browser blocked the clipboard. This is what it would have copied.");
});

/* ================================================================ The light table */

/* Recorded from HarfBuzz with a message callback, one entry per lookup that changed the buffer:
   [lookup index, name, stage, buffer after it]. "." is an untouched glyph, "#" is bar.solid,
   letters are marker glyphs (g go, t tok, h hex, c cc, @ email_at, r email_r, l email_l). */
const SS01 = "ss01_blackout_prefixes";
const ROLLS = {
  key: {
    text: join("sk", "-proj-9xK2mPq8vL4n"),
    passes: [
      [14, "api_prefix", 1, "..g................."], [15, "api_first", 1, "..gt................"], [16, "api_prefix_done", 1, "...t................"],
      [17, "api_tok_propagate", 2, "...ttttttttttttttttt"],
    ],
    ss01: [39, SS01, 3, "###ttttttttttttttttt"],
    ends: ["...#################", "####################"],
    say: [
      "The font finds sk- at a word boundary with at least six key characters after it, and marks the hyphen. That turns the next character into a marker glyph, state.tok, and the hyphen goes back to normal.",
      "A key character after a marker becomes a marker. The shaper reads left to right and sees what it just changed, so one pass runs the whole key, or a 500-character JWT.",
      "Nothing to do backward. The marker still remembers what kind of secret this is, which is how Total Blackout knows to take the sk- as well.",
    ],
  },
  email: {
    text: "alice@acme.dev",
    passes: [
      [31, "email_seed", 1, ".....@........"], [32, "email_fwd", 2, ".....@rrrrrrrr"], [34, "email_bwd", 3, "lllll@rrrrrrrr"],
    ],
    ends: ["##############", "##############"],
    say: [
      "Emails start in the middle. The @ needs a letter or digit before it, and a domain with a dot and two letters after it.",
      "The domain falls in a single pass, dot included.",
      "The username sits in front of the @. OpenType has one kind of rule that reads right to left, made for Nastaliq calligraphy, and a single pass of it covers a username of any length.",
    ],
  },
  card: {
    text: "4242-4242-4242-4242",
    passes: [[29, "cc_redact", 1, "cccc.cccc.cccc....."]],
    ss01: [39, SS01, 3, "cccc#cccc#cccc#####"],
    ends: ["####.####.####.....", "###################"],
    say: [
      "All sixteen digits and their dashes have to match before anything changes. Then twelve digits flip at once, and the last four never do.",
      "Nothing to pass along. The card rule already reached every digit it wanted.",
      "The digits became state.cc, not state.tok, so a card can't run on into the text beside it. Total Blackout takes the dashes and the last four.",
    ],
  },
  hex: {
    text: "0xac0974bec39a17e36ba4",
    passes: [[19, "hex_key_trigger", 1, "......h..............."], [20, "hex_key_propagate", 2, "......hhhhhhhhhhhhhhhh"]],
    ss01: [39, SS01, 3, "######hhhhhhhhhhhhhhhh"],
    ends: ["......################", "######################"],
    say: [
      "0x plus at least sixteen hex digits. The first four stay readable so you can tell two keys apart. The fifth becomes state.hex.",
      "A hex digit after a marker becomes a marker. One pass, any length.",
      "Nothing to do backward. Total Blackout takes 0xac09 too.",
    ],
  },
  gas: {
    text: "0x5208",
    passes: [],
    ends: ["......", "......"],
    say: [
      "Four hex digits. The rule wants sixteen, so it never fires.",
      "No marker, nothing to pass along.",
      "None of the font's 42 lookups match this string, with ss01 on or off.",
    ],
  },
};
const LAST = "Every marker becomes one glyph, bar.solid. This strip isn't a drawing: it's your browser, typing in Redact Mono.";
const LAST_GAS = "No bar. Gas limits, colors and error codes stay readable. This strip is your browser, typing in Redact Mono.";
const FEA = {
  api_prefix: "sub s k hyphen' lookup to_go\n    @TOK_CHAR @TOK_CHAR @TOK_CHAR @TOK_CHAR @TOK_CHAR @TOK_CHAR;",
  api_first: "sub @GO @TOK_CHAR' lookup to_tok;",
  api_prefix_done: "sub hyphen.go by hyphen;",
  api_tok_propagate: "sub state.tok @TOK_BODY' by state.tok;",
  hex_key_trigger: "sub zero [x X] @HEX @HEX @HEX @HEX @HEX' lookup to_hex\n    @HEX @HEX @HEX @HEX @HEX @HEX @HEX @HEX @HEX @HEX @HEX;",
  hex_key_propagate: "sub state.hex @HEX' by state.hex;",
  cc_redact: "sub @DIGIT' lookup to_cc  ...three more...  hyphen'\n    ...the same twice more...\n    hyphen @DIGIT @DIGIT @DIGIT @DIGIT;",
  email_seed: "sub @ALNUM at' lookup to_email_at\n    @EMAIL_DOM_CHAR @EMAIL_DOM_CHAR @EMAIL_DOM_CHAR @EMAIL_DOM_CHAR\n    period @ALPHA @ALPHA;",
  email_fwd: "sub [state.email_at state.email_r] @EMAIL_DOM_CHAR' by state.email_r;\nsub [state.email_at state.email_r] period' @ALNUM by state.email_r;",
  email_bwd: "rsub @EMAIL_USER_SAFE' [state.email_at state.email_l]\n    by state.email_l;",
  finalize_bars: "sub @ALL_STATES by bar.solid;",
  ss02_hatch_bars: "sub bar.solid by bar.hatch;",
};
const FEA_SS01 = {
  key: "sub s' lookup to_bar k' lookup to_bar hyphen' lookup to_bar state.tok;",
  hex: "sub zero' lookup to_bar [x X]' lookup to_bar\n    @HEX' lookup to_bar  ...three more...  state.hex;",
  card: "sub state.cc hyphen' lookup to_bar state.cc;\nsub state.cc hyphen' lookup to_bar @DIGIT' lookup to_bar  ...three more...;",
};
const MARKS = { g: "go", t: "tok", h: "hex", c: "cc", "@": "@", r: "r", l: "l" };

const strips = all("#strips > li");
const scrub = $("scrub");
let roll = "key";
let at = 0;
let run = [];
let playing;

function load() {
  const { passes, ss01, ends } = ROLLS[roll];
  const [black, hatch] = [$("x-ss01").checked, $("x-ss02").checked];
  run = [...passes];
  if (black && ss01) run.push(ss01);
  const end = ends[Number(black)];
  if (end.includes("#")) {
    run.push([40, "finalize_bars", 4, end]);
    if (hatch) run.push([41, "ss02_hatch_bars", 4, end.replaceAll("#", "/")]);
  }
  scrub.max = run.length;
  scrub.disabled = $("play").disabled = !run.length;
}

function expose(fresh = false) {
  const { text, say } = ROLLS[roll];
  const current = at ? run[at - 1] : null;
  const before = at > 1 ? run[at - 2][3] : ".".repeat(text.length);
  const done = at === run.length;

  strips.forEach((strip, i) => {
    const step = i + 1;
    const ran = run.slice(0, at).filter((pass) => pass[2] <= step).at(-1);
    const own = run.slice(0, at).filter((pass) => pass[2] === step);
    const buffer = ran ? ran[3] : ".".repeat(text.length);
    strip.classList.toggle("later", !done && step > (current?.[2] ?? 0));
    strip.querySelector(".say p").textContent = step < 4 ? say[i] : run.length ? LAST : LAST_GAS;

    const changed = [...buffer].map((mark, n) => fresh && current?.[2] === step && mark !== before[n]);
    const first = changed.indexOf(true);
    strip.querySelector(".frames").replaceChildren(
      ...[...buffer.padEnd(22, " ")].map((mark, n) => {
        const cell = make("span", mark === " " || mark === "." ? "" : mark === "#" ? "bar" : "m", MARKS[mark] ?? (mark === "." ? text[n] : ""));
        if (changed[n]) {
          cell.classList.add("new");
          cell.style.setProperty("--i", n - first);
        }
        return cell;
      }),
    );

    const names = own.map((pass) => `lookup ${pass[0]}  ${pass[1]}`);
    strip.querySelector(".edge").textContent = strip.classList.contains("later")
      ? ""
      : names.length > 2 ? `lookups ${own[0][0]} to ${own.at(-1)[0]}  ${own[0][1]} …` : names.join("   ") || (step > 1 && !run.length ? "nothing matched" : "nothing to do here");
  });

  const inked = run.slice(0, at).map((pass) => pass[1]);
  const final = $("final");
  final.textContent = text;
  final.style.fontFeatureSettings = `"calt" 1, "ss01" ${Number($("x-ss01").checked)}, "ss02" ${Number(inked.includes("ss02_hatch_bars"))}`;

  scrub.value = at;
  scrub.setAttribute("aria-valuetext", current ? `${current[1]}, pass ${at} of ${run.length}` : "Before the first pass");
  $("back").disabled = at === 0;
  $("next").disabled = done;
  $("pass").textContent = !run.length ? "No lookup matches this one." : current ? `Pass ${at} of ${run.length}: ${current[1]}` : `Plain text, ${`${run.length} ${run.length === 1 ? "pass" : "passes"}`} to go`;
  const name = current?.[1] ?? "";
  $("fea").textContent = !run.length ? "# sixteen hex digits needed, four found" : name === SS01 ? FEA_SS01[roll] : (FEA[name] ?? "# nothing has run yet");
  $("fea-note").hidden = !$("fea").textContent.includes("'");
}

function pause() {
  clearTimeout(playing);
  playing = undefined;
  $("play").textContent = "Play";
}
function step(to, fresh = true) {
  at = Math.min(run.length, Math.max(0, to));
  expose(fresh);
}
function play() {
  if (at >= run.length) step(0, false);
  $("play").textContent = "Pause";
  const beat = () => {
    if (at >= run.length) return pause();
    step(at + 1);
    const spread = document.querySelectorAll("#strips .new").length;
    playing = setTimeout(beat, 900 + spread * 26);
  };
  playing = setTimeout(beat, 500);
}
$("strips").style.setProperty("--beat", "26ms");
$("play").addEventListener("click", () => (playing ? pause() : play()));
$("back").addEventListener("click", () => (pause(), step(at - 1, false)));
$("next").addEventListener("click", () => (pause(), step(at + 1)));
scrub.addEventListener("input", () => (pause(), step(Number(scrub.value))));
for (const button of all("[data-roll]")) {
  button.addEventListener("click", () => {
    pause();
    roll = button.dataset.roll;
    for (const other of all("[data-roll]")) other.setAttribute("aria-pressed", String(other === button));
    load();
    if (calm.matches || !run.length) return step(run.length, false);
    step(0, false);
    play();
  });
}
for (const box of [$("x-ss01"), $("x-ss02")]) {
  box.addEventListener("change", () => {
    pause();
    load();
    step(run.length, false);
  });
}

/* ================================================================ The loupe */

const index = $("index");
if (matchMedia("(hover: hover) and (pointer: fine)").matches) {
  const lens = make("div", "lens");
  lens.setAttribute("aria-hidden", "true");
  lens.inert = true;
  lens.append(...index.cloneNode(true).childNodes);
  index.append(lens, make("i", "ring"));
  index.addEventListener("pointermove", (event) => {
    if (event.pointerType === "touch") return;
    const box = index.getBoundingClientRect();
    index.style.setProperty("--lx", `${event.clientX - box.left}px`);
    index.style.setProperty("--ly", `${event.clientY - box.top}px`);
    index.classList.add("looking");
  });
  index.addEventListener("pointerleave", () => index.classList.remove("looking"));
}

/* ================================================================ Setup guides */

$("guide-tabs").hidden = false;
for (const tab of all("#guide-tabs [role=tab]")) {
  const panel = $(tab.getAttribute("aria-controls"));
  panel.setAttribute("role", "tabpanel");
  panel.setAttribute("aria-labelledby", tab.id);
}
const openGuide = tablist($("guide-tabs"), (tab) => openGuide(tab));
openGuide($("g-web"));

for (const button of all("[data-copy]")) {
  button.addEventListener("click", async () => {
    const source = $(button.dataset.copy);
    if (await toClipboard(source.textContent)) return flash(button, "Copied");
    getSelection().selectAllChildren(source);
    flash(button, "Press Ctrl+C");
  });
}

/* ================================================================ First light */

develop();
root.classList.add("ready"); // until now the plain textarea was on screen, redacted by the font alone
report();
tick();
load();
step(run.length, false);
scanner.hidden = false;

/* One moment on load: the file is covered, then the scanner comes in from the right and shows what's under it. */
function begin() {
  fit();
  readBack();
  if (calm.matches) return scan(rest());
  document.fonts.load('15px "Redact Mono"').finally(() =>
    setTimeout(() => {
      if (x === 100 && redact.checked) glide(rest(), 1300);
    }, 450),
  );
}
scan(100);
// Safari can run a deferred script before the stylesheet applies, and everything in begin() measures the page.
const sheet = document.querySelector('link[rel="stylesheet"]');
if (sheet.sheet && getComputedStyle(scanner).position === "absolute") begin();
else addEventListener("load", begin, { once: true });
