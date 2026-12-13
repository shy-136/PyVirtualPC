"""
磁盘模拟模块 - Disk Controller Simulation
==========================================
用一个文件夹来模拟物理硬盘。支持:
  - MBR (主引导记录)
  - 分区表
  - 扇区级读写 (512 字节/扇区)
  - 磁盘映像文件 (可选)

磁盘布局 (模拟硬盘):
  扇区 0: MBR (引导代码 + 分区表)
  分区 1: 系统分区 (NTFS/FAT32 格式)
"""

import os
import struct
import hashlib


class DiskController:
    """硬盘控制器模拟器 - 用文件夹模拟物理磁盘"""

    SECTOR_SIZE = 512  # 每扇区 512 字节

    def __init__(self, disk_path, size_mb=2048):
        """
        初始化磁盘控制器。

        Args:
            disk_path: 用于模拟磁盘的文件夹路径
            size_mb: 磁盘大小 (MB)，默认 2 GB (满足 XP 的 1.5 GB 要求)
        """
        self.disk_path = os.path.abspath(disk_path)
        self.size = size_mb * 1024 * 1024
        self.sector_count = self.size // self.SECTOR_SIZE
        self.disk_file = os.path.join(self.disk_path, "disk.img")

        # 确保目录存在
        os.makedirs(self.disk_path, exist_ok=True)

        # 初始化或加载磁盘映像
        if os.path.exists(self.disk_file):
            file_size = os.path.getsize(self.disk_file)
            if file_size < self.size:
                print(f"[磁盘] 扩展磁盘映像: {file_size // 1024 // 1024} MB -> {size_mb} MB")
                self._expand_disk(file_size)
            print(f"[磁盘] 已加载磁盘映像: {self.disk_file} ({size_mb} MB)")
        else:
            print(f"[磁盘] 创建新磁盘映像: {self.disk_file} ({size_mb} MB)")
            self._create_disk()

        # 文件系统缓存 (扇区号 -> 数据)
        self._cache = {}
        self._cache_max = 1024  # 最多缓存 1024 个扇区
        self._dirty = set()     # 需要写回的扇区

        # 读取分区信息
        self.partitions = self._read_partition_table()
        print(f"[磁盘] 分区表: {len(self.partitions)} 个分区")
        for i, part in enumerate(self.partitions):
            if part['type'] != 0:
                print(f"  分区 {i+1}: 类型=0x{part['type']:02X} "
                      f"起始扇区={part['start_lba']} "
                      f"大小={part['sectors'] * self.SECTOR_SIZE // 1024 // 1024} MB")

    def _create_disk(self):
        """创建新的磁盘映像文件"""
        # 使用稀疏文件技术，不立即分配全部空间
        with open(self.disk_file, 'wb') as f:
            # 写入 MBR
            mbr = self._create_mbr()
            f.write(mbr)
            # 跳到文件末尾写入一个标记字节，使文件系统分配空间
            f.seek(self.size - 1)
            f.write(b'\x00')
        print(f"[磁盘] 磁盘映像创建完成")

    def _expand_disk(self, current_size):
        """扩展磁盘映像"""
        with open(self.disk_file, 'ab') as f:
            f.seek(self.size - 1)
            f.write(b'\x00')

    def _create_mbr(self):
        """
        创建主引导记录 (MBR)。
        MBR 结构 (512 字节):
          0x000 - 0x1BD : 引导代码 (446 字节)
          0x1BE - 0x1FD : 分区表 (4 × 16 字节)
          0x1FE - 0x1FF : 签名 0x55AA
        """
        mbr = bytearray(self.SECTOR_SIZE)

        # 引导代码 - 最小引导程序
        # 在完整实现中，这里会加载操作系统的引导扇区
        # 目前放一个简单的 halt 循环
        boot_code = bytes([
            0xFA,        # CLI - 关中断
            0x31, 0xC0,  # XOR AX, AX
            0x8E, 0xD0,  # MOV SS, AX
            0xBC, 0x00, 0x7C,  # MOV SP, 0x7C00
            0xFB,        # STI - 开中断
            0xB8, 0x00, 0x00,  # MOV AX, 0x0000
            0x8E, 0xD8,  # MOV DS, AX
            0x8E, 0xC0,  # MOV ES, AX
            # 打印 "Booting PyVirtualPC..."
            0xBE, 0x20, 0x7C,  # MOV SI, 0x7C20 (message offset)
            0xE8, 0x0D, 0x00,  # CALL print_string
            0xEB, 0xFE,        # JMP $ (halt loop)
        ])
        mbr[0:len(boot_code)] = boot_code

        # 引导消息字符串 (放在 MBR 的 0x20 偏移处)
        msg = b"Booting PyVirtualPC...\r\n\0"
        mbr[0x20:0x20 + len(msg)] = msg

        # 分区表 (从 0x1BE 开始)
        # 分区 1: 覆盖整个磁盘 (类型 0x07 = NTFS)
        part_offset = 0x1BE
        # 状态: 0x80 = 可引导
        mbr[part_offset + 0] = 0x80
        # 起始 CHS: 头 0, 扇区 1, 柱面 0
        mbr[part_offset + 1] = 0x00  # 磁头
        mbr[part_offset + 2] = 0x01  # 扇区 (bits 7-6 = 柱面高位)
        mbr[part_offset + 3] = 0x00  # 柱面低 8 位
        # 分区类型: 0x07 = NTFS/exFAT
        mbr[part_offset + 4] = 0x07
        # 结束 CHS (近似)
        end_sectors = self.sector_count - 1
        end_cyl = min(end_sectors // (255 * 63), 1023)
        end_head = (end_sectors // 63) % 255
        end_sector = (end_sectors % 63) + 1
        mbr[part_offset + 5] = end_head
        mbr[part_offset + 6] = end_sector | ((end_cyl >> 8) << 6)
        mbr[part_offset + 7] = end_cyl & 0xFF
        # 起始 LBA
        struct.pack_into('<I', mbr, part_offset + 8, 63)  # 从扇区 63 开始
        # 分区大小 (扇区数)
        part_sectors = self.sector_count - 63
        struct.pack_into('<I', mbr, part_offset + 12, part_sectors)

        # MBR 签名
        mbr[0x1FE] = 0x55
        mbr[0x1FF] = 0xAA

        return bytes(mbr)

    def _read_partition_table(self):
        """读取分区表"""
        partitions = []
        mbr_data = self.read_sector(0)
        if len(mbr_data) < self.SECTOR_SIZE:
            return partitions

        # 检查 MBR 签名
        if mbr_data[0x1FE] != 0x55 or mbr_data[0x1FF] != 0xAA:
            print("[磁盘] 警告: MBR 签名无效")
            return partitions

        for i in range(4):
            offset = 0x1BE + i * 16
            part = {
                'status': mbr_data[offset],
                'type': mbr_data[offset + 4],
                'start_lba': struct.unpack_from('<I', mbr_data, offset + 8)[0],
                'sectors': struct.unpack_from('<I', mbr_data, offset + 12)[0],
            }
            partitions.append(part)

        return partitions

    def read_sector(self, lba):
        """
        读取一个扇区。

        Args:
            lba: 逻辑块地址 (Logical Block Address)

        Returns:
            bytes: 512 字节的扇区数据
        """
        if lba < 0 or lba >= self.sector_count:
            return bytes(self.SECTOR_SIZE)  # 越界返回空数据

        # 检查缓存
        if lba in self._cache:
            return self._cache[lba]

        # 从文件读取
        offset = lba * self.SECTOR_SIZE
        try:
            with open(self.disk_file, 'rb') as f:
                f.seek(offset)
                data = f.read(self.SECTOR_SIZE)
                if len(data) < self.SECTOR_SIZE:
                    data = data + bytes(self.SECTOR_SIZE - len(data))
        except IOError:
            data = bytes(self.SECTOR_SIZE)

        # 放入缓存
        self._put_cache(lba, data)
        return data

    def write_sector(self, lba, data):
        """
        写入一个扇区。

        Args:
            lba: 逻辑块地址
            data: 512 字节的数据
        """
        if lba < 0 or lba >= self.sector_count:
            return

        if len(data) < self.SECTOR_SIZE:
            data = data + bytes(self.SECTOR_SIZE - len(data))
        elif len(data) > self.SECTOR_SIZE:
            data = data[:self.SECTOR_SIZE]

        self._put_cache(lba, bytes(data))
        self._dirty.add(lba)

    def flush(self):
        """将缓存中的脏数据写回磁盘文件"""
        if not self._dirty:
            return

        try:
            with open(self.disk_file, 'r+b') as f:
                for lba in sorted(self._dirty):
                    offset = lba * self.SECTOR_SIZE
                    f.seek(offset)
                    f.write(self._cache[lba])
            self._dirty.clear()
        except IOError as e:
            print(f"[磁盘] 写回失败: {e}")

    def _put_cache(self, lba, data):
        """放入缓存，必要时淘汰"""
        if len(self._cache) >= self._cache_max and lba not in self._cache:
            # 淘汰最旧的干净扇区
            oldest = None
            for k in self._cache:
                if k not in self._dirty:
                    oldest = k
                    break
            if oldest is not None:
                del self._cache[oldest]
            else:
                # 所有缓存都是脏的，先写回再淘汰
                self.flush()
                if self._cache:
                    first_key = next(iter(self._cache))
                    del self._cache[first_key]
        self._cache[lba] = data

    def read_lba(self, lba, count=1):
        """读取多个连续扇区"""
        result = bytearray()
        for i in range(count):
            result.extend(self.read_sector(lba + i))
        return bytes(result)

    def write_lba(self, lba, data):
        """写入多个连续扇区"""
        offset = 0
        while offset < len(data):
            sector_data = data[offset:offset + self.SECTOR_SIZE]
            if len(sector_data) < self.SECTOR_SIZE:
                sector_data = sector_data + bytes(self.SECTOR_SIZE - len(sector_data))
            self.write_sector(lba + offset // self.SECTOR_SIZE, sector_data)
            offset += self.SECTOR_SIZE

    def get_boot_sector(self):
        """获取引导扇区 (MBR)"""
        return self.read_sector(0)

    def get_disk_info(self):
        """获取磁盘信息"""
        return {
            'path': self.disk_file,
            'size_bytes': self.size,
            'size_mb': self.size // 1024 // 1024,
            'sector_size': self.SECTOR_SIZE,
            'sector_count': self.sector_count,
            'partitions': self.partitions,
        }

    def create_filesystem(self, fs_type='FAT32'):
        """
        在分区上创建文件系统。
        这里只写一个简化的引导扇区，完整文件系统需要更多工作。
        """
        if not self.partitions or self.partitions[0]['type'] == 0:
            print("[磁盘] 没有可用分区")
            return False

        part = self.partitions[0]
        boot_sector = bytearray(self.SECTOR_SIZE)

        # 写入简化的卷引导记录 (VBR)
        if fs_type == 'FAT32':
            boot_sector[0:3] = b'\xEB\x58\x90'  # JMP 短跳转
            boot_sector[3:11] = b'PYVPC1.0'      # OEM 名称
        elif fs_type == 'NTFS':
            boot_sector[0:3] = b'\xEB\x52\x90'
            boot_sector[3:11] = b'NTFS    '

        # 跳转目标
        boot_sector[0x1FE] = 0x55
        boot_sector[0x1FF] = 0xAA

        self.write_sector(part['start_lba'], bytes(boot_sector))
        print(f"[磁盘] 已在分区 1 创建 {fs_type} 文件系统")
        return True

    def __del__(self):
        """析构时确保数据写回"""
        try:
            self.flush()
        except Exception:
            pass
