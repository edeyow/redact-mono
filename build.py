#!/usr/bin/env python3
"""
Build script for Redact Mono — an OpenType color font that automatically
redacts API keys, private keys, emails, IPv4 addresses, credit cards, SSNs,
database URIs, and .env secrets with CIA-style black bars as you type.
Zero JavaScript required.

It builds two families from the same rules:
  Redact Mono  on Geist Mono, for code, terminals and inputs
  Redact Sans  on Geist, Regular and Bold, for chat, feeds and dashboards

Usage:
    uv run --with fonttools --with brotli --with uharfbuzz python build.py
"""

from __future__ import annotations

import copy
import io
import shutil
import unicodedata
import urllib.request
from pathlib import Path

from fontTools.colorLib.builder import buildCOLR, buildCPAL
from fontTools.feaLib.builder import addOpenTypeFeaturesFromString
from fontTools.merge import layout  # noqa: F401  (adds mapLookups to the GSUB tables)
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont

ROOT = Path(__file__).resolve().parent
SHARED_BASE_DIR = ROOT.parent / "_base-fonts"
LOCAL_CACHE_DIR = ROOT / ".cache"
DIST_DIR = ROOT / "dist"
DOCS_DIR = ROOT / "docs"

GOOGLE_FONTS = "https://raw.githubusercontent.com/google/fonts/main/ofl/"
GEIST_MONO = ("GeistMono-Variable.ttf", GOOGLE_FONTS + "geistmono/GeistMono%5Bwght%5D.ttf")
GEIST = ("Geist-Variable.ttf", GOOGLE_FONTS + "geist/Geist%5Bwght%5D.ttf")
OFL = ("GeistMono-OFL.txt", GOOGLE_FONTS + "geistmono/OFL.txt")

# Geometry constants (Geist Mono UPM = 1000, advance width = 600).
# Redact Sans uses the same 600-unit bar for every letter, although Geist's letters all have
# their own widths. Bars as wide as the letters would keep the line from moving, but where two
# bars meet they leave a faint tick, and those ticks spell out the width of every hidden letter.
# From a screenshot that is enough to pick the right email address out of a list of guesses.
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

# How a quoted value opens and closes. Each kind has a marker of its own, so a ' inside "..." ends nothing.
QUOTED = {
    "dq": ("quotedbl", "quotedbl"),
    "sq": ("quotesingle", "quotesingle"),
    "cdq": ("quotedblleft quotedblright quotedblbase", "quotedblleft quotedblright"),
    "csq": ("quoteleft quoteright", "quoteleft quoteright"),
    "bt": ("grave", "grave"),  # JavaScript templates, and code in a chat message
}

# Glyphs with a twin: it looks the same and tells a later rule what comes next. They are all swapped
# back at the end. Hanging the rules on these few characters, and not on the letters of the secret,
# is what keeps the font fast: an ordinary letter has almost nothing to check.
TWINS = {
    "go": ("underscore", "hyphen", "period", "slash", "colon", "space", "uni00A0", "A", "a", "J", "i"),  # a key prefix ends here
    "key": ("equal", "colon"),  # a secret value follows
    "words": ("equal", "colon"),  # a recovery phrase follows
    "loose": ("equal",),  # a value follows after a space, without quotes
    "uri": ("slash",),  # the credentials of a database URL follow
    "open": tuple(" ".join(opens for opens, _ in QUOTED.values()).split()),  # a quoted value follows
}

# Config values and type names that never need a bar
LITERALS = ("true", "false", "null", "none", "undefined", "TRUE", "FALSE", "NULL", "None")
TYPES = ("string", "String", "str")  # only in an annotation: `password: string`, but "string" can be a password


