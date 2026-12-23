"""Show focal length for every CPU lens in Nikon Z fc photo live view.

Verified on Z fc C 1.81:
  - Focal updater gate call: 0x10329B2A (halfword-aligned, 10-byte window):
      0x10329B2A: 3b20        movs r0, #0x3b
      0x10329B2C: fbf71cfb    bl   0x10325168  ; widget_gate
      0x10329B30: 0028        cmp  r0, #0
      0x10329B32: 22d0        beq  0x10329b7a  ; zero_exit
      0x10329B34: ...         resume
  - Widget descriptor table: 0x107439D0 (entry array at descriptor + 0x30)
"""
from ...assembly import assemble, constant as c, invoke as n, jump

WIDGET = 0x3B
RAM_LO, RAM_HI = 0xC1800000, 0xC3000000


def code(entry, table, gate, resume, zero_exit):
    return assemble(f'''
        push {{r1-r3}};
        {c('r0', table + WIDGET * 4)}ldr r0,[r0];
        {c('r1', RAM_LO)}cmp r0,r1;blo skip;{c('r1', RAM_HI)}cmp r0,r1;bhs skip;
        ldr r0,[r0,#0x30];
        {c('r1', RAM_LO)}cmp r0,r1;blo skip;{c('r1', RAM_HI)}cmp r0,r1;bhs skip;
        movs r1,#1;strb r1,[r0,#1];
        skip:
        pop {{r1-r3}};
        movs r0,#{WIDGET};
        {n(gate)}
        cmp r0,#0;beq is_zero;
        ldr.w pc,={resume};
        is_zero:
        ldr.w pc,={zero_exit};
    ''', entry, 112)


def add(plan):
    ex = plan.profile.exports
    anc = ex['lv.focal_gate_call']
    site, expected = anc.address, anc.stock
    gate = ex['lv.widget_gate'] & ~1
    table = ex['lv.widget_table']
    resume = ex['lv.focal_resume']
    zero_exit = ex['lv.focal_zero']
    entry, body = plan.emit(code, table, gate, resume, zero_exit)
    plan.edit(site, jump(site, entry, len(expected)),
              'focal-length: enable CPU lens focal length display', expected)
    plan.features['focal_length'] = dict(
        site=hex(site), entry=hex(entry | 1), size=len(body), widget=hex(WIDGET),
        descriptor_table=hex(table), value_address=hex(ex['lv.focal_value']),
        camera_verified=False,
    )
