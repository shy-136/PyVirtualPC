"""
PyVirtualPC 配置文件
====================
定义虚拟机的默认硬件配置。
目标: 满足 Windows XP 最低运行要求。
"""

# ── 系统配置 ──
VM_NAME = "PyVirtualPC"
VM_VERSION = "1.0.0"

# ── CPU 配置 ──
CPU_ARCH = "x86"
CPU_BITS = 32
CPU_FREQ_MHZ = 233          # 模拟频率 (XP 最低要求)
CPU_MAX_INSTRUCTIONS = 10_000_000

# ── 内存配置 ──
MEMORY_MB = 128             # 默认 128 MB (XP 推荐 128 MB, 最低 64 MB)
MEMORY_MIN_MB = 64          # XP 最低要求
MEMORY_MAX_MB = 4096        # 最大 4 GB (32位寻址限制)

# ── 磁盘配置 ──
DISK_SIZE_MB = 2048         # 默认 2 GB (XP 最低 1.5 GB)
DISK_SECTOR_SIZE = 512      # 扇区大小
DISK_PATH = "disk_image"    # 磁盘映像文件夹

# ── 显卡配置 ──
GPU_VGA_COMPATIBLE = True
GPU_DEFAULT_MODE = 0x03     # 80x25 文本模式
GPU_TEXT_COLS = 80
GPU_TEXT_ROWS = 25
GPU_GRAPHICS_MODES = {
    0x03: (80, 25, 4),      # 文本模式 80x25, 16色
    0x13: (320, 200, 8),    # 图形模式 320x200, 256色 (Mode 13h)
    0x12: (640, 480, 4),    # 图形模式 640x480, 16色
}

# ── BIOS 配置 ──
BIOS_ROM_START = 0xF0000
BIOS_ROM_SIZE = 0x10000     # 64 KB

# ── 内存布局 ──
MEM_MAP = {
    'conventional': (0x00000, 0x9FFFF),     # 640 KB 常规内存
    'vga':         (0xA0000, 0xBFFFF),     # 128 KB VGA 显存
    'bios_rom':    (0xC0000, 0xFFFFF),     # 256 KB BIOS/ROM
    'extended':    (0x100000, None),       # 扩展内存 (到物理内存末尾)
}

# ── 中断向量 ──
IVT_BASE = 0x0000
IVT_SIZE = 0x0400   # 256 个中断 × 4 字节

# ── BDA (BIOS 数据区) ──
BDA_BASE = 0x0400
BDA_SIZE = 0x0100

# ── 引导配置 ──
BOOT_SECTOR_ADDR = 0x7C00
BOOT_SECTOR_SIZE = 512

# ── I/O 端口 ──
IO_PORTS = {
    'PIC1_CMD':  0x20,    # 主中断控制器命令
    'PIC1_DATA': 0x21,    # 主中断控制器数据
    'PIT_CH0':   0x40,    # 定时器通道 0
    'PIT_CMD':   0x43,    # 定时器命令
    'KB_DATA':   0x60,    # 键盘数据
    'KB_CMD':    0x64,    # 键盘命令
    'CMOS_ADDR': 0x70,    # CMOS 地址
    'CMOS_DATA': 0x71,    # CMOS 数据
    'COM1':      0x3F8,   # 串口 1
    'VGA_CRTC':  0x3D4,   # VGA CRT 控制器
    'VGA_DATA':  0x3D5,   # VGA 数据
}

# ── Windows XP 最低配置要求 ──
WINXP_REQUIREMENTS = {
    'cpu_mhz': 233,
    'memory_mb': 64,
    'disk_mb': 1500,
    'gpu_mode': 0x12,     # 640x480x16
}

# ── Windows XP 推荐配置 ──
WINXP_RECOMMENDED = {
    'cpu_mhz': 300,
    'memory_mb': 128,
    'disk_mb': 2048,
    'gpu_mode': 0x12,
}
