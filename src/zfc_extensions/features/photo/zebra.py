"""Native highlight zebra display in Nikon Z fc C 1.81 photo live view with independent menu switch."""
from ...assembly import constant, invoke, jump

BINDING_ADDR = 0x115FDAEC
BINDING_EXPECTED = (0x1099, 0, 0x115F5410, 0x115FAC7C, 0x101764E7, 0x10176633)
HELPER_FN = 0x10163232
GATES = (
    (0x101765DA, bytes.fromhex('ecf72afe9db1032c11d106e0'), 'Photo zebra effective-pattern gate'),
    (0x10176706, bytes.fromhex('ecf794fd9db1032f11d106e0'), 'Photo zebra availability gate'),
)
GATE_A = 0x101765DE
GATE_B = 0x1017670A


def add(plan):
    if plan.image.words(BINDING_ADDR, 6) != BINDING_EXPECTED:
        raise ValueError(f'Unexpected Z fc native highlight binding at {BINDING_ADDR:#x}')
    if 'photo_zebra_control' not in plan.features:
        # Standalone fallback without menu framework
        plan.edit(GATE_A, bytes.fromhex('00bf'), 'photo-zebra: bypass gate A', bytes.fromhex('9db1'))
        plan.edit(GATE_B, bytes.fromhex('00bf'), 'photo-zebra: bypass gate B', bytes.fromhex('9db1'))
        plan.features['photo_zebra'] = {'gates': [hex(GATE_A), hex(GATE_B)], 'menu_switch': False}
        return

    control = plan.features['photo_zebra_control']
    get = int(plan.features['menu_framework']['functions']['get'], 16)
    switch = f"""cmp r5,#0;bne switch_done;
        push {{r0-r3,r12,lr}};{invoke(get)}cmp r0,#0;beq disabled;
        {constant('r1', control['state_offset'])}ldr r0,[r0,r1];cmp r0,#1;
        pop {{r0-r3,r12,lr}};bne reject;b switch_done;
        disabled:pop {{r0-r3,r12,lr}};b reject;
        switch_done:"""
    hooks = []
    for (address, expected, name), peaking, accept, reject in zip(
            GATES, ('r4', 'r7'), (0x101765F4, 0x10176720), (0x10176608, 0x10176734)):
        entry, code = plan.assemble(f'''
            push {{r2, r12}};
            {invoke(HELPER_FN)}
            pop {{r2, r12}};
            {switch}
            push {{r1}};
            cmp r5, #0; bne restore;
            movw r1, #0x2a1; tst r6, r1;
            pop {{r1}}; bne reject;
            b peaking;
          restore:
            pop {{r1}};
          peaking:
            cmp {peaking}, #3; bne reject;
            ldr.w pc, ={accept | 1};
          reject:
            ldr.w pc, ={reject | 1};
        ''', 128)
        plan.edit(address, jump(address, entry, len(expected)), name, expected)
        hooks.append(dict(site=hex(address), entry=hex(entry | 1), size=len(code)))
    plan.features['photo_zebra'] = dict(
        pattern_property='0x1099',
        patches=[hex(a) for a, _, _ in GATES],
        hooks=hooks,
        menu_switch=True,
        switch_default=0,
        camera_verified=False,
    )
