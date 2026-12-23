"""Compose Nikon Z fc C 1.81 modular firmware presets (SD-card patch or direct EG)."""
from .plan import Plan

FEATURE_ORDER = (
    'liveview-dual',
    'custom-disp',
    'shutter-sound',
    'm900',
    'mtp-fast',
    'video-rot',
    'bitrate-slowmo-uncap',
    'aspect-profiles',
    'photo-zebra',
    'imenu-page2',
    'wifi-5ghz',
    'skin-soften',
    'soft-focus',
    'photo-lut',
    'film-grain',
    'date-stamp',
    'portrait-ui',
    'nef-menu',
    'gyro-evr',
    '3d-tracking',
    'af-frame-colour',
    'af-tracker',
    'focus-lock',
    'level-type-a',
    'iso-double-click',
    'focal-length',
    'imu-embedding',
    'nef-uncompressed',
    'nef-compressed',
    'battery-percent',
)
NEF_FIXED_FEATURES = ('nef-uncompressed', 'nef-compressed')
NEF_COMPRESSION_FEATURES = ('nef-menu',) + NEF_FIXED_FEATURES
IMU_FEATURES = ('gyro-evr', 'imu-embedding')
EXPERIMENTAL_FEATURES = ('battery-percent',)
# Replaced in full by custom-disp (still available as standalone opt-in presets).
SUPERSEDED_FEATURES = ('liveview-dual', 'level-type-a')
FULL_FEATURES = tuple(
    name for name in FEATURE_ORDER
    if name not in NEF_FIXED_FEATURES + EXPERIMENTAL_FEATURES + SUPERSEDED_FEATURES + ('imu-embedding',)
)

# Features that pull the decoupled extension menu framework automatically (without shutter-sound).
MENU_FEATURES = (
    'custom-disp',
    'shutter-sound',
    'bitrate-slowmo-uncap',
    'aspect-profiles',
    'photo-zebra',
    'imenu-page2',
    'skin-soften',
    'soft-focus',
    'photo-lut',
    'film-grain',
    'date-stamp',
    'portrait-ui',
    'nef-menu',
    'gyro-evr',
    '3d-tracking',
    'af-frame-colour',
    'af-tracker',
    'focus-lock',
    'level-type-a',
    'iso-double-click',
)

PRESETS = ('full',) + FEATURE_ORDER


def resolve_presets(preset='full'):
    selected = [preset] if isinstance(preset, str) else list(preset)
    if not selected:
        raise ValueError('Select at least one feature preset')
    features = set()
    for name in selected:
        if name not in PRESETS:
            raise ValueError(f'Unknown feature preset: {name!r}')
        if name == 'full':
            features.update(FULL_FEATURES)
        else:
            features.add(name)
    # Fixed NEF preset chosen alongside full replaces nef-menu automatically.
    if 'nef-menu' not in selected and any(name in features for name in NEF_FIXED_FEATURES):
        features.discard('nef-menu')
    if sum(name in features for name in NEF_COMPRESSION_FEATURES) > 1:
        raise ValueError('Select only one NEF compression preset (nef-menu, nef-uncompressed, or nef-compressed)')
    # Standalone imu-embedding chosen alongside full replaces gyro-evr automatically.
    if 'gyro-evr' not in selected and 'imu-embedding' in features:
        features.discard('gyro-evr')
    if sum(name in features for name in IMU_FEATURES) > 1:
        raise ValueError('gyro-evr and imu-embedding are mutually exclusive (gyro-evr already includes optional Gyroflow data)')
    if 'custom-disp' in features and 'liveview-dual' in features:
        raise ValueError('custom-disp replaces liveview-dual: choose one')
    if 'custom-disp' in features and 'level-type-a' in features:
        raise ValueError('custom-disp includes per-page Type A level: do not also select level-type-a')
    if 'level-type-a' in features and 'focus-lock' not in features:
        raise ValueError('level-type-a requires focus-lock')
    if 'battery-percent' in features and 'focus-lock' in features:
        raise ValueError('battery-percent and focus-lock share the live-view image draw hook')
    return list(dict.fromkeys(selected)), [f for f in FEATURE_ORDER if f in features]


