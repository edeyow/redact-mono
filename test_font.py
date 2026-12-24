#!/usr/bin/env python3
"""
Comprehensive HarfBuzz + fontTools verification suite for Redact Mono and Redact Sans.

Verifies, for Redact Mono Regular and Redact Sans Regular and Bold:
  1. Every target secret category redacts accurately under calt=1
  2. ss01=1 (Total Blackout) redacts prefixes, separators, and last 4 CC/SSN digits
  3. ss02=1 (Classified Tape) swaps bar.solid -> bar.hatch
  4. calt=0 leaves every string 100% unredacted
  5. Negative controls (normal code, short hex, semver, @decorators, prose) do NOT misfire
  6. Both .ttf and .woff2 load cleanly in fontTools, have valid COLR/CPAL/name tables,
     and produce identical HarfBuzz shaping results.
  7. What a bar covers never shows in the layout: two secrets of the same length
     take up exactly the same space, whatever their letters are

Usage:
    uv run --with fonttools --with brotli --with uharfbuzz python test_font.py
"""

from __future__ import annotations

import io
import sys
from pathlib import Path

import uharfbuzz as hb
from fontTools.ttLib import TTFont

ROOT = Path(__file__).resolve().parent
FONTS = ("RedactMono-Regular", "RedactSans-Regular", "RedactSans-Bold")
# Geist joins these letters in ordinary text
LIGATURES = {"f_f.liga": "ff", "t_t.liga": "tt", "fi": "fi", "fl": "fl"}


class Shaper:
    def __init__(self, font_bytes: bytes, ttfont: TTFont):
        blob = hb.Blob(font_bytes)
        face = hb.Face(blob)
        self.hb_font = hb.Font(face)
        self.glyph_order = ttfont.getGlyphOrder()
        self.cmap = ttfont.getBestCmap()
        self.rev_cmap = {g: chr(cp) for cp, g in sorted(self.cmap.items(), reverse=True)}

    def shape(self, text: str, features: dict[str, bool] | None = None) -> list[tuple[str, int]]:
        """Each glyph on screen with the width it takes up, kerning included."""
        buf = hb.Buffer()
        buf.add_str(text)
        buf.guess_segment_properties()
        hb.shape(self.hb_font, buf, features or {})
        return [(self.glyph_order[i.codepoint], p.x_advance) for i, p in zip(buf.glyph_infos, buf.glyph_positions)]

    def shape_glyphs(self, text: str, features: dict[str, bool] | None = None) -> list[str]:
        return [glyph for glyph, _ in self.shape(text, features)]

    def render_visual(self, text: str, features: dict[str, bool] | None = None) -> str:
        """Render shaped glyphs as readable ASCII where bar.solid -> '#' and bar.hatch -> '/'."""
        glyphs = self.shape_glyphs(text, features)
        out = []
        for g in glyphs:
            if g == "bar.solid":
                out.append("#")
            elif g == "bar.hatch":
                out.append("/")
            elif g.startswith("state."):
                out.append(f"<{g}>")
            else:
                out.append(LIGATURES.get(g) or self.rev_cmap.get(g, f"[{g}]"))
        return "".join(out)


def assert_visual(
    shaper: Shaper,
    text: str,
    expected: str,
    features: dict[str, bool] | None = None,
    label: str = "",
) -> None:
    actual = shaper.render_visual(text, features)
    if actual != expected:
        raise AssertionError(
            f"FAIL [{label or text}]\n"
            f"  features: {features}\n"
            f"  input:    {text!r}\n"
            f"  expected: {expected!r}\n"
            f"  actual:   {actual!r}"
        )


