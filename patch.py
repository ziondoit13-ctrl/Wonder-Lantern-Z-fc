#!/usr/bin/env python3
"""Wonder Lantern Z fc (Nikon Z fc C 1.81) firmware & SD card patch builder."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / 'src'))

from zfc_extensions import build as build_mod, card
from zfc_extensions.patch import write_new_files
from zfc_extensions.platform import profile as camera_profile, zfc_181


def main():
    ap = argparse.ArgumentParser(description='Build Nikon Z fc C 1.81 resident loader and ZFC/WL.PATCH card kit.')
    ap.add_argument('presets', nargs='*', default=['full'],
                    help=f'Feature presets (default: full). Available: {", ".join(build_mod.PRESETS)}')
    ap.add_argument('--source', required=True, help='Path to official Nikon Z_fc_0181.bin (or unpacked EG)')
    ap.add_argument('--output', required=True, help='Output directory (card mode) or EG198581.BIN path (direct mode)')
    ap.add_argument('--card', action='store_true', help='Build resident EG198581.BIN + ZFC/WL.PATCH SD card kit')
    ap.add_argument('--patch-only', action='store_true', help='With --card: only rebuild ZFC/WL.PATCH')
    ap.add_argument('--no-banner', action='store_true', help='Omit the live-view ready checkmark badge')
    ap.add_argument('--menu-tab', action='store_true', help='Expose Extensions as an 8th tab in the main menu tab bar')
    ap.add_argument('--universal', action='store_true', help='Set resident_id=0 (universal v2.5+ card patch)')
    args = ap.parse_args()
    if not args.card and (args.patch_only or args.universal or args.no_banner):
        ap.error('--patch-only, --universal and --no-banner require --card')
    if not args.card:
        out_path = Path(args.output)
        report_path = out_path.with_suffix('.json')
        if out_path.suffix.lower() == '.json':
            ap.error('direct image and JSON report must have different paths')
        for path in (out_path, report_path):
            if path.exists():
                ap.error(f'Refusing to overwrite existing {path}')

    eg = zfc_181.load_source(args.source)
    prof = camera_profile.get()
    problems = prof.verify(eg)
    if problems:
        raise SystemExit('CameraProfile verification failed:\n  ' + '\n  '.join(problems))

    if args.card:
        resident, patch, report, checks = card.write_kit(
            eg, args.presets, args.output,
            patch_only=args.patch_only, ready_banner=not args.no_banner,
            universal=args.universal, menu_tab=args.menu_tab,
        )
        out = Path(args.output)
        if not args.patch_only:
            print(f'Built resident EG : {out / prof.resident_name} ({len(resident.image):,} B, id={resident.identity:#010x})')
        print(f'Built card patch  : {out / prof.card_dir / "WL.PATCH"} ({report["patch_bytes"]:,} B, '
              f'{report["card"]["edits"]} edits, {report["card"]["tail_bytes"]:,} B tail)')
        print(f'Enabled features  : {", ".join(report["enabled_features"])}')
        for chk in checks:
            print(f'Restore check     : {chk.describe()}')
    else:
        image, report = build_mod.build(eg, args.presets, card=False, menu_tab=args.menu_tab)
        write_new_files(((report_path, json.dumps(report, indent=2).encode()), (out_path, image)))
        print(f'Built direct EG   : {out_path} ({len(image):,} B, sha256={report["sha256"][:16]}...)')
        print(f'Enabled features  : {", ".join(report["enabled_features"])}')


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError) as exc:
        raise SystemExit(str(exc)) from exc
