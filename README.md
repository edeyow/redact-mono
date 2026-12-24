# Redact Mono and Redact Sans

**Fonts that draw black bars over API keys, passwords, seed phrases, emails and card numbers while you type them. No JavaScript.**

![A .env file on a shared screen. Left of a scanner bar the secrets are black bars. Right of it the same text is readable.](docs/og-image.png)

**[Try it →](https://edeyow.github.io/redact-mono/)** · **[Chrome extension →](https://github.com/edeyow/redact-mono-extension)**

The rules are compiled into the font files. Your text never changes, only how it's drawn, so this protects screen shares, streams, recordings and screenshots, and nothing else. Copy and paste still gives you the real key.

| | For | Files |
| --- | --- | --- |
| **Redact Mono** | Editors, terminals, code. Built on Geist Mono. | [`.ttf`](dist/RedactMono-Regular.ttf) · [`.woff2`](dist/RedactMono-Regular.woff2) (52 KB) |
| **Redact Sans** | Chat, feeds, dashboards. Built on Geist. | Regular [`.ttf`](dist/RedactSans-Regular.ttf) · [`.woff2`](dist/RedactSans-Regular.woff2) (55 KB), Bold [`.ttf`](dist/RedactSans-Bold.ttf) · [`.woff2`](dist/RedactSans-Bold.woff2) (56 KB) |

## What it covers

| Secret | You type | You see |
| --- | --- | --- |
| API keys and tokens: OpenAI, Anthropic, xAI, Stripe, GitHub, GitLab, AWS, Google, Slack, Supabase, Shopify, npm, PyPI and more | `sk-proj-9xK2mPq8vL4n` | `sk-█████████████████` |
| JWTs, `Bearer` and `Basic` headers | `eyJhbGciOiJIUzI1NiJ9` | `eyJ█████████████████` |
| Values in `.env`, JSON, YAML, `~/.aws/credentials` and HTTP headers | `DB_PASSWORD=hunter2` | `DB_PASSWORD=███████` |
| Seed phrases and quoted passwords, every word | `MNEMONIC="abandon ability"` | `MNEMONIC="███████████████"` |
| Private keys: `0x`, bare hex, Solana | `0xac0974bec39a17e36ba4` | `0xac09████████████████` |
| Telegram and Discord bot tokens, Discord and Slack webhooks | `7123456789:AAHdqTcvCH1v…` | `7123456789:█████████████` |
| Database URLs | `postgres://admin:pass@db/app` | `postgres://█████████████████` |
| Cards and US Social Security numbers | `4532-1190-8821-4242` | `████-████-████-4242` |
| Emails and IPv4 addresses | `founder@startup.io` | `██████████████████` |

It leaves `0xdeadbeef`, `v1.2.3`, `task-runner`, `@types/node`, `AUTH=false`, `password: string` and `sorted(items, key=len)` alone.

### Two switches

- **`ss01` Total Blackout** also hides the prefix, the separators and the last four digits.
- **`ss02` Classified Tape** draws striped bars.

### Four palettes

`0` CIA Ink (black) · `1` Terminal Chalk (for dark backgrounds) · `2` Classified Red · `3` Stealth Amber

## Use it

### On a web page

```css
@font-face {
  font-family: "Redact Mono";
  src: url("RedactMono-Regular.woff2") format("woff2");
  font-display: block; /* never flash the secrets in a fallback font */
}

@font-palette-values --redact-chalk {
  font-family: "Redact Mono";
  base-palette: 1;
}

.logs {
  font-family: "Redact Mono", monospace;
  font-feature-settings: "calt" 1;    /* letter-spacing switches the bars off without this. Add "ss01" 1, "ss02" 1 */
  font-palette: --redact-chalk;       /* leave out for black bars */
  white-space: pre;                   /* a secret that wraps shows its tail */
}
```

### In an app

Install the `.ttf`, pick the font, and switch on ligatures.

- **VS Code, Cursor:** `"editor.fontFamily": "'Redact Mono'"`, `"editor.fontLigatures": "'calt' 1"`, `"editor.wordWrap": "off"`. Put them in a profile called "Screen share".
- **Ghostty:** `font-family = Redact Mono`, `font-feature = +calt`, `font-shaping-break = no-cursor`
- **WezTerm:** `font = wezterm.font 'Redact Mono'`, `harfbuzz_features = { 'calt=1' }`
- **iTerm2:** Settings, Profiles, Text: choose the font and turn on ligatures.
- **Windows Terminal:** `"font": { "face": "Redact Mono", "features": { "calt": 1 } }`

Every app draws text its own way, and we only tested browsers. Try a fake key first.

## What it can't do

- **A key that wraps onto a second line. This is the one to watch for.** Chrome and Safari draw every line on its own, so the font loses track of the key. The rest of it shows, and with a key that has hyphens, like `sk-proj-…`, often all of it. Keep secrets on one line with `white-space: pre`, or turn word wrap off. Firefox doesn't have this problem.
- **Keys on several lines,** like an SSH key or a `.pem` file. The font sees one line at a time, and those lines look like any random text.
- **A name and a value that aren't one piece of text.** The rules stop wherever the style changes (font, size, weight, spacing, language) and at the edge of a box. So a bold `Password:` can't cover a plain `hunter2`, and a label can't cover the table cell or field next to it. Secrets with a shape of their own, like `sk-…` or an email, don't need a name.
- **Text that CSS redraws.** `text-transform: uppercase` or `capitalize` turns `sk-` into `SK-` or `Sk-`, and the font goes by the exact letters. Passwords with a name in front, emails and cards still work there. Nothing works in small caps, in a `::first-line` with its own font, or right behind a bigger `::first-letter`: browsers draw those in pieces.
- **Other alphabets and emoji.** Browsers hand those to the font separately, so in `"пароль 123"` or `"secret 🔑 key"` they stay readable, and so does what comes after. Accents, as in `"café"`, are covered.
- **Symbols in a password without quotes.** The bar stops at the first space, quote, bracket, comma, semicolon, `|`, `\`, `..` or sign like `£`, so `PASSWORD=ab(cd)` shows `(cd)`. If the password starts with one of those, or with `.`, `:` or `=`, all of it shows. In quotes or backticks everything is covered, as long as it doesn't start with a space, another quote or one of `, ; : . ) ] } >`.
- **A value that starts with a key the font knows,** like `sk-… and more`. The bar ends where that key does.
- **Secrets it can't recognize.** A random string, a key written as a list of numbers, or "my password is hunter2". The font goes by how a name ends and what comes right after it: `DB_PASSWORD=hunter2` and `password: hunter2` are covered, but not `PASSWORD_2=hunter2`, `pw: hunter2`, `password:hunter2`, `--password hunter2`, JSON inside a string like `{\"password\": \"hunter2\"}`, or values lined up with extra spaces or a tab. `password = hunter2` needs quotes around the value, because `password = getPassword()` in code looks the same.
- **Anything that reads text instead of pixels:** the clipboard, DevTools, screen readers, PDFs with selectable text.
- **A font that didn't load.** The fallback hides nothing.

If a key was ever on screen uncovered, replace it.

## How it works

The font is a small state machine built from OpenType `calt` rules. A prefix, a key name or an `@` turns its neighbor into a marker glyph, markers spread along the secret, and at the end each marker becomes a bar. The [website](https://edeyow.github.io/redact-mono/#how) plays it back step by step.

- **The rules hang on rare characters** like `=`, `:`, `@` and the end of a prefix. An ordinary letter has almost nothing to check, so a page of text stays fast.
- **Every bar is 600 units wide,** in Redact Sans too, where a W is almost four times as wide as an i. Bars as wide as their letters leave a faint tick at every letter edge. From a screenshot of those ticks, a script picked the right email address out of 372 guesses.

## Build

You need [uv](https://docs.astral.sh/uv/). `build.py` downloads Geist if it isn't there.

```bash
uv run --with fonttools --with brotli --with uharfbuzz python build.py
uv run --with fonttools --with brotli --with uharfbuzz python test_font.py
```

The rules are in `build_fea()` in [`build.py`](build.py). A new token prefix is one line in `api_prefixes`, and one test case in [`test_font.py`](test_font.py).

## License

[SIL Open Font License 1.1](OFL.txt). Based on [Geist and Geist Mono](https://github.com/vercel/geist-font) by Vercel and basement.studio.
