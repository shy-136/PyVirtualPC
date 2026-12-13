#!/usr/bin/env python3
"""
PyVirtualPC - Python x86 32-bit 计算机模拟器
=============================================
主入口程序

用法:
  python main.py                        # 使用默认配置启动
  python main.py --iso <ISO文件路径>     # 加载 ISO 并引导
  python main.py --memory 256           # 设置内存大小 (MB)
  python main.py --disk-size 4096       # 设置磁盘大小 (MB)
  python main.py --no-gpu               # 禁用图形显示
  python main.py --interactive          # 直接进入交互模式
  python main.py --demo                 # 运行内置演示

目标: 模拟一台完整的 x86 计算机，能加载 ISO 并尝试引导操作系统
配置要求: 满足 Windows XP 最低配置 (233MHz CPU, 64MB RAM, 1.5GB 硬盘)
"""

import argparse
import os
import sys

# 确保能找到 vpc 包
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from vpc import VirtualMachine


def parse_args():
    parser = argparse.ArgumentParser(
        description='PyVirtualPC - Python x86 32-bit 计算机模拟器',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  python main.py --demo                    运行内置演示
  python main.py --iso winxp.iso           尝试引导 Windows XP
  python main.py --memory 128 --disk-size 2048  自定义配置
  python main.py --interactive             交互调试模式
        """
    )

    parser.add_argument('--iso', type=str, default=None,
                        help='ISO 映像文件路径')
    parser.add_argument('--floppy', type=str, default=None,
                        help='软盘镜像文件路径 (.img, 支持 1.44MB/720KB/360KB)')
    parser.add_argument('--memory', type=int, default=128,
                        help='内存大小 (MB), 默认 128')
    parser.add_argument('--disk-size', type=int, default=2048,
                        help='磁盘大小 (MB), 默认 2048 (2GB)')
    parser.add_argument('--disk-path', type=str, default=None,
                        help='磁盘映像文件夹路径')
    parser.add_argument('--no-gpu', action='store_true',
                        help='禁用图形显示 (仅文本模式)')
    parser.add_argument('--interactive', action='store_true',
                        help='直接进入交互调试模式')
    parser.add_argument('--demo', action='store_true',
                        help='运行内置演示程序')
    parser.add_argument('--max-instructions', type=int, default=10_000_000,
                        help='最大指令数 (防止无限循环)')

    return parser.parse_args()


def run_demo(vm):
    """
    运行内置演示: 在内存中写入一小段引导程序并执行。
    演示 CPU 的基本指令执行能力。
    """
    print()
    print("=" * 60)
    print("  内置演示: Hello from PyVirtualPC!")
    print("=" * 60)
    print()

    # 在内存 0x7C00 处写入一个简单的引导程序
    # 这个程序会:
    # 1. 设置段寄存器
    # 2. 通过 INT 10h 在屏幕上打印字符
    # 3. 进入 HLT 循环

    boot_program = bytes([
        # === 引导程序入口 (0x7C00) ===
        0xFA,                 # CLI           - 关中断
        0x31, 0xC0,           # XOR AX, AX    - AX = 0
        0x8E, 0xD0,           # MOV SS, AX    - SS = 0
        0xBC, 0x00, 0x7C,     # MOV SP, 0x7C00 - 设置栈顶
        0xFB,                 # STI           - 开中断
        0x8E, 0xD8,           # MOV DS, AX    - DS = 0
        0x8E, 0xC0,           # MOV ES, AX    - ES = 0

        # === 清屏 (INT 10h, AH=06h) ===
        0xB4, 0x06,           # MOV AH, 06h   - 滚动功能
        0xB0, 0x00,           # MOV AL, 00h   - 滚动全部
        0xB9, 0x00, 0x00,     # MOV CX, 0000h - 左上角 (0,0)
        0xBA, 0x18, 0x4F,     # MOV DX, 184Fh - 右下角 (24,79)
        0xBB, 0x07, 0x00,     # MOV BX, 0007h - 属性 (白底黑字)
        0xCD, 0x10,           # INT 10h       - 调用视频服务

        # === 设置光标位置 (INT 10h, AH=02h) ===
        0xB4, 0x02,           # MOV AH, 02h   - 设置光标
        0xBA, 0x00, 0x00,     # MOV DX, 0000h - 行 0, 列 0
        0xBB, 0x00, 0x00,     # MOV BX, 0000h - 页 0
        0xCD, 0x10,           # INT 10h

        # === 打印字符串 (逐个字符 INT 10h, AH=0Eh) ===
        0xBE, 0x70, 0x7C,     # MOV SI, 0x7C70 - 指向消息字符串
        # 循环:
        0xAC,                 # LODSB          - AL = [DS:SI], SI++
        0x3C, 0x00,           # CMP AL, 0      - 是否结束?
        0x74, 0x08,           # JZ done         - 是则跳出
        0xB4, 0x0E,           # MOV AH, 0Eh    - TTY 输出
        0xBB, 0x0F, 0x00,     # MOV BX, 000Fh  - 白色
        0xCD, 0x10,           # INT 10h
        0xEB, 0xF2,           # JMP loop        - 继续循环
        # done:

        # === 打印换行 ===
        0xB4, 0x0E,           # MOV AH, 0Eh
        0xB0, 0x0D,           # MOV AL, 0Dh    - CR
        0xBB, 0x0F, 0x00,     # MOV BX, 000Fh
        0xCD, 0x10,           # INT 10h
        0xB0, 0x0A,           # MOV AL, 0Ah    - LF
        0xCD, 0x10,           # INT 10h

        # === HLT 循环 ===
        0xF4,                 # HLT             - 停机
        0xEB, 0xFD,           # JMP halt        - 无限循环

        # === 填充到偏移 0x70 (消息字符串位置) ===
    ])

    # 填充到 0x70
    padding = bytes(0x70 - len(boot_program))
    boot_program = boot_program + padding

    # 消息字符串
    message = b"Hello from PyVirtualPC! x86 CPU is working.\0"
    boot_program = boot_program + message

    # 填充到 510 字节 + 引导签名
    remaining = 510 - len(boot_program)
    if remaining > 0:
        boot_program = boot_program + bytes(remaining)
    boot_program = boot_program + bytes([0x55, 0xAA])

    # 写入内存
    vm.memory.write_block(0x7C00, boot_program)

    # 设置 CPU 状态
    vm.cpu.eip = 0x7C00
    vm.cpu.seg_regs['cs'] = 0x0000
    vm.cpu.seg_regs['ds'] = 0x0000
    vm.cpu.seg_regs['es'] = 0x0000
    vm.cpu.seg_regs['ss'] = 0x0000
    vm.cpu.regs['esp'] = 0x7C00

    print(f"[演示] 引导程序已加载到 0x7C00 ({len(boot_program)} 字节)")
    print(f"[演示] 消息: {message[:-1].decode()}")
    print()

    # 执行
    print("[演示] 开始执行引导程序...")
    print("-" * 40)

    vm.cpu.run(max_steps=500)

    print("-" * 40)
    print()

    # 显示结果
    print("[演示] 执行结果:")
    vm.cpu.dump_state()
    print()

    # 显示屏幕内容
    print("[演示] 屏幕输出:")
    screen = vm.gpu.get_text_content()
    for line in screen.split('\n'):
        if line.strip():
            print(f"  | {line}")

    print()
    print("[演示] 演示完成!")
    print()

    # 保存截图
    screenshot_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'demo_screenshot.bmp')
    vm.gpu.save_screenshot(screenshot_path)


def main():
    args = parse_args()

    # 构建配置
    disk_path = args.disk_path or os.path.join(
        os.path.dirname(os.path.abspath(__file__)), 'disk_image'
    )

    config = {
        'memory_mb': args.memory,
        'disk_path': disk_path,
        'disk_size_mb': args.disk_size,
        'iso_path': args.iso,
        'floppy_path': args.floppy,
        'use_gpu': not args.no_gpu,
        'max_instructions': args.max_instructions,
    }

    # 创建虚拟机
    vm = VirtualMachine(config)

    if args.demo:
        # 运行演示
        run_demo(vm)
    elif args.interactive:
        # 交互模式
        vm.bios.post()
        vm._interactive_mode()
    elif args.iso or args.floppy:
        # 从 ISO / 软盘引导
        if args.iso and not os.path.exists(args.iso):
            print(f"错误: ISO 文件不存在: {args.iso}")
            sys.exit(1)
        if args.floppy and not os.path.exists(args.floppy):
            print(f"错误: 软盘镜像不存在: {args.floppy}")
            sys.exit(1)
        vm.power_on()
    else:
        # 默认: 运行演示
        print("提示: 未指定操作，运行内置演示。使用 --help 查看选项。")
        print()
        run_demo(vm)

    # 清理
    vm.disk.flush()
    vm.gpu.close()
    if vm.iso:
        vm.iso.close()


if __name__ == '__main__':
    main()