def verify_tables(name: str) -> tuple[Shaper, Shaper]:
    """Check the files of one font and return shapers for its TTF and its unpacked WOFF2."""
    ttf_path, woff2_path = (ROOT / "dist" / f"{name}.{suffix}" for suffix in ("ttf", "woff2"))
    for path in (ttf_path, woff2_path):
        assert path.exists(), f"Missing {path}"
        copied = ROOT / "docs" / path.name
        assert copied.exists() and copied.read_bytes() == path.read_bytes(), f"{copied} is not the font in dist/"
    assert (ROOT / "OFL.txt").exists(), "Missing OFL.txt in repo root"
    assert (ROOT / "docs" / "OFL.txt").exists(), "Missing OFL.txt in docs/"

    ttf = TTFont(ttf_path)
    woff2 = TTFont(woff2_path)
    family, style = name.replace("Redact", "Redact ").split("-")

    for kind, f in (("ttf", ttf), ("woff2", woff2)):
        for tbl in ("GSUB", "COLR", "CPAL", "GDEF", "hmtx", "name"):
            assert tbl in f, f"{name} {kind} missing {tbl} table"
        assert f["name"].getDebugName(1) == family, f"Unexpected family name in {name} {kind}"
        assert f["name"].getDebugName(2) == style, f"Unexpected style name in {name} {kind}"
        assert f["OS/2"].usWeightClass == {"Regular": 400, "Bold": 700}[style], f"Wrong weight in {name} {kind}"
        assert bool(f["head"].macStyle & 1) == bool(f["OS/2"].fsSelection & 32) == (style == "Bold")
        assert len(f["CPAL"].palettes) == 4, f"Expected 4 CPAL palettes in {name} {kind}"
        # One bar width in every cut, on every custom glyph
        for g in ("bar.solid", "bar.hatch", "bar.solid.fill", "bar.hatch.bg"):
            assert f["hmtx"][g][0] == 600, f"{g} advance width != 600 in {name} {kind}"

    # Verify WOFF2 decodes cleanly back to TTF bytes for HarfBuzz cross-check
    buf = io.BytesIO()
    woff2.flavor = None
    woff2.save(buf)

    return Shaper(ttf_path.read_bytes(), ttf), Shaper(buf.getvalue(), ttf)


def verify_bars_keep_quiet(shaper: Shaper) -> None:
    """
    In Redact Sans "W" is four times as wide as "i". Neither the bars nor the visible letters
    next to them may show which one is underneath, or a screenshot gives the secret away.
    """
    lines = ("To: {}@{}.{} ok", "T sk-{}{}{} T", "V 0xac09{}{}{} V", "Y DB_PASSWORD={}{}{} Y", "PASS=T{}T{}T{}T.")
    hidden = [("WWWW", "MMMMMM", "WM"), ("iiii", "llllll", "il"), ("affl", "offtti", "fi"), ("AVAV", "LYTATo", "Yo")]
    hex_only = [("dddd", "aaaaaaaaa", "bbb"), ("1111", "fffffffff", "fff")]
    for line in lines:
        for features in ({"calt": True}, {"calt": True, "ss01": True}, {"calt": True, "ss02": True}):
            shaped = {tuple(shaper.shape(line.format(*parts), features)) for parts in (hex_only if "0x" in line else hidden)}
            assert len(shaped) == 1, f"The hidden letters change the layout of {line!r} with {features}: {shaped}"
    for shape in ("dddd-dddd-dddd-4242", "ddd-dd-6789", "ddd.ddd.d.dd"):
        assert len({tuple(shaper.shape(shape.replace("d", d))) for d in "0123456789"}) == 1, f"Digits show in {shape}"

    # Geist has "ff", "fi", "fl" and "tt" ligatures. Formed inside a key, they would end the bars there.
    assert_visual(shaper, "sk-offtttfifl12 0xffffttff", "sk-" + "#" * 12 + " 0xffffttff", None, "ligatures in a key")
    assert_visual(shaper, "DB_PASSWORD=affluentffitt", "DB_PASSWORD=" + "#" * 13, None, "ligatures in a password")
    print(f"[PASS] {len(lines) + 3} line shapes look the same whatever is under the bars")


