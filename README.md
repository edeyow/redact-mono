# Redact Mono

**An OpenType color font that automatically redacts API keys, private keys, emails, IPv4 addresses, credit cards, SSNs, database URIs, and `.env` secrets with CIA-style black bars as you type. Zero JavaScript.**

Built on [Geist Mono](https://vercel.com/font) (SIL OFL 1.1) using a multi-pass `GSUB calt` OpenType state machine + `COLR` v0 / `CPAL` v1 color palettes. Designed for **screen-shares, livestreams, Loom recordings, pair-programming in VS Code/Cursor, terminal demos, and web log viewers**.

> **Live Interactive Specimen & Playground:** [`https://edeyow.github.io/redact-mono/`](https://edeyow.github.io/redact-mono/)
> **Chrome Extension (One-Key `Alt+Shift+R` Screen-Share Panic Button):** [`edeyow/redact-mono-extension`](https://github.com/edeyow/redact-mono-extension)

---

## Honest Threat Model & Limitations

Redact Mono is a **visual redaction layer** inside the font shaper — it never mutates your files, DOM, or clipboard. Know what it protects and what it does not:

| Protects Against (Visual Layer) | Does NOT Protect Against (Data Layer) |
| --- | --- |
| **Screen-shares & livestreams** (Zoom, Meet, Discord, Twitch, OBS) | **Clipboard copy-paste** — copying redacted text still copies the real underlying secrets! |
| **Looms, demos, & tutorials** (accidentally opening `.env` or logs on camera) | **DOM / DevTools / View Source** — HTML text nodes still contain plaintext |
| **Raster screenshots** (PNG / JPEG / MP4 recordings) | **Vector PDFs & selectable text exports** — text layer remains searchable/copyable |
| **Shoulder-surfing** (coffee shops, conferences, open offices) | **Screen readers & accessibility trees** — assistive tech reads the underlying Unicode |
| **Zero-JS web log viewers & dashboards** | **Hard line-wraps mid-token** — OpenType shaping resets across line breaks |

> **Rule of thumb:** Use Redact Mono to prevent accidental *visual* leaks while streaming, presenting, or recording. Always still rotate leaked keys and use proper secret managers / server-side scrubbing for actual data security.

---

## What It Redacts Automatically

No regex engine. No browser extension. No JavaScript. Just HarfBuzz / CoreText / DirectWrite shaping your text in real time:

| Category | Example Input | Default (`calt=1`) | Total Blackout (`ss01=1`) |
| --- | --- | --- | --- |
| **API Keys & Tokens** | `sk-proj-9xK2mPq8vL4n...` | `sk-████████████████████` | `███████████████████████` |
| **Stripe / GitHub / AWS / Slack / Google** | `sk_live_...`, `ghp_...`, `AKIA...`, `xoxb-...`, `AIza...` | Prefix kept + `████████` | Full blackout |
| **JWTs & Auth Headers** | `eyJhbGci...`, `Bearer tok_...` | `eyJ████████████` | Full blackout |
| **Ethereum / Hex Private Keys** | `0xac0974bec39a...` (16+ hex chars) | `0xac09████████████████` | Full blackout |
| **`.env` / JSON / YAML / HTTP Headers** | `DB_PASSWORD=supersecret`, `X-API-Key: ...` | `DB_PASSWORD=███████████` | `DB_PASSWORD=███████████` |
| **Database Credential URIs** | `postgres://admin:pass@db:5432/app` | `postgres://████████████` | Full blackout |
| **Credit Cards & Amex** | `4532-1190-8821-4242` | `████-████-████-4242` | `███████████████████` |
| **US SSNs** | `123-45-6789` | `███-██-6789` | `███████████` |
| **Email Addresses** | `founder@startup.io` | `██████████████████` | `██████████████████` |
| **IPv4 Addresses** | `192.168.1.42` | `████████████` | `████████████` |

### Zero False Positives on Everyday Code
- Short hex constants (`0xff`, `0x1a2b`, `0x5208`, `0xdeadbeef`) stay readable.
- Semantic versions (`v1.2.3`, `version = 1.2`) and OIDs (`1.2.3.4.5`) stay readable.
- Word boundaries (`task-runner`, `ask-me`, `flask-app`, `re_match`) never trigger `sk-` or `re_`.
- Decorators & scoped packages (`@decorator`, `@types/node`, `@vercel/analytics`) never trigger email redaction.
- Code constructs (`sorted(items, key=len)`, `<Item key={id} />`, `const password = getPassword()`, `AUTH=false`, `TOKEN_EXPIRY=3600`) stay untouched.

---

## OpenType Features & `COLR`/`CPAL` Palettes

### Feature Tags
| Tag | Default | Effect |
| --- | --- | --- |
| `calt` | **ON** | Smart CIA redaction (preserves recognizable prefixes & last 4 card digits). Set `"calt" 0` to reveal raw plaintext. |
| `ss01` | OFF | **Total Blackout** — also blacks out prefixes (`sk-`, `ghp_`, `0xac09`, `postgres://`), card/SSN separators, and last 4/5 digits. |
| `ss02` | OFF | **Classified Security Tape** — replaces solid black bars with mathematically tiled 45° diagonal security-hatch bars. Composes cleanly with `ss01`. |

### Built-in Color Palettes (`CPAL` v1)
| Index | Name | Surface | Styling |
| --- | --- | --- | --- |
| `0` | **CIA Ink** | Light | Pitch-black `#0D0D0D` solid bar; `#DC2626` crimson diagonal stripes in `ss02` |
| `1` | **Terminal Chalk** | Dark | Crisp `#ECECE8` bone-white solid bar; `#E11D48` diagonal stripes in `ss02` |
| `2` | **Classified Red** | Light & Dark | Top-secret `#C81E1E` crimson tape with `#991B1B` rails & `#7F1D1D` stripes |
| `3` | **Stealth Amber** | Dark | Obsidian `#16161A` bar with `#F59E0B` amber hazard top/bottom rails & stripes |

---

## Real-World Install & Setup Guides

Download [`dist/RedactMono-Regular.ttf`](./dist/RedactMono-Regular.ttf) (desktop/IDE/terminal) or [`dist/RedactMono-Regular.woff2`](./dist/RedactMono-Regular.woff2) (web, 43 KB).

### 1. Web / CSS
```css
@font-face {
  font-family: "Redact Mono";
  src: url("./RedactMono-Regular.woff2") format("woff2"),
       url("./RedactMono-Regular.ttf") format("truetype");
  font-weight: 400;
  font-style: normal;
  font-display: swap;
}

@font-palette-values --redact-dark {
  font-family: "Redact Mono";
  base-palette: 1; /* 0: Light, 1: Dark, 2: Classified Red, 3: Stealth Amber */
}

.log-viewer {
  font-family: "Redact Mono", monospace;
  font-variant-ligatures: contextual;
  font-feature-settings: "calt" 1;
  font-palette: --redact-dark;
}

/* Optional modes */
.log-viewer.total-blackout { font-feature-settings: "calt" 1, "ss01" 1; }
.log-viewer.security-tape  { font-feature-settings: "calt" 1, "ss02" 1; }
.log-viewer.declassified   { font-feature-settings: "calt" 0; }
```

### 2. VS Code & Cursor (Screen-Share / Livestream Profile)
Create a dedicated **"Streaming / Demo"** profile in VS Code or Cursor so one click turns on automatic redaction across both your editor and integrated terminal:

```json
{
  "editor.fontFamily": "'Redact Mono', 'Geist Mono', monospace",
  "editor.fontLigatures": "'calt' 1",
  "editor.wordWrap": "off",
  "terminal.integrated.fontFamily": "'Redact Mono', 'Geist Mono', monospace",
  "terminal.integrated.fontLigatures.enabled": true
}
```
> **Tip:** Want Total Blackout or Classified Security Tape in your editor? Use `"editor.fontLigatures": "'calt' 1, 'ss01' 1"` or `"'calt' 1, 'ss02' 1"`. Note that Redact Mono explicitly matches both standard spaces (`U+0020`) and Monaco's non-breaking spaces (`U+00A0`), so `password: hunter2`, `Bearer ...`, and spaced credit cards redact cleanly inside VS Code and Cursor.

### 3. Terminals

**Ghostty (`~/.config/ghostty/config`)**
```ini
font-family = "Redact Mono"
font-feature = +calt
# Keep bars whole under the cursor (Ghostty 1.2+)
font-shaping-break = no-cursor
# Optional:
# font-feature = +ss01
# font-feature = +ss02
```

**WezTerm (`~/.wezterm.lua`)**
```lua
local wezterm = require 'wezterm'
return {
  font = wezterm.font({
    family = 'Redact Mono',
    harfbuzz_features = { 'calt=1' }, -- add 'ss01=1' or 'ss02=1' if desired
  }),
}
```

**iTerm2 (macOS)**
1. Install `RedactMono-Regular.ttf` via Font Book.
2. Open **Settings → Profiles → Text**.
3. Set **Font** to `Redact Mono` and check **Use ligatures**.

**Windows Terminal (`settings.json`)**
```json
{
  "profiles": {
    "defaults": {
      "font": {
        "face": "Redact Mono",
        "features": { "calt": 1 }
      }
    }
  }
}
```

### 4. Obsidian, Notion & Browser Overrides (Stylus)
Use the [Stylus](https://add0n.com/stylus.html) browser extension (or Obsidian CSS Snippets in `.obsidian/snippets/redact-mono.css`) to auto-redact code blocks on any web dashboard, cloud console, or note app while screen-sharing:

```css
/* Obsidian snippet or Stylus userstyle (install RedactMono-Regular.ttf locally) */
code, pre, .cm-line, .notion-code-block {
  font-family: "Redact Mono", monospace !important;
  font-variant-ligatures: contextual !important;
  font-feature-settings: "calt" 1 !important;
}
```

---

## How the OpenType State Machine Works

Redact Mono compiles a 4-stage `GSUB` pipeline directly into the font binary (`build.py`):

1. **Prefix & Pattern Triggers:** Contextual substitution lookups detect API key prefixes (with strict word-boundary `ignore sub` guards and minimum lookahead), `0x` + 16+ hex keys, database URIs, `.env`/JSON/YAML/HTTP secret keys, credit cards, SSNs, `@` email anchors, and 4-octet IPv4 addresses.
2. **Single-Pass Arbitrary-Length Propagation:** Because OpenType evaluates each `ChainContextSubst` lookup left-to-right over the live glyph buffer, a single rule (`sub state.tok @TOK_BODY' by state.tok;`) cascades across 500-character JWTs or API keys in **one lookup pass**, stopping cleanly at whitespace, quotes, or sentence-ending punctuation. Email usernames propagate backward through 24 chained reverse lookups (`email_bwd_01`..`email_bwd_24`).
3. **Typed State Isolation + `ss01`:** Eight distinct internal state glyphs (`state.tok`, `state.env`, `state.hex`, `state.cc`, `state.email_at`, `state.email_l`, `state.email_r`, `state.ip`) prevent cross-category bleed and allow `ss01` (Total Blackout) to black out adjacent prefixes and card tails right before collapse.
4. **Final Collapse + `COLR` v0 / `CPAL` v1 + `ss02`:** All internal states collapse to `bar.solid` (width `600`, drawn from `-30` to `630` for a 60-unit horizontal overlap that eliminates subpixel seams across sizes and display densities). Enabling `ss02` swaps `bar.solid` → `bar.hatch`, whose 45° stripes have period `300 = 600 / 2` for mathematically seamless tiling across arbitrary lengths.

---

## Build & Verify from Source

Requires [`uv`](https://docs.astral.sh/uv/) (Python + `fonttools`, `brotli`, `uharfbuzz` are fetched automatically; `GeistMono-Variable.ttf` is automatically downloaded if not present locally):

```bash
# Build dist/RedactMono-Regular.ttf and .woff2 (and mirror to docs/)
uv run --with fonttools --with brotli --with uharfbuzz python build.py

# Run 77 HarfBuzz + fontTools assertions (positive cases, Monaco U+00A0 NBSP, ss01/ss02, negative controls)
uv run --with fonttools --with brotli --with uharfbuzz python test_font.py
```

---

## License

Font binaries and source modifications are licensed under the **SIL Open Font License, Version 1.1** (see [`OFL.txt`](./OFL.txt)). Based on **Geist Mono** by Vercel.
