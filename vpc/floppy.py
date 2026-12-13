"""
软盘控制器模拟 - Floppy Disk Controller
=========================================
支持加载软盘镜像文件 (.img):
  - 1.44 MB (3.5 英寸, 2880 扇区, 80 柱面 x 2 磁头 x 18 扇区)
  - 720 KB  (3.5 英寸, 1440 扇区, 80 柱面 x 2 磁头 x 9 扇区)
  - 360 KB  (5.25 英寸, 720 扇区, 40 柱面 x 2 磁头 x 9 扇区)
  - 1.2 MB  (5.25 英寸, 2400 扇区, 80 柱面 x 2 磁头 x 15 扇区)
  - 自定义大小

软盘驱动器号:
  0x00 = A: (第一软驱)
  0x01 = B: (第二软驱)
"""

import os
import struct


class FloppyController:
    """软盘控制器"""

    SECTOR_SIZE = 512

    # 标准软盘格式
    FORMATS = {
        1474560: {'name': '1.44 MB 3.5"',  'cylinders': 80,  'heads': 2, 'sectors': 18},
        737280:  {'name': '720 KB 3.5"',    'cylinders': 80,  'heads': 2, 'sectors': 9},
        368640:  {'name': '360 KB 5.25"',   'cylinders': 40,  'heads': 2, 'sectors': 9},
        1228800: {'name': '1.2 MB 5.25"',   'cylinders': 80,  'heads': 2, 'sectors': 15},
    }

    def __init__(self, image_path, drive_id=0x00):
        """
        初始化软盘控制器。

        Args:
            image_path: 软盘镜像文件路径
            drive_id: 驱动器号 (0x00=A:, 0x01=B:)
        """
        self.image_path = os.path.abspath(image_path)
        self.drive_id = drive_id
        self.drive_letter = 'A' if drive_id == 0x00 else 'B'

        if not os.path.exists(image_path):
            raise FileNotFoundError(f"软盘镜像不存在: {image_path}")

        self.image_size = os.path.getsize(image_path)

        # 自动检测格式
        fmt = self.FORMATS.get(self.image_size)
        if fmt:
            self.cylinders = fmt['cylinders']
            self.heads = fmt['heads']
            self.sectors_per_track = fmt['sectors']
            self.format_name = fmt['name']
        else:
            # 自定义大小, 假设标准布局
            self.sector_count = self.image_size // self.SECTOR_SIZE
            self.cylinders = 80
            self.heads = 2
            self.sectors_per_track = max(1, self.sector_count // (self.cylinders * self.heads))
            self.format_name = f"自定义 {self.image_size // 1024} KB"

        self.sector_count = self.image_size // self.SECTOR_SIZE

        # 缓存
        self._cache = {}
        self._dirty = set()
        self._cache_max = 512

        # 加载整个镜像到内存 (软盘比较小)
        self._load_image()

        print(f"[软驱 {self.drive_letter}:] 已加载: {os.path.basename(image_path)}")
        print(f"[软驱 {self.drive_letter}:] 格式: {self.format_name}")
        print(f"[软驱 {self.drive_letter}:] 大小: {self.image_size:,} 字节 "
              f"({self.cylinders} 柱面 x {self.heads} 磁头 x {self.sectors_per_track} 扇区)")

    def _load_image(self):
        """将镜像文件加载到缓存"""
        with open(self.image_path, 'rb') as f:
            data = f.read()

        for i in range(0, len(data), self.SECTOR_SIZE):
            lba = i // self.SECTOR_SIZE
            sector = data[i:i + self.SECTOR_SIZE]
            if len(sector) < self.SECTOR_SIZE:
                sector = sector + bytes(self.SECTOR_SIZE - len(sector))
            self._cache[lba] = sector

    def chs_to_lba(self, cylinder, head, sector):
        """CHS 转 LBA"""
        return (cylinder * self.heads + head) * self.sectors_per_track + (sector - 1)

    def lba_to_chs(self, lba):
        """LBA 转 CHS"""
        sector = (lba % self.sectors_per_track) + 1
        temp = lba // self.sectors_per_track
        head = temp % self.heads
        cylinder = temp // self.heads
        return cylinder, head, sector

    def read_sector(self, lba):
        """读取一个扇区"""
        if lba < 0 or lba >= self.sector_count:
            return bytes(self.SECTOR_SIZE)
        return self._cache.get(lba, bytes(self.SECTOR_SIZE))

    def write_sector(self, lba, data):
        """写入一个扇区"""
        if lba < 0 or lba >= self.sector_count:
            return
        if len(data) < self.SECTOR_SIZE:
            data = data + bytes(self.SECTOR_SIZE - len(data))
        elif len(data) > self.SECTOR_SIZE:
            data = data[:self.SECTOR_SIZE]
        self._cache[lba] = bytes(data)
        self._dirty.add(lba)

    def read_chs(self, cylinder, head, sector, count=1):
        """按 CHS 读取扇区"""
        result = bytearray()
        for i in range(count):
            lba = self.chs_to_lba(cylinder, head, sector + i)
            result.extend(self.read_sector(lba))
        return bytes(result)

    def write_chs(self, cylinder, head, sector, data):
        """按 CHS 写入扇区"""
        offset = 0
        while offset < len(data):
            sector_data = data[offset:offset + self.SECTOR_SIZE]
            lba = self.chs_to_lba(cylinder, head, (offset // self.SECTOR_SIZE) + 1)
            self.write_sector(lba, sector_data)
            offset += self.SECTOR_SIZE

    def read_lba(self, lba, count=1):
        """读取多个连续扇区"""
        result = bytearray()
        for i in range(count):
            result.extend(self.read_sector(lba + i))
        return bytes(result)

    def get_boot_sector(self):
        """获取引导扇区 (LBA 0)"""
        return self.read_sector(0)

    def flush(self):
        """将脏数据写回镜像文件"""
        if not self._dirty:
            return
        try:
            with open(self.image_path, 'r+b') as f:
                for lba in sorted(self._dirty):
                    offset = lba * self.SECTOR_SIZE
                    f.seek(offset)
                    f.write(self._cache[lba])
            self._dirty.clear()
            print(f"[软驱 {self.drive_letter}:] 数据已保存")
        except IOError as e:
            print(f"[软驱 {self.drive_letter}:] 写回失败: {e}")

    def get_info(self):
        """获取软盘信息"""
        return {
            'drive_id': self.drive_id,
            'drive_letter': self.drive_letter,
            'image_path': self.image_path,
            'image_size': self.image_size,
            'format': self.format_name,
            'cylinders': self.cylinders,
            'heads': self.heads,
            'sectors_per_track': self.sectors_per_track,
            'sector_count': self.sector_count,
        }

    def __del__(self):
        try:
            self.flush()
        except Exception:
            pass
