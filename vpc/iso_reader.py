"""
ISO 9660 光盘映像读取模块 - ISO Reader
========================================
读取 ISO 9660 格式的光盘映像文件，支持:
  - 卷描述符解析
  - 目录树遍历
  - 文件提取
  - 引导扇区读取 (El Torito)

ISO 9660 结构:
  扇区 0-15: 系统区 (未使用)
  扇区 16: 主卷描述符 (Primary Volume Descriptor)
  扇区 17+: 补充卷描述符 / 目录 / 文件数据
  最后一个扇区: 卷描述符集终止符
"""

import struct
import os
import sys


class ISOReader:
    """ISO 9660 光盘映像读取器"""

    SECTOR_SIZE = 2048  # ISO 标准扇区大小

    # 卷描述符类型
    VD_BOOT        = 0x00
    VD_PRIMARY     = 0x01
    VD_SUPPLEMENT  = 0x02
    VD_PARTITION   = 0x03
    VD_TERMINATOR  = 0xFF

    def __init__(self, iso_path):
        """
        打开 ISO 文件。

        Args:
            iso_path: ISO 文件路径
        """
        self.iso_path = os.path.abspath(iso_path)
        self.file = None
        self.file_size = 0

        # 卷信息
        self.volume_id = ""
        self.system_id = ""
        self.volume_size = 0
        self.root_dir_record = None

        # El Torito 引导信息
        self.bootable = False
        self.boot_catalog_sector = 0
        self.boot_image_sector = 0
        self.boot_image_size = 0

        if not os.path.exists(iso_path):
            raise FileNotFoundError(f"ISO 文件不存在: {iso_path}")

        self.file_size = os.path.getsize(iso_path)
        self.file = open(iso_path, 'rb')

        print(f"[ISO] 打开: {iso_path} ({self.file_size:,} 字节, "
              f"{self.file_size // self.SECTOR_SIZE} 扇区)")

        self._parse_volume_descriptors()
        self._check_el_torito()

    def _read_sector(self, sector_num):
        """读取指定扇区"""
        offset = sector_num * self.SECTOR_SIZE
        if offset + self.SECTOR_SIZE > self.file_size:
            return bytes(self.SECTOR_SIZE)
        self.file.seek(offset)
        return self.file.read(self.SECTOR_SIZE)

    def _parse_volume_descriptors(self):
        """解析卷描述符"""
        sector = 16  # 从扇区 16 开始

        while sector < self.file_size // self.SECTOR_SIZE:
            data = self._read_sector(sector)

            # 检查标准 ID ("CD001")
            if data[1:6] != b'CD001':
                break

            vd_type = data[0]

            if vd_type == self.VD_PRIMARY:
                self._parse_primary_volume_descriptor(data)
            elif vd_type == self.VD_SUPPLEMENT:
                # 补充卷描述符 (通常用于 Joliet 长文件名)
                pass
            elif vd_type == self.VD_TERMINATOR:
                break

            sector += 1

    def _parse_primary_volume_descriptor(self, data):
        """解析主卷描述符 (扇区 16)"""
        # 系统标识符 (32 字节, 偏移 8)
        self.system_id = data[8:40].decode('ascii', errors='replace').strip()
        # 卷标识符 (32 字节, 偏移 40)
        self.volume_id = data[40:72].decode('ascii', errors='replace').strip()
        # 卷空间大小 (32 位, 小端 + 大端, 偏移 80)
        self.volume_size = struct.unpack_from('<I', data, 80)[0]

        print(f"[ISO] 系统: {self.system_id}")
        print(f"[ISO] 卷标: {self.volume_id}")
        print(f"[ISO] 大小: {self.volume_size * self.SECTOR_SIZE:,} 字节 "
              f"({self.volume_size * self.SECTOR_SIZE // 1024 // 1024} MB)")

        # 根目录记录 (偏移 156, 34 字节)
        root_data = data[156:190]
        self.root_dir_record = self._parse_directory_record(root_data, 0)

    def _check_el_torito(self):
        """检查 El Torito 可引导光盘信息"""
        # El Torito 引导卷描述符在扇区 17
        data = self._read_sector(17)

        # 检查标识 "EL TORITO SPECIFICATION"
        if data[7:30] != b'EL TORITO SPECIFICATION':
            print("[ISO] 非可引导光盘 (无 El Torito)")
            return

        self.bootable = True
        # 引导目录扇区 (偏移 71, 32 位小端)
        self.boot_catalog_sector = struct.unpack_from('<I', data, 71)[0]

        print(f"[ISO] 可引导光盘, 引导目录在扇区 {self.boot_catalog_sector}")

        # 读取引导目录
        catalog = self._read_sector(self.boot_catalog_sector)

        # 验证关键字 (偏移 0x1E = 30)
        if catalog[0x1E] == 0x55 and catalog[0x1F] == 0xAA:
            # 默认引导条目 (偏移 32)
            entry = catalog[32:64]
            boot_indicator = entry[0]
            if boot_indicator == 0x88:  # 可引导
                media_type = entry[1] & 0x0F
                self.boot_image_sector = struct.unpack_from('<I', entry, 8)[0]
                self.boot_image_size = struct.unpack_from('<I', entry, 12)[0]
                print(f"[ISO] 引导映像: 扇区 {self.boot_image_sector}, "
                      f"大小 {self.boot_image_size * 512} 字节, "
                      f"介质类型 {media_type}")

    def _parse_directory_record(self, data, offset):
        """
        解析目录记录。

        目录记录结构:
          0: 记录长度
          1: 扩展属性记录长度
          2-9: 数据位置 (LBA, 小端 + 大端)
          10-17: 数据长度 (小端 + 大端)
          18-24: 日期时间
          25: 文件标志
          26: 交叉文件大小间隔
          27-28: 卷集序号
          29: 文件标识符长度
          30: 文件标识符
        """
        if offset >= len(data) or data[offset] == 0:
            return None

        record_len = data[offset]
        if record_len < 33:
            return None

        extent_lba = struct.unpack_from('<I', data, offset + 2)[0]
        data_length = struct.unpack_from('<I', data, offset + 10)[0]
        flags = data[offset + 25]
        name_len = data[offset + 32]

        if offset + 33 + name_len <= len(data):
            name_bytes = data[offset + 33: offset + 33 + name_len]
            if name_len == 1 and name_bytes[0] == 0:
                name = '.'
            elif name_len == 1 and name_bytes[0] == 1:
                name = '..'
            else:
                name = name_bytes.decode('ascii', errors='replace')
        else:
            name = '?'

        return {
            'name': name,
            'lba': extent_lba,
            'size': data_length,
            'is_directory': bool(flags & 0x02),
            'flags': flags,
        }

    def list_directory(self, path='/'):
        """
        列出目录内容。

        Args:
            path: 目录路径 (如 '/', '/I386', '/BOOT')

        Returns:
            list: 目录记录列表
        """
        if not self.root_dir_record:
            return []

        parts = [p for p in path.strip('/').split('/') if p]
        current = self.root_dir_record

        # 导航到目标目录
        for part in parts:
            entries = self._read_directory(current)
            found = False
            for entry in entries:
                if entry['is_directory'] and entry['name'].upper() == part.upper():
                    current = entry
                    found = True
                    break
                elif entry['name'].upper() == part.upper() + ';1':
                    # ISO 9660 文件名通常带 ;1 版本号
                    current = entry
                    found = True
                    break
            if not found:
                return []

        return self._read_directory(current)

    def _read_directory(self, dir_record):
        """读取目录的所有条目"""
        entries = []
        lba = dir_record['lba']
        size = dir_record['size']
        offset = 0

        while offset < size:
            sector_offset = offset % self.SECTOR_SIZE
            if sector_offset == 0:
                sector_data = self._read_sector(lba + offset // self.SECTOR_SIZE)

            record_len = sector_data[sector_offset]
            if record_len == 0:
                # 跳到下一扇区
                next_sector = (offset // self.SECTOR_SIZE + 1) * self.SECTOR_SIZE
                offset = next_sector
                continue

            record = self._parse_directory_record(sector_data, sector_offset)
            if record and record['name'] not in ('.', '..'):
                entries.append(record)

            offset += record_len

        return entries

    def read_file(self, file_record):
        """
        读取文件内容。

        Args:
            file_record: list_directory 返回的文件记录

        Returns:
            bytes: 文件数据
        """
        if file_record['is_directory']:
            return b''

        lba = file_record['lba']
        size = file_record['size']
        data = bytearray()

        sectors_needed = (size + self.SECTOR_SIZE - 1) // self.SECTOR_SIZE
        for i in range(sectors_needed):
            sector_data = self._read_sector(lba + i)
            remaining = size - len(data)
            if remaining >= self.SECTOR_SIZE:
                data.extend(sector_data)
            else:
                data.extend(sector_data[:remaining])

        return bytes(data)

    def extract_file(self, file_record, output_path):
        """
        提取文件到磁盘。

        Args:
            file_record: 文件记录
            output_path: 输出文件路径
        """
        data = self.read_file(file_record)
        os.makedirs(os.path.dirname(output_path) or '.', exist_ok=True)
        with open(output_path, 'wb') as f:
            f.write(data)
        print(f"[ISO] 已提取: {file_record['name']} -> {output_path} ({len(data)} 字节)")

    def extract_all(self, output_dir):
        """
        提取整个 ISO 内容到目录。

        Args:
            output_dir: 输出目录
        """
        os.makedirs(output_dir, exist_ok=True)
        self._extract_directory(self.root_dir_record, output_dir, '/')

    def _extract_directory(self, dir_record, base_dir, path):
        """递归提取目录"""
        entries = self._read_directory(dir_record)
        for entry in entries:
            entry_path = f"{path}{entry['name']}"
            if entry['is_directory']:
                dir_path = os.path.join(base_dir, entry['name'])
                os.makedirs(dir_path, exist_ok=True)
                print(f"[ISO] 目录: {entry_path}")
                self._extract_directory(entry, dir_path, entry_path + '/')
            else:
                file_path = os.path.join(base_dir, entry['name'].split(';')[0])
                self.extract_file(entry, file_path)

    def get_boot_sector(self):
        """获取引导扇区数据 (用于加载到内存)"""
        if not self.bootable:
            return None
        return self._read_sector(self.boot_image_sector)

    def get_boot_data(self):
        """获取完整引导映像数据"""
        if not self.bootable:
            return None

        data = bytearray()
        sectors = self.boot_image_size if self.boot_image_size > 0 else 4  # 默认 4 扇区
        for i in range(sectors):
            data.extend(self._read_sector(self.boot_image_sector + i))
        return bytes(data)

    def print_tree(self, path='/', indent=0):
        """打印目录树"""
        entries = self.list_directory(path)
        for entry in entries:
            prefix = "  " * indent + ("[DIR] " if entry['is_directory'] else "      ")
            size_str = (f" ({entry['size']:,} 字节)"
                       if not entry['is_directory'] else "")
            print(f"{prefix}{entry['name']}{size_str}")
            if entry['is_directory'] and entry['name'] not in ('.', '..'):
                sub_path = f"{path.rstrip('/')}/{entry['name']}"
                self.print_tree(sub_path, indent + 1)

    def close(self):
        """关闭 ISO 文件"""
        if self.file:
            self.file.close()
            self.file = None

    def __del__(self):
        self.close()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()