def run_tests(name: str) -> None:
    print(f"== {name}")
    shaper, shaper_woff2 = verify_tables(name)

    calt_on = {"calt": True}
    calt_off = {"calt": False}
    total_blackout = {"calt": True, "ss01": True}
    hatch_mode = {"calt": True, "ss02": True}
    total_hatch = {"calt": True, "ss01": True, "ss02": True}

    # ------------------------------------------------------------------
    # 1. Positive tests under default calt=1 (Smart Prefix-Preserving Mode)
    # ------------------------------------------------------------------
    # Split fake prefixes in source so GitHub secret scanning never flags unit tests
    def tok(*parts: str) -> str:
        return "".join(parts)

    positive_cases: list[tuple[str, str, str]] = [
        # API keys & tokens
        (
            "OpenAI sk-proj",
            tok("sk", "-proj-abc123XYZ987654321"),
            "sk-" + "#" * 23,
        ),
        (
            "OpenAI sk- inside prose with trailing period",
            tok("Use key sk", "-1234567890."),
            "Use key sk-" + "#" * 10 + ".",
        ),
        (
            "Stripe sk_live_",
            tok("sk_live", "_51Nx92kLmPqR8vT2"),
            "sk_live_" + "#" * 16,
        ),
        (
            "Stripe sk_test_ & whsec_",
            tok("sk_test", "_abcd1234 ", "whsec", "_99887766aabb"),
            "sk_test_" + "#" * 8 + " whsec_" + "#" * 12,
        ),
        (
            "GitHub ghp_",
            tok("ghp", "_1234567890abcdefGHIJK"),
            "ghp_" + "#" * 21,
        ),
        (
            "GitHub fine-grained PAT",
            tok("github_pat", "_11ABCDEF0123456789_xyz"),
            "github_pat_" + "#" * 22,
        ),
        (
            "AWS AKIA",
            tok("AKIA", "IOSFODNN7EXAMPLE"),
            "AKIA" + "#" * 16,
        ),
        (
            "Google AIza",
            tok("AIza", "SyDaGmWKa4JsXZ-HjGw7ISLn_3namBGewQe"),
            "AIza" + "#" * 35,
        ),
        (
            "Slack xoxb-",
            tok("xoxb", "-1234567890-abcdef123456"),
            "xoxb-" + "#" * 23,
        ),
        (
            "JWT 3-part token",
            tok("eyJ", "hbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.", "eyJ", "zdWIiOiIxMjM0NTY3ODkwIn0.abc"),
            "eyJ" + "#" * 65,
        ),
        (
            "Bearer header",
            "Authorization: Bearer tok_998877665544332211",
            "Authorization: Bearer " + "#" * 22,
        ),
        (
            "npm / hf / r8 / gsk / re / vercel",
            tok("npm", "_12345678 ", "hf", "_abcdef1234 ", "r8", "_9876543210 ", "gsk", "_aabbccddeeff ", "re", "_1234567890ab ", "vercel", "_xyz98765"),
            "npm_" + "#" * 8 + " hf_" + "#" * 10 + " r8_" + "#" * 10
            + " gsk_" + "#" * 12 + " re_" + "#" * 12 + " vercel_" + "#" * 8,
        ),
        (
            "200-char arbitrary-length API token",
            "sk-" + "aB3_" * 50,
            "sk-" + "#" * 200,
        ),
        # Ethereum / Hex private keys
        (
            "Ethereum 64-char private key",
            tok("0x", "ac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80"),
            "0xac09" + "#" * 60,
        ),
        (
            "Ethereum 40-char address",
            "0x71C7656EC7ab88b098defB751B7401B5f6d8976F",
            "0x71C7" + "#" * 36,
        ),
        # .env / Config secrets
        (
            ".env OPENAI_API_KEY with sk- prefix",
            tok("OPENAI_API_KEY=sk", "-1234567890"),
            "OPENAI_API_KEY=sk-" + "#" * 10,
        ),
        (
            ".env DB_PASSWORD raw value",
            "DB_PASSWORD=supersecretpassword123",
            "DB_PASSWORD=" + "#" * 22,
        ),
        (
            ".env SEED_PHRASE raw value",
            "SEED_PHRASE=alpha_beta_gamma_delta",
            "SEED_PHRASE=" + "#" * 22,
        ),
        (
            ".env quoted STRIPE_SECRET",
            tok('STRIPE_SECRET="whsec', '_abcdef123456"'),
            'STRIPE_SECRET="whsec_' + "#" * 12 + '"',
        ),
        (
            ".env DATABASE_URL with postgres://",
            "DATABASE_URL=postgres://admin:p4ssw0rd@db.prod.io:5432/app",
            "DATABASE_URL=postgres://" + "#" * 34,
        ),
        (
            "Inline postgres:// URI in logs",
            "Connecting to postgres://root:hunter2@10.0.0.5:5432/main",
            "Connecting to postgres://" + "#" * 31,
        ),
        (
            "HTTP header X-API-Key",
            'curl -H "X-API-Key: raw_internal_key_9988" https://api.acme.dev/v2/users',
            'curl -H "X-API-Key: ' + "#" * 21 + '" https://api.acme.dev/v2/users',
        ),
        (
            "JSON apiKey & password",
            '{"apiKey": "my_raw_key_999", "password": "hunter2!"}',
            '{"apiKey": "' + "#" * 14 + '", "password": "' + "#" * 8 + '"}',
        ),
        (
            "JS const password quoted",
            'const password = "top-secret-value";',
            'const password = "' + "#" * 16 + '";',
        ),
        # Values with spaces: covering only the first word would look safe and not be
        (
            "Quoted recovery phrase",
            'MNEMONIC="abandon ability able about above absent" # keep',
            'MNEMONIC="' + "#" * 39 + '" # keep',
        ),
        (
            "Recovery phrase without quotes, in chat",
            "seed phrase: abandon ability able about above absent",
            "seed phrase: " + "#" * 39,
        ),
        (
            "Quoted password with spaces and an apostrophe",
            """{"password": "it's a horse, ok?", "id": 7}""",
            '{"password": "' + "#" * 17 + '", "id": 7}',
        ),
        (
            "Curly quotes, as phones and Macs type them",
            "PASSWORD=\u201cdon\u2019t tell them\u201d ok",
            "PASSWORD=\u201c" + "#" * 15 + "\u201d ok",
        ),
        (
            "Password that starts like a literal",
            "PASSWORD=trueblood99 SECRET=noneofyourbusiness",
            "PASSWORD=" + "#" * 11 + " SECRET=" + "#" * 18,
        ),
        # "true" is in the word list for recovery phrases
        ("Recovery phrase that starts with a literal", 'MNEMONIC="true ability able"', 'MNEMONIC="' + "#" * 17 + '"'),
        ("The same without quotes", "seed phrase: true ability able", "seed phrase: " + "#" * 17),
        ("Passwords that start with a literal", 'PASSWORD="false alarm 99" SECRET=none.of.this', 'PASSWORD="' + "#" * 14 + '" SECRET=' + "#" * 12),
        ("Quoted name of a recovery phrase", '{"recovery phrase": "abandon ability"}', '{"recovery phrase": "' + "#" * 15 + '"}'),
        # Inside quotes, everything up to the closing quote is the value
        *(
            (f"Quoted value: {secret}", f"PASSWORD={quotes[0]}{secret}{quotes[1]} ok", f"PASSWORD={quotes[0]}{'#' * len(secret)}{quotes[1]} ok")
            for quotes, secret in (
                ('""', "(secret) phrase"),
                ('""', "[brackets] {too} <tag>"),
                ('""', "caf\u00e9 secret \u2013 50\u20ac"),
                ('""', "hello'123 more"),
                ('""', "it\u2019s \u201cquoted\u201d inside"),
                ('""', 'escaped \\" quote'),
                ('""', '\\"escaped first'),
                ('""', "ends in a backslash \\\\"),
                ('""', "string"),  # a type name, but here it's the password
                ('""', "secret='test' hunter2"),  # a name and quotes inside the value
                ('""', "token=`a` password: \u201cb\u201d c"),
                ("''", 'say "hi" twice'),
                ("''", 'token="a" password=b c'),
                ("''", "it's me"),
                ("''", "none's business"),  # starts like the word none
                ("''", "l'\u00e9t\u00e9 none"),
                ("\u2018\u2019", "l\u2019\u00e9t\u00e9 none"),
                ("''", "it''s doubled"),  # how YAML and PowerShell write it
                ("''", 'true"'),  # not the word true, that would end with a '
                ("\u201c\u201d", "(don\u2019t) tell"),
                ("\u201e\u201c", "hunter2"),  # German quotes
                ("``", "it's (\"me\") ${too}"),
            )
        ),
        ("Accents without quotes", "PASSWORD=\u00fcber-caf\u00e9 ok", "PASSWORD=#########" + " ok"),
        ("AWS secret key in Python", 'aws_secret_access_key = "wJalr/K7MDENG" # x', 'aws_secret_access_key = "' + "#" * 13 + '" # x'),
        ("AWS session token", "aws_session_token = " + "IQoJb3JpZ2luX2VjEJrwEaCXVz", "aws_session_token = " + "#" * 26),
        ("DB_PASS", "DB_PASS=hunter2", "DB_PASS=" + "#" * 7),
        (
            "AWS credentials file",
            "aws_secret_access_key = " + "wJalrXUtnFEMI/K7MDENG+bPxRfiCY",
            "aws_secret_access_key = " + "#" * 30,
        ),
        # Tokens recognized by their shape
        (
            "Telegram bot token",
            tok("7123456789:", "AAHdqTcvCH1vGWJxfSeofSAs0K5PALDsaw"),
            "7123456789:" + "#" * 34,
        ),
        (
            "Discord bot token",
            tok("MTE2NzQ4OTIxMDM4NDc2", "NDcw.GaBcDe.x7Kf9mPq2vL4nR8tW3yZ1aB5cD8e"),
            "#" * 60,
        ),
        (
            "Discord and Slack webhooks",
            tok("https://discord.com/api/web", "hooks/1167/x7Kf9mPq hooks.slack", ".com/services/T01/B01/x7Kf9m"),
            "https://discord.com/api/webhooks/" + "#" * 13 + " hooks.slack.com/services/" + "#" * 14,
        ),
        (
            "Wallet export: 64 hex digits without 0x",
            "ac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80",
            "ac09" + "#" * 60,
        ),
        (
            "Solana private key",
            "5Kb8kLf9zgWQnogidDA76MzPL6TsZZY36hWXMssSzNydYXYB9KF" + "4wHfRk7mPq2vL4nR8tW3yZ1aB5cD8eF9xK2mP",
            "5Kb8" + "#" * 84,
        ),
        (
            "xAI / Shopify / Notion / Slack app",
            tok("xa", "i-9xK2mPq8vL4nR7tWab shp", "at_9f8e7d6c5b4a nt", "n_9xK2mPq8vL xap", "p-1-A0B1C2"),
            "xai-" + "#" * 18 + " shpat_" + "#" * 12 + " ntn_" + "#" * 10 + " xapp-" + "#" * 8,
        ),
        # Credit Cards & SSN
        (
            "Credit card dashed 4-4-4-4",
            "4242-4242-4242-4242",
            "####-####-####-4242",
        ),
        (
            "Credit card spaced 4-4-4-4",
            "4532 1190 8821 4242",
            "#### #### #### 4242",
        ),
        (
            "Credit card 16 consecutive digits",
            "4242424242424242",
            "############4242",
        ),
        (
            "Amex 15-digit dashed",
            "3782-822463-10005",
            "####-######-10005",
        ),
        (
            "US SSN",
            "SSN: 123-45-6789",
            "SSN: ###-##-6789",
        ),
        # Emails
        (
            "Simple email",
            "founder@startup.io",
            "#" * 18,
        ),
        (
            "Complex email with dot, plus, multi-level TLD, trailing period",
            "Email alice.smith+ops@mail.acme-corp.co.uk.",
            "Email " + "#" * 36 + ".",
        ),
        # IPv4
        (
            "IPv4 standard",
            "192.168.1.42",
            "#" * 12,
        ),
        (
            "IPv4 with port and CIDR",
            "host=10.0.0.1:8080 cidr=172.16.254.1/24",
            "host=" + "#" * 8 + ":8080 cidr=" + "#" * 12 + "/24",
        ),
        # VS Code / Monaco non-breaking space (U+00A0) cases
        (
            "Monaco NBSP YAML password",
            "password:\u00A0hunter2",
            "password:\u00A0" + "#" * 7,
        ),
        (
            "Monaco NBSP JS quoted password",
            'const\u00A0password\u00A0=\u00A0"top-secret-value";',
            'const\u00A0password\u00A0=\u00A0"' + "#" * 16 + '";',
        ),
        (
            "Monaco NBSP HTTP X-API-Key",
            'X-API-Key:\u00A0raw_internal_key_9988',
            'X-API-Key:\u00A0' + "#" * 21,
        ),
        (
            "Monaco NBSP Bearer token",
            "Authorization:\u00A0Bearer\u00A0tok_998877665544332211",
            "Authorization:\u00A0Bearer\u00A0" + "#" * 22,
        ),
        (
            "Monaco NBSP spaced credit card",
            "4532\u00A01190\u00A08821\u00A04242",
            "####\u00A0####\u00A0####\u00A04242",
        ),
        (
            "Monaco NBSP spaced Amex",
            "3782\u00A0822463\u00A010005",
            "####\u00A0######\u00A010005",
        ),
    ]

    for label, text, expected in positive_cases:
        assert_visual(shaper, text, expected, calt_on, f"calt=1 | {label}")
        # Verify WOFF2 shapes identically
        assert_visual(shaper_woff2, text, expected, calt_on, f"woff2 calt=1 | {label}")
        # Verify calt=0 does NOT redact anything
        assert_visual(shaper, text, text, calt_off, f"calt=0 | {label}")

    print(f"[PASS] {len(positive_cases)} positive cases verified (calt=1, woff2, and calt=0)")

    # ------------------------------------------------------------------
    # 2. ss01 (Total Blackout) & ss02 (Classified Hatch Tape) tests
    # ------------------------------------------------------------------
    ss01_cases: list[tuple[str, str, str]] = [
        ("ss01 sk- prefix blacked out", tok("sk", "-proj-abc123XYZ987"), "#" * 20),
        ("ss01 ghp_ prefix blacked out", tok("ghp", "_1234567890abcdef"), "#" * 20),
        ("ss01 0x hex key blacked out", tok("0x", "ac0974bec39a17e36ba4a6b4d238ff944bacb478"), "#" * 42),
        ("ss01 bare hex key blacked out", "ac0974bec39a17e3" * 4, "#" * 64),
        ("ss01 Solana key blacked out", "5Kb8kLf9zgWQ" * 7 + "nogi", "#" * 88),
        ("ss01 CC dashed blacked out", "4242-4242-4242-4242", "#" * 19),
        ("ss01 CC spaced blacked out", "4532 1190 8821 4242", "#" * 19),
        ("ss01 CC NBSP spaced blacked out", "4532\u00A01190\u00A08821\u00A04242", "#" * 19),
        ("ss01 Amex NBSP spaced blacked out", "3782\u00A0822463\u00A010005", "#" * 17),
        ("ss01 CC raw blacked out", "4242424242424242", "#" * 16),
        ("ss01 SSN blacked out", "123-45-6789", "#" * 11),
        ("ss01 postgres:// blacked out", "DATABASE_URL=postgres://user:pass@host/db", "DATABASE_URL=" + "#" * 28),
    ]
    for label, text, expected in ss01_cases:
        assert_visual(shaper, text, expected, total_blackout, label)
        # ss01 + ss02 => all '#' become '/' (bar.hatch)
        assert_visual(shaper, text, expected.replace("#", "/"), total_hatch, f"{label} + ss02")

    # ss02 alone (keeps prefix, hatches bars)
    assert_visual(shaper, "sk-proj-abc123", "sk-" + "/" * 11, hatch_mode, "ss02 sk- hatch")
    assert_visual(shaper, "4242-4242-4242-4242", "////-////-////-4242", hatch_mode, "ss02 CC hatch")
    assert_visual(shaper, "192.168.1.42", "/" * 12, hatch_mode, "ss02 IPv4 hatch")

    print(f"[PASS] {len(ss01_cases) + 3} ss01 / ss02 feature combination tests verified")

    # ------------------------------------------------------------------
    # 3. Negative controls (MUST NOT misfire under calt=1 OR calt+ss01+ss02)
    # ------------------------------------------------------------------
    negative_controls = [
        "const x = 42;",
        "0xff",
        "0x1a2b",
        "0xdeadbeef",
        "function login(user, pass) { return true; }",
        "version = 1.2",
        "release v1.2.3",
        "oid 1.2.3.4.5",
        "badip 1.2.3.4567",
        "tag 1.2.3.4beta",
        "hello world",
        "ask-me-anything task-runner desk-lamp flask-app",
        "sorted(items, key=len)",
        "<Item key={id} />",
        "const password = getPassword();",
        "if (password == expected && token === null) {}",
        "AUTH=false TOKEN=null SECRET=undefined",
        "AUTH=false other TOKEN=true. mnemonic: string, name: string",
        """{"password": "none", 'mnemonic': 'null'} PASSWORD="" SECRET=''""",
        # The quote after these colons closes. It doesn't open a value.
        """{"label": "Password:", "type": "x"} <input placeholder="Password:"/> <input title="Token: " id="y">""",
        "Set `password:` first. `token`: The token. TOKEN=`` secret: `true`",
        "session_token = get_token() aws_session_token = creds.token self.session_token = None",
        "@decorator @override @media @keyframes @types/node @vercel/analytics",
        "foo@bar user@localhost",
        "re_match re_compile re_search",
        "https://github.com/edeyow/redact-mono",
        "date 2026-12-23 phone 555-123-4567",
        "longnum 12345678901234567890",
        "TOKEN_EXPIRY=3600 SECRET_NAME=public_label",
        "seed=42 random.seed(42)",
        "password: string; apiKey: String, token: str = None",
        "function validateMnemonic(mnemonic: string, wordlist: string[]): boolean",
        "--- PASS: TestLogin (0.02s)",
        "commit 054aa9c3f1e2d4b5a69788c7d6e5f4a3b2c1d0e9",
        "at 12:30:45 ratio 1234:5678 MONDAY.jan.2026",
    ]
    for ctrl in negative_controls:
        assert_visual(shaper, ctrl, ctrl, calt_on, f"neg calt=1 | {ctrl}")
        assert_visual(shaper, ctrl, ctrl, total_hatch, f"neg all-on | {ctrl}")
        # Also test every negative control with VS Code / Monaco non-breaking spaces (U+00A0)
        nbsp_ctrl = ctrl.replace(" ", "\u00A0")
        if nbsp_ctrl != ctrl:
            assert_visual(shaper, nbsp_ctrl, nbsp_ctrl, calt_on, f"neg nbsp calt=1 | {ctrl}")
            assert_visual(shaper, nbsp_ctrl, nbsp_ctrl, total_hatch, f"neg nbsp all-on | {ctrl}")

    print(f"[PASS] {len(negative_controls)} negative controls verified (zero false positives)")
    verify_bars_keep_quiet(shaper)


if __name__ == "__main__":
    try:
        for font_name in FONTS:
            run_tests(font_name)
        print("ALL REDACT MONO AND REDACT SANS CHECKS PASSED!")
    except AssertionError as exc:
        print(exc, file=sys.stderr)
        sys.exit(1)
