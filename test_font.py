#!/usr/bin/env python3
"""
Comprehensive HarfBuzz + fontTools verification suite for Redact Mono.

Verifies:
  1. Every target secret category redacts accurately under calt=1
  2. ss01=1 (Total Blackout) redacts prefixes, separators, and last 4 CC/SSN digits
  3. ss02=1 (Classified Tape) swaps bar.solid -> bar.hatch
  4. calt=0 leaves every string 100% unredacted
  5. Negative controls (normal code, short hex, semver, @decorators, prose) do NOT misfire
  6. Both .ttf and .woff2 load cleanly in fontTools, have valid COLR/CPAL/name tables,
     and produce identical HarfBuzz shaping results.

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
TTF_PATH = ROOT / "dist" / "RedactMono-Regular.ttf"
WOFF2_PATH = ROOT / "dist" / "RedactMono-Regular.woff2"
DOCS_TTF_PATH = ROOT / "docs" / "RedactMono-Regular.ttf"
DOCS_WOFF2_PATH = ROOT / "docs" / "RedactMono-Regular.woff2"

BAR_GLYPHS = {"bar.solid", "bar.hatch"}


class Shaper:
    def __init__(self, font_bytes: bytes, ttfont: TTFont):
        blob = hb.Blob(font_bytes)
        face = hb.Face(blob)
        self.hb_font = hb.Font(face)
        self.glyph_order = ttfont.getGlyphOrder()
        self.cmap = ttfont.getBestCmap()
        self.rev_cmap = {g: chr(cp) for cp, g in self.cmap.items() if 32 <= cp < 127}
        if 0x00A0 in self.cmap:
            self.rev_cmap[self.cmap[0x00A0]] = "\u00A0"

    def shape_glyphs(self, text: str, features: dict[str, bool] | None = None) -> list[str]:
        buf = hb.Buffer()
        buf.add_str(text)
        buf.guess_segment_properties()
        hb.shape(self.hb_font, buf, features or {})
        return [self.glyph_order[info.codepoint] for info in buf.glyph_infos]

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
                out.append(self.rev_cmap.get(g, f"[{g}]"))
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


def verify_tables(ttf_path: Path, woff2_path: Path) -> tuple[TTFont, bytes]:
    assert ttf_path.exists(), f"Missing {ttf_path}"
    assert woff2_path.exists(), f"Missing {woff2_path}"
    assert DOCS_TTF_PATH.exists(), f"Missing {DOCS_TTF_PATH}"
    assert DOCS_WOFF2_PATH.exists(), f"Missing {DOCS_WOFF2_PATH}"
    assert (ROOT / "OFL.txt").exists(), "Missing OFL.txt in repo root"
    assert (ROOT / "docs" / "OFL.txt").exists(), "Missing OFL.txt in docs/"

    ttf = TTFont(ttf_path)
    woff2 = TTFont(woff2_path)

    for name, f in (("ttf", ttf), ("woff2", woff2)):
        for tbl in ("GSUB", "COLR", "CPAL", "GDEF", "hmtx", "name"):
            assert tbl in f, f"{name} missing {tbl} table"
        assert f["name"].getDebugName(1) == "Redact Mono", f"Unexpected family name in {name}"
        assert len(f["CPAL"].palettes) == 4, f"Expected 4 CPAL palettes in {name}"
        # Verify exact monospace width 600 on all custom glyphs
        for g in ("bar.solid", "bar.hatch", "bar.solid.fill", "bar.hatch.bg"):
            assert f["hmtx"][g][0] == 600, f"{g} advance width != 600 in {name}"

    # Verify WOFF2 decodes cleanly back to TTF bytes for HarfBuzz cross-check
    buf = io.BytesIO()
    woff2.flavor = None
    woff2.save(buf)
    woff2_decoded_bytes = buf.getvalue()

    return ttf, woff2_decoded_bytes


def run_tests() -> None:
    ttf, woff2_decoded_bytes = verify_tables(TTF_PATH, WOFF2_PATH)
    shaper = Shaper(TTF_PATH.read_bytes(), ttf)
    shaper_woff2 = Shaper(woff2_decoded_bytes, ttf)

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
        "@decorator @override @media @keyframes @types/node @vercel/analytics",
        "foo@bar user@localhost",
        "re_match re_compile re_search",
        "https://github.com/edeyow/redact-mono",
        "date 2026-12-23 phone 555-123-4567",
        "longnum 12345678901234567890",
        "TOKEN_EXPIRY=3600 SECRET_NAME=public_label",
        "seed=42 random.seed(42)",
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
    print("ALL REDACT MONO CHECKS PASSED!")


if __name__ == "__main__":
    try:
        run_tests()
    except AssertionError as exc:
        print(exc, file=sys.stderr)
        sys.exit(1)
