"""Small Thumb-2 harness for isolated code paths with stubbed camera services."""
import struct
import sys
from pathlib import Path

from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_THUMB
from unicorn.arm_const import (
    UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
    UC_ARM_REG_R3, UC_ARM_REG_SP,
)

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from zfc_extensions.assembly import assemble

CODE, RET, DATA, STACK = 0x20000000, 0x2000FF00, 0x20010000, 0x20030000
ARGS = (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)


class Thumb:
    def __init__(self, source, capacity=0xF000):
        self.uc = uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        uc.mem_map(CODE, STACK - CODE)
        uc.mem_write(CODE, assemble(source, CODE, capacity) if isinstance(source, str) else source)
        uc.mem_map(0x10000000, 0x600000)
        uc.mem_map(0xC1800000, 0x900000)

    def put(self, addr, *words):
        self.uc.mem_write(addr, struct.pack(f'<{len(words)}I', *(w & 0xffffffff for w in words)))

    def word(self, addr):
        return struct.unpack('<I', self.uc.mem_read(addr, 4))[0]

    def stub(self, address, fn):
        def call(uc, pc, size, data):
            if uc.reg_read(UC_ARM_REG_SP) % 8:
                raise AssertionError(f'unaligned stack at native call {address:#x}')
            result = fn(*(uc.reg_read(reg) for reg in ARGS))
            uc.reg_write(UC_ARM_REG_R0, (result or 0) & 0xffffffff)
            uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))
        self.uc.hook_add(UC_HOOK_CODE, call, begin=address, end=address)

    def run(self, *values, entry=CODE, limit=500_000):
        uc = self.uc
        uc.reg_write(UC_ARM_REG_SP, STACK)
        uc.reg_write(UC_ARM_REG_LR, RET | 1)
        for reg, value in zip(ARGS, values):
            uc.reg_write(reg, value & 0xffffffff)
        uc.emu_start(entry | 1, RET, count=limit)
        if uc.reg_read(UC_ARM_REG_PC) != RET or uc.reg_read(UC_ARM_REG_SP) != STACK:
            raise AssertionError(f'did not return with balanced stack at {uc.reg_read(UC_ARM_REG_PC):#x}')
        return uc.reg_read(UC_ARM_REG_R0)
