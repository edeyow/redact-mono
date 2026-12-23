#!/usr/bin/env python3
"""
Build script for Redact Mono — an OpenType color font that automatically
redacts API keys, private keys, emails, IPv4 addresses, credit cards, SSNs,
database URIs, and .env secrets with CIA-style black bars as you type.
Zero JavaScript required.

Usage:
    uv run --with fonttools --with brotli --with uharfbuzz python build.py
"""

from __future__ import annotations

import shutil
import urllib.request
from pathlib import Path

from fontTools.colorLib.builder import buildCOLR, buildCPAL
from fontTools.feaLib.builder import addOpenTypeFeaturesFromString
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont

ROOT = Path(__file__).resolve().parent
SHARED_BASE_DIR = ROOT.parent / "_base-fonts"
LOCAL_CACHE_DIR = ROOT / ".cache"
DIST_DIR = ROOT / "dist"
DOCS_DIR = ROOT / "docs"

BASE_FONT_URL = (
    "https://raw.githubusercontent.com/google/fonts/main/ofl/geistmono/"
    "GeistMono%5Bwght%5D.ttf"
)
BASE_OFL_URL = (
    "https://raw.githubusercontent.com/google/fonts/main/ofl/geistmono/OFL.txt"
)

# Geometry constants (Geist Mono UPM = 1000, advance width = 600)
ADVANCE_WIDTH = 600
BAR_X0 = -30
BAR_X1 = ADVANCE_WIDTH + 30  # 630: 60-unit overlap between adjacent glyphs -> eliminates subpixel seams at all sizes/DPIs
BAR_Y0 = -180
BAR_Y1 = 840
RAIL_THICKNESS = 48

# 45-degree diagonal security hatch parameters
HATCH_PERIOD = 300  # divides ADVANCE_WIDTH (600 = 2 * 300) -> mathematically seamless tiling
HATCH_STRIPE_W = 76
HATCH_X0 = BAR_X0
HATCH_X1 = BAR_X1


def ensure_base_assets() -> tuple[Path, Path]:
    """Locate shared _base-fonts or download Geist Mono automatically."""
    shared_ttf = SHARED_BASE_DIR / "GeistMono-Variable.ttf"
    shared_ofl = SHARED_BASE_DIR / "GeistMono-OFL.txt"

    if shared_ttf.exists():
        ttf_path = shared_ttf
    else:
        LOCAL_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        ttf_path = LOCAL_CACHE_DIR / "GeistMono-Variable.ttf"
        if not ttf_path.exists():
            print(f"Downloading base font from {BASE_FONT_URL} ...")
            urllib.request.urlretrieve(BASE_FONT_URL, ttf_path)

    if shared_ofl.exists():
        ofl_path = shared_ofl
    else:
        LOCAL_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        ofl_path = LOCAL_CACHE_DIR / "OFL.txt"
        if not ofl_path.exists():
            print(f"Downloading OFL license from {BASE_OFL_URL} ...")
            urllib.request.urlretrieve(BASE_OFL_URL, ofl_path)

    return ttf_path, ofl_path


# ---------------------------------------------------------------------------
# Polygon helpers for crisp TrueType contours
# ---------------------------------------------------------------------------

def signed_area(poly: list[tuple[float, float]]) -> float:
    """Shoelace signed area. Positive -> CCW in math coords, negative -> CW."""
    area = 0.0
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        area += x1 * y2 - x2 * y1
    return 0.5 * area


def ensure_clockwise(poly: list[tuple[float, float]]) -> list[tuple[int, int]]:
    """TrueType outer contours must be wound clockwise (negative math area)."""
    pts = [(round(x), round(y)) for x, y in poly]
    # Remove consecutive duplicate points
    dedup: list[tuple[int, int]] = []
    for p in pts:
        if not dedup or dedup[-1] != p:
            dedup.append(p)
    if len(dedup) > 1 and dedup[0] == dedup[-1]:
        dedup.pop()
    if signed_area(dedup) > 0:
        dedup.reverse()
    return dedup


def clip_polygon_halfplane(
    poly: list[tuple[float, float]],
    a: float,
    b: float,
    c: float,
) -> list[tuple[float, float]]:
    """Clip polygon to half-plane a*x + b*y <= c (Sutherland-Hodgman)."""
    if not poly:
        return []

    def inside(p: tuple[float, float]) -> bool:
        return a * p[0] + b * p[1] <= c + 1e-9

    def intersect(p1: tuple[float, float], p2: tuple[float, float]) -> tuple[float, float]:
        v1 = a * p1[0] + b * p1[1] - c
        v2 = a * p2[0] + b * p2[1] - c
        denom = v1 - v2
        if abs(denom) < 1e-12:
            return p1
        t = v1 / denom
        return (p1[0] + t * (p2[0] - p1[0]), p1[1] + t * (p2[1] - p1[1]))

    out: list[tuple[float, float]] = []
    prev = poly[-1]
    prev_in = inside(prev)
    for curr in poly:
        curr_in = inside(curr)
        if curr_in:
            if not prev_in:
                out.append(intersect(prev, curr))
            out.append(curr)
        elif prev_in:
            out.append(intersect(prev, curr))
        prev = curr
        prev_in = curr_in
    return out