def fetch(name: str, url: str) -> Path:
    """Use the shared copy next to this repo if there is one, or download it once."""
    shared = SHARED_BASE_DIR / name
    if shared.exists():
        return shared
    cached = LOCAL_CACHE_DIR / name
    if not cached.exists():
        LOCAL_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        print(f"Downloading {url} ...")
        urllib.request.urlretrieve(url, cached)
    return cached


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
        "state.phrase": (solid_rect, BAR_X0),
        **{f"state.{kind}": (solid_rect, BAR_X0) for kind in QUOTED},
        "state.hex": (solid_rect, BAR_X0),
        "state.cc": (solid_rect, BAR_X0),
        "state.email_at": (solid_rect, BAR_X0),
        "state.email_l": (solid_rect, BAR_X0),
        "state.email_r": (solid_rect, BAR_X0),
        "state.ip": (solid_rect, BAR_X0),
    }

    for note, names in TWINS.items():
        for g in names:
            new_glyphs[f"{g}.{note}"] = (glyf[g], hmtx[g][1])

    for gname, (glyph_obj, lsb) in new_glyphs.items():
        if gname not in glyph_order:
            glyph_order.append(gname)
        glyf[gname] = glyph_obj
        base, _, note = gname.rpartition(".")
        hmtx[gname] = (hmtx[base][0] if note in TWINS else ADVANCE_WIDTH, lsb)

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
        ("sb_secret_", 6, "@TOK_CHAR", "strict"),
        ("GOCSPX-", 6, "@TOK_CHAR", "strict"),
        ("shpat_", 6, "@TOK_CHAR", "strict"),
        ("ya29.", 8, "@TOK_CHAR", "strict"),
        ("xapp-", 6, "@TOK_CHAR", "strict"),
        ("pplx-", 8, "@TOK_CHAR", "strict"),
        ("pypi-", 16, "@TOK_CHAR", "strict"),
        ("figd_", 6, "@TOK_CHAR", "strict"),
        ("xai-", 16, "@TOK_CHAR", "strict"),
        ("ntn_", 8, "@TOK_CHAR", "strict"),
        ("dapi", 16, "@HEX", "strict"),
        # Webhook URLs are passwords: whoever has one can post
        ("discord.com/api/webhooks/", 8, "@TOK_CHAR", "word"),
        ("discordapp.com/api/webhooks/", 8, "@TOK_CHAR", "word"),
        ("hooks.slack.com/services/", 8, "@TOK_CHAR", "word"),
        ("Authorization: Basic ", 4, "@TOK_CHAR", "word"),
        ("authorization: Basic ", 4, "@TOK_CHAR", "word"),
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

    # A recovery phrase is a list of words, so its value runs on to the end of the line.
    phrase_keywords = ["MNEMONIC", "SEED_PHRASE", "SEED PHRASE", "SEEDPHRASE", "RECOVERY PHRASE", "SECRET PHRASE", "WALLET_SEED"]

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
    # Everything a character can turn into, except the two line separators
    any_text = sorted({glyph for char, glyph in cmap.items() if char not in (0x2028, 0x2029)})
    accented = sorted({glyph for char, glyph in cmap.items() if char > 0x7F and unicodedata.category(chr(char))[0] in "LMN"})
    lines.append(f"@LETTER = [@ALNUM {' '.join(accented)}];")  # with one behind it, a ' is an apostrophe
    # Values in .env / JSON / YAML (excludes whitespace, quotes, commas, semicolons, brackets, =)
    lines.append(
        "@ENV_START = [@ALNUM underscore hyphen plus slash at exclam numbersign dollar "
        f"percent asciicircum ampersand asterisk asciitilde question {' '.join(accented)}];"
    )
    lines.append(
        "@ENV_BODY = [@ENV_START equal colon];"
    )
    lines.append("@GO = [" + " ".join(f"{g}.go" for g in TWINS["go"]) + "];")
    lines.append("@WORDS = [equal.words colon.words];")
    # A secret can contain a name of its own: DATABASE_URL=...?password=x
    names = " ".join(f"{g}.{note}" for note in ("key", "words", "loose") for g in TWINS[note])
    lines.append(f"@NAMED = [{names}];")
    lines.append("@ENV_BODY_ANY = [@ENV_BODY @NAMED slash.uri];")
    # A recovery phrase can hold spaces and punctuation too
    lines.append(
        "@PHRASE_BODY = [@ENV_BODY_ANY space uni00A0 period comma semicolon parenleft parenright "
        "bracketleft bracketright braceleft braceright less greater bar grave backslash];"
    )
    # Phones and Macs turn straight quotes into curly ones. Backticks only count around values:
    # in Markdown, `token`: is where an explanation of it starts.
    name_quotes = " ".join(opens for kind, (opens, _) in QUOTED.items() if kind != "bt")
    lines.append(f"@NAME_QUOTE = [{name_quotes}];")
    lines.append("@QUOTE = [@NAME_QUOTE grave];")
    # Monaco (VS Code, Cursor) renders spaces as U+00A0, so match both space and NBSP
    lines.append("@SP = [space uni00A0];")
    lines.append("@EMAIL_USER_SAFE = [@ALNUM underscore plus percent];")
    lines.append("@EMAIL_DOM_CHAR = [@ALNUM hyphen];")
    lines.append(
        "@ALL_STATES = [state.tok state.env state.phrase state.hex state.cc "
        "state.email_at state.email_l state.email_r state.ip " + " ".join(f"state.{kind}" for kind in QUOTED) + "];"
    )
    # A quoted value can have a name with a quoted value of its own in it: "token='x' y"
    anything = any_text + [f"{glyph}.open" for glyph in TWINS["open"]]
    lines.append(f"@ANYTHING = [{' '.join(anything)} @NAMED slash.uri @ALL_STATES];")
    for kind, (_, closes) in QUOTED.items():
        inside = [glyph for glyph in anything if glyph.removesuffix(".open") not in closes.split()]
        lines.append(f"@INSIDE_{kind.upper()} = [{' '.join(inside)} @NAMED slash.uri @ALL_STATES];")
    # In "Password:", the quote after the colon closes, it doesn't open. So a value can't start with
    # anything that usually comes after a closing quote.
    after_quote = "space uni00A0 comma semicolon colon period parenright bracketright braceright greater"
    never = {*after_quote.split(), *name_quotes.split()}
    lines.append(f"@QUOTED_START = [{' '.join(glyph for glyph in any_text if glyph not in never)} slash.uri state.tok state.hex];")
    lines.append("")

    # ------------------------------------------------------------------
    # Helper single-substitution lookups (only invoked contextually)
    # ------------------------------------------------------------------
    lines.append("lookup to_tok { sub @TOK_CHAR by state.tok; } to_tok;")
    lines.append("lookup to_hex { sub @HEX by state.hex; } to_hex;")
    lines.append("lookup to_env { sub @ENV_START by state.env; } to_env;")
    lines.append("lookup to_phrase { sub @ENV_START by state.phrase; } to_phrase;")
    for note, names in TWINS.items():
        twins = " ".join(f"{g}.{note}" for g in names)
        lines.append(f"lookup to_{note} {{ sub [{' '.join(names)}] by [{twins}]; }} to_{note};")
    lines.append("lookup not_a_name {")
    lines += [f"    sub {g}.{note} by {g};" for note in ("key", "words", "loose") for g in TWINS[note]]
    lines.append("} not_a_name;")
    lines.append("lookup to_cc  { sub @DIGIT by state.cc; } to_cc;")
    lines.append("lookup to_ip  { sub [@DIGIT period] by state.ip; } to_ip;")
    lines.append("lookup to_email_at { sub at by state.email_at; } to_email_at;")
    lines.append(
        "lookup to_bar { sub [@ALNUM underscore hyphen period colon slash slash.uri space uni00A0 plus] "
        "by bar.solid; } to_bar;"
    )
    lines.append("")

    # ------------------------------------------------------------------
    # 1. API Keys, Access Tokens & JWTs — Trigger
    # ------------------------------------------------------------------
    lines.append("lookup api_prefix {")
    for prefix, _, la_cls, bmode in api_prefixes:
        *head, last = word_to_glyphs(cmap, prefix)
        prev_cls = "@PREFIX_STRICT" if bmode == "strict" else "@WORD"
        lines.append(f"    ignore sub {prev_cls} {' '.join(head)} {last}' {la_cls};")
    for prefix, min_len, la_cls, _ in api_prefixes:
        *head, last = word_to_glyphs(cmap, prefix)
        lines.append(f"    sub {' '.join(head)} {last}' lookup to_go {' '.join([la_cls] * min_len)};")
    # Telegram bot token: 7123456789:AAH...
    lines.append(f"    sub {' '.join(['@DIGIT'] * 8)} colon' lookup to_go {' '.join(['@TOK_BODY'] * 25)};")
    lines.append("} api_prefix;")
    lines.append("")

    lines.append("lookup api_first {")
    lines.append("    sub @GO @TOK_CHAR' lookup to_tok;")
    # Discord bot token: three parts, the first starting with M, N or O
    lines.append("    ignore sub [@ALNUM underscore hyphen period slash] [M N O]';")
    for first in (24, 26, 28):
        lines.append(
            f"    sub [M N O]' lookup to_tok {' '.join(['@TOK_BODY'] * (first - 1))} period "
            f"{' '.join(['@TOK_BODY'] * 6)} period {' '.join(['@TOK_BODY'] * 20)};"
        )
    # Solana private key, and any other unbroken run of 80 letters and digits (keeps the first 4)
    lines.append("    ignore sub [@ALNUM underscore hyphen slash plus] @ALNUM @ALNUM @ALNUM @ALNUM @ALNUM';")
    lines.append(f"    sub @ALNUM @ALNUM @ALNUM @ALNUM @ALNUM' lookup to_tok {' '.join(['@ALNUM'] * 75)};")
    lines.append("} api_first;")
    lines.append("")

    lines.append("lookup api_prefix_done {")
    lines += [f"    sub {g}.go by {g};" for g in TWINS["go"]]
    lines.append("} api_prefix_done;")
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
    # Wallets export private keys as 64 hex digits without the 0x (keeps the first 4)
    lines.append("    ignore sub @WORD @HEX @HEX @HEX @HEX @HEX';")
    lines.append(f"    sub @HEX @HEX @HEX @HEX @HEX' lookup to_hex {' '.join(['@HEX'] * 59)};")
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
    lines.append("lookup db_uri {")
    for scheme in db_schemes:
        head = " ".join(word_to_glyphs(cmap, scheme)[:-1])
        lines.append(f"    ignore sub @WORD {head} slash' @ENV_START;")
        lines.append(f"    sub {head} slash' lookup to_uri @ENV_START @ENV_BODY @ENV_BODY;")
    lines.append("} db_uri;")
    lines.append("")

    # ------------------------------------------------------------------
    # 6. .env / Config / JSON / YAML Secret Values — Trigger
    # ------------------------------------------------------------------
    # First find the names. These rules only ever look at an "=" or a ":".
    lines.append("lookup secret_names {")
    for kw in phrase_keywords:
        kw_toks = " ".join("@SP" if tok == "space" else tok for tok in word_to_ci_tokens(cmap, kw))
        lines.append(f"    sub {kw_toks} [equal colon]' lookup to_words;")
        lines.append(f"    sub {kw_toks} @SP equal' lookup to_words;")
        lines.append(f"    sub {kw_toks} @NAME_QUOTE colon' lookup to_words;")
        lines.append(f"    sub {kw_toks} @NAME_QUOTE @SP colon' lookup to_words;")
    # ~/.aws/credentials puts spaces around the = and no quotes
    for kw in ("SECRET_ACCESS_KEY", "SESSION_TOKEN"):
        lines.append(f"    sub {' '.join(word_to_ci_tokens(cmap, kw))} @SP equal' lookup to_loose;")
    for kw, ci in env_keywords:
        kw_toks = " ".join(word_to_ci_tokens(cmap, kw) if ci else word_to_glyphs(cmap, kw))
        lines.append(f"    sub {kw_toks} [equal colon]' lookup to_key;")  # NAME=  name:
        lines.append(f"    sub {kw_toks} @SP equal' lookup to_key;")  # name = "..."
        lines.append(f"    sub {kw_toks} @NAME_QUOTE colon' lookup to_key;")  # "name":
        lines.append(f"    sub {kw_toks} @NAME_QUOTE @SP colon' lookup to_key;")  # "name" :
    # DB_PASS=value. Not "PASS: value", which is what test runners print.
    lines.append("    sub P A S S equal' lookup to_key;")
    lines.append("} secret_names;")
    lines.append("")

    # Then drop the names whose value needs no bar, or already has one after a readable prefix
    lines.append("lookup harmless_values {")
    for gap in ("", "@SP", "@QUOTE", "@SP @QUOTE"):
        for prefix, _, _, _ in api_prefixes:
            if not prefix.endswith(" "):
                lines.append(f"    sub @NAMED' lookup not_a_name {gap} {' '.join(word_to_glyphs(cmap, prefix))} state.tok;")
        lines.append(f"    sub @NAMED' lookup not_a_name {gap} zero [x X] @HEX @HEX @HEX @HEX state.hex;")
        for scheme in db_schemes:
            lines.append(f"    sub @NAMED' lookup not_a_name {gap} {' '.join(word_to_glyphs(cmap, scheme)[:-1])} slash.uri;")
        # AUTH=false and `password: string` hide nothing, but only if that is the whole value.
        # PASSWORD=trueblood99 is a password, and "true" is a word in recovery phrases.
        if gap.endswith("@QUOTE"):
            for opens, closes in QUOTED.values():
                before = gap.replace("@QUOTE", f"[{opens}]")
                for lit in LITERALS:
                    value = f"{before} {' '.join(word_to_glyphs(cmap, lit))} [{closes}]"
                    lines.append(f"    ignore sub @NAMED' {value} [@LETTER {closes}];")  # 'none's business'
                    lines.append(f"    sub @NAMED' lookup not_a_name {value};")
            continue
        for names, literals in (("@NAMED", LITERALS), ("[colon.key colon.words]", TYPES)):
            for lit in literals:
                word = " ".join(word_to_glyphs(cmap, lit))
                lines.append(f"    ignore sub {names}' {gap} {word} @ENV_BODY_ANY;")
                lines.append(f"    ignore sub {names}' {gap} {word} period @ENV_BODY_ANY;")
                lines.append(f"    ignore sub @WORDS' {gap} {word} @SP @ALPHA;")
                lines.append(f"    sub {names}' lookup not_a_name {gap} {word};")
    lines.append("} harmless_values;")
    lines.append("")

    for kind in QUOTED:
        lines.append(f"lookup to_{kind} {{ sub @ANYTHING by state.{kind}; }} to_{kind};")
    lines.append("")

    # What can stand between the name and the value, and how far the value runs
    lines.append("lookup env_val_trigger {")
    for before in ("[slash.uri equal.key]", "colon.key @SP"):
        lines.append(f"    sub {before} @ENV_START' lookup to_env;")
    # Code says session_token = get_token() a lot. A real one is much longer.
    lines.append(f"    sub equal.loose @SP @TOK_BODY' lookup to_env {' '.join(['@TOK_BODY'] * 19)};")
    for before in ("@WORDS", "@WORDS @SP"):
        lines.append(f"    sub {before} @ENV_START' lookup to_phrase;")
    for gap in ("", "@SP "):
        lines.append(f"    ignore sub @NAMED {gap}@QUOTE' slash greater;")  # placeholder="Password:"/>
        lines.append(f"    sub @NAMED {gap}@QUOTE' lookup to_open @QUOTED_START;")
    lines.append("} env_val_trigger;")
    lines.append("")

    # ------------------------------------------------------------------
    # 7. .env / DB URI Values — Forward Propagation
    # ------------------------------------------------------------------
    lines.append("lookup env_val_propagate {")
    lines.append("    sub state.env @ENV_BODY_ANY' by state.env;")
    lines.append("    sub state.env period' @ENV_BODY_ANY by state.env;")
    # A recovery phrase carries on through spaces, up to a quote or the end of the line
    lines.append("    sub state.phrase @PHRASE_BODY' by state.phrase;")
    lines.append("    sub state.phrase [quotesingle quoteright]' @LETTER by state.phrase;")
    # A quoted value carries on through everything, up to the quote that closes it: not one after
    # a backslash, and not an apostrophe, which has a letter or a digit right behind it. In "x\\" the
    # two backslashes belong together, so that quote does close.
    for kind, (opens, closes) in QUOTED.items():
        inside = f"[state.{kind} {' '.join(f'{glyph}.open' for glyph in opens.split())}]"
        lines.append(f"    sub {inside} backslash' lookup to_{kind} [backslash {closes}]' lookup to_{kind};")
        if kind in ("dq", "sq"):  # YAML, SQL and PowerShell write it twice: 'it''s'
            lines.append(f"    sub state.{kind} [{closes}]' lookup to_{kind} [{closes}]' lookup to_{kind};")
        if kind in ("sq", "csq"):
            either = " ".join(f"{glyph} {glyph}.open" for glyph in closes.split())
            lines.append(f"    sub state.{kind} [{either}]' lookup to_{kind} @LETTER;")
        lines.append(f"    sub {inside} @INSIDE_{kind.upper()}' lookup to_{kind};")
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
    # 12. Email Addresses — Backward Propagation. "rsub" reads right to left, so one pass covers a
    #     username of any length.
    # ------------------------------------------------------------------
    lines.append("lookup email_bwd {")
    lines.append("    rsub @EMAIL_USER_SAFE' [state.email_at state.email_l] by state.email_l;")
    lines.append("    rsub @ALNUM [period hyphen]' [state.email_at state.email_l] by state.email_l;")
    lines.append("} email_bwd;")
    lines.append("")

    # ------------------------------------------------------------------
    # 13. IPv4 Addresses (d.d.d.d with strict boundary & non-OID guards)
    # ------------------------------------------------------------------
    octets = [" ".join(["@DIGIT"] * n) for n in (3, 2, 1)]
    lines.append("lookup ipv4_first_dot {")
    # Not a fifth octet, a longer number or a letter after the last one (1.2.3.4.5, 1.2.3.4567, 1.2.3.4beta)
    for o2 in octets:
        for o3 in octets:
            for o4 in octets:
                for tail in ("@ALPHA", "period @DIGIT"):
                    lines.append(f"    ignore sub period' {o2} period {o3} period {o4} {tail};")
            lines.append(f"    ignore sub period' {o2} period {o3} period @DIGIT @DIGIT @DIGIT @DIGIT;")
    # Nor anything glued to the front of the first
    lines.append("    ignore sub @DIGIT @DIGIT @DIGIT @DIGIT period';")
    for o1 in octets:
        lines.append(f"    ignore sub [@ALPHA period] {o1} period';")
    for o2 in octets:
        for o3 in octets:
            lines.append(f"    sub @DIGIT period' lookup to_ip {o2} period {o3} period @DIGIT;")
    lines.append("} ipv4_first_dot;")
    lines.append("")
    lines.append("lookup ipv4_fwd {")
    lines.append("    sub state.ip @DIGIT' by state.ip;")
    lines.append("    sub state.ip period' @DIGIT by state.ip;")
    lines.append("} ipv4_fwd;")
    lines.append("")
    lines.append("lookup ipv4_bwd {")
    lines.append("    rsub @DIGIT' state.ip by state.ip;")
    lines.append("} ipv4_bwd;")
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
    # Keys without a prefix keep their first four characters, until here
    for run, state in (("@HEX", "state.hex"), ("@ALNUM", "state.tok")):
        four = " ".join([f"{run}' lookup to_bar"] * 4)
        lines.append(f"    sub {four} {state};")
    # Blackout DB URI schemes before state.env
    for scheme in db_schemes:
        sg = [*word_to_glyphs(cmap, scheme)[:-1], "slash.uri"]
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
    lines += [f"    sub {g}.{note} by {g};" for note, names in TWINS.items() if note != "go" for g in names]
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
    lines.append("    lookup api_prefix;")
    lines.append("    lookup api_first;")
    lines.append("    lookup api_prefix_done;")
    lines.append("    lookup api_tok_propagate;")
    lines.append("    lookup hex_key_trigger;")
    lines.append("    lookup hex_key_propagate;")
    lines.append("    lookup db_uri;")
    lines.append("    lookup secret_names;")
    lines.append("    lookup harmless_values;")
    lines.append("    lookup env_val_trigger;")
    lines.append("    lookup env_val_propagate;")
    lines.append("    lookup cc_redact;")
    lines.append("    lookup ssn_redact;")
    lines.append("    lookup email_seed;")
    lines.append("    lookup email_fwd;")
    lines.append("    lookup email_bwd;")
    lines.append("    lookup ipv4_first_dot;")
    lines.append("    lookup ipv4_fwd;")
    lines.append("    lookup ipv4_bwd;")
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


