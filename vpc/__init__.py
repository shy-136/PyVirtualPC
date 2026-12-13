"""
PyVirtualPC - Python x86 32-bit Computer Simulator
===================================================
用纯 Python 模拟一台完整的 x86 32 位计算机，包括：
  - CPU (Intel 80386 指令集子集)
  - 内存 (可配置容量)
  - 硬盘 (用文件夹模拟)
  - 显卡 (VGA 帧缓冲)
  - BIOS (基础中断服务)
  - ISO 9660 光盘读取

目标配置 (满足 Windows XP 最低要求):
  - CPU: 模拟 32 位 x86, >= 233 MHz (软件模拟, 实际速度取决于宿主机)
  - 内存: >= 64 MB (默认 128 MB)
  - 硬盘: >= 1.5 GB (用文件夹模拟)
  - 显卡: VGA 兼容, 640x480x16色 或 800x600x256色
"""

from .cpu import CPU
from .memory import Memory
from .disk import DiskController
from .floppy import FloppyController
from .gpu import GPU
from .bios import BIOS
from .iso_reader import ISOReader
from .vm import VirtualMachine

__all__ = [
    'CPU', 'Memory', 'DiskController', 'FloppyController', 'GPU',
    'BIOS', 'ISOReader', 'VirtualMachine',
]