def make_rect_glyph(rects: list[tuple[int, int, int, int]]):
    """Build a TrueType glyph from a list of (x0, y0, x1, y1) rectangles."""
    pen = TTGlyphPen(None)
    for x0, y0, x1, y1 in rects:
        # Clockwise: BL -> TL -> TR -> BR
        pen.moveTo((x0, y0))
        pen.lineTo((x0, y1))
        pen.lineTo((x1, y1))
        pen.lineTo((x1, y0))
        pen.closePath()
    return pen.glyph()


def make_hatch_stripes_glyph():
    """Build seamlessly tiling 45-degree diagonal security stripes."""
    box = [
        (float(HATCH_X0), float(BAR_Y0)),
        (float(HATCH_X0), float(BAR_Y1)),
        (float(HATCH_X1), float(BAR_Y1)),
        (float(HATCH_X1), float(BAR_Y0)),
    ]
    pen = TTGlyphPen(None)
    # x - y ranges from HATCH_X0 - BAR_Y1 (-844) to HATCH_X1 - BAR_Y0 (784)
    min_k = int((HATCH_X0 - BAR_Y1) // HATCH_PERIOD) - 1
    max_k = int((HATCH_X1 - BAR_Y0) // HATCH_PERIOD) + 1

    for k in range(min_k, max_k + 1):
        c0 = k * HATCH_PERIOD
        c1 = c0 + HATCH_STRIPE_W
        # Strip: c0 <= x - y <= c1  =>  (x - y <= c1) AND (-x + y <= -c0)
        poly = clip_polygon_halfplane(box, 1.0, -1.0, float(c1))
        poly = clip_polygon_halfplane(poly, -1.0, 1.0, float(-c0))
        if len(poly) < 3:
            continue
        cw = ensure_clockwise(poly)
        if len(cw) < 3:
            continue
        pen.moveTo(cw[0])
        for pt in cw[1:]:
            pen.lineTo(pt)
        pen.closePath()

    return pen.glyph()


def make_empty_glyph():
    pen = TTGlyphPen(None)
    return pen.glyph()


def add_custom_glyphs(font: TTFont) -> None:
    """Add redaction bar glyphs, COLR layer glyphs, and internal state glyphs."""
    glyf = font["glyf"]
    hmtx = font["hmtx"]
    glyph_order = list(font.getGlyphOrder())

    solid_rect = make_rect_glyph([(BAR_X0, BAR_Y0, BAR_X1, BAR_Y1)])
    rails_glyph = make_rect_glyph([
        (BAR_X0, BAR_Y1 - RAIL_THICKNESS, BAR_X1, BAR_Y1),
        (BAR_X0, BAR_Y0, BAR_X1, BAR_Y0 + RAIL_THICKNESS),
    ])
    hatch_stripes = make_hatch_stripes_glyph()

    new_glyphs: dict[str, tuple[object, int]] = {
        # Visible final redaction glyphs (also carry solid fallback outlines for non-COLR renderers)
        "bar.solid": (solid_rect, BAR_X0),
        "bar.solid.fill": (solid_rect, BAR_X0),
        "bar.solid.rails": (rails_glyph, BAR_X0),
        "bar.hatch": (solid_rect, BAR_X0),
        "bar.hatch.bg": (solid_rect, BAR_X0),
        "bar.hatch.stripe": (hatch_stripes, HATCH_X0),
        # Internal typed propagation state glyphs (all collapsed into bar.solid at end of calt)
        "state.tok": (solid_rect, BAR_X0),
        "state.env": (solid_rect, BAR_X0),
        "state.hex": (solid_rect, BAR_X0),
        "state.cc": (solid_rect, BAR_X0),
        "state.email_at": (solid_rect, BAR_X0),
        "state.email_l": (solid_rect, BAR_X0),
        "state.email_r": (solid_rect, BAR_X0),
        "state.ip": (solid_rect, BAR_X0),
    }

    for gname, (glyph_obj, lsb) in new_glyphs.items():
        if gname not in glyph_order:
            glyph_order.append(gname)
        glyf[gname] = glyph_obj
        hmtx[gname] = (ADVANCE_WIDTH, lsb)

    font.setGlyphOrder(glyph_order)

    # Register new glyphs in GDEF as base glyphs (class 1)
    if "GDEF" in font and font["GDEF"].table.GlyphClassDef:
        class_defs = font["GDEF"].table.GlyphClassDef.classDefs
        for gname in new_glyphs:
            class_defs[gname] = 1


def hex_to_rgba(hex_str: str, alpha: float = 1.0) -> tuple[float, float, float, float]:
    h = hex_str.lstrip("#")
    return (
        int(h[0:2], 16) / 255.0,
        int(h[2:4], 16) / 255.0,
        int(h[4:6], 16) / 255.0,
        alpha,
    )


def add_colr_cpal(font: TTFont) -> None:
    """
    Build COLR v0 + CPAL v1 color tables with 4 palettes:
      Palette 0 (Light):          Pure CIA Ink Black bars (#0D0D0D), red stripes in ss02
      Palette 1 (Dark):           Crisp Chalk/Bone bars (#ECECE8), red stripes in ss02
      Palette 2 (Classified Red): Top-Secret Crimson tape (#C81E1E) with deep-red rails
      Palette 3 (Stealth Amber):  Obsidian blackout (#16161A) with amber hazard rails/stripes
    """
    # Color slots per palette: [0: Bar Fill, 1: Top/Bottom Rails, 2: Hatch Stripes (ss02)]
    palettes = [
        # 0: Light (CIA Ink)
        [hex_to_rgba("#0D0D0D"), hex_to_rgba("#0D0D0D"), hex_to_rgba("#DC2626")],
        # 1: Dark (Terminal Chalk)
        [hex_to_rgba("#ECECE8"), hex_to_rgba("#ECECE8"), hex_to_rgba("#E11D48")],
        # 2: Classified Red (Top Secret)
        [hex_to_rgba("#C81E1E"), hex_to_rgba("#991B1B"), hex_to_rgba("#7F1D1D")],
        # 3: Stealth Obsidian + Amber Rails
        [hex_to_rgba("#16161A"), hex_to_rgba("#F59E0B"), hex_to_rgba("#F59E0B")],
    ]

    # CPAL v1 palette types: 1 = light bg, 2 = dark bg, 3 = both
    palette_types = [1, 2, 3, 2]

    palette_names = [
        {"en": "CIA Ink (Light)"},
        {"en": "Terminal Chalk (Dark)"},
        {"en": "Classified Red"},
        {"en": "Stealth Amber"},
    ]
    entry_names = [
        {"en": "Redaction Bar"},
        {"en": "Security Rails"},
        {"en": "Classified Hatch"},
    ]

    font["CPAL"] = buildCPAL(
        palettes,
        paletteTypes=palette_types,
        paletteLabels=palette_names,
        paletteEntryLabels=entry_names,
        nameTable=font["name"],
    )

    color_glyphs = {
        "bar.solid": [
            ("bar.solid.fill", 0),
            ("bar.solid.rails", 1),
        ],
        "bar.hatch": [
            ("bar.hatch.bg", 0),
            ("bar.hatch.stripe", 2),
        ],
    }
    font["COLR"] = buildCOLR(color_glyphs, version=0)


# ---------------------------------------------------------------------------
# OpenType GSUB State Machine FEA Generator
# ---------------------------------------------------------------------------

def char_to_glyph(cmap: dict[int, str], ch: str) -> str:
    g = cmap.get(ord(ch))
    if not g:
        raise KeyError(f"Character {ch!r} missing from base font cmap")
    return g


def word_to_glyphs(cmap: dict[int, str], text: str) -> list[str]:
    return ["@SP" if ch == " " else char_to_glyph(cmap, ch) for ch in text]


def word_to_ci_tokens(cmap: dict[int, str], text: str) -> list[str]:
    """Convert ASCII word into case-insensitive FEA glyph class tokens."""
    tokens: list[str] = []
    for ch in text:
        if ch.isalpha():
            lo = char_to_glyph(cmap, ch.lower())
            hi = char_to_glyph(cmap, ch.upper())
            tokens.append(f"[{lo} {hi}]")
        else:
            tokens.append(char_to_glyph(cmap, ch))
    return tokens


def build_fea(font: TTFont) -> str:
    """Generate the complete multi-pass OpenType GSUB state machine."""
    cmap = font.getBestCmap()

    def g(ch: str) -> str:
        return char_to_glyph(cmap, ch)

    upper = [g(c) for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"]
    lower = [g(c) for c in "abcdefghijklmnopqrstuvwxyz"]
    digits = [g(c) for c in "0123456789"]
    hex_chars = digits + [g(c) for c in "ABCDEFabcdef"]

    # Prefix specs: (prefix_string, min_lookahead_chars, lookahead_class, boundary_mode)
    # boundary_mode: "strict" -> cannot be preceded by alnum/_/hyphen
    #                "word"   -> cannot be preceded by alnum/_
    api_prefixes: list[tuple[str, int, str, str]] = [
        # Longer / more specific prefixes FIRST so they match before shorter ones!
        ("github_pat_", 4, "@TOK_CHAR", "strict"),
        ("sk_live_", 4, "@TOK_CHAR", "strict"),
        ("sk_test_", 4, "@TOK_CHAR", "strict"),
        ("pk_live_", 4, "@TOK_CHAR", "strict"),
        ("pk_test_", 4, "@TOK_CHAR", "strict"),
        ("rk_live_", 4, "@TOK_CHAR", "strict"),
        ("rk_test_", 4, "@TOK_CHAR", "strict"),
        ("lin_api_", 6, "@TOK_CHAR", "strict"),
        ("vercel_", 6, "@TOK_CHAR", "strict"),
        ("dop_v1_", 6, "@TOK_CHAR", "strict"),
        ("Bearer ", 6, "@TOK_CHAR", "word"),
        ("whsec_", 4, "@TOK_CHAR", "strict"),
        ("glpat-", 6, "@TOK_CHAR", "strict"),
        ("xoxb-", 4, "@TOK_CHAR", "strict"),
        ("xoxp-", 4, "@TOK_CHAR", "strict"),
        ("xoxa-", 4, "@TOK_CHAR", "strict"),
        ("xoxr-", 4, "@TOK_CHAR", "strict"),
        ("xoxs-", 4, "@TOK_CHAR", "strict"),
        ("AKIA", 6, "@ALNUM", "strict"),
        ("ASIA", 6, "@ALNUM", "strict"),
        ("AIza", 6, "@TOK_CHAR", "strict"),
        ("ghp_", 4, "@TOK_CHAR", "strict"),
        ("gho_", 4, "@TOK_CHAR", "strict"),
        ("ghu_", 4, "@TOK_CHAR", "strict"),
        ("ghs_", 4, "@TOK_CHAR", "strict"),
        ("ghr_", 4, "@TOK_CHAR", "strict"),
        ("npm_", 6, "@TOK_CHAR", "strict"),
        ("gsk_", 6, "@TOK_CHAR", "strict"),
        ("sbp_", 6, "@TOK_CHAR", "strict"),
        ("eyJ", 6, "@ALNUM", "strict"),
        ("sk-", 6, "@TOK_CHAR", "strict"),
        ("hf_", 6, "@TOK_CHAR", "strict"),
        ("r8_", 6, "@TOK_CHAR", "strict"),
        ("re_", 10, "@TOK_CHAR", "strict"),
        ("SG.", 8, "@TOK_CHAR", "strict"),
    ]

    db_schemes = [
        "postgresql://",
        "mongodb+srv://",
        "postgres://",
        "mongodb://",
        "rediss://",
        "redis://",
        "mysql://",
        "amqp://",
    ]

    # .env / config secret key suffixes:
    # (keyword, case_insensitive)
    env_keywords: list[tuple[str, bool]] = [
        # Multi-word & specific keys (safe case-insensitive)
        ("PRIVATE_KEY", True),
        ("SECRET_KEY", True),
        ("ACCESS_KEY", True),
        ("SIGNING_KEY", True),
        ("API_KEY", True),
        ("API-KEY", True),
        ("AUTH-TOKEN", True),
        ("DATABASE_URL", True),
        ("POSTGRES_URL", True),
        ("WEBHOOK_URL", True),
        ("REDIS_URL", True),
        ("MONGO_URI", True),
        ("MONGO_URL", True),
        ("DB_URL", True),
        ("CREDENTIALS", True),
        ("CREDENTIAL", True),
        ("PASSPHRASE", True),
        ("PASSWORD", True),
        ("MNEMONIC", True),
        ("WEBHOOK", True),
        ("PASSWD", True),
        ("SECRET", True),
        ("COOKIE", True),
        ("TOKEN", True),
        ("AUTH", True),
        ("SALT", True),
        ("SEED_PHRASE", True),
        ("WALLET_SEED", True),
        ("DSN", True),
        # Uppercase-only KEY (avoids Python `sorted(..., key=len)` and React `key={id}`)
        ("KEY", False),
        # Common camelCase JS/TS/JSON keys
        ("privateKey", False),
        ("secretKey", False),
        ("accessKey", False),
        ("signingKey", False),
        ("apiKey", False),
        ("seedPhrase", False),
        ("databaseUrl", False),
        ("clientSecret", False),
        ("authToken", False),
        ("accessToken", False),
        ("refreshToken", False),
    ]

    lines: list[str] = []
    lines.append("languagesystem DFLT dflt;")
    lines.append("languagesystem latn dflt;")
    lines.append("")

    # Glyph classes
    lines.append(f"@UPPER = [{' '.join(upper)}];")
    lines.append(f"@LOWER = [{' '.join(lower)}];")
    lines.append(f"@DIGIT = [{' '.join(digits)}];")
    lines.append("@ALPHA = [@UPPER @LOWER];")
    lines.append("@ALNUM = [@ALPHA @DIGIT];")
    lines.append(f"@HEX = [{' '.join(hex_chars)}];")
    lines.append("@WORD = [@ALNUM underscore];")
    lines.append("@PREFIX_STRICT = [@ALNUM underscore hyphen];")
    lines.append("@TOK_BODY = [@ALNUM underscore hyphen plus slash equal];")
    lines.append("@TOK_CHAR = [@TOK_BODY period];")
    # Values in .env / JSON / YAML (excludes whitespace, quotes, commas, semicolons, brackets, =)
    lines.append(
        "@ENV_START = [@ALNUM underscore hyphen plus slash at exclam numbersign dollar "
        "percent asciicircum ampersand asterisk asciitilde question];"
    )
    lines.append(
        "@ENV_BODY = [@ENV_START equal colon];"
    )
    lines.append("@QUOTE = [quotedbl quotesingle];")
    # Monaco (VS Code, Cursor) renders spaces as U+00A0, so match both space and NBSP
    lines.append("@SP = [space uni00A0];")
    lines.append("@EMAIL_USER_SAFE = [@ALNUM underscore plus percent];")
    lines.append("@EMAIL_DOM_CHAR = [@ALNUM hyphen];")
    lines.append(
        "@ALL_STATES = [state.tok state.env state.hex state.cc "
        "state.email_at state.email_l state.email_r state.ip];"
    )
    lines.append("")

    # ------------------------------------------------------------------
    # Helper single-substitution lookups (only invoked contextually)
    # ------------------------------------------------------------------
    lines.append("lookup to_tok { sub @TOK_CHAR by state.tok; } to_tok;")
    lines.append("lookup to_hex { sub @HEX by state.hex; } to_hex;")
    lines.append("lookup to_env { sub @ENV_START by state.env; } to_env;")
    lines.append("lookup to_cc  { sub @DIGIT by state.cc; } to_cc;")
    lines.append("lookup to_ip  { sub [@DIGIT period] by state.ip; } to_ip;")
    lines.append("lookup to_email_at { sub at by state.email_at; } to_email_at;")
    lines.append(
        "lookup to_bar { sub [@ALNUM underscore hyphen period colon slash space uni00A0 plus] "
        "by bar.solid; } to_bar;"
    )
    lines.append("")

    # ------------------------------------------------------------------
    # 1. API Keys, Access Tokens & JWTs — Trigger
    # ------------------------------------------------------------------
    lines.append("lookup api_prefix_trigger {")
    for prefix, min_len, la_cls, bmode in api_prefixes:
        pg = word_to_glyphs(cmap, prefix)
        prev_cls = "@PREFIX_STRICT" if bmode == "strict" else "@WORD"
        pg_str = " ".join(pg)
        lines.append(f"    ignore sub {prev_cls} {pg_str} {la_cls}';")
    for prefix, min_len, la_cls, _ in api_prefixes:
        pg = word_to_glyphs(cmap, prefix)
        pg_str = " ".join(pg)
        rest = " ".join([la_cls] * (min_len - 1))
        lines.append(f"    sub {pg_str} {la_cls}' lookup to_tok {rest};")
    lines.append("} api_prefix_trigger;")
    lines.append("")

    # ------------------------------------------------------------------
    # 2. API Keys — Forward Propagation (1 single pass covers arbitrary length!)
    # ------------------------------------------------------------------
    lines.append("lookup api_tok_propagate {")
    lines.append("    sub state.tok @TOK_BODY' by state.tok;")
    lines.append("    sub state.tok period' @ALNUM by state.tok;")
    lines.append("} api_tok_propagate;")
    lines.append("")

    # ------------------------------------------------------------------
    # 3. Ethereum / Hex Private Keys (0x + 16+ hex chars; keeps 0x + first 4 hex)
    # ------------------------------------------------------------------
    lines.append("lookup hex_key_trigger {")
    lines.append(
        "    ignore sub @WORD zero [x X] @HEX @HEX @HEX @HEX @HEX';"
    )
    lines.append(
        "    sub zero [x X] @HEX @HEX @HEX @HEX @HEX' lookup to_hex "
        + " ".join(["@HEX"] * 11)
        + ";"
    )
    lines.append("} hex_key_trigger;")
    lines.append("")

    # ------------------------------------------------------------------
    # 4. Hex Private Keys — Forward Propagation
    # ------------------------------------------------------------------
    lines.append("lookup hex_key_propagate {")
    lines.append("    sub state.hex @HEX' by state.hex;")
    lines.append("} hex_key_propagate;")
    lines.append("")

    # ------------------------------------------------------------------
    # 5. Database Credential URIs (postgres://, mongodb+srv://, redis://, etc.)
    # ------------------------------------------------------------------
    lines.append("lookup db_uri_trigger {")
    for scheme in db_schemes:
        sg = " ".join(word_to_glyphs(cmap, scheme))
        lines.append(f"    ignore sub @WORD {sg} @ENV_START';")
    for scheme in db_schemes:
        sg = " ".join(word_to_glyphs(cmap, scheme))
        lines.append(f"    sub {sg} @ENV_START' lookup to_env @ENV_BODY @ENV_BODY;")
    lines.append("} db_uri_trigger;")
    lines.append("")

    # ------------------------------------------------------------------
    # 6. .env / Config / JSON / YAML Secret Values — Trigger
    # ------------------------------------------------------------------
    lines.append("lookup env_val_trigger {")
    # Protect already-redacted prefixed tokens (keeps sk-, ghp_, 0xac09, postgres:// visible!)
    for prefix, _, _, _ in api_prefixes:
        if prefix.endswith(" "):
            continue  # Bearer has a space, wouldn't be single-token start without space
        pg = word_to_glyphs(cmap, prefix)
        first, tail = pg[0], " ".join(pg[1:])
        if tail:
            lines.append(f"    ignore sub {first}' {tail} state.tok;")
        else:
            lines.append(f"    ignore sub {first}' state.tok;")
    lines.append("    ignore sub zero' [x X] @HEX @HEX @HEX @HEX state.hex;")
    for scheme in db_schemes:
        sg = word_to_glyphs(cmap, scheme)
        lines.append(f"    ignore sub {sg[0]}' {' '.join(sg[1:])} state.env;")

    # Protect literal boolean / null / placeholder values in config
    for lit in ("true", "false", "null", "none", "undefined", "TRUE", "FALSE", "NULL", "None"):
        lg = word_to_glyphs(cmap, lit)
        lines.append(f"    ignore sub {lg[0]}' {' '.join(lg[1:])};")

    # Trigger rules for every secret keyword
    for kw, ci in env_keywords:
        kw_toks = " ".join(word_to_ci_tokens(cmap, kw) if ci else word_to_glyphs(cmap, kw))
        # .env style: SECRET=value  and  SECRET="value"  and  SECRET='value'
        lines.append(f"    sub {kw_toks} equal @ENV_START' lookup to_env;")
        lines.append(f"    sub {kw_toks} equal @QUOTE @ENV_START' lookup to_env;")
        # JS/Python style with spaces around '=' ONLY when quoted (avoids `password = getPass()`)
        lines.append(f"    sub {kw_toks} @SP equal @SP @QUOTE @ENV_START' lookup to_env;")
        # YAML style: secret: value  and  secret: "value"
        lines.append(f"    sub {kw_toks} colon @SP @ENV_START' lookup to_env;")
        lines.append(f"    sub {kw_toks} colon @SP @QUOTE @ENV_START' lookup to_env;")
        # JSON style: "secret": "value"  and  "secret":"value"
        lines.append(f"    sub {kw_toks} @QUOTE colon @SP @QUOTE @ENV_START' lookup to_env;")
        lines.append(f"    sub {kw_toks} @QUOTE colon @QUOTE @ENV_START' lookup to_env;")
    lines.append("} env_val_trigger;")
    lines.append("")

    # ------------------------------------------------------------------
    # 7. .env / DB URI Values — Forward Propagation
    # ------------------------------------------------------------------
    lines.append("lookup env_val_propagate {")
    lines.append("    sub state.env @ENV_BODY' by state.env;")
    lines.append("    sub state.env period' @ENV_BODY by state.env;")
    lines.append("} env_val_propagate;")
    lines.append("")

    # ------------------------------------------------------------------
    # 8. Credit Card Numbers (keep last 4 digits visible; Amex keeps last 5)
    # ------------------------------------------------------------------
    d4 = "@DIGIT @DIGIT @DIGIT @DIGIT"
    d4_sub = "@DIGIT' lookup to_cc @DIGIT' lookup to_cc @DIGIT' lookup to_cc @DIGIT' lookup to_cc"
    d6_sub = " ".join(["@DIGIT' lookup to_cc"] * 6)
    lines.append("lookup cc_redact {")
    lines.append("    ignore sub @ALNUM @DIGIT';")
    # Ignore if trailing char is alnum (e.g. 17+ digit number)
    lines.append(f"    ignore sub @DIGIT' @DIGIT @DIGIT @DIGIT hyphen {d4} hyphen {d4} hyphen {d4} @ALNUM;")
    lines.append(f"    ignore sub @DIGIT' @DIGIT @DIGIT @DIGIT @SP {d4} @SP {d4} @SP {d4} @ALNUM;")
    lines.append(f"    ignore sub @DIGIT' {' '.join(['@DIGIT'] * 15)} @ALNUM;")
    lines.append(
        "    ignore sub @DIGIT' @DIGIT @DIGIT @DIGIT hyphen "
        + " ".join(["@DIGIT"] * 6)
        + " hyphen "
        + " ".join(["@DIGIT"] * 5)
        + " @ALNUM;"
    )
    lines.append(
        "    ignore sub @DIGIT' @DIGIT @DIGIT @DIGIT @SP "
        + " ".join(["@DIGIT"] * 6)
        + " @SP "
        + " ".join(["@DIGIT"] * 5)
        + " @ALNUM;"
    )
    # 16-digit dashed: 4242-4242-4242-4242 -> ████-████-████-4242
    lines.append(f"    sub {d4_sub} hyphen' {d4_sub} hyphen' {d4_sub} hyphen {d4};")
    # 16-digit spaced: 4242 4242 4242 4242 -> ████ ████ ████ 4242
    lines.append(f"    sub {d4_sub} @SP' {d4_sub} @SP' {d4_sub} @SP {d4};")
    # 16-digit raw: 4242424242424242 -> ████████████4242
    lines.append(f"    sub {d4_sub} {d4_sub} {d4_sub} {d4};")
    # 15-digit Amex dashed: 3782-822463-10005 -> ████-██████-10005
    lines.append(f"    sub {d4_sub} hyphen' {d6_sub} hyphen @DIGIT @DIGIT @DIGIT @DIGIT @DIGIT;")
    # 15-digit Amex spaced: 3782 822463 10005 -> ████ ██████ 10005
    lines.append(f"    sub {d4_sub} @SP' {d6_sub} @SP @DIGIT @DIGIT @DIGIT @DIGIT @DIGIT;")
    lines.append("} cc_redact;")
    lines.append("")

    # ------------------------------------------------------------------
    # 9. US SSN (123-45-6789 -> ███-██-6789)
    # ------------------------------------------------------------------
    lines.append("lookup ssn_redact {")
    lines.append("    ignore sub [@ALNUM hyphen] @DIGIT';")
    lines.append(
        "    ignore sub @DIGIT' @DIGIT @DIGIT hyphen @DIGIT @DIGIT hyphen "
        "@DIGIT @DIGIT @DIGIT @DIGIT [@ALNUM hyphen];"
    )
    lines.append(
        "    sub @DIGIT' lookup to_cc @DIGIT' lookup to_cc @DIGIT' lookup to_cc hyphen' "
        "@DIGIT' lookup to_cc @DIGIT' lookup to_cc hyphen "
        "@DIGIT @DIGIT @DIGIT @DIGIT;"
    )
    lines.append("} ssn_redact;")
    lines.append("")

    # ------------------------------------------------------------------
    # 10. Email Addresses — Seed at '@' (requires alnum before & domain.tld after)
    # ------------------------------------------------------------------
    lines.append("lookup email_seed {")
    for dom_len in range(1, 25):
        dom_seq = " ".join(["@EMAIL_DOM_CHAR"] * dom_len)
        lines.append(f"    sub @ALNUM at' lookup to_email_at {dom_seq} period @ALPHA @ALPHA;")
    lines.append("} email_seed;")
    lines.append("")

    # ------------------------------------------------------------------
    # 11. Email Addresses — Forward Propagation (domain & multi-level TLDs)
    # ------------------------------------------------------------------
    lines.append("lookup email_fwd {")
    lines.append("    sub [state.email_at state.email_r] @EMAIL_DOM_CHAR' by state.email_r;")
    lines.append("    sub [state.email_at state.email_r] period' @ALNUM by state.email_r;")
    lines.append("} email_fwd;")
    lines.append("")

    # ------------------------------------------------------------------
    # 12. Email Addresses — Backward Propagation (24 chained lookups -> 24+ char usernames)
    # ------------------------------------------------------------------
    email_bwd_names: list[str] = []
    for step in range(1, 25):
        lname = f"email_bwd_{step:02d}"
        email_bwd_names.append(lname)
        lines.append(f"lookup {lname} {{")
        lines.append("    sub @EMAIL_USER_SAFE' [state.email_at state.email_l] by state.email_l;")
        lines.append("    sub @ALNUM [period hyphen]' [state.email_at state.email_l] by state.email_l;")
        lines.append(f"}} {lname};")
    lines.append("")

    # ------------------------------------------------------------------
    # 13. IPv4 Addresses (d.d.d.d with strict boundary & non-OID guards)
    # ------------------------------------------------------------------
    lines.append("lookup ipv4_redact {")
    lines.append("    ignore sub [@ALNUM period] @DIGIT';")
    lines.append("    ignore sub @DIGIT' @DIGIT @DIGIT @DIGIT;")
    # Block 4+ digits in 4th octet
    for l1 in (3, 2, 1):
        for l2 in (3, 2, 1):
            for l3 in (3, 2, 1):
                o1 = "@DIGIT'" + (" " + " ".join(["@DIGIT"] * (l1 - 1)) if l1 > 1 else "")
                o2 = " ".join(["@DIGIT"] * l2)
                o3 = " ".join(["@DIGIT"] * l3)
                lines.append(
                    f"    ignore sub {o1} period {o2} period {o3} period @DIGIT @DIGIT @DIGIT @DIGIT;"
                )
    # Block trailing letter (e.g. 1.2.3.4beta) or 5th octet (e.g. 1.2.3.4.5)
    for l1 in (3, 2, 1):
        for l2 in (3, 2, 1):
            for l3 in (3, 2, 1):
                for l4 in (3, 2, 1):
                    o1 = "@DIGIT'" + (" " + " ".join(["@DIGIT"] * (l1 - 1)) if l1 > 1 else "")
                    o2 = " ".join(["@DIGIT"] * l2)
                    o3 = " ".join(["@DIGIT"] * l3)
                    o4 = " ".join(["@DIGIT"] * l4)
                    lines.append(
                        f"    ignore sub {o1} period {o2} period {o3} period {o4} @ALPHA;"
                    )
                    lines.append(
                        f"    ignore sub {o1} period {o2} period {o3} period {o4} period @DIGIT;"
                    )
    # Match valid 4-octet IPv4 addresses (descending lengths so longest 4th octet wins)
    for l1 in (3, 2, 1):
        for l2 in (3, 2, 1):
            for l3 in (3, 2, 1):
                for l4 in (3, 2, 1):
                    s1 = " ".join(["@DIGIT' lookup to_ip"] * l1)
                    s2 = " ".join(["@DIGIT' lookup to_ip"] * l2)
                    s3 = " ".join(["@DIGIT' lookup to_ip"] * l3)
                    s4 = " ".join(["@DIGIT' lookup to_ip"] * l4)
                    lines.append(
                        f"    sub {s1} period' lookup to_ip {s2} period' lookup to_ip "
                        f"{s3} period' lookup to_ip {s4};"
                    )
    lines.append("} ipv4_redact;")
    lines.append("")

    # ------------------------------------------------------------------
    # 14. ss01: Total Blackout (blacks out prefixes, CC separators & last 4 digits)
    #     Defined BEFORE finalize_bars so HarfBuzz runs it while state.* still exist!
    # ------------------------------------------------------------------
    lines.append("lookup ss01_blackout_prefixes {")
    # Blackout API key prefixes before state.tok
    for prefix, _, _, _ in api_prefixes:
        if prefix == "Bearer ":
            # Keep 'Bearer ' header scheme visible, token is already blacked out
            continue
        pg = word_to_glyphs(cmap, prefix)
        marked = " ".join(f"{gl}' lookup to_bar" for gl in pg)
        lines.append(f"    sub {marked} state.tok;")
    # Blackout 0x + first 4 visible hex chars before state.hex
    lines.append(
        "    sub zero' lookup to_bar [x X]' lookup to_bar "
        "@HEX' lookup to_bar @HEX' lookup to_bar @HEX' lookup to_bar @HEX' lookup to_bar state.hex;"
    )
    # Blackout DB URI schemes before state.env
    for scheme in db_schemes:
        sg = word_to_glyphs(cmap, scheme)
        marked = " ".join(f"{gl}' lookup to_bar" for gl in sg)
        lines.append(f"    sub {marked} state.env;")
    # Blackout CC / SSN separators between redacted blocks
    lines.append("    sub state.cc hyphen' lookup to_bar state.cc;")
    lines.append("    sub state.cc @SP' lookup to_bar state.cc;")
    # Blackout Amex last 5 digits (before 4-digit rule!)
    d5_bar = " ".join(["@DIGIT' lookup to_bar"] * 5)
    d4_bar = " ".join(["@DIGIT' lookup to_bar"] * 4)
    lines.append(f"    sub state.cc hyphen' lookup to_bar {d5_bar};")
    lines.append(f"    sub state.cc @SP' lookup to_bar {d5_bar};")
    # Blackout CC / SSN last 4 digits
    lines.append(f"    sub state.cc hyphen' lookup to_bar {d4_bar};")
    lines.append(f"    sub state.cc @SP' lookup to_bar {d4_bar};")
    lines.append(f"    sub state.cc {d4_bar};")
    lines.append("} ss01_blackout_prefixes;")
    lines.append("")

    # ------------------------------------------------------------------
    # 15. Finalize: collapse all internal state glyphs into bar.solid
    # ------------------------------------------------------------------
    lines.append("lookup finalize_bars {")
    lines.append("    sub @ALL_STATES by bar.solid;")
    lines.append("} finalize_bars;")
    lines.append("")

    # ------------------------------------------------------------------
    # 16. ss02: Classified Hatch Tape (swaps bar.solid -> bar.hatch)
    # ------------------------------------------------------------------
    lines.append("lookup ss02_hatch_bars {")
    lines.append("    sub bar.solid by bar.hatch;")
    lines.append("} ss02_hatch_bars;")
    lines.append("")

    # ------------------------------------------------------------------
    # Features
    # ------------------------------------------------------------------
    lines.append("feature calt {")
    lines.append("    lookup api_prefix_trigger;")
    lines.append("    lookup api_tok_propagate;")
    lines.append("    lookup hex_key_trigger;")
    lines.append("    lookup hex_key_propagate;")
    lines.append("    lookup db_uri_trigger;")
    lines.append("    lookup env_val_trigger;")
    lines.append("    lookup env_val_propagate;")
    lines.append("    lookup cc_redact;")
    lines.append("    lookup ssn_redact;")
    lines.append("    lookup email_seed;")
    lines.append("    lookup email_fwd;")
    for lname in email_bwd_names:
        lines.append(f"    lookup {lname};")
    lines.append("    lookup ipv4_redact;")
    lines.append("    lookup finalize_bars;")
    lines.append("} calt;")
    lines.append("")

    lines.append("feature ss01 {")
    lines.append("    featureNames {")
    lines.append('        name "Total Blackout (Redact Prefixes & Last 4 Digits)";')
    lines.append("    };")
    lines.append("    lookup ss01_blackout_prefixes;")
    lines.append("} ss01;")
    lines.append("")

    lines.append("feature ss02 {")
    lines.append("    featureNames {")
    lines.append('        name "Classified Security Tape (Diagonal Hatch)";')
    lines.append("    };")
    lines.append("    lookup ss02_hatch_bars;")
    lines.append("} ss02;")
    lines.append("")

    return "\n".join(lines)


def update_name_table(font: TTFont) -> None:
    """Set clean OpenType name table records for Redact Mono Regular."""
    name_table = font["name"]
    # Keep only standard Windows/Mac records we explicitly set (drop legacy Geist names)
    name_table.names = [n for n in name_table.names if n.nameID >= 256]

    records = {
        0: "Copyright 2026 Redact Mono Authors. Based on Geist Mono (Copyright 2024 The Geist Project Authors), licensed under SIL OFL 1.1.",
        1: "Redact Mono",
        2: "Regular",
        3: "1.000;RDCT;RedactMono-Regular",
        4: "Redact Mono Regular",
        5: "Version 1.000",
        6: "RedactMono-Regular",
        8: "edeyow",
        9: "Redact Mono (based on Geist Mono by Vercel)",
        10: "An OpenType color font that automatically redacts API keys, private keys, emails, IPv4 addresses, credit cards, and .env secrets with CIA-style bars as you type. Zero JavaScript.",
        11: "https://github.com/edeyow/redact-mono",
        13: "SIL Open Font License, Version 1.1",
        14: "https://openfontlicense.org",
    }

    for nid, text in records.items():
        # Windows Unicode BMP (English US)
        name_table.setName(text, nid, 3, 1, 0x0409)
        # macOS Roman (English)
        name_table.setName(text, nid, 1, 0, 0)


def build() -> None:
    ttf_src, ofl_src = ensure_base_assets()
    print(f"Loading base font: {ttf_src}")
    font = TTFont(ttf_src)

    # Instantiate static Regular (weight 400)
    print("Instantiating static Regular (wght=400) ...")
    font = instantiateVariableFont(font, {"wght": 400})

    # Clean up variable-only metadata if any remains
    for tag in ("STAT", "fvar", "gvar", "HVAR", "MVAR", "avar"):
        if tag in font:
            del font[tag]

    # Set clean font identity
    update_name_table(font)
    font["head"].fontRevision = 1.0

    # Add redaction glyphs & COLR/CPAL tables
    print("Adding redaction glyphs and COLR/CPAL palettes ...")
    add_custom_glyphs(font)
    add_colr_cpal(font)

    # Compile OpenType GSUB state machine
    print("Compiling OpenType GSUB state machine ...")
    fea_src = build_fea(font)
    addOpenTypeFeaturesFromString(font, fea_src, tables=["GSUB"])

    # Output directories
    DIST_DIR.mkdir(parents=True, exist_ok=True)
    DOCS_DIR.mkdir(parents=True, exist_ok=True)

    # Copy OFL.txt into repo root and docs/
    shutil.copy2(ofl_src, ROOT / "OFL.txt")
    shutil.copy2(ofl_src, DOCS_DIR / "OFL.txt")

    # Save TTF
    ttf_out = DIST_DIR / "RedactMono-Regular.ttf"
    font.save(ttf_out)
    print(f"Wrote {ttf_out} ({ttf_out.stat().st_size:,} bytes)")

    # Save WOFF2
    woff2_out = DIST_DIR / "RedactMono-Regular.woff2"
    font.flavor = "woff2"
    font.save(woff2_out)
    print(f"Wrote {woff2_out} ({woff2_out.stat().st_size:,} bytes)")

    # Mirror built fonts into docs/ for the GitHub Pages playground
    shutil.copy2(ttf_out, DOCS_DIR / "RedactMono-Regular.ttf")
    shutil.copy2(woff2_out, DOCS_DIR / "RedactMono-Regular.woff2")
    print("Copied fonts and OFL.txt into docs/")


if __name__ == "__main__":
    build()