def merge_gsub(font: TTFont, geist_gsub) -> None:
    """
    Put the redaction lookups ahead of Geist's own and keep Geist's features: accents, localized
    forms, ligatures. Ahead, because an "ff" ligature inside a key would end the bars right there.
    """
    ours, geist = font["GSUB"].table, geist_gsub.table

    shift = {i: i + len(ours.LookupList.Lookup) for i in range(len(geist.LookupList.Lookup))}
    geist.LookupList.mapLookups(shift)
    geist.FeatureList.mapLookups(shift)
    geist.LookupList.Lookup = ours.LookupList.Lookup + geist.LookupList.Lookup
    geist.LookupList.LookupCount = len(geist.LookupList.Lookup)

    # Our ss01 and ss02 replace Geist's. Records must be sorted by tag, so remember where each came from.
    added = ours.FeatureList.FeatureRecord
    taken = {record.FeatureTag for record in added}
    kept = [(r, i) for i, r in enumerate(geist.FeatureList.FeatureRecord) if r.FeatureTag not in taken]
    merged = sorted(kept + [(r, None) for r in added], key=lambda item: item[0].FeatureTag)
    moved = {old: new for new, (_, old) in enumerate(merged) if old is not None}
    new_ones = [new for new, (_, old) in enumerate(merged) if old is None]
    geist.FeatureList.FeatureRecord = [record for record, _ in merged]
    geist.FeatureList.FeatureCount = len(merged)

    for script in geist.ScriptList.ScriptRecord:
        for langsys in [script.Script.DefaultLangSys, *(r.LangSys for r in script.Script.LangSysRecord)]:
            if langsys is not None:
                langsys.FeatureIndex = sorted([moved[i] for i in langsys.FeatureIndex if i in moved] + new_ones)
                langsys.FeatureCount = len(langsys.FeatureIndex)

    font["GSUB"] = geist_gsub


