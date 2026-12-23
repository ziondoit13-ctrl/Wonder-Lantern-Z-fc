"""Unified Noto Sans CJK UI font replacing stock Z fc CJK fonts 0-3."""
import struct

from ...platform.fonts import (
    FONT_COUNT, FONT_SIZES, FONT_SIZES_LITERAL, FONT_TABLE, FONT_TABLE_LITERAL,
    HANS_FONT, HANT_FONT, UNIFIED_CJK_FONTS, build_font, coverage, extra_glyphs, font_blob,
)


def label_chars(font, extra=()):
    from .text import TRANSLATIONS
    column = 0 if font == HANS_FONT else 1
    pairs = list(TRANSLATIONS.values()) + list(extra)
    return set(map(chr, range(0x20, 0x7F))) | {c for pair in pairs for c in pair[column]}


def unified_chars(extra=()):
    stock = {chr(cp) for cp in (coverage(HANT_FONT, False) | coverage(HANS_FONT, False))}
    return stock | label_chars(HANS_FONT, extra) | label_chars(HANT_FONT, extra)


def add(plan, functions, common=False):
    if 'cjk_font_table' in functions:
        return functions['cjk_font_table']
    if getattr(plan, 'card', False):
        if not plan.resident.get('cjk_font_table'):
            raise ValueError('Card build requires a resident EG built with unified CJK fonts')
        functions['cjk_font_table'] = plan.resident['cjk_font_table']
        return functions['cjk_font_table']

    pointers = list(plan.image.words(FONT_TABLE, FONT_COUNT))
    sizes = list(plan.image.words(FONT_SIZES, FONT_COUNT))
    for dup, canonical in getattr(plan, 'font_aliases', {}).items():
        pointers[dup], sizes[dup] = pointers[canonical], sizes[canonical]

    template = font_blob(plan.image, HANS_FONT)
    stock_cjk_start = pointers[UNIFIED_CJK_FONTS[0]]
    stock_cjk_end = pointers[UNIFIED_CJK_FONTS[-1]] + sizes[UNIFIED_CJK_FONTS[-1]]
    if not plan.card and plan.tail_base == plan.stock_end and stock_cjk_start < stock_cjk_end:
        plan.reclaim(stock_cjk_start, stock_cjk_end, 'stock-cjk-fonts-0-3')

    all_glyphs = extra_glyphs('unified')
    wanted = None if common else unified_chars(getattr(plan, 'feature_labels', ()))
    chosen = {char: record for char, record in all_glyphs.items()
              if wanted is None or char in wanted}
    glyphs = {ord(char): bytes.fromhex(record) for char, record in chosen.items()}

    blob = build_font(template, glyphs)
    unified_addr = plan.alloc(blob)
    for font in UNIFIED_CJK_FONTS:
        pointers[font], sizes[font] = unified_addr, len(blob)

    table = plan.alloc(struct.pack(f'<{FONT_COUNT}I', *pointers))
    size_table = plan.alloc(struct.pack(f'<{FONT_COUNT}I', *sizes))
    plan.edit(FONT_TABLE_LITERAL, struct.pack('<2I', table, size_table), 'cjk-font-tables',
              expected=struct.pack('<2I', FONT_TABLE, FONT_SIZES))
    functions['cjk_font_table'] = table
    plan.features['cjk_fonts'] = dict(
        font_table=hex(table),
        size_table=hex(size_table),
        unified_font=hex(unified_addr),
        unified_size=len(blob),
        glyph_count=len(chosen),
        replaced_fonts=list(UNIFIED_CJK_FONTS),
        source='Noto Sans CJK SC Regular / Noto Sans Mono CJK SC Regular (SIL OFL 1.1)',
    )
    return table
