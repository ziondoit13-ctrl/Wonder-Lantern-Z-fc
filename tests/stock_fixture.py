"""Locate local integration inputs without bundling firmware with the tests."""
import os
from pathlib import Path
import unittest

from zfc_extensions.platform import zfc_181


ROOT = Path(__file__).resolve().parents[1]
STOCK_CONTAINER = ROOT.parent / 'firmware' / 'Z_fc_0181.bin'
STOCK_EG_CACHE = ROOT.parent / 'unpacked' / 'zfc_eg.bin'
EXPLICIT_SOURCE = os.environ.get('ZFC_FIRMWARE')


def load_eg():
    # An explicit but wrong path, or a corrupt local file, is a test failure.
    if EXPLICIT_SOURCE:
        return zfc_181.load_source(EXPLICIT_SOURCE)
    if STOCK_EG_CACHE.is_file():
        return zfc_181.StockImage(STOCK_EG_CACHE.read_bytes()).data
    if STOCK_CONTAINER.is_file():
        return zfc_181.load_source(STOCK_CONTAINER)
    raise unittest.SkipTest('requires a local C 1.81 image (set ZFC_FIRMWARE)')


def stock_container():
    if EXPLICIT_SOURCE and Path(EXPLICIT_SOURCE).stat().st_size == zfc_181.CONTAINER_SIZE:
        return Path(EXPLICIT_SOURCE)
    return STOCK_CONTAINER
