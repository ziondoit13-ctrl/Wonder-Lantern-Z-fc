"""Enable native Nikon Z fc extended M-mode shutter times (up to 900 seconds).

Verified on Z fc C 1.81:
  - Flag getter: 0x100F2D50 (38b5 0c46 0021 2160)
  - Extended M-mode shutter key: 0x10C1 (confirmed at 0x1022DE78 -> movw r6, #0x384 = 900s!)
    (Note: Z30 uses 0x11A3; Z fc uses 0x10C1.)
"""
import struct
from ...thumb import Thumb


def read_hook(address, getter, key, expected):
    a = Thumb(address)
    a.load(3, 'extended_m_key', key)
    a.emit('9842')                   # cmp r0, r3
    a.branch(1, 'original')          # bne original
    a.emit('0120 0860 7047')         # movs r0, #1; str r0, [r1]; bx lr
    a.label('original')
    a.emit(expected.hex())
    a.load(3, 'continuation', (getter + len(expected)) | 1)
    a.emit('1847')                   # bx r3
    return a.finish()


def add(plan):
    anc = plan.profile.exports['prop.read_flag']
    getter, expected = anc.address, anc.stock
    key = plan.profile.exports['prop.extended_m_key']
    address, _ = plan.emit(read_hook, getter, key, expected)
    jump = bytes.fromhex('004b1847') + struct.pack('<I', address | 1)
    plan.edit(getter, jump, 'm900: read extended M-mode 900s flag (key 0x10C1) as enabled', expected)
    plan.features['m900'] = {
        'getter': hex(getter),
        'read_hook': hex(address | 1),
        'property_key': hex(key),
        'maximum_seconds': 900,
        'stored_setting_unchanged': True,
        'camera_verified': False,
    }
