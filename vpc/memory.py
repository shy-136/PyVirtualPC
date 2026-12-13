"""
内存模拟模块 - Memory Simulation
=================================
模拟 PC 的物理内存 (RAM)，支持字节级读写和多块内存区域管理。

内存布局:
  0x00000000 - 0x0009FFFF : 常规内存 (640 KB)
  0x000A0000 - 0x000BFFFF : VGA 显存 (128 KB)
  0x000B8000 - 0x000BFFFF : 文本模式显存 (32 KB)
  0x000C0000 - 0x000FFFFF : BIOS ROM 区域 (256 KB)
  0x00100000 - ...         : 扩展内存 (Extended Memory)
"""

import struct
import os


class Memory:
    """物理内存模拟器"""

    # 内存区域常量
    CONVENTIONAL_END   = 0x000A0000   # 640 KB
    VGA_MEM_START      = 0x000A0000   # VGA 显存起始
    VGA_MEM_END        = 0x000C0000   # VGA 显存结束 (128 KB)
    TEXT_MEM_START     = 0x000B8000   # 文本模式显存
    BIOS_ROM_START     = 0x000C0000   # BIOS ROM 起始
    BIOS_ROM_END       = 0x00100000   # BIOS ROM 结束 (256 KB)
    EXTENDED_MEM_START = 0x00100000   # 扩展内存起始 (1 MB)

    def __init__(self, size_mb=128):
        """
        初始化内存。

        Args:
            size_mb: 内存大小 (MB)，默认 128 MB，满足 XP 推荐配置
        """
        self.size = size_mb * 1024 * 1024
        self.data = bytearray(self.size)

        # VGA 显存单独管理 (可被 GPU 模块映射)
        self.vga_memory = bytearray(128 * 1024)  # 128 KB
        self.bios_rom = bytearray(256 * 1024)     # 256 KB

        print(f"[内存] 初始化完成: {size_mb} MB (总大小 {self.size:,} 字节)")
        print(f"[内存]   常规内存: 0 - {self.CONVENTIONAL_END:#x} ({self.CONVENTIONAL_END // 1024} KB)")
        print(f"[内存]   VGA 显存: {self.VGA_MEM_START:#x} - {self.VGA_MEM_END:#x}")
        print(f"[内存]   BIOS ROM: {self.BIOS_ROM_START:#x} - {self.BIOS_ROM_END:#x}")
        print(f"[内存]   扩展内存: {self.EXTENDED_MEM_START:#x} - {self.size:#x} ({(self.size - self.EXTENDED_MEM_START) // 1024 // 1024} MB)")

    def read_byte(self, addr):
        """读取一个字节"""
        addr = addr & 0xFFFFFFFF  # 32 位地址截断
        if self.VGA_MEM_START <= addr < self.VGA_MEM_END:
            return self.vga_memory[addr - self.VGA_MEM_START]
        elif self.BIOS_ROM_START <= addr < self.BIOS_ROM_END:
            return self.bios_rom[addr - self.BIOS_ROM_START]
        elif addr < self.size:
            return self.data[addr]
        else:
            return 0xFF  # 未映射内存返回 0xFF

    def write_byte(self, addr, value):
        """写入一个字节"""
        addr = addr & 0xFFFFFFFF
        value = value & 0xFF
        if self.VGA_MEM_START <= addr < self.VGA_MEM_END:
            self.vga_memory[addr - self.VGA_MEM_START] = value
        elif self.BIOS_ROM_START <= addr < self.BIOS_ROM_END:
            # BIOS ROM 区域通常只读，但允许 BIOS 初始化时写入
            self.bios_rom[addr - self.BIOS_ROM_START] = value
        elif addr < self.size:
            self.data[addr] = value
        # 超出范围的写入被忽略 (静默)

    def read_word(self, addr):
        """读取一个字 (16 位, 小端序)"""
        lo = self.read_byte(addr)
        hi = self.read_byte(addr + 1)
        return (hi << 8) | lo

    def write_word(self, addr, value):
        """写入一个字 (16 位, 小端序)"""
        self.write_byte(addr, value & 0xFF)
        self.write_byte(addr + 1, (value >> 8) & 0xFF)

    def read_dword(self, addr):
        """读取双字 (32 位, 小端序)"""
        b0 = self.read_byte(addr)
        b1 = self.read_byte(addr + 1)
        b2 = self.read_byte(addr + 2)
        b3 = self.read_byte(addr + 3)
        return (b3 << 24) | (b2 << 16) | (b1 << 8) | b0

    def write_dword(self, addr, value):
        """写入双字 (32 位, 小端序)"""
        self.write_byte(addr, value & 0xFF)
        self.write_byte(addr + 1, (value >> 8) & 0xFF)
        self.write_byte(addr + 2, (value >> 16) & 0xFF)
        self.write_byte(addr + 3, (value >> 24) & 0xFF)

    def read_block(self, addr, size):
        """批量读取内存块"""
        return bytes(self.read_byte(addr + i) for i in range(size))

    def write_block(self, addr, data):
        """批量写入内存块"""
        for i, b in enumerate(data):
            self.write_byte(addr + i, b)

    def load_binary(self, addr, filepath):
        """从文件加载二进制数据到内存"""
        if not os.path.exists(filepath):
            raise FileNotFoundError(f"找不到文件: {filepath}")
        with open(filepath, 'rb') as f:
            data = f.read()
        self.write_block(addr, data)
        print(f"[内存] 已加载 {filepath} -> 0x{addr:08X} ({len(data)} 字节)")
        return len(data)

    def load_bios(self, bios_path=None):
        """
        加载 BIOS ROM。
        如果没有提供 BIOS 文件，则加载内置的最小 BIOS。
        """
        if bios_path and os.path.exists(bios_path):
            self.load_binary(self.BIOS_ROM_START, bios_path)
        else:
            print("[内存] 使用内置最小 BIOS")
            # 内置 BIOS 由 BIOS 模块填充

    def dump(self, start, length, per_line=16):
        """调试用: 打印内存转储"""
        for offset in range(0, length, per_line):
            addr = start + offset
            hex_bytes = []
            ascii_chars = []
            for i in range(per_line):
                if offset + i < length:
                    b = self.read_byte(addr + i)
                    hex_bytes.append(f"{b:02X}")
                    ascii_chars.append(chr(b) if 32 <= b < 127 else '.')
                else:
                    hex_bytes.append("  ")
                    ascii_chars.append(' ')
            hex_str = ' '.join(hex_bytes)
            ascii_str = ''.join(ascii_chars)
            print(f"  {addr:08X}: {hex_str}  |{ascii_str}|")

    def clear(self):
        """清空所有内存"""
        self.data = bytearray(self.size)
        self.vga_memory = bytearray(128 * 1024)

    def get_extended_memory_kb(self):
        """返回扩展内存大小 (KB)"""
        ext = self.size - self.EXTENDED_MEM_START
        return ext // 1024

    def get_total_memory_kb(self):
        """返回总内存大小 (KB)"""
        return self.size // 1024
