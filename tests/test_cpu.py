"""
CPU 单元测试
============
测试 x86 CPU 模拟器的基本指令执行。
"""

import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from vpc.memory import Memory
from vpc.cpu import CPU


def make_cpu(mem_size_mb=1):
    """创建测试用 CPU"""
    mem = Memory(mem_size_mb)
    cpu = CPU(mem)
    cpu.max_instructions = 10000
    cpu.seg_regs['cs'] = 0x0000  # 测试时使用 CS=0, 线性地址 = EIP
    return cpu, mem


def test_nop():
    """测试 NOP 指令"""
    cpu, mem = make_cpu()
    cpu.eip = 0x1000
    cpu.seg_regs['cs'] = 0x0000
    mem.write_byte(0x1000, 0x90)  # NOP
    old_eip = cpu.eip
    cpu.step()
    assert cpu.eip == old_eip + 1, f"NOP 应该推进 EIP, got {cpu.eip:#x}"
    print("  PASS: NOP")


def test_mov_immediate():
    """测试 MOV 立即数到寄存器"""
    cpu, mem = make_cpu()
    cpu.eip = 0x1000

    # MOV AX, 0x1234  (B8 34 12)
    mem.write_byte(0x1000, 0xB8)
    mem.write_byte(0x1001, 0x34)
    mem.write_byte(0x1002, 0x12)
    cpu.step()
    assert (cpu.regs['eax'] & 0xFFFF) == 0x1234, f"MOV AX, imm16 failed: {cpu.regs['eax']:#x}"
    print("  PASS: MOV AX, 0x1234")

    # MOV AL, 0xAB  (B0 AB)
    mem.write_byte(cpu.eip, 0xB0)
    mem.write_byte(cpu.eip + 1, 0xAB)
    cpu.step()
    assert (cpu.regs['eax'] & 0xFF) == 0xAB, f"MOV AL, imm8 failed: {cpu.regs['eax']:#x}"
    print("  PASS: MOV AL, 0xAB")


def test_push_pop():
    """测试 PUSH/POP"""
    cpu, mem = make_cpu()
    cpu.eip = 0x1000
    cpu.seg_regs['ss'] = 0x0000
    cpu.regs['esp'] = 0x8000

    # MOV AX, 0x5678
    mem.write_byte(0x1000, 0xB8)
    mem.write_byte(0x1001, 0x78)
    mem.write_byte(0x1002, 0x56)
    cpu.step()

    # PUSH AX (50)
    mem.write_byte(cpu.eip, 0x50)
    cpu.step()
    assert cpu.regs['esp'] == 0x7FFE, f"PUSH ESP should be 0x7FFE, got {cpu.regs['esp']:#x}"

    # 检查内存中的值
    val = mem.read_word(0x7FFE)
    assert val == 0x5678, f"PUSH value should be 0x5678, got {val:#x}"

    # 修改 AX
    mem.write_byte(cpu.eip, 0xB8)
    mem.write_byte(cpu.eip + 1, 0x00)
    mem.write_byte(cpu.eip + 2, 0x00)
    cpu.step()

    # POP BX (5B)
    mem.write_byte(cpu.eip, 0x5B)
    cpu.step()
    assert (cpu.regs['ebx'] & 0xFFFF) == 0x5678, f"POP BX should be 0x5678, got {cpu.regs['ebx']:#x}"
    print("  PASS: PUSH/POP")