def update_name_table(font: TTFont, family: str, style: str, base: str) -> None:
    """Set clean OpenType name table records."""
    name_table = font["name"]
    # Keep only standard Windows/Mac records we explicitly set (drop legacy Geist names)
    name_table.names = [n for n in name_table.names if n.nameID >= 256]

    postscript = f"{family.replace(' ', '')}-{style}"
    records = {
        0: f"Copyright 2026 {family} Authors. Based on {base} (Copyright 2024 The Geist Project Authors), licensed under SIL OFL 1.1.",
        1: family,
        2: style,
        3: f"1.000;RDCT;{postscript}",
        4: f"{family} {style}",
        5: "Version 1.000",
        6: postscript,
        8: "edeyow",
        9: f"{family} (based on {base} by Vercel)",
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

    # Regular and Bold are a linked pair, so apps offer them as one family with a bold button.
    if style == "Bold":
        font["OS/2"].fsSelection = font["OS/2"].fsSelection & ~0b1000000 | 0b0100000
        font["head"].macStyle |= 1


def same_font(a: TTFont, b: TTFont) -> bool:
    """True if nothing but the build timestamp differs."""
    for font in (a, b):
        font["head"].modified = font["head"].checkSumAdjustment = 0
    return set(a.keys()) == set(b.keys()) and all(a.getTableData(t) == b.getTableData(t) for t in a.keys() if t != "GlyphOrder")


def export(font: TTFont, name: str) -> None:
    """Write dist/ and docs/, leaving files alone that would only get a new timestamp."""
    DIST_DIR.mkdir(parents=True, exist_ok=True)
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    for flavor, suffix in ((None, "ttf"), ("woff2", "woff2")):
        out = DIST_DIR / f"{name}.{suffix}"
        font.flavor = flavor
        data = io.BytesIO()
        font.save(data)
        unchanged = out.exists() and same_font(TTFont(out), TTFont(io.BytesIO(data.getvalue())))
        if not unchanged:
            out.write_bytes(data.getvalue())
        shutil.copy2(out, DOCS_DIR / out.name)
        print(f"{'Unchanged' if unchanged else 'Wrote'} {out.name} ({out.stat().st_size:,} bytes)")


def build_font(family: str, base: tuple[str, str], base_name: str, weight: int, style: str) -> None:
    font = instantiateVariableFont(TTFont(fetch(*base)), {"wght": weight})
    # Clean up variable-only metadata if any remains
    for tag in ("STAT", "fvar", "gvar", "HVAR", "MVAR", "avar"):
        if tag in font:
            del font[tag]

    update_name_table(font, family, style, base_name)
    font["head"].fontRevision = 1.0
    add_custom_glyphs(font)
    add_colr_cpal(font)

    base_gsub = copy.deepcopy(font["GSUB"])
    addOpenTypeFeaturesFromString(font, build_fea(font), tables=["GSUB"])
    if family == "Redact Sans":
        merge_gsub(font, base_gsub)
    export(font, f"{family.replace(' ', '')}-{style}")


def build() -> None:
    build_font("Redact Mono", GEIST_MONO, "Geist Mono", 400, "Regular")
    build_font("Redact Sans", GEIST, "Geist", 400, "Regular")
    build_font("Redact Sans", GEIST, "Geist", 700, "Bold")
    for folder in (ROOT, DOCS_DIR):
        shutil.copy2(fetch(*OFL), folder / "OFL.txt")


if __name__ == "__main__":
    build()
