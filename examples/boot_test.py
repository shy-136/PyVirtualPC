"""
引导测试示例
============
演示如何编写一个简单的引导程序并在 PyVirtualPC 中运行。
"""

import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from vpc import VirtualMachine


def write_boot_sector(memory):
    """
    编写一个简单的引导扇区。
    引导扇区位于 0x7C00, 大小 512 字节, 最后两字节为 0x55AA。

    这个程序:
    1. 清屏
    2. 打印 "PyVirtualPC Boot Test"
    3. 计算 1+2+3+...+10 并显示结果
    4. 停机
    """

    # 引导程序机器码
    code = bytes([
        # === 初始化 ===
        0xFA,                 # CLI
        0x31, 0xC0,           # XOR AX, AX
        0x8E, 0xD0,           # MOV SS, AX
        0xBC, 0x00, 0x7C,     # MOV SP, 7C00h
        0xFB,                 # STI
        0x8E, 0xD8,           # MOV DS, AX
        0x8E, 0xC0,           # MOV ES, AX

        # === 清屏 ===
        0xB4, 0x06,           # MOV AH, 06h (scroll up)
        0xB0, 0x00,           # MOV AL, 00h (all lines)
        0xB9, 0x00, 0x00,     # MOV CX, 0000h (top-left)
        0xBA, 0x18, 0x4F,     # MOV DX, 184Fh (bottom-right)
        0xBB, 0x07, 0x00,     # MOV BX, 0007h (attr)
        0xCD, 0x10,           # INT 10h

        # === 设置光标到 (0,0) ===
        0xB4, 0x02,           # MOV AH, 02h
        0xBA, 0x00, 0x00,     # MOV DX, 0000h
        0xBB, 0x00, 0x00,     # MOV BX, 0000h
        0xCD, 0x10,           # INT 10h

        # === 打印 "Boot Test OK!" ===
        0xBE, 0x70, 0x7C,     # MOV SI, 7C70h (message)
        # loop:
        0xAC,                 # LODSB
        0x3C, 0x00,           # CMP AL, 0
        0x74, 0x08,           # JZ done
        0xB4, 0x0E,           # MOV AH, 0Eh
        0xBB, 0x0F, 0x00,     # MOV BX, 000Fh
        0xCD, 0x10,           # INT 10h
        0xEB, 0xF2,           # JMP loop
        # done:

        # === 计算 1+2+...+10 ===
        0x31, 0xC0,           # XOR AX, AX (sum = 0)
        0xB9, 0x01, 0x00,     # MOV CX, 1 (counter)
        # add_loop:
        0x01, 0xC8,           # ADD AX, CX
        0x41,                 # INC CX
        0x83, 0xF9, 0x0B,     # CMP CX, 11
        0x75, 0xF8,           # JNZ add_loop (offset = 60 - 68 = -8)
        # AX = 55 (0x37) = 1+2+...+10

        # === 停机 ===
        0xF4,                 # HLT
        0xEB, 0xFD,           # JMP halt
    ])

    # 填充到偏移 0x70 (消息位置)
    padding = bytes(0x70 - len(code))
    code = code + padding

    # 消息字符串
    message = b"Boot Test OK!\0"
    code = code + message

    # 填充到 510 字节
    remaining = 510 - len(code)
    if remaining > 0:
        code = code + bytes(remaining)

    # 引导签名
    code = code + bytes([0x55, 0xAA])

    return code


def main():
    print("=" * 50)
    print("  引导测试示例")
    print("=" * 50)
    print()

    # 创建虚拟机
    vm = VirtualMachine({
        'memory_mb': 64,
        'disk_size_mb': 512,
        'use_gpu': False,
        'max_instructions': 100000,
    })

    # 写入引导扇区
    boot_code = write_boot_sector(vm.memory)
    vm.memory.write_block(0x7C00, boot_code)

    # 设置 CPU 状态
    vm.cpu.eip = 0x7C00
    vm.cpu.seg_regs['cs'] = 0x0000
    vm.cpu.seg_regs['ds'] = 0x0000
    vm.cpu.seg_regs['es'] = 0x0000
    vm.cpu.seg_regs['ss'] = 0x0000
    vm.cpu.regs['esp'] = 0x7C00

    print("[测试] 引导程序已加载")
    print(f"[测试] 大小: {len(boot_code)} 字节")
    print(f"[测试] 入口: 0x7C00")
    print(f"[测试] 签名: 0x{boot_code[510]:02X}{boot_code[511]:02X}")
    print()

    # 运行
    print("[测试] 执行引导程序...")
    vm.cpu.run(max_steps=1000)
    print()

    # 检查结果
    print("[测试] 结果:")
    vm.cpu.dump_state()
    print()

    # 验证: AX 应该等于 55 (1+2+...+10)
    ax = vm.cpu.regs['eax'] & 0xFFFF
    if ax == 55:
        print(f"  [OK] AX = {ax} (1+2+...+10 = 55)")
    else:
        print(f"  [FAIL] AX = {ax}, 期望 55")

    # 验证: 屏幕输出
    screen = vm.gpu.get_text_content()
    if "Boot Test OK!" in screen:
        print(f"  [OK] 屏幕显示: Boot Test OK!")
    else:
        print(f"  [INFO] 屏幕内容: {repr(screen[:80])}")

    print()
    print("[测试] 完成!")


if __name__ == '__main__':
    main()