def test_add_sub():
    """测试 ADD/SUB"""
    cpu, mem = make_cpu()
    cpu.eip = 0x1000

    # MOV AX, 10
    mem.write_byte(0x1000, 0xB8)
    mem.write_byte(0x1001, 0x0A)
    mem.write_byte(0x1002, 0x00)
    cpu.step()

    # ADD AX, 5  (05 05 00)
    mem.write_byte(cpu.eip, 0x05)
    mem.write_byte(cpu.eip + 1, 0x05)
    mem.write_byte(cpu.eip + 2, 0x00)
    cpu.step()
    assert (cpu.regs['eax'] & 0xFFFF) == 15, f"ADD AX, 5 failed: {cpu.regs['eax']:#x}"
    assert cpu.eflags['zf'] == 0, "ZF should be 0"
    print("  PASS: ADD AX, 5")

    # SUB AX, 15  (2D 0F 00)
    mem.write_byte(cpu.eip, 0x2D)
    mem.write_byte(cpu.eip + 1, 0x0F)
    mem.write_byte(cpu.eip + 2, 0x00)
    cpu.step()
    assert (cpu.regs['eax'] & 0xFFFF) == 0, f"SUB AX, 15 failed: {cpu.regs['eax']:#x}"
    assert cpu.eflags['zf'] == 1, "ZF should be 1"
    print("  PASS: SUB AX, 15 (ZF=1)")


def test_cmp_jz():
    """测试 CMP + JZ"""
    cpu, mem = make_cpu()
    cpu.eip = 0x1000

    # MOV AX, 42
    mem.write_byte(0x1000, 0xB8)
    mem.write_byte(0x1001, 0x2A)
    mem.write_byte(0x1002, 0x00)
    cpu.step()

    # CMP AX, 42  (3D 2A 00)
    mem.write_byte(cpu.eip, 0x3D)
    mem.write_byte(cpu.eip + 1, 0x2A)
    mem.write_byte(cpu.eip + 2, 0x00)
    cpu.step()
    assert cpu.eflags['zf'] == 1, "CMP should set ZF"

    # JZ +5  (74 05)
    jz_addr = cpu.eip
    mem.write_byte(cpu.eip, 0x74)
    mem.write_byte(cpu.eip + 1, 0x05)
    cpu.step()
    expected_eip = (jz_addr + 2 + 5) & 0xFFFF
    assert cpu.eip == expected_eip, f"JZ should jump to {expected_eip:#x}, got {cpu.eip:#x}"
    print("  PASS: CMP + JZ")


def test_loop():
    """测试 LOOP 指令"""
    cpu, mem = make_cpu()
    cpu.eip = 0x1000

    # MOV CX, 3
    mem.write_byte(0x1000, 0xB9)
    mem.write_byte(0x1001, 0x03)
    mem.write_byte(0x1002, 0x00)
    cpu.step()

    # MOV AX, 0
    mem.write_byte(cpu.eip, 0xB8)
    mem.write_byte(cpu.eip + 1, 0x00)
    mem.write_byte(cpu.eip + 2, 0x00)
    cpu.step()

    loop_start = cpu.eip
    # ADD AX, 1
    mem.write_byte(cpu.eip, 0x05)
    mem.write_byte(cpu.eip + 1, 0x01)
    mem.write_byte(cpu.eip + 2, 0x00)
    cpu.step()

    # LOOP loop_start (E2 xx)
    offset = loop_start - (cpu.eip + 2)
    mem.write_byte(cpu.eip, 0xE2)
    mem.write_byte(cpu.eip + 1, offset & 0xFF)
    cpu.step()  # CX=2, 跳回

    # 再执行 ADD
    cpu.step()
    # 再执行 LOOP
    cpu.step()  # CX=1, 跳回

    cpu.step()  # ADD
    cpu.step()  # LOOP -> CX=0, 不跳

    assert (cpu.regs['eax'] & 0xFFFF) == 3, f"LOOP should run 3 times, AX={cpu.regs['eax']:#x}"
    print("  PASS: LOOP x3")


