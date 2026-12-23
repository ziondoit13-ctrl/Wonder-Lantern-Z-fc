"""Keep one file record alive across MTP GetObjectPropList per-object builder on Z fc C 1.81."""
from ...assembly import assemble, constant, invoke, jump

FOLDER_KIND = 2
VIRTUAL_KIND = 7
CAPACITY = 128


def wrapper(address, builder, expected, handle_to_file, acquire, release, count_only):
    displaced = ','.join(str(value) for value in expected)
    return assemble(f'''
        push {{r3-r7,lr}}; mov r4,r0; mov r5,r1; mov r6,r2; movs r7,#0;
        lsrs r0,r4,#27; cmp r0,#{FOLDER_KIND}; beq run; cmp r0,#{VIRTUAL_KIND}; beq run;
        {constant('r0', count_only)} ldr r0,[r0]; cmp r0,#0; bne run;
        mov r0,r4; {invoke(handle_to_file)} {invoke(acquire)} mov r7,r0;
        run: mov r0,r4; mov r1,r5; mov r2,r6; bl body; mov r4,r0;
        cmp r7,#0; beq done; mov r0,r7; {invoke(release)}
        done: mov r0,r4; pop {{r3-r7,pc}};
        body: .byte {displaced}; {constant('r12', (builder + len(expected)) | 1)} bx r12;
    ''', address, CAPACITY)


def add(plan):
    ex = plan.profile.exports
    anc = ex['mtp.prop_list_object']
    builder, expected = anc.address, anc.stock
    handle_to_file = ex['mtp.handle_to_file'] & ~1
    acquire = ex['mtp.record_acquire'] & ~1
    release = ex['mtp.record_release'] & ~1
    count_only = ex['mtp.count_only']
    address, _ = plan.emit(wrapper, builder, expected, handle_to_file, acquire, release, count_only)
    plan.edit(builder, jump(builder, address, len(expected)),
              'mtp-fast: hold file record across MTP object property list', expected)
    plan.features['mtp_fast'] = {
        'wrapper': hex(address | 1),
        'builder': hex(builder),
        'handle_to_file': hex(handle_to_file),
        'record_acquire': hex(acquire),
        'record_release': hex(release),
        'count_only': hex(count_only),
        'camera_verified': False,
    }
