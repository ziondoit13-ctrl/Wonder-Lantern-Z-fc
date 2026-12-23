"""Latch native orientation metadata when a new movie mux context is configured on Z fc C 1.81."""
from ...assembly import assemble, constant, invoke, jump

EXPECTED_MATRIX = bytes.fromhex(
    '00010000 00000000 00000000'
    '00000000 00010000 00000000'
    '00000000 00000000 40000000')
ROT90_MATRIX = bytes.fromhex(
    '00000000 ffff0000 00000000'
    '00010000 00000000 00000000'
    '00000000 00000000 40000000')
ROT180_MATRIX = bytes.fromhex(
    'ffff0000 00000000 00000000'
    '00000000 ffff0000 00000000'
    '00000000 00000000 40000000')
ROT270_MATRIX = bytes.fromhex(
    '00000000 00010000 00000000'
    'ffff0000 00000000 00000000'
    '00000000 00000000 40000000')

POSE_DEGREES = (0, 90, 270, 180)
POSE_MATRICES = (EXPECTED_MATRIX, ROT90_MATRIX, ROT270_MATRIX, ROT180_MATRIX)
ORIENTATION_PREFIX = bytes.fromhex('ec48c16804200129')
VIDEO_MATRIX_OFFSET = 0x109
CONFIGURE_CAPACITY = 192
COPY_CAPACITY = 64


def configure_wrapper(address, matrices, get_orient, memcpy_arm, resume, err_exit):
    return assemble(f'''
        push {{r3-r7,lr}}; mov r4,r0; bl body; mov r6,r0;
        cmp r6,#0; bne done;
        {invoke(get_orient)}
        cmp r0,#3; bls known; movs r0,#0;
        known: movs r1,#36; mul r0,r0,r1;
        {constant('r1', matrices)} add r1,r0;
        addw r0,r4,#{VIDEO_MATRIX_OFFSET}; movs r2,#36;
        {invoke(memcpy_arm, thumb=False)}
        done: mov r0,r6; pop {{r3-r7,pc}};
        body: push {{r4-r8,lr}};
        cbz r0,invalid; cbz r1,invalid; ldr r2,[r1];
        {constant('r12', resume | 1)} bx r12;
        invalid: {constant('r12', err_exit | 1)} bx r12;
    ''', address, CONFIGURE_CAPACITY)


def copy_wrapper(address, stock_matrix, memcpy_arm, resume):
    return assemble(f'''
        cbz r4,stock; addw r1,r4,#{VIDEO_MATRIX_OFFSET}; b copy;
        stock: {constant('r1', stock_matrix)}
        copy: add r0,sp,#0x2c;
        {invoke(memcpy_arm, thumb=False)}
        {constant('r12', resume | 1)} bx r12;
    ''', address, COPY_CAPACITY)


def add(plan):
    ex = plan.profile.exports
    matrix_addr = ex['video.stock_matrix']
    get_orient = ex['video.orientation'] & ~1
    cfg_anc = ex['video.mux_configure']
    cfg_err = ex['video.mux_configure_error'] & ~1
    copy_anc = ex['video.matrix_copy']
    memcpy_arm = ex['libc.memcpy_arm']
    if plan.image.read(matrix_addr, 36) != EXPECTED_MATRIX:
        raise ValueError(f'Unexpected stock video matrix at {matrix_addr:#x}')
    if plan.image.read(get_orient, len(ORIENTATION_PREFIX)) != ORIENTATION_PREFIX:
        raise ValueError(f'Unexpected Z fc orientation getter at {get_orient:#x}')
    matrices = plan.alloc(b''.join(POSE_MATRICES))
    cfg_resume = cfg_anc.address + len(cfg_anc.stock)
    copy_resume = copy_anc.address + len(copy_anc.stock)
    configure, _ = plan.emit(configure_wrapper, matrices, get_orient, memcpy_arm, cfg_resume, cfg_err)
    copier, _ = plan.emit(copy_wrapper, matrix_addr, memcpy_arm, copy_resume)
    plan.edit(cfg_anc.address, jump(cfg_anc.address, configure, len(cfg_anc.stock)),
              'video-rot: latch movie orientation on mux configure', cfg_anc.stock)
    plan.edit(copy_anc.address, jump(copy_anc.address, copier, len(copy_anc.stock)),
              'video-rot: copy latched orientation into tkhd', copy_anc.stock)
    plan.features['video_rot'] = {
        'orientation_getter': hex(get_orient),
        'configure_hook': hex(configure | 1),
        'copy_hook': hex(copier | 1),
        'matrix_table': hex(matrices),
        'matrix_slot_offset': hex(VIDEO_MATRIX_OFFSET),
        'camera_verified': False,
    }
