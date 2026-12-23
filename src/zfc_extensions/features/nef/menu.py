"""Dynamic NEF compression hooks driven by Z fc extension menu (struct offsets +0x224 / +0x252)."""
from ...assembly import constant, invoke, jump

MODE_UNCOMPRESSED = 0
MODE_COMPRESSED = 2
SNAPSHOT_MODE_OFFSET = 0x224    # Verified on Z fc C 1.81 (vs 0x22C on Z30!)

SITES = (
    # 0x101E510C (mod4=0, 8B): ldrb r1,[r0,#3]; strb.w r1,[sl,#0x25a]; ldrb r1,[r0,#4]
    dict(kind='register', address=0x101E510C, expected=bytes.fromhex('c1788af85a120179'),
         head='ldrb r1,[r0,#3];', tail='strb.w r1,[sl,#0x25a];ldrb r1,[r0,#4];',
         slot=8, resume=0x101E5114, name='NEF compression menu: source record byte'),
    # 0x101523CE (mod4=2, 12B): ldrb.w r1,[r0,#0x252]; strb.w r1,[r0,#0x224]; ldr.w r0,[r4,#0x3a4]
    dict(kind='register', address=0x101523CE, expected=bytes.fromhex('90f8521280f82412d4f8a403'),
         head='ldrb.w r1,[r0,#0x252];', tail='strb.w r1,[r0,#0x224];ldr.w r0,[r4,#0x3a4];',
         slot=8, resume=0x101523DA, name='NEF compression menu: shot path'),
    # 0x10152736 (mod4=2, 12B): ldrb.w r0,[r5,#0x252]; strb.w r0,[r6,#0x24]; ldrb.w r0,[r5,#0x251]
    dict(kind='register', address=0x10152736, expected=bytes.fromhex('95f8520286f8240095f85102'),
         head='ldrb.w r0,[r5,#0x252];', tail='strb.w r0,[r6,#0x24];ldrb.w r0,[r5,#0x251];',
         slot=4, resume=0x10152742, name='NEF compression menu: pipeline request'),
    # 0x1015E672 (mod4=2, 10B): ldrb.w r1,[r0,#0x252]; strb.w r1,[r0,#0x224]; ldr r0,[sp,#4]
    dict(kind='register', address=0x1015E672, expected=bytes.fromhex('90f8521280f824120198'),
         head='ldrb.w r1,[r0,#0x252];', tail='strb.w r1,[r0,#0x224];ldr r0,[sp,#4];',
         slot=8, resume=0x1015E67C, name='NEF compression menu: alternate shot path'),
    # 0x1014240E (mod4=2, 10B): push {r4-r6,lr}; movs r5,#0; mov r4,r1; sub sp,#0x170; mov r6,r0
    dict(kind='snapshot', address=0x1014240E, expected=bytes.fromhex('70b500250c46dcb00646'),
         head='', tail='push {r4,r5,r6,lr};movs r5,#0;mov r4,r1;sub sp,#0x170;mov r6,r0;',
         slot=8, resume=0x10142418, name='NEF compression menu: capture config creation'),
)


def selection_code(site, get, state_offset):
    if site['kind'] == 'register':
        apply = f"str r3,[sp,#{site['slot']}];"
    else:
        apply = f"ldr r1,[sp,#{site['slot']}];cmp r1,#0;beq stock;strb.w r3,[r1,#{SNAPSHOT_MODE_OFFSET}];"
    return f'''
        {invoke(get)}cmp r0,#0;beq stock;
        {constant('r1', state_offset)}ldr r0,[r0,r1];
        cmp r0,#1;beq compressed;cmp r0,#2;bne stock;
        movs r3,#{MODE_UNCOMPRESSED};b put;
        compressed:movs r3,#{MODE_COMPRESSED};
        put:{apply}
    '''


def cave_source(site, get, state_offset):
    return f'''
        {site['head']}
        push {{r0-r3,r12,lr}};mrs r0,apsr;push {{r0}};
        {selection_code(site, get, state_offset)}
        stock:pop {{r0}};msr apsr_nzcvq,r0;pop {{r0-r3,r12,lr}};
        {site['tail']}
        ldr.w pc, ={site['resume'] | 1};
    '''


def add(plan):
    control = plan.features['nef_compression_control']
    get = int(plan.features['menu_framework']['functions']['get'], 16)
    hooks = []
    for site in SITES:
        entry, code = plan.assemble(cave_source(site, get, control['state_offset']), 192)
        plan.edit(site['address'], jump(site['address'], entry, len(site['expected'])),
                  site['name'], site['expected'])
        hooks.append(dict(site=hex(site['address']), kind=site['kind'], entry=hex(entry | 1), size=len(code)))
    plan.features['nef_menu'] = dict(
        hooks=hooks,
        selections={'0': 'stock lossless', '1': 'compressed (mode 2)', '2': 'uncompressed (mode 0)'},
        state_offset=control['state_offset'], settings_file='WL-NEF.CFG',
        snapshot_offset=hex(SNAPSHOT_MODE_OFFSET), camera_verified=False,
    )