def build(source, preset='full', *, tail_base=None, card=False, resident=None, ready_banner=True,
          menu_tab=False, resident_id=None, aspect_mask=None, aspect_native_lv=None, build_tag='zfc-perf'):
    selected, features = resolve_presets(preset)
    plan = Plan(source, tail_base=tail_base, card=card, resident=resident)
    plan.overlay_available = bool(card and ready_banner and 'battery-percent' not in features)

    if aspect_native_lv is None:
        aspect_native_lv = ('aspect-profiles' in features and not aspect_mask)
    if aspect_mask is None:
        aspect_mask = False

    if 'liveview-dual' in features:
        from .features.liveview import dual as liveview_dual
        liveview_dual.add(plan)

    if 'm900' in features:
        from .features.photo import long_exposure
        long_exposure.add(plan)

    # focus-lock payload must be placed before menu_fw so focus_lock_ui can bind its entry table.
    if 'focus-lock' in features:
        from .features.photo import focus_lock
        focus_lock.prepare(plan)

    # Extension menu framework is independent of shutter-sound; pulled automatically by any menu feature.
    if menu_tab or any(name in features for name in MENU_FEATURES):
        from .features.menu import framework as menu_fw
        menu_fw.add(
            plan,
            sound='shutter-sound' in features,
            menu_tab=menu_tab,
            bitrate='bitrate-slowmo-uncap' in features,
            aspect='aspect-profiles' in features,
            aspect_mask=aspect_mask,
            aspect_native_lv=aspect_native_lv,
            zebra='photo-zebra' in features,
            imenu='imenu-page2' in features,
            plut='photo-lut' in features,
            soft='soft-focus' in features,
            skin='skin-soften' in features,
            grain='film-grain' in features,
            stamp='date-stamp' in features,
            portrait='portrait-ui' in features,
            nef='nef-menu' in features,
            gyro='gyro-evr' in features,
            trk3d='3d-tracking' in features,
            afcol='af-frame-colour' in features,
            aftrk='af-tracker' in features,
            flock='focus-lock' in features,
            level='level-type-a' in features,
            cdisp='custom-disp' in features,
            isodbl='iso-double-click' in features,
            build_tag=build_tag,
            resident_id=resident_id,
            feature_count=len(features),
        )

    if 'mtp-fast' in features:
        from .features.connect import mtp_fast
        mtp_fast.add(plan)
    if 'custom-disp' in features:
        from .features.liveview import custom_disp
        custom_disp.add(plan)
    if 'video-rot' in features:
        from .features.video import rotation
        rotation.add(plan)
    if 'bitrate-slowmo-uncap' in features:
        from .features.video import bitrate
        bitrate.add(plan)
    if 'photo-zebra' in features:
        from .features.photo import zebra
        zebra.add(plan)
    if 'wifi-5ghz' in features:
        from .features.connect import wifi_5ghz
        wifi_5ghz.add(plan)
    if 'skin-soften' in features:
        from .features.photo import skin_soften
        skin_soften.add(
            plan,
            downstream=any(f in features for f in ('soft-focus', 'photo-lut', 'film-grain', 'date-stamp')),
            shared_detect=('3d-tracking' in features),
        )
    if 'soft-focus' in features:
        from .features.photo import soft_focus
        soft_focus.add(
            plan,
            downstream=any(f in features for f in ('photo-lut', 'film-grain', 'date-stamp')),
        )
    if 'photo-lut' in features:
        from .features.photo import photo_lut
        photo_lut.add(plan, downstream=('date-stamp' in features or 'film-grain' in features))
    if 'imenu-page2' in features:
        from .features.photo import imenu_page2
        imenu_page2.add(plan)
    if 'film-grain' in features:
        from .features.photo import film_grain
        film_grain.add(plan, stamp='date-stamp' in features)
    if 'date-stamp' in features:
        from .features.photo import date_stamp
        date_stamp.add(plan)
    if 'portrait-ui' in features:
        from .features.portrait import layout as portrait_layout
        portrait_layout.add(plan)
    if '3d-tracking' in features:
        from .features.tracking3d import tracking as tracking3d
        tracking3d.add(plan)
    if 'af-frame-colour' in features:
        from .features.photo import af_frame_colour
        af_frame_colour.add(plan)
    if 'iso-double-click' in features:
        from .features.photo import iso_double_click
        iso_double_click.add(plan)
    if 'focal-length' in features:
        from .features.photo import focal_length
        focal_length.add(plan)

    # Focus-lock and level-type-a must register before IMU hook (direct EG imu_extras) and ready_banner.
    if 'focus-lock' in features:
        from .features.photo import focus_lock
        focus_lock.add(plan, readout=True)
    if 'level-type-a' in features or ('custom-disp' in features and 'focus-lock' in features):
        from .features.photo import level as level_type_a
        level_type_a.add(plan)

    # Gyro e-VR, standalone imu-embedding, af-tracker, and direct-EG imu_extras share ONE IMU-task hook.
    if 'gyro-evr' in features:
        from .features.gyro import evr as gyro_evr
        gyro_evr.add(plan, install_imu=('af-tracker' not in features))
    if 'af-tracker' in features:
        from .features.photo import af_tracker
        af_tracker.add(
            plan,
            choice=plan.aftrk_choice,
            gyro_autostart=getattr(plan, 'gyro_autostart', None),
            install_imu=('imu-embedding' not in features),
        )
    if 'imu-embedding' in features:
        from .features.gyro import imu_embedding
        imu_embedding.add(plan)
    if getattr(plan, 'imu_extras', None) and 'imu_hook' not in plan.features:
        from .features.modules import imu_hook
        imu_hook.add(plan)

    for nef_preset in NEF_FIXED_FEATURES:
        if nef_preset in features:
            from .features.nef import compression
            compression.add(plan, nef_preset)
    if 'nef-menu' in features:
        from .features.nef import menu as nef_menu
        nef_menu.add(plan)
    if 'battery-percent' in features:
        from .features.photo import battery_percent
        battery_percent.add(plan)

    if card and ready_banner and 'battery-percent' not in features:
        from .features.card import ready_banner as rb
        rb.add(plan, len(features))

    from .features.menu import images as menu_images
    menu_images.install(plan)

    report = {
        'model': plan.profile.model,
        'firmware': plan.profile.firmware,
        'preset': selected[0] if len(selected) == 1 else selected,
        'selected_presets': selected,
        'enabled_features': features,
        'features': plan.features,
    }
    if card:
        return plan, report
    output, patch_report = plan.finish()
    patch_report.update(report)
    return output, patch_report
