"""
虚拟机主模块 - Virtual Machine Coordinator
============================================
将所有模拟组件整合在一起，管理完整的虚拟机生命周期:
  1. 初始化所有硬件
  2. 执行 POST (上电自检)
  3. 加载引导设备
  4. 运行 CPU 主循环
  5. 处理 I/O 和中断
"""

import os
import sys
import time

from .cpu import CPU
from .memory import Memory
from .disk import DiskController
from .floppy import FloppyController
from .gpu import GPU
from .bios import BIOS
from .iso_reader import ISOReader


class VirtualMachine:
    """PyVirtualPC 虚拟机"""

    VERSION = "1.0.0"
    NAME = "PyVirtualPC"

    def __init__(self, config=None):
        """
        初始化虚拟机。

        Args:
            config: 配置字典，包含:
                - memory_mb: 内存大小 (MB)
                - disk_path: 磁盘映像路径
                - disk_size_mb: 磁盘大小 (MB)
                - iso_path: ISO 文件路径 (可选)
                - bios_path: BIOS ROM 路径 (可选)
                - use_gpu: 是否启用图形显示
                - max_instructions: 最大指令数
        """
        if config is None:
            config = {}

        self.config = config
        self.running = False
        self.start_time = 0

        print("=" * 60)
        print(f"  {self.NAME} v{self.VERSION}")
        print(f"  Python x86 32-bit 计算机模拟器")
        print("=" * 60)
        print()

        # ── 初始化内存 ──
        mem_mb = config.get('memory_mb', 128)
        self.memory = Memory(mem_mb)
        print()

        # ── 初始化磁盘 ──
        disk_path = config.get('disk_path', os.path.join(os.getcwd(), 'disk_image'))
        disk_mb = config.get('disk_size_mb', 2048)
        self.disk = DiskController(disk_path, disk_mb)
        print()

        # ── 初始化显卡 ──
        use_gpu = config.get('use_gpu', True)
        self.gpu = GPU(self.memory, use_pygame=use_gpu)
        print()

        # ── 加载 ISO (可选) ──
        self.iso = None
        iso_path = config.get('iso_path')
        if iso_path and os.path.exists(iso_path):
            self.iso = ISOReader(iso_path)
            print()

        # ── 初始化软驱 (可选) ──
        self.floppy = None
        floppy_path = config.get('floppy_path')
        if floppy_path and os.path.exists(floppy_path):
            self.floppy = FloppyController(floppy_path, drive_id=0x00)
            print()

        # ── 初始化 CPU ──
        self.cpu = CPU(self.memory)
        max_instr = config.get('max_instructions', 10_000_000)
        self.cpu.max_instructions = max_instr
        print()

        # ── 初始化 BIOS ──
        bios_path = config.get('bios_path')
        self.bios = BIOS(self.memory, self.disk, self.gpu, self.iso, self.floppy)

        # 注册中断处理
        self.cpu.int_handler = lambda int_num, cpu: self.bios.handle_interrupt(int_num, cpu)
        print()

        # ── 加载 BIOS ROM ──
        self.memory.load_bios(bios_path)

        print()
        print("=" * 60)
        print("  硬件配置总览")
        print("=" * 60)
        print(f"  CPU:    x86 32-bit (模拟)")
        print(f"  内存:   {mem_mb} MB")
        print(f"  硬盘:   {disk_mb} MB @ {disk_path}")
        print(f"  显卡:   VGA 兼容 {'(pygame)' if use_gpu else '(文本)'}")
        print(f"  光驱:   {'已加载 ISO' if self.iso else '无'}")
        print(f"  软驱:   {'已加载 ' + os.path.basename(floppy_path) if self.floppy else '无'}")
        print(f"  指令上限: {max_instr:,}")
        print("=" * 60)
        print()

    def power_on(self):
        """
        开机: POST -> 引导 -> 运行
        """
        print("[VM] === 开机 ===")
        self.running = True
        self.start_time = time.time()

        # 1. POST
        self.bios.post()
        print()

        # 2. 引导
        boot_info = self.bios.boot()
        if boot_info:
            print(f"[VM] 引导源: {boot_info['source']}")
            print(f"[VM] 引导扇区已加载到 0x{boot_info['address']:05X}")
            print()

            # 3. 设置 CPU 初始状态
            self.cpu.eip = 0x7C00  # 引导扇区入口
            self.cpu.seg_regs['cs'] = 0x0000
            self.cpu.seg_regs['ds'] = 0x0000
            self.cpu.seg_regs['es'] = 0x0000
            self.cpu.seg_regs['ss'] = 0x0000
            self.cpu.regs['esp'] = 0x7C00  # 栈在引导扇区下方

            # 4. 运行
            print("[VM] === 开始执行 ===")
            self._run_loop()
        else:
            print("[VM] 没有可引导设备，进入 BIOS 交互模式")
            self._interactive_mode()

    def _run_loop(self):
        """CPU 主执行循环"""
        try:
            while self.running and not self.cpu.halted:
                self.cpu.step()

                # 定期更新显示
                if self.cpu.instruction_count % 10000 == 0 and self.gpu.pygame_available:
                    self.gpu.update_display()

        except KeyboardInterrupt:
            print("\n[VM] 用户中断 (Ctrl+C)")
        finally:
            self._shutdown()

    def _interactive_mode(self):
        """交互式调试模式"""
        print("[VM] 进入交互式调试模式")
        print("  命令: step, run, regs, mem <addr>, disk, gpu, quit")
        print()

        while True:
            try:
                cmd = input("PyVPC> ").strip().lower()
            except (EOFError, KeyboardInterrupt):
                break

            if not cmd:
                continue
            elif cmd == 'quit' or cmd == 'exit' or cmd == 'q':
                break
            elif cmd == 'step' or cmd == 's':
                self.cpu.step()
                self.cpu.dump_state()
            elif cmd == 'run' or cmd == 'r':
                self.cpu.run()
                self.cpu.dump_state()
            elif cmd == 'regs':
                self.cpu.dump_state()
            elif cmd.startswith('mem'):
                parts = cmd.split()
                if len(parts) >= 2:
                    try:
                        addr = int(parts[1], 16)
                        length = int(parts[2], 16) if len(parts) >= 3 else 64
                        self.memory.dump(addr, length)
                    except ValueError:
                        print("用法: mem <十六进制地址> [长度]")
                else:
                    print("用法: mem <十六进制地址> [长度]")
            elif cmd == 'disk':
                info = self.disk.get_disk_info()
                for k, v in info.items():
                    print(f"  {k}: {v}")
            elif cmd == 'gpu':
                if self.gpu.mode == self.gpu.MODE_TEXT_80x25:
                    content = self.gpu.get_text_content()
                    print(content)
                else:
                    print(f"  图形模式: {self.gpu.pixel_width}x{self.gpu.pixel_height}")
            elif cmd == 'screen':
                content = self.gpu.get_text_content()
                print(content)
            elif cmd == 'screenshot':
                self.gpu.save_screenshot('screenshot.bmp')
            elif cmd == 'iso':
                if self.iso:
                    self.iso.print_tree()
                else:
                    print("没有加载 ISO")
            elif cmd == 'help':
                print("  step/s    - 单步执行")
                print("  run/r     - 连续执行")
                print("  regs      - 显示寄存器")
                print("  mem <addr> [len] - 查看内存")
                print("  disk      - 磁盘信息")
                print("  gpu       - 显卡状态")
                print("  screen    - 显示屏幕文本")
                print("  screenshot - 保存截图")
                print("  iso       - 列出 ISO 内容")
                print("  quit/q    - 退出")
            else:
                print(f"未知命令: {cmd}")

        self._shutdown()

    def _shutdown(self):
        """关机"""
        elapsed = time.time() - self.start_time if self.start_time else 0
        print()
        print("[VM] === 关机 ===")
        print(f"  运行时间: {elapsed:.2f} 秒")
        print(f"  执行指令: {self.cpu.instruction_count:,}")
        if elapsed > 0:
            mips = self.cpu.instruction_count / elapsed / 1_000_000
            print(f"  模拟速度: {mips:.2f} MIPS")

        # 保存磁盘数据
        self.disk.flush()
        if self.floppy:
            self.floppy.flush()
        self.gpu.close()
        self.running = False

    def load_iso(self, iso_path):
        """加载 ISO 文件"""
        if self.iso:
            self.iso.close()
        self.iso = ISOReader(iso_path)
        self.bios.iso = self.iso

    def load_disk_image(self, disk_path):
        """加载磁盘映像"""
        self.disk = DiskController(disk_path, self.config.get('disk_size_mb', 2048))
        self.bios.disk = self.disk

    def load_floppy(self, floppy_path):
        """加载软盘镜像"""
        self.floppy = FloppyController(floppy_path, drive_id=0x00)
        self.bios.floppy = self.floppy
        print(f"[VM] 软盘已加载: {floppy_path}")

    def reset(self):
        """重置虚拟机"""
        print("[VM] 重置...")
        self.cpu.__init__(self.memory)
        self.cpu.int_handler = lambda int_num, cpu: self.bios.handle_interrupt(int_num, cpu)
        self.memory.clear()
        self.bios.__init__(self.memory, self.disk, self.gpu, self.iso)
        self.cpu.int_handler = lambda int_num, cpu: self.bios.handle_interrupt(int_num, cpu)