def test_call_ret():
    """测试 CALL/RET"""
    cpu, mem = make_cpu()
    cpu.eip = 0x1000
    cpu.seg_regs['ss'] = 0x0000
    cpu.regs['esp'] = 0x8000

    # CALL +5 (E8 05 00) - 跳到 0x1007
    mem.write_byte(0x1000, 0xE8)
    mem.write_byte(0x1001, 0x02)
    mem.write_byte(0x1002, 0x00)
    cpu.step()

    # 现在 EIP 应该在 0x1005 (子程序)
    # MOV AX, 0x42
    mem.write_byte(cpu.eip, 0xB8)
    mem.write_byte(cpu.eip + 1, 0x42)
    mem.write_byte(cpu.eip + 2, 0x00)
    cpu.step()

    # RET (C3)
    mem.write_byte(cpu.eip, 0xC3)
    cpu.step()

    # 应该返回到 0x1005 (CALL 下一条)
    assert (cpu.regs['eax'] & 0xFFFF) == 0x42, f"CALL/RET: AX should be 0x42"
    print("  PASS: CALL/RET")


def test_flags():
    """测试标志位"""
    cpu, mem = make_cpu()
    cpu.eip = 0x1000

    # STC - 设置 CF
    mem.write_byte(0x1000, 0xF9)
    cpu.step()
    assert cpu.eflags['cf'] == 1, "STC should set CF"

    # CLC - 清除 CF
    mem.write_byte(cpu.eip, 0xF8)
    cpu.step()
    assert cpu.eflags['cf'] == 0, "CLC should clear CF"

    # STD - 设置 DF
    mem.write_byte(cpu.eip, 0xFD)
    cpu.step()
    assert cpu.eflags['df'] == 1, "STD should set DF"

    # CLD - 清除 DF
    mem.write_byte(cpu.eip, 0xFC)
    cpu.step()
    assert cpu.eflags['df'] == 0, "CLD should clear DF"

    # CMC - 翻转 CF
    mem.write_byte(cpu.eip, 0xF5)
    cpu.step()
    assert cpu.eflags['cf'] == 1, "CMC should flip CF"

    print("  PASS: 标志位操作 (STC/CLC/STD/CLD/CMC)")


def test_xor_self():
    """测试 XOR REG, REG (清零惯用法)"""
    cpu, mem = make_cpu()
    cpu.eip = 0x1000

    # 先设置 AX 为非零
    mem.write_byte(0x1000, 0xB8)
    mem.write_byte(0x1001, 0xFF)
    mem.write_byte(0x1002, 0xFF)
    cpu.step()

    # XOR AX, AX (31 C0)
    mem.write_byte(cpu.eip, 0x31)
    mem.write_byte(cpu.eip + 1, 0xC0)
    cpu.step()

    assert (cpu.regs['eax'] & 0xFFFF) == 0, "XOR AX, AX should clear AX"
    assert cpu.eflags['zf'] == 1, "XOR AX, AX should set ZF"
    assert cpu.eflags['cf'] == 0, "XOR should clear CF"
    print("  PASS: XOR AX, AX (清零)")


def test_hlt():
    """测试 HLT 指令"""
    cpu, mem = make_cpu()
    cpu.eip = 0x1000

    mem.write_byte(0x1000, 0xF4)  # HLT
    cpu.step()
    assert cpu.halted == True, "HLT should stop CPU"
    print("  PASS: HLT")


def run_all_tests():
    """运行所有测试"""
    print("=" * 50)
    print("  PyVirtualPC CPU 单元测试")
    print("=" * 50)
    print()

    tests = [
        test_nop,
        test_mov_immediate,
        test_push_pop,
        test_add_sub,
        test_cmp_jz,
        test_loop,
        test_call_ret,
        test_flags,
        test_xor_self,
        test_hlt,
    ]

    passed = 0
    failed = 0

    for test in tests:
        try:
            test()
            passed += 1
        except Exception as e:
            print(f"  FAIL: {test.__name__}: {e}")
            failed += 1

    print()
    print(f"  结果: {passed} 通过, {failed} 失败, 共 {len(tests)} 个测试")
    print("=" * 50)
    return failed == 0


if __name__ == '__main__':
    success = run_all_tests()
    sys.exit(0 if success else 1)
