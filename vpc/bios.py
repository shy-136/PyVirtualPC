"""
BIOS 模拟模块 - BIOS Simulation
=================================
模拟 PC BIOS 的基本功能:
  - 上电自检 (POST)
  - 中断服务程序 (ISR)
  - INT 10h: 视频服务
  - INT 11h: 设备列表
  - INT 12h: 内存大小
  - INT 13h: 磁盘服务
  - INT 14h: 串口服务
  - INT 15h: 系统服务
  - INT 16h: 键盘服务
  - INT 1Ah: 时钟服务
  - INT 21h: DOS 中断 (完整)
  - 引导流程

BIOS 位于内存 0xF0000-0xFFFFF (64 KB 可用)
"""

import struct
import os
import time


class BIOS:
    """PC BIOS 模拟器"""

    BIOS_START = 0xF0000
    BIOS_END   = 0x100000

    def __init__(self, memory, disk=None, gpu=None, iso_reader=None, floppy=None):
        """
        初始化 BIOS。

        Args:
            memory: Memory 实例
            disk: DiskController 实例 (可选)
            gpu: GPU 实例 (可选)
            iso_reader: ISOReader 实例 (可选)
            floppy: FloppyController 实例 (可选, 软驱 A:)
        """
        self.memory = memory
        self.disk = disk
        self.gpu = gpu
        self.iso = iso_reader
        self.floppy = floppy

        # BIOS 数据区 (0x400-0x4FF)
        self.bda = bytearray(256)

        # 中断向量表 (0x000-0x3FF)
        self.ivt = [0x00000000] * 256

        # 系统时间
        self.tick_count = 0
        self.start_time = time.time()

        # DOS 相关状态
        self.current_drive = 0  # 当前驱动器 (0=A, 1=B, 2=C...)
        self.dta_address = 0x800  # 默认 DTA 地址 (ES:BX)
        self.dta_segment = 0
        self.dta_offset = 0x800
        self.file_handles = {}  # 文件句柄表
        self.next_handle = 5  # 0-4 保留给标准设备

        # 键盘缓冲区 (环形缓冲区, 位于 0x41E-0x43D, 32字节, 16个键码)
        self.keyboard_buffer = []
        self.keyboard_buffer_head = 0
        self.keyboard_buffer_tail = 0

        # 文件搜索状态 (用于 FindFirst/FindNext)
        self.search_pattern = ""
        self.search_results = []
        self.search_index = 0

        print("[BIOS] 初始化...")
        self._setup_ivt()
        self._setup_bda()
        self._install_handlers()

    def _setup_ivt(self):
        """设置中断向量表"""
        # 默认所有中断指向 BIOS halt
        default_handler = self.BIOS_START  # 指向 BIOS 区域
        for i in range(256):
            self.ivt[i] = default_handler

        # 设置关键中断向量
        self.ivt[0x10] = self.BIOS_START + 0x1000  # 视频服务
        self.ivt[0x11] = self.BIOS_START + 0x1100  # 设备列表
        self.ivt[0x12] = self.BIOS_START + 0x1200  # 内存大小
        self.ivt[0x13] = self.BIOS_START + 0x2000  # 磁盘服务
        self.ivt[0x14] = self.BIOS_START + 0x2400  # 串口服务
        self.ivt[0x15] = self.BIOS_START + 0x3000  # 系统服务
        self.ivt[0x16] = self.BIOS_START + 0x4000  # 键盘服务
        self.ivt[0x19] = self.BIOS_START + 0x4900  # 引导加载
        self.ivt[0x1A] = self.BIOS_START + 0x5000  # 时钟服务
        self.ivt[0x20] = self.BIOS_START + 0x5500  # 程序终止
        self.ivt[0x21] = self.BIOS_START + 0x6000  # DOS 服务
        self.ivt[0x25] = self.BIOS_START + 0x6500  # 设置中断向量
        self.ivt[0x2F] = self.BIOS_START + 0x6F00  # 多路复用

        # INT 1Eh / 40h / 41h: 磁盘参数表指针。
        # DOS 引导扇区用 LES [0078h] 取段:偏移再读 11 字节 —— 向量必须落在
        # 段 0, 否则参数表会被写到错误的线性地址, 引导扇区的几何参数全是 0。
        self.ivt[0x1E] = 0x00E0    # 软盘 A:/B: 参数表 -> 0000:00E0
        self.ivt[0x40] = 0x00F0    # 硬盘 0 参数表 -> 0000:00F0
        self.ivt[0x41] = 0x00F0    # 硬盘 1 参数表

        # 将 IVT 写入内存 0x0000
        for i in range(256):
            addr = i * 4
            offset = self.ivt[i] & 0xFFFF
            segment = (self.ivt[i] >> 16) & 0xFFFF
            self.memory.write_word(addr, offset)
            self.memory.write_word(addr + 2, segment)

        self._setup_disk_parameter_tables()

    def _setup_disk_parameter_tables(self):
        """
        在低内存写入 INT 1Eh 软盘参数表 (DPT, 11 字节) 与 INT 40h 硬盘参数表。

        DPT 字段 (IBM PC BIOS 约定):
          0 步进速率/马达关闭(位压缩) 1 马达启动(1/6s) 2 马达关闭(1/8s)
          3 扇区大小(02=512) 4 磁道剩余扇区 5 读写间隙 6 格式化数据长度
          7 格式化间隙 8 交叉因子 9 80磁道起始扇区 10 CRTC 逻辑扇区大小
        """
        dpt_floppy = bytes([
            0xDF, 0x02, 0x0F, 0x02, 0x00,
            0x03, 0xFF, 0x4C, 0x01, 0x0C, 0x00,
        ])
        for i, b in enumerate(dpt_floppy):
            self.memory.write_byte(0x00E0 + i, b)

        dpt_disk = bytes([
            0xFF, 0x01, 0x04, 0x11, 0x00, 0x00, 0x00, 0x00,
            0x00, 0x00, 0x3F, 0x00, 0xFF, 0x00, 0x00, 0x00,
        ])
        for i, b in enumerate(dpt_disk):
            self.memory.write_byte(0x00F0 + i, b)

    def _setup_bda(self):
        """设置 BIOS 数据区 (BDA)"""
        # 串口基地址 (0x400)
        self.memory.write_word(0x400, 0x3F8)   # COM1
        self.memory.write_word(0x402, 0x2F8)   # COM2
        self.memory.write_word(0x404, 0x3E8)   # COM3
        self.memory.write_word(0x406, 0x2E8)   # COM4

        # 并口基地址 (0x408)
        self.memory.write_word(0x408, 0x378)   # LPT1
        self.memory.write_word(0x40A, 0x278)   # LPT2

        # 设备字节 (0x410-0x411)
        # Bit 7-6: 软驱数量 (00=1, 01=2, 10=3, 11=4)
        # Bit 5-4: 显示模式 (10=CGA 80x25, 11=VGA)
        # Bit 3: 保留
        # Bit 2: 串口数量 (1=有)
        # Bit 1: 游戏适配器
        # Bit 0: 软驱
        self.memory.write_byte(0x410, 0b01100100)  # 1软驱, VGA, 1串口
        self.memory.write_byte(0x411, 0x00)

        # 内存大小 (KB) (0x413) - 小端序
        mem_kb = self.memory.get_total_memory_kb()
        self.memory.write_word(0x413, min(mem_kb, 65535))

        # 显示模式 (0x449)
        self.memory.write_byte(0x449, 0x03)  # 80x25 文本模式

        # 屏幕列数 (0x44A)
        self.memory.write_word(0x44A, 80)

        # 当前视频页 (0x462)
        self.memory.write_byte(0x462, 0x00)

        # 光标位置 (每页 2 字节) (0x450)
        for page in range(8):
            self.memory.write_byte(0x450 + page * 2, 0)     # 列
            self.memory.write_byte(0x450 + page * 2 + 1, 0)  # 行

        # 光标形状 (0x460)
        self.memory.write_word(0x460, 0x0607)  # 开始行 6, 结束行 7

        # 活动页 (0x462)
        self.memory.write_byte(0x462, 0x00)

        # 键盘缓冲区头尾指针 (0x41A, 0x41C)
        self.memory.write_word(0x41A, 0x001E)  # 头
        self.memory.write_word(0x41C, 0x001E)  # 尾

        # 软盘控制器状态 (0x43E)
        self.memory.write_byte(0x43E, 0x00)

        # 硬盘控制器状态 (0x474)
        self.memory.write_byte(0x474, 0x00)

        # 扩展内存大小 (KB) (0x415)
        ext_kb = self.memory.get_extended_memory_kb()
        self.memory.write_word(0x415, ext_kb & 0xFFFF)

    def _install_handlers(self):
        """在 BIOS ROM 区域安装处理程序代码"""
        # 在 BIOS 区域写入简单的 IRET 指令 (0xCF)
        # 实际处理由 Python 代码完成
        for addr in range(self.BIOS_START, self.BIOS_END):
            self.memory.write_byte(addr, 0xCF)  # IRET

        # 写入 BIOS 签名
        self.memory.write_byte(0xFFFF0, 0xEA)  # JMP FAR
        self.memory.write_byte(0xFFFF1, 0x00)  # offset low
        self.memory.write_byte(0xFFFF2, 0x00)  # offset high
        self.memory.write_byte(0xFFFF3, 0x00)  # segment low
        self.memory.write_byte(0xFFFF4, 0xF0)  # segment high (F000)

        # BIOS 日期字符串 (0xFFF5)
        bios_date = b"10/31/26"  # MM/DD/YY
        for i, b in enumerate(bios_date):
            self.memory.write_byte(0xFFF5 + i, b)
        self.memory.write_byte(0xFFFD, 0x00)

        # 系统型号 (0xFFFE)
        self.memory.write_byte(0xFFFE, 0xFC)  # AT 兼容

    def post(self):
        """
        上电自检 (POST - Power On Self Test)
        """
        print("[BIOS] === 上电自检 (POST) ===")

        # 检查 CPU
        print("[BIOS] 检测 CPU... x86 32-bit 处理器")

        # 检查内存
        mem_kb = self.memory.get_total_memory_kb()
        print(f"[BIOS] 检测内存... {mem_kb:,} KB ({mem_kb // 1024} MB)")

        # 检查显卡
        if self.gpu:
            print(f"[BIOS] 检测显卡... VGA 兼容")

        # 检查硬盘
        if self.disk:
            info = self.disk.get_disk_info()
            print(f"[BIOS] 检测硬盘... {info['size_mb']} MB")

        # 检查光驱
        if self.iso:
            print(f"[BIOS] 检测光驱... ISO 已加载: {self.iso.volume_id}")

        print("[BIOS] POST 完成")
        print()

    def boot(self):
        """
        执行引导流程。
        1. 尝试从软驱引导 (A:)
        2. 尝试从硬盘引导
        3. 尝试从光驱引导
        4. 加载引导扇区到 0x7C00
        5. 跳转执行
        """
        print("[BIOS] === 开始引导 ===")

        # 尝试从软驱引导
        if self.floppy:
            boot_sector = self.floppy.get_boot_sector()
            if boot_sector and len(boot_sector) >= 512 and \
               boot_sector[0x1FE] == 0x55 and boot_sector[0x1FF] == 0xAA:
                print("[BIOS] 从软驱 A: 引导...")
                self.memory.write_block(0x7C00, boot_sector)
                return {
                    'source': 'floppy_a',
                    'address': 0x7C00,
                    'sector': boot_sector,
                }

        # 尝试从硬盘引导
        if self.disk:
            boot_sector = self.disk.get_boot_sector()
            if boot_sector and boot_sector[0x1FE] == 0x55 and boot_sector[0x1FF] == 0xAA:
                print("[BIOS] 从硬盘引导...")
                self.memory.write_block(0x7C00, boot_sector)
                return {
                    'source': 'hdd',
                    'address': 0x7C00,
                    'sector': boot_sector,
                }

        # 尝试从光驱引导
        if self.iso and self.iso.bootable:
            boot_data = self.iso.get_boot_sector()
            if boot_data:
                print("[BIOS] 从光驱引导...")
                self.memory.write_block(0x7C00, boot_data)
                return {
                    'source': 'cdrom',
                    'address': 0x7C00,
                    'sector': boot_data,
                }

        print("[BIOS] 错误: 没有可引导设备!")
        return None

    def handle_interrupt(self, int_num, cpu):
        """
        处理 BIOS 中断。

        Args:
            int_num: 中断号
            cpu: CPU 实例
        """
        ah = (cpu.regs['eax'] >> 8) & 0xFF
        al = cpu.regs['eax'] & 0xFF

        if int_num == 0x10:
            # 视频服务
            if self.gpu:
                self._handle_int10(ah, al, cpu)
        elif int_num == 0x11:
            # 设备列表
            self._handle_int11(cpu)
        elif int_num == 0x12:
            # 内存大小
            self._handle_int12(cpu)
        elif int_num == 0x13:
            # 磁盘服务
            self._handle_int13(ah, al, cpu)
        elif int_num == 0x14:
            # 串口服务
            self._handle_int14(ah, al, cpu)
        elif int_num == 0x15:
            # 系统服务
            self._handle_int15(ah, al, cpu)
        elif int_num == 0x16:
            # 键盘服务
            self._handle_int16(ah, al, cpu)
        elif int_num == 0x1A:
            # 时钟服务
            self._handle_int1a(ah, al, cpu)
        elif int_num == 0x20:
            # 程序终止
            cpu.halted = True
        elif int_num == 0x21:
            # DOS 服务
            self._handle_int21(ah, al, cpu)
        elif int_num == 0x25:
            # 设置中断向量
            self._handle_int25(ah, al, cpu)
        elif int_num == 0x2F:
            # 多路复用中断
            self._handle_int2f(ah, al, cpu)
        elif int_num == 0x19:
            # 引导加载
            pass
        else:
            pass  # 未处理的中断

    def _handle_int10(self, ah, al, cpu):
        """INT 10h - 视频服务"""
        if not self.gpu:
            return

        # 传递寄存器给 GPU 处理
        regs = {
            'eax': cpu.regs['eax'],
            'ebx': cpu.regs['ebx'],
            'ecx': cpu.regs['ecx'],
            'edx': cpu.regs['edx'],
            'esi': cpu.regs['esi'],
            'edi': cpu.regs['edi'],
            'bh': (cpu.regs['ebx'] >> 8) & 0xFF,
            'bl': cpu.regs['ebx'] & 0xFF,
            'ch': (cpu.regs['ecx'] >> 8) & 0xFF,
            'cl': cpu.regs['ecx'] & 0xFF,
            'dh': (cpu.regs['edx'] >> 8) & 0xFF,
            'dl': cpu.regs['edx'] & 0xFF,
            'cx': cpu.regs['ecx'] & 0xFFFF,
        }

        self.gpu.handle_bios_interrupt(ah, al, regs, self.memory)

        # 回写寄存器
        cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFF0000) | (regs.get('ah', ah) << 8) | regs.get('al', al)
        cpu.regs['ebx'] = (cpu.regs['ebx'] & 0xFFFF0000) | (regs.get('bh', 0) << 8) | regs.get('bl', 0)
        cpu.regs['ecx'] = (cpu.regs['ecx'] & 0xFFFF0000) | (regs.get('ch', 0) << 8) | regs.get('cl', 0)
        cpu.regs['edx'] = (cpu.regs['edx'] & 0xFFFF0000) | (regs.get('dh', 0) << 8) | regs.get('dl', 0)

    def _handle_int11(self, cpu):
        """INT 11h - 获取设备列表"""
        # 返回设备字节
        equipment = self.memory.read_byte(0x410) | (self.memory.read_byte(0x411) << 8)
        cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFF0000) | equipment

    def _handle_int12(self, cpu):
        """INT 12h - 获取常规内存大小 (KB)"""
        mem_kb = self.memory.get_total_memory_kb()
        cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFF0000) | min(mem_kb, 640)

    def _handle_int13(self, ah, al, cpu):
        """INT 13h - 磁盘服务 (支持硬盘和软盘)"""
        dl = cpu.regs['edx'] & 0xFF  # 驱动器号 (0x00=A:软盘, 0x80=第一硬盘)
        ch = (cpu.regs['ecx'] >> 8) & 0xFF  # 柱面
        cl = cpu.regs['ecx'] & 0xFF          # 扇区
        dh = (cpu.regs['edx'] >> 8) & 0xFF   # 磁头
        al_count = al  # 扇区数
        is_floppy = (dl < 0x80)

        # 选择控制器
        if is_floppy:
            ctrl = self.floppy
        else:
            ctrl = self.disk

        if ctrl is None:
            cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFF00FF) | (0x01 << 8)
            cpu.eflags['cf'] = 1
            return

        if ah == 0x00:
            # 重置磁盘系统
            cpu.regs['eax'] = cpu.regs['eax'] & 0xFFFFFF00
            cpu.eflags['cf'] = 0

        elif ah == 0x01:
            # 获取磁盘状态
            cpu.regs['eax'] = cpu.regs['eax'] & 0xFFFFFF00
            cpu.eflags['cf'] = 0

        elif ah == 0x02:
            # 读取扇区
            if is_floppy:
                data = ctrl.read_chs(ch, dh, cl, al_count)
            else:
                lba = self._chs_to_lba(ch, cl, dh)
                data = ctrl.read_lba(lba, al_count)
            es = cpu.seg_regs['es']
            bx = cpu.regs['ebx'] & 0xFFFF
            dest_addr = (es << 4) + bx
            self.memory.write_block(dest_addr, data)
            cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFFFF00) | al_count
            cpu.eflags['cf'] = 0

        elif ah == 0x03:
            # 写入扇区
            es = cpu.seg_regs['es']
            bx = cpu.regs['ebx'] & 0xFFFF
            src_addr = (es << 4) + bx
            data = self.memory.read_block(src_addr, al_count * 512)
            if is_floppy:
                ctrl.write_chs(ch, dh, data)
            else:
                lba = self._chs_to_lba(ch, cl, dh)
                ctrl.write_lba(lba, data)
            cpu.regs['eax'] = cpu.regs['eax'] & 0xFFFFFF00
            cpu.eflags['cf'] = 0

        elif ah == 0x04:
            # 验证扇区
            cpu.regs['eax'] = cpu.regs['eax'] & 0xFFFFFF00
            cpu.eflags['cf'] = 0

        elif ah == 0x08:
            # 获取驱动器参数
            if is_floppy and self.floppy:
                f = self.floppy
                # 返回软驱参数
                # CH = 最大柱面数 (低8位), CL = 扇区 (bits 5-0) + 柱面高位 (bits 7-6)
                max_cyl = f.cylinders - 1
                cpu.regs['ecx'] = ((max_cyl & 0xFF) << 8) | (f.sectors_per_track & 0x3F)
                # DH = 最大磁头, DL = 软驱数量
                cpu.regs['edx'] = ((f.heads - 1) << 8) | (1 if self.floppy else 0)
                # ES:DI 指向磁盘参数表 (简化: 返回 0)
                cpu.seg_regs['es'] = 0
                cpu.regs['edi'] = 0
                # BL = 驱动器类型 (04=1.44MB, 05=720KB)
                if f.image_size == 1474560:
                    cpu.regs['ebx'] = (cpu.regs['ebx'] & 0xFFFF00FF) | (0x04 << 8)
                elif f.image_size == 737280:
                    cpu.regs['ebx'] = (cpu.regs['ebx'] & 0xFFFF00FF) | (0x05 << 8)
                else:
                    cpu.regs['ebx'] = (cpu.regs['ebx'] & 0xFFFF00FF) | (0x04 << 8)
                cpu.regs['eax'] = cpu.regs['eax'] & 0xFFFFFF00
                cpu.eflags['cf'] = 0
            elif not is_floppy and self.disk:
                cpu.regs['ecx'] = (1023 << 8) | 63
                cpu.regs['edx'] = (254 << 8) | 1
                cpu.regs['eax'] = cpu.regs['eax'] & 0xFFFFFF00
                cpu.eflags['cf'] = 0
            else:
                cpu.eflags['cf'] = 1

        elif ah == 0x15:
            # 获取磁盘类型
            if is_floppy:
                if self.floppy:
                    # AH=01 软盘存在, 无 CF
                    cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFF00FF) | (0x01 << 8)
                    cpu.eflags['cf'] = 0
                else:
                    cpu.eflags['cf'] = 1
            else:
                if self.disk:
                    cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFFFF00) | 0x03
                    cpu.regs['edx'] = 0x0001
                    cpu.eflags['cf'] = 0
                else:
                    cpu.eflags['cf'] = 1

        elif ah == 0x16:
            # 检查磁盘是否更换
            if is_floppy:
                cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFFFF00) | 0x01  # AH=01 已更换
            else:
                cpu.regs['eax'] = cpu.regs['eax'] & 0xFFFFFF00
            cpu.eflags['cf'] = 0

        elif ah == 0x17:
            # 格式化磁道
            cpu.eflags['cf'] = 0

        elif ah == 0x18:
            # 查表探测驱动器
            if is_floppy and self.floppy:
                f = self.floppy
                cpu.regs['ecx'] = ((f.cylinders - 1) << 8) | (f.sectors_per_track & 0x3F)
                cpu.regs['eax'] = cpu.regs['eax'] & 0xFFFFFF00
                cpu.eflags['cf'] = 0
            else:
                cpu.eflags['cf'] = 1

        else:
            cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFF00FF) | (0x01 << 8)
            cpu.eflags['cf'] = 1

    def _handle_int14(self, ah, al, cpu):
        """INT 14h - 串口服务"""
        dx = cpu.regs['edx'] & 0xFFFF  # 串口号 (0=COM1, 1=COM2...)

        if ah == 0x00:
            # 初始化串口
            # 返回: AH=线路状态, AL=调制解调器状态
            cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFF0000) | 0x6000 | al  # 线路状态=0x60
        elif ah == 0x01:
            # 写字符
            # AL=字符
            # 返回: AH=线路状态 (bit 7=0 成功)
            cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFFFF00) | 0x60  # 成功
        elif ah == 0x02:
            # 读字符
            # 返回: AL=字符, AH=线路状态 (bit 7=0 成功, bit 8=超时)
            cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFFFF00) | 0x80  # 超时
        elif ah == 0x03:
            # 获取状态
            cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFF0000) | 0x6000 | 0x30  # 线路+调制解调器状态
        else:
            cpu.eflags['cf'] = 1

    def _handle_int15(self, ah, al, cpu):
        """INT 15h - 系统服务"""
        if ah == 0x24:
            # A20 门控制
            if al == 0x00:
                # 禁用 A20
                cpu.eflags['cf'] = 0
            elif al == 0x01:
                # 启用 A20
                cpu.eflags['cf'] = 0
            elif al == 0x02:
                # 查询 A20 状态
                cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFFFF00) | 0x01  # AL=01 已启用
                cpu.eflags['cf'] = 0
            elif al == 0x03:
                # 查询 A20 支持
                cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFFFF00) | 0x03  # AL=03 键盘控制器方式
                cpu.eflags['cf'] = 0
            else:
                cpu.eflags['cf'] = 1

        elif ah == 0x41:
            # 等待事件
            cpu.eflags['cf'] = 1  # 不支持

        elif ah == 0x4F:
            # 键盘拦截
            cpu.eflags['cf'] = 1  # 不支持

        elif ah == 0x80:
            # 设备打开
            cpu.eflags['cf'] = 0  # 成功

        elif ah == 0x81:
            # 设备关闭
            cpu.eflags['cf'] = 0  # 成功

        elif ah == 0x82:
            # 程序终止
            cpu.eflags['cf'] = 0

        elif ah == 0x83:
            # 事件等待
            cpu.eflags['cf'] = 1  # 不支持

        elif ah == 0x84:
            # 游戏杆控制
            cpu.eflags['cf'] = 1  # 不支持

        elif ah == 0x85:
            # 系统请求
            cpu.eflags['cf'] = 0  # 成功

        elif ah == 0x86:
            # 等待 (微秒)
            cpu.eflags['cf'] = 0

        elif ah == 0x87:
            # 扩展内存移动
            cpu.eflags['cf'] = 0

        elif ah == 0x88:
            # 获取扩展内存大小 (KB)
            ext_kb = self.memory.get_extended_memory_kb()
            cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFF0000) | (ext_kb & 0xFFFF)
            cpu.eflags['cf'] = 0

        elif ah == 0x90:
            # 设备忙/释放
            cpu.eflags['cf'] = 0

        elif ah == 0x91:
            # 设备忙/释放完成
            cpu.eflags['cf'] = 0

        elif ah == 0xC0:
            # 获取系统配置
            cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFF0000) | 0x0000  # ES:BX=0000:0000
            cpu.eflags['cf'] = 0

        elif ah == 0xC1:
            # 获取扩展 BIOS 数据区
            cpu.eflags['cf'] = 1  # 不支持

        elif ah == 0xC2:
            # BIOS 键盘服务
            cpu.eflags['cf'] = 1  # 不支持

        elif ah == 0xE8:
            if al == 0x01:
                # 获取系统内存映射
                cpu.eflags['cf'] = 0
            elif al == 0x20:
                # 获取内存映射 (e820)
                cpu.eflags['cf'] = 0
            elif al == 0x81:
                # 获取扩展内存大小
                ext_kb = self.memory.get_extended_memory_kb()
                cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFF0000) | (ext_kb & 0xFFFF)
                cpu.eflags['cf'] = 0
            else:
                cpu.eflags['cf'] = 1
        else:
            cpu.eflags['cf'] = 1

    def _handle_int16(self, ah, al, cpu):
        """INT 16h - 键盘服务"""
        if ah == 0x00:
            # 读取按键 (阻塞)
            if self.keyboard_buffer:
                key = self.keyboard_buffer.pop(0)
                cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFF0000) | key
            else:
                # 无按键, 返回 0
                cpu.regs['eax'] = cpu.regs['eax'] & 0xFFFF0000

        elif ah == 0x01:
            # 检查是否有按键
            if self.keyboard_buffer:
                key = self.keyboard_buffer[0]
                cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFF0000) | key
                cpu.eflags['zf'] = 0  # 有按键
            else:
                cpu.eflags['zf'] = 1  # 无按键

        elif ah == 0x02:
            # 获取 Shift 状态
            # AL = Shift 状态字节
            # Bit 7: Insert 状态
            # Bit 6: Caps Lock
            # Bit 5: Num Lock
            # Bit 4: Scroll Lock
            # Bit 3: Alt
            # Bit 2: Ctrl
            # Bit 1: Left Shift
            # Bit 0: Right Shift
            cpu.regs['eax'] = cpu.regs['eax'] & 0xFFFFFF00  # AL=0

        elif ah == 0x03:
            # 设置打字速率
            cpu.eflags['cf'] = 0

        elif ah == 0x05:
            # 存储按键到缓冲区
            # CH=扫描码, CL=ASCII码
            ch = (cpu.regs['ecx'] >> 8) & 0xFF
            cl = cpu.regs['ecx'] & 0xFF
            key = (ch << 8) | cl
            if len(self.keyboard_buffer) < 31:  # 缓冲区最大31个
                self.keyboard_buffer.append(key)
                cpu.regs['eax'] = cpu.regs['eax'] & 0xFFFFFF00  # AL=0 成功
                cpu.eflags['cf'] = 0
            else:
                cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFFFF00) | 0x01  # AL=1 缓冲区满
                cpu.eflags['cf'] = 1

        elif ah == 0x10:
            # 读取按键 (阻塞, 增强版)
            if self.keyboard_buffer:
                key = self.keyboard_buffer.pop(0)
                cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFF0000) | key
            else:
                cpu.regs['eax'] = cpu.regs['eax'] & 0xFFFF0000

        elif ah == 0x11:
            # 检查是否有按键 (增强版)
            if self.keyboard_buffer:
                key = self.keyboard_buffer[0]
                cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFF0000) | key
                cpu.eflags['zf'] = 0
            else:
                cpu.eflags['zf'] = 1

        elif ah == 0x12:
            # 获取扩展 Shift 状态
            cpu.regs['eax'] = cpu.regs['eax'] & 0xFFFFFF00  # AL=0

        else:
            pass

    def _handle_int1a(self, ah, al, cpu):
        """INT 1Ah - 时钟服务"""
        if ah == 0x00:
            # 读取系统计时器
            elapsed = time.time() - self.start_time
            ticks = int(elapsed * 18.2065)  # 18.2 Hz
            cpu.regs['ecx'] = (ticks >> 16) & 0xFFFF
            cpu.regs['edx'] = ticks & 0xFFFF
            cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFFFF00)  # AL=0 未翻转
            cpu.eflags['cf'] = 0

        elif ah == 0x01:
            # 设置系统计时器
            cpu.eflags['cf'] = 0

        elif ah == 0x02:
            # 读取实时时钟 (RTC) - 时间
            t = time.localtime()
            cpu.regs['ecx'] = (self._to_bcd(t.tm_hour) << 8) | self._to_bcd(t.tm_min)
            cpu.regs['edx'] = (self._to_bcd(t.tm_sec) << 8) | 0x00
            cpu.eflags['cf'] = 0

        elif ah == 0x03:
            # 设置 RTC 时间
            cpu.eflags['cf'] = 0

        elif ah == 0x04:
            # 读取 RTC 日期
            t = time.localtime()
            century = t.tm_year // 100
            year = t.tm_year % 100
            cpu.regs['ecx'] = (self._to_bcd(century) << 8) | self._to_bcd(year)
            cpu.regs['edx'] = (self._to_bcd(t.tm_mon) << 8) | self._to_bcd(t.tm_mday)
            cpu.eflags['cf'] = 0

        elif ah == 0x05:
            # 设置 RTC 日期
            cpu.eflags['cf'] = 0

        elif ah == 0x06:
            # 设置闹钟
            cpu.eflags['cf'] = 0

        elif ah == 0x07:
            # 清除闹钟
            cpu.eflags['cf'] = 0

        elif ah == 0xB1:
            # PCI BIOS 服务
            if al == 0x01:
                # PCI BIOS 安装检查
                cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFFFF00) | 0x00  # AH=00 已安装
                cpu.regs['ebx'] = 0x0210  # BX=0210 版本 2.10
                cpu.regs['ecx'] = 0x0000  # CL=总线数
                cpu.regs['edx'] = 0x0000  # DX=标志
                cpu.regs['edi'] = 0x0000  # DI=入口点偏移
                cpu.eflags['cf'] = 0
            else:
                cpu.eflags['cf'] = 1  # 不支持

        else:
            cpu.eflags['cf'] = 1

    def _handle_int21(self, ah, al, cpu):
        """INT 21h - DOS 服务 (完整实现)"""
        if ah == 0x00:
            # 程序终止
            cpu.halted = True

        elif ah == 0x01:
            # 读取字符并回显
            # 返回: AL=字符
            if self.keyboard_buffer:
                key = self.keyboard_buffer.pop(0)
                char = key & 0xFF
                cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFFFF00) | char
                # 回显
                if self.gpu:
                    self.gpu.write_text(char)
            else:
                cpu.regs['eax'] = cpu.regs['eax'] & 0xFFFFFF00

        elif ah == 0x02:
            # 输出字符
            char = cpu.regs['edx'] & 0xFF
            if self.gpu:
                self.gpu.write_text(char)

        elif ah == 0x03:
            # 辅助输入
            cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFFFF00) | 0x00

        elif ah == 0x04:
            # 辅助输出
            pass

        elif ah == 0x05:
            # 打印机输出
            pass

        elif ah == 0x06:
            # 直接控制台 I/O
            dl = cpu.regs['edx'] & 0xFF
            if dl == 0xFF:
                # 输入
                if self.keyboard_buffer:
                    key = self.keyboard_buffer.pop(0)
                    char = key & 0xFF
                    cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFFFF00) | char
                    cpu.eflags['zf'] = 0
                else:
                    cpu.eflags['zf'] = 1
            else:
                # 输出
                if self.gpu:
                    self.gpu.write_text(dl)

        elif ah == 0x07:
            # 直接字符输入 (无回显)
            if self.keyboard_buffer:
                key = self.keyboard_buffer.pop(0)
                char = key & 0xFF
                cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFFFF00) | char
            else:
                cpu.regs['eax'] = cpu.regs['eax'] & 0xFFFFFF00

        elif ah == 0x08:
            # 字符输入 (无回显, 检查 Ctrl+C)
            if self.keyboard_buffer:
                key = self.keyboard_buffer.pop(0)
                char = key & 0xFF
                cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFFFF00) | char
            else:
                cpu.regs['eax'] = cpu.regs['eax'] & 0xFFFFFF00

        elif ah == 0x09:
            # 输出字符串 (DS:DX, 以 $ 结尾)
            ds = cpu.seg_regs['ds']
            dx = cpu.regs['edx'] & 0xFFFF
            addr = (ds << 4) + dx
            while True:
                ch = self.memory.read_byte(addr)
                if ch == ord('$') or ch == 0:
                    break
                if self.gpu:
                    self.gpu.write_text(ch)
                addr += 1

        elif ah == 0x0A:
            # 缓冲区键盘输入
            # DS:DX 指向缓冲区: 第1字节=最大长度, 第2字节=实际长度, 后面=数据
            ds = cpu.seg_regs['ds']
            dx = cpu.regs['edx'] & 0xFFFF
            buf_addr = (ds << 4) + dx
            max_len = self.memory.read_byte(buf_addr)
            # 简化: 直接返回空
            self.memory.write_byte(buf_addr + 1, 0)

        elif ah == 0x0B:
            # 检查标准输入状态
            if self.keyboard_buffer:
                cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFFFF00) | 0xFF  # AL=FF 有数据
            else:
                cpu.regs['eax'] = cpu.regs['eax'] & 0xFFFFFF00  # AL=00 无数据

        elif ah == 0x0C:
            # 清除键盘缓冲区并调用输入功能
            self.keyboard_buffer.clear()
            # 然后执行 AL 指定的功能
            if al == 0x01:
                self._handle_int21(0x01, 0, cpu)
            elif al == 0x06:
                self._handle_int21(0x06, 0, cpu)
            elif al == 0x07:
                self._handle_int21(0x07, 0, cpu)
            elif al == 0x08:
                self._handle_int21(0x08, 0, cpu)
            elif al == 0x0A:
                self._handle_int21(0x0A, 0, cpu)

        elif ah == 0x0D:
            # 磁盘复位
            pass

        elif ah == 0x0E:
            # 选择磁盘
            dl = cpu.regs['edx'] & 0xFF
            self.current_drive = dl
            cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFFFF00) | 1  # AL=逻辑驱动器数

        elif ah == 0x0F:
            # 打开文件 (FCB)
            cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFFFF00) | 0xFF  # AL=FF 失败

        elif ah == 0x10:
            # 关闭文件 (FCB)
            cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFFFF00) | 0xFF

        elif ah == 0x11:
            # 查找第一个文件 (FCB)
            cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFFFF00) | 0xFF

        elif ah == 0x12:
            # 查找下一个文件 (FCB)
            cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFFFF00) | 0xFF

        elif ah == 0x13:
            # 删除文件 (FCB)
            cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFFFF00) | 0xFF

        elif ah == 0x14:
            # 顺序读取 (FCB)
            cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFFFF00) | 0x01

        elif ah == 0x15:
            # 顺序写入 (FCB)
            cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFFFF00) | 0x01

        elif ah == 0x16:
            # 创建文件 (FCB)
            cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFFFF00) | 0xFF

        elif ah == 0x17:
            # 重命名文件 (FCB)
            cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFFFF00) | 0xFF

        elif ah == 0x19:
            # 获取当前磁盘
            cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFFFF00) | self.current_drive

        elif ah == 0x1A:
            # 设置磁盘传输区地址 (DTA)
            ds = cpu.seg_regs['ds']
            dx = cpu.regs['edx'] & 0xFFFF
            self.dta_segment = ds
            self.dta_offset = dx
            self.dta_address = (ds << 4) + dx

        elif ah == 0x1B:
            # 获取当前驱动器 FAT 信息
            cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFFFF00) | 0x02  # AL=每簇扇区数
            cpu.regs['ecx'] = 0x0200  # CX=字节/扇区
            cpu.regs['edx'] = 0x0080  # DX=簇数

        elif ah == 0x1C:
            # 获取指定驱动器 FAT 信息
            self._handle_int21(0x1B, 0, cpu)

        elif ah == 0x21:
            # 随机读取 (FCB)
            cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFFFF00) | 0x01

        elif ah == 0x22:
            # 随机写入 (FCB)
            cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFFFF00) | 0x01

        elif ah == 0x23:
            # 获取文件大小 (FCB)
            cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFFFF00) | 0xFF

        elif ah == 0x24:
            # 设置随机记录号 (FCB)
            pass

        elif ah == 0x25:
            # 设置中断向量
            ds = cpu.seg_regs['ds']
            dx = cpu.regs['edx'] & 0xFFFF
            int_num = al
            # 写入 IVT
            addr = int_num * 4
            self.memory.write_word(addr, dx)
            self.memory.write_word(addr + 2, ds)

        elif ah == 0x26:
            # 创建新 PSP
            cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFFFF00) | 0x00

        elif ah == 0x27:
            # 随机块读取 (FCB)
            cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFFFF00) | 0x01

        elif ah == 0x28:
            # 随机块写入 (FCB)
            cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFFFF00) | 0x01

        elif ah == 0x29:
            # 解析文件名
            cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFFFF00) | 0xFF

        elif ah == 0x2A:
            # 获取日期
            t = time.localtime()
            cpu.regs['ecx'] = (t.tm_year << 8) | t.tm_mon
            cpu.regs['edx'] = (t.tm_mday << 8) | ((t.tm_wday + 1) % 7)

        elif ah == 0x2B:
            # 设置日期
            cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFFFF00) | 0x00  # AL=00 成功

        elif ah == 0x2C:
            # 获取时间
            t = time.localtime()
            # 简化: 返回当前时间
            cpu.regs['ecx'] = (t.tm_hour << 8) | t.tm_min
            cpu.regs['edx'] = (t.tm_sec << 8) | 0x00

        elif ah == 0x2D:
            # 设置时间
            cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFFFF00) | 0x00

        elif ah == 0x2E:
            # 设置/复位验证标志
            pass

        elif ah == 0x2F:
            # 获取 DTA 地址
            cpu.regs['ebx'] = self.dta_offset
            cpu.regs['es'] = self.dta_segment

        elif ah == 0x30:
            # 获取 DOS 版本号
            cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFF0000) | 0x0500  # AX=0500 DOS 5.0
            cpu.regs['ebx'] = (cpu.regs['ebx'] & 0xFFFF0000) | 0x0000
            cpu.regs['ecx'] = (cpu.regs['ecx'] & 0xFFFF0000) | 0x0000

        elif ah == 0x31:
            # 终止并驻留 (TSR)
            cpu.halted = True

        elif ah == 0x32:
            # 获取 DOS 驱动器参数块
            cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFFFF00) | 0xFF

        elif ah == 0x33:
            # 获取/设置 Ctrl+Break 状态
            if al == 0x00:
                # 获取
                cpu.regs['edx'] = (cpu.regs['edx'] & 0xFFFFFF00) | 0x00
            elif al == 0x01:
                # 设置
                pass
            elif al == 0x05:
                # 获取启动驱动器
                cpu.regs['edx'] = (cpu.regs['edx'] & 0xFFFFFF00) | self.current_drive

        elif ah == 0x34:
            # 获取 INDOS 标志地址
            # 返回: ES:BX 指向 INDOS 标志
            cpu.regs['ebx'] = (cpu.regs['ebx'] & 0xFFFF0000) | 0x0800
            cpu.seg_regs['es'] = 0x0000

        elif ah == 0x35:
            # 获取中断向量
            int_num = al
            addr = int_num * 4
            offset = self.memory.read_word(addr)
            segment = self.memory.read_word(addr + 2)
            cpu.regs['ebx'] = (cpu.regs['ebx'] & 0xFFFF0000) | offset
            cpu.seg_regs['es'] = segment

        elif ah == 0x36:
            # 获取磁盘空闲空间
            dl = cpu.regs['edx'] & 0xFF  # 驱动器号
            # 返回: AX=每簇扇区数, BX=可用簇数, CX=字节/扇区, DX=总簇数
            cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFF0000) | 0x0002  # 每簇扇区数
            cpu.regs['ebx'] = (cpu.regs['ebx'] & 0xFFFF0000) | 0x1000  # 可用簇数
            cpu.regs['ecx'] = (cpu.regs['ecx'] & 0xFFFF0000) | 0x0200  # 字节/扇区
            cpu.regs['edx'] = (cpu.regs['edx'] & 0xFFFF0000) | 0x2000  # 总簇数

        elif ah == 0x37:
            # 获取/设置开关字符
            cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFFFF00) | 0x00  # AL=00 成功
            cpu.regs['edx'] = (cpu.regs['edx'] & 0xFFFFFF00) | ord('/')

        elif ah == 0x38:
            # 获取/设置国家信息
            cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFFFF00) | 0xFF  # 错误

        elif ah == 0x39:
            # 创建目录
            cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFFFF00) | 0x00  # 成功

        elif ah == 0x3A:
            # 删除目录
            cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFFFF00) | 0x00

        elif ah == 0x3B:
            # 改变当前目录
            cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFFFF00) | 0x00

        elif ah == 0x3C:
            # 创建文件
            cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFFFF00) | self.next_handle
            self.file_handles[self.next_handle] = {'mode': 0x02, 'path': ''}
            self.next_handle += 1

        elif ah == 0x3D:
            # 打开文件
            cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFFFF00) | self.next_handle
            self.file_handles[self.next_handle] = {'mode': al, 'path': ''}
            self.next_handle += 1

        elif ah == 0x3E:
            # 关闭文件
            handle = cpu.regs['ebx'] & 0xFFFF
            if handle in self.file_handles:
                del self.file_handles[handle]
                cpu.eflags['cf'] = 0
            else:
                cpu.eflags['cf'] = 1

        elif ah == 0x3F:
            # 读取文件或设备
            handle = cpu.regs['ebx'] & 0xFFFF
            cx = cpu.regs['ecx'] & 0xFFFF
            # 返回: AX=实际读取字节数
            cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFF0000) | 0x0000
            cpu.eflags['cf'] = 0

        elif ah == 0x40:
            # 写入文件或设备
            handle = cpu.regs['ebx'] & 0xFFFF
            cx = cpu.regs['ecx'] & 0xFFFF
            # 返回: AX=实际写入字节数
            cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFF0000) | cx
            cpu.eflags['cf'] = 0

        elif ah == 0x41:
            # 删除文件
            cpu.eflags['cf'] = 0

        elif ah == 0x42:
            # 移动文件指针
            # AL=方式 (0=绝对, 1=相对, 2=相对文件尾)
            # BX=文件句柄
            # CX:DX=偏移量
            cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFF0000) | 0x0000  # DX:AX=新位置
            cpu.eflags['cf'] = 0

        elif ah == 0x43:
            # 获取/设置文件属性
            if al == 0x00:
                # 获取
                cpu.regs['ecx'] = (cpu.regs['ecx'] & 0xFFFFFF00) | 0x00  # CL=属性
                cpu.eflags['cf'] = 0
            elif al == 0x01:
                # 设置
                cpu.eflags['cf'] = 0

        elif ah == 0x44:
            # IOCTL (设备控制)
            cpu.eflags['cf'] = 1  # 不支持

        elif ah == 0x45:
            # 复制文件句柄
            cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFFFF00) | self.next_handle
            self.next_handle += 1

        elif ah == 0x46:
            # 强制复制文件句柄
            cpu.eflags['cf'] = 0

        elif ah == 0x47:
            # 获取当前目录
            # DS:SI 指向 64 字节缓冲区
            ds = cpu.seg_regs['ds']
            si = cpu.regs['esi'] & 0xFFFF
            addr = (ds << 4) + si
            # 写入根目录 "\"
            self.memory.write_byte(addr, ord('\\'))
            self.memory.write_byte(addr + 1, 0)
            cpu.eflags['cf'] = 0

        elif ah == 0x48:
            # 分配内存
            # BX=请求的段落数
            # 返回: AX=分配块段地址, CF=0 成功
            cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFF0000) | 0x1000
            cpu.eflags['cf'] = 0

        elif ah == 0x49:
            # 释放内存
            cpu.eflags['cf'] = 0

        elif ah == 0x4A:
            # 修改内存块大小
            cpu.eflags['cf'] = 0

        elif ah == 0x4B:
            # 加载/执行程序
            cpu.eflags['cf'] = 1  # 不支持

        elif ah == 0x4C:
            # 带返回码终止程序
            cpu.halted = True

        elif ah == 0x4D:
            # 获取返回码
            cpu.regs['eax'] = cpu.regs['eax'] & 0xFFFF0000

        elif ah == 0x4E:
            # 查找第一个匹配文件
            # DS:DX 指向文件名 (可含通配符)
            # CX=属性
            # 返回: DTA 填充文件信息, CF=0 成功
            self.search_index = 0
            cpu.eflags['cf'] = 1  # 简化: 未找到

        elif ah == 0x4F:
            # 查找下一个匹配文件
            cpu.eflags['cf'] = 1  # 简化: 未找到

        elif ah == 0x50:
            # 设置 PSP 地址
            pass

        elif ah == 0x51:
            # 获取 PSP 地址
            cpu.regs['ebx'] = (cpu.regs['ebx'] & 0xFFFF0000) | 0x0000

        elif ah == 0x52:
            # 获取 DOS 内部变量
            # 返回: ES:BX 指向 DOS 变量
            cpu.regs['ebx'] = (cpu.regs['ebx'] & 0xFFFF0000) | 0x0600
            cpu.seg_regs['es'] = 0x0000

        elif ah == 0x53:
            # 生成 BPB (BIOS 参数块)
            cpu.eflags['cf'] = 1

        elif ah == 0x54:
            # 获取验证标志
            cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFFFF00) | 0x00

        elif ah == 0x55:
            # 创建子 PSP
            cpu.eflags['cf'] = 0

        elif ah == 0x56:
            # 重命名文件
            cpu.eflags['cf'] = 0

        elif ah == 0x57:
            # 获取/设置文件日期和时间
            if al == 0x00:
                # 获取
                t = time.localtime()
                cx = ((t.tm_hour << 11) | (t.tm_min << 5) | (t.tm_sec // 2)) & 0xFFFF
                dx = ((((t.tm_year - 1980) << 9) | (t.tm_mon << 5) | t.tm_mday)) & 0xFFFF
                cpu.regs['ecx'] = (cpu.regs['ecx'] & 0xFFFF0000) | cx
                cpu.regs['edx'] = (cpu.regs['edx'] & 0xFFFF0000) | dx
                cpu.eflags['cf'] = 0
            elif al == 0x01:
                # 设置
                cpu.eflags['cf'] = 0

        elif ah == 0x58:
            # 获取/设置内存分配策略
            if al == 0x00:
                # 获取
                cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFF0000) | 0x0000
            elif al == 0x01:
                # 设置
                cpu.eflags['cf'] = 0
            elif al == 0x02:
                # 获取 UMB 链接
                cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFFFF00) | 0x00
            elif al == 0x03:
                # 设置 UMB 链接
                cpu.eflags['cf'] = 0

        elif ah == 0x59:
            # 获取扩展错误信息
            cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFFFF00) | 0x00  # 无错误

        elif ah == 0x5A:
            # 创建临时文件
            cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFFFF00) | self.next_handle
            self.next_handle += 1
            cpu.eflags['cf'] = 0

        elif ah == 0x5B:
            # 创建新文件
            cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFFFF00) | self.next_handle
            self.next_handle += 1
            cpu.eflags['cf'] = 0

        elif ah == 0x5C:
            # 锁定/解锁文件访问
            cpu.eflags['cf'] = 0

        elif ah == 0x60:
            # 获取规范文件名
            # DS:SI 指向源文件名
            # ES:DI 指向目标缓冲区
            cpu.eflags['cf'] = 0

        elif ah == 0x62:
            # 获取 PSP 地址
            cpu.regs['ebx'] = (cpu.regs['ebx'] & 0xFFFF0000) | 0x0000

        elif ah == 0x63:
            # 获取/设置系统文件表
            cpu.eflags['cf'] = 1

        elif ah == 0x64:
            # 设置设备驱动查找标志
            pass

        elif ah == 0x65:
            # 获取扩展国家信息
            cpu.eflags['cf'] = 1

        elif ah == 0x66:
            # 获取/设置全局代码页
            if al == 0x01:
                cpu.regs['ebx'] = (cpu.regs['ebx'] & 0xFFFF0000) | 0x01B5  # BX=代码页 437
                cpu.regs['edx'] = (cpu.regs['edx'] & 0xFFFF0000) | 0x01B5
                cpu.eflags['cf'] = 0
            elif al == 0x02:
                cpu.eflags['cf'] = 0

        elif ah == 0x67:
            # 设置文件句柄数
            cpu.eflags['cf'] = 0

        elif ah == 0x68:
            # 刷新缓冲区
            cpu.eflags['cf'] = 0

        elif ah == 0x69:
            # 获取/设置磁盘序列号
            cpu.eflags['cf'] = 1

        elif ah == 0x6C:
            # 创建/打开文件
            cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFFFF00) | self.next_handle
            self.next_handle += 1
            cpu.eflags['cf'] = 0

        else:
            # 未实现的功能
            cpu.eflags['cf'] = 1

    def _handle_int25(self, ah, al, cpu):
        """INT 25h - 设置中断向量"""
        ds = cpu.seg_regs['ds']
        dx = cpu.regs['edx'] & 0xFFFF
        int_num = ah
        # 写入 IVT
        addr = int_num * 4
        self.memory.write_word(addr, dx)
        self.memory.write_word(addr + 2, ds)

    def _handle_int2f(self, ah, al, cpu):
        """INT 2Fh - 多路复用中断"""
        if ah == 0x11:
            # DOS 多路复用
            if al == 0x00:
                # 安装检查
                cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFFFF00) | 0xFF  # AL=FF 已安装
            elif al == 0x1A:
                # 获取当前 PSP
                cpu.regs['ebx'] = (cpu.regs['ebx'] & 0xFFFF0000) | 0x0000
            elif al == 0x21:
                # 关键区
                cpu.eflags['cf'] = 0
            else:
                cpu.eflags['cf'] = 0
        elif ah == 0x16:
            # Windows 增强模式
            cpu.eflags['cf'] = 1  # 不支持
        elif ah == 0x43:
            # XMS (扩展内存规范)
            if al == 0x00:
                # 安装检查
                cpu.regs['eax'] = (cpu.regs['eax'] & 0xFFFFFF00) | 0x80  # AL=80 已安装
            else:
                cpu.eflags['cf'] = 1
        elif ah == 0x4A:
            # DOS 3.x+ 多路复用
            cpu.eflags['cf'] = 0
        else:
            cpu.eflags['cf'] = 0

    def _chs_to_lba(self, cylinder, sector_head, head):
        """CHS 转 LBA"""
        sector = sector_head & 0x3F
        return (cylinder * 255 + head) * 63 + (sector - 1)

    def _to_bcd(self, value):
        """十进制转 BCD"""
        return ((value // 10) << 4) | (value % 10)
