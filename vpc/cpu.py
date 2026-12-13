"""
x86 32 位 CPU 模拟模块 - CPU Emulation
========================================
模拟 Intel 80386 (i386) 32 位处理器，支持:

寄存器:
  - 通用寄存器: EAX, EBX, ECX, EDX, ESI, EDI, EBP, ESP
  - 段寄存器: CS, DS, ES, FS, GS, SS
  - 标志寄存器: EFLAGS (CF, PF, AF, ZF, SF, TF, IF, DF, OF)
  - 指令指针: EIP

指令支持:
  - 数据传送: MOV, PUSH, POP, XCHG, LEA, LDS, LES
  - 算术运算: ADD, ADC, SUB, SBB, INC, DEC, NEG, CMP, MUL, IMUL, DIV, IDIV
  - 逻辑运算: AND, OR, XOR, NOT, TEST
  - 移位循环: SHL, SHR, SAR, ROL, ROR, RCL, RCR
  - 控制转移: JMP, Jcc, CALL, RET, LOOP, INT, IRET
  - 字符串操作: MOVS, CMPS, SCAS, LODS, STOS
  - 标志操作: CLC, STC, CMC, CLD, STD, CLI, STI, PUSHF, POPF
  - I/O: IN, OUT
  - 其他: NOP, HLT, CBW, CWDE, CDQ, XLAT, MOVZX, MOVSX

寻址模式:
  - 寄存器寻址
  - 立即数寻址
  - 直接寻址
  - 寄存器间接寻址
  - 基址变址寻址 (含 SIB)
  - 相对寻址
"""

import struct
import sys


class UnknownOpcode(Exception):
    """解码器遇到未实现指令时抛出, 避免静默吞字节导致后续全部错位"""

    def __init__(self, codes, eip, bytes_, reason=''):
        self.codes = tuple(codes)
        self.eip = eip
        self.bytes_ = bytes_
        op = ' '.join(f"{c:02X}" for c in codes)
        raw = ' '.join(f"{b:02X}" for b in bytes_)
        self.key = op
        super().__init__(f"未实现指令 [{op}] @ 0x{eip:08X}  字节流: {raw} {reason}")


class CPU:
    """x86 32 位 CPU 模拟器"""

    # ──────────────── 寄存器编号 ────────────────
    REG_EAX, REG_ECX, REG_EDX, REG_EBX = 0, 1, 2, 3
    REG_ESP, REG_EBP, REG_ESI, REG_EDI = 4, 5, 6, 7

    # ──────────────── 初始化 ────────────────
    def __init__(self, memory):
        """
        初始化 CPU。

        Args:
            memory: Memory 实例
        """
        self.memory = memory

        # 32 位通用寄存器
        self.regs = {
            'eax': 0, 'ecx': 0, 'edx': 0, 'ebx': 0,
            'esp': 0x0000FFF0,  # 栈指针 (指向常规内存顶部)
            'ebp': 0,
            'esi': 0, 'edi': 0,
        }

        # 段寄存器
        self.seg_regs = {
            'cs': 0xF000,  # 代码段 (指向 BIOS)
            'ds': 0x0000,
            'es': 0x0000,
            'fs': 0x0000,
            'gs': 0x0000,
            'ss': 0x0000,
        }

        # 指令指针
        self.eip = 0x0000  # 上电后从 0xFFFF0 开始 (BIOS 入口)

        # EFLAGS 标志寄存器
        self.eflags = {
            'cf': 0,   # 进位标志
            'pf': 0,   # 奇偶标志
            'af': 0,   # 辅助进位
            'zf': 0,   # 零标志
            'sf': 0,   # 符号标志
            'tf': 0,   # 陷阱标志
            'if': 1,   # 中断允许
            'df': 0,   # 方向标志
            'of': 0,   # 溢出标志
            'iopl': 0, # IO 特权级
            'nt': 0,   # 嵌套任务
            'rf': 0,   # 恢复标志
            'vm': 0,   # 虚拟 8086 模式
            'ac': 0,   # 对齐检查
        }

        # 运行状态
        self.halted = False
        self.instruction_count = 0
        self.cycle_count = 0

        # 中断处理回调 (由 BIOS 注册)
        self.int_handler = None

        # 指令计数限制 (防止无限循环)
        self.max_instructions = 10_000_000

        # I/O 端口空间
        self.io_ports = {}

        # 默认操作数大小 (实模式下为 16 位)
        self.default_op_size = 16

        # 当前正在解码的指令的操作数/地址大小 (由 _execute_one 每条指令重置)
        self._op_size = 16
        self._addr_size = 16

        # 未实现指令: True = 立即停机报错, False = 记录后继续
        self.strict_unknown = True
        self.unknown_opcodes = {}
        self._insn_eip = 0

        # I/O 设备注册表: {端口: device} (由 vm 层填充)
        self.io_devices = {}

        # 运行模式: 'real' (16位实模式), 'protected' (32位保护模式), 'long' (64位长模式)
        self.mode = 'real'

        # 64 位扩展寄存器
        self.regs64 = {
            'rax': 0, 'rcx': 0, 'rdx': 0, 'rbx': 0,
            'rsp': 0x0000FFF0, 'rbp': 0,
            'rsi': 0, 'rdi': 0,
            'r8': 0, 'r9': 0, 'r10': 0, 'r11': 0,
            'r12': 0, 'r13': 0, 'r14': 0, 'r15': 0,
            'rip': 0,
        }

        # GDT / IDT (保护模式)
        self.gdtr = {'base': 0, 'limit': 0}
        self.idtr = {'base': 0, 'limit': 0x3FF}

        # 控制寄存器
        self.cr = {0: 0, 1: 0, 2: 0, 3: 0, 4: 0}

        # 页表开关
        self.paging_enabled = False

        print(f"[CPU] x86 32-bit 处理器初始化完成")
        print(f"[CPU]   EIP = 0x{self.eip:08X}")
        print(f"[CPU]   CS  = 0x{self.seg_regs['cs']:04X}")
        print(f"[CPU]   ESP = 0x{self.regs['esp']:08X}")

    # ════════════════════════════════════════════════
    #                    寄存器访问
    # ════════════════════════════════════════════════

    def get_reg32(self, idx):
        """获取 32 位寄存器"""
        names = ['eax', 'ecx', 'edx', 'ebx', 'esp', 'ebp', 'esi', 'edi']
        return self.regs[names[idx]] & 0xFFFFFFFF

    def set_reg32(self, idx, value):
        """设置 32 位寄存器"""
        names = ['eax', 'ecx', 'edx', 'ebx', 'esp', 'ebp', 'esi', 'edi']
        self.regs[names[idx]] = value & 0xFFFFFFFF

    def get_reg16(self, idx):
        """获取 16 位寄存器"""
        return self.get_reg32(idx) & 0xFFFF

    def set_reg16(self, idx, value):
        """设置 16 位寄存器"""
        self.set_reg32(idx, value & 0xFFFF)

    def get_reg8(self, idx):
        """获取 8 位寄存器 (AL, CL, DL, BL, AH, CH, DH, BH)"""
        if idx < 4:
            return self.get_reg32(idx) & 0xFF
        else:
            return (self.get_reg32(idx - 4) >> 8) & 0xFF

    def set_reg8(self, idx, value):
        """设置 8 位寄存器"""
        if idx < 4:
            names = ['eax', 'ecx', 'edx', 'ebx', 'esp', 'ebp', 'esi', 'edi']
            self.regs[names[idx]] = (self.regs[names[idx]] & 0xFFFFFF00) | (value & 0xFF)
        else:
            names = ['eax', 'ecx', 'edx', 'ebx', 'esp', 'ebp', 'esi', 'edi']
            self.regs[names[idx - 4]] = (self.regs[names[idx - 4]] & 0xFFFF00FF) | ((value & 0xFF) << 8)

    def get_seg(self, idx):
        """获取段寄存器"""
        names = ['es', 'cs', 'ss', 'ds', 'fs', 'gs']
        return self.seg_regs[names[idx]]

    def set_seg(self, idx, value):
        """设置段寄存器"""
        names = ['es', 'cs', 'ss', 'ds', 'fs', 'gs']
        self.seg_regs[names[idx]] = value & 0xFFFF

    def get_flags_register(self):
        """将标志位打包为 32 位 EFLAGS 值"""
        eflags = 0x00000002  # 位 1 始终为 1
        if self.eflags['cf']: eflags |= 0x0001
        if self.eflags['pf']: eflags |= 0x0004
        if self.eflags['af']: eflags |= 0x0010
        if self.eflags['zf']: eflags |= 0x0040
        if self.eflags['sf']: eflags |= 0x0080
        if self.eflags['tf']: eflags |= 0x0100
        if self.eflags['if']: eflags |= 0x0200
        if self.eflags['df']: eflags |= 0x0400
        if self.eflags['of']: eflags |= 0x0800
        eflags |= (self.eflags['iopl'] & 3) << 12
        if self.eflags['nt']: eflags |= 0x4000
        if self.eflags['rf']: eflags |= 0x10000
        if self.eflags['vm']: eflags |= 0x20000
        if self.eflags['ac']: eflags |= 0x40000
        return eflags

    def set_flags_register(self, value):
        """从 32 位值恢复 EFLAGS"""
        self.eflags['cf']  = (value >> 0) & 1
        self.eflags['pf']  = (value >> 2) & 1
        self.eflags['af']  = (value >> 4) & 1
        self.eflags['zf']  = (value >> 6) & 1
        self.eflags['sf']  = (value >> 7) & 1
        self.eflags['tf']  = (value >> 8) & 1
        self.eflags['if']  = (value >> 9) & 1
        self.eflags['df']  = (value >> 10) & 1
        self.eflags['of']  = (value >> 11) & 1
        self.eflags['iopl'] = (value >> 12) & 3
        self.eflags['nt']  = (value >> 14) & 1
        self.eflags['rf']  = (value >> 16) & 1
        self.eflags['vm']  = (value >> 17) & 1
        self.eflags['ac']  = (value >> 18) & 1

    # ════════════════════════════════════════════════
    #                  标志位计算
    # ════════════════════════════════════════════════

    def _calc_flags_add(self, result, op1, op2, size=32):
        """计算加法相关标志 (ADD, ADC, INC)"""
        mask = (1 << size) - 1
        sign_bit = 1 << (size - 1)

        result &= mask
        op1 &= mask
        op2 &= mask

        # CF: 无符号溢出
        if result < op1:
            self.eflags['cf'] = 1
        else:
            self.eflags['cf'] = 0

        # ZF
        self.eflags['zf'] = 1 if result == 0 else 0
        # SF
        self.eflags['sf'] = 1 if result & sign_bit else 0
        # PF
        self.eflags['pf'] = self._calc_parity(result)
        # AF: 半进位
        self.eflags['af'] = 1 if ((op1 ^ op2 ^ result) & 0x10) else 0
        # OF: 有符号溢出
        self.eflags['of'] = 1 if (~(op1 ^ op2) & (op1 ^ result) & sign_bit) else 0

        return result

    def _calc_flags_sub(self, result, op1, op2, size=32):
        """计算减法相关标志 (SUB, SBB, CMP, DEC, NEG)"""
        mask = (1 << size) - 1
        sign_bit = 1 << (size - 1)

        result &= mask
        op1 &= mask
        op2 &= mask

        # CF: 借位
        self.eflags['cf'] = 1 if op1 < op2 else 0
        # ZF
        self.eflags['zf'] = 1 if result == 0 else 0
        # SF
        self.eflags['sf'] = 1 if result & sign_bit else 0
        # PF
        self.eflags['pf'] = self._calc_parity(result)
        # AF
        self.eflags['af'] = 1 if ((op1 ^ op2 ^ result) & 0x10) else 0
        # OF
        self.eflags['of'] = 1 if ((op1 ^ op2) & (op1 ^ result) & sign_bit) else 0

        return result

    def _calc_flags_logic(self, result, size=32):
        """计算逻辑运算标志 (AND, OR, XOR, TEST)"""
        mask = (1 << size) - 1
        sign_bit = 1 << (size - 1)
        result &= mask

        self.eflags['cf'] = 0
        self.eflags['of'] = 0
        self.eflags['zf'] = 1 if result == 0 else 0
        self.eflags['sf'] = 1 if result & sign_bit else 0
        self.eflags['pf'] = self._calc_parity(result)
        self.eflags['af'] = 0  # 未定义

        return result

    def _calc_flags_incdec(self, result, op1, delta, size=32):
        """INC/DEC 标志: 与 ADD/SUB 相同, 但 CF 必须保持不变"""
        cf = self.eflags['cf']
        if delta > 0:
            self._calc_flags_add(result, op1, delta, size)
        else:
            self._calc_flags_sub(result, op1, -delta, size)
        self.eflags['cf'] = cf

    def _calc_flags_shift(self, result, size=32):
        """移位/循环标志: SF/ZF/PF 按结果更新, CF/OF 由移位过程设置, 不得覆盖"""
        self.eflags['zf'] = 1 if (result & ((1 << size) - 1)) == 0 else 0
        self.eflags['sf'] = 1 if result & (1 << (size - 1)) else 0
        self.eflags['pf'] = self._calc_parity(result)

    def _calc_parity(self, value):
        """计算奇偶标志 (低 8 位中 1 的个数为偶数则 PF=1)"""
        v = value & 0xFF
        v ^= v >> 4
        v ^= v >> 2
        v ^= v >> 1
        return (~v) & 1

    # ════════════════════════════════════════════════
    #               内存地址计算
    # ════════════════════════════════════════════════

    def _linear_addr(self, segment, offset):
        """将段:偏移转换为线性地址 (实模式)"""
        return ((segment << 4) + offset) & 0xFFFFFFFF

    def _read_mem8(self, addr):
        return self.memory.read_byte(addr)

    def _read_mem16(self, addr):
        return self.memory.read_word(addr)

    def _read_mem32(self, addr):
        return self.memory.read_dword(addr)

    def _write_mem8(self, addr, value):
        self.memory.write_byte(addr, value & 0xFF)

    def _write_mem16(self, addr, value):
        self.memory.write_word(addr, value & 0xFFFF)

    def _write_mem32(self, addr, value):
        self.memory.write_dword(addr, value & 0xFFFFFFFF)

    # ════════════════════════════════════════════════
    #              指令解码 (ModR/M + SIB)
    # ════════════════════════════════════════════════

    def _fetch_byte(self):
        """从 EIP 取一个字节并推进"""
        addr = self._linear_addr(self.seg_regs['cs'], self.eip)
        b = self.memory.read_byte(addr)
        self.eip = (self.eip + 1) & 0xFFFFFFFF
        return b

    def _fetch_word(self):
        """取 16 位立即数"""
        lo = self._fetch_byte()
        hi = self._fetch_byte()
        return (hi << 8) | lo

    def _fetch_dword(self):
        """取 32 位立即数"""
        b0 = self._fetch_byte()
        b1 = self._fetch_byte()
        b2 = self._fetch_byte()
        b3 = self._fetch_byte()
        return (b3 << 24) | (b2 << 16) | (b1 << 8) | b0

    def _sign_extend(self, value, bits):
        """符号扩展"""
        sign_bit = 1 << (bits - 1)
        if value & sign_bit:
            value -= (1 << bits)
        return value

    def _decode_modrm(self):
        """
        解码 ModR/M 字节，返回 (mod, reg, rm)
        """
        byte = self._fetch_byte()
        mod = (byte >> 6) & 3
        reg = (byte >> 3) & 7
        rm  = byte & 7
        return mod, reg, rm

    def _decode_sib(self):
        """
        解码 SIB 字节，返回 (scale, index, base)
        """
        byte = self._fetch_byte()
        scale = (byte >> 6) & 3
        index = (byte >> 3) & 7
        base  = byte & 7
        return scale, index, base

    def _memory_address(self, mod, rm, seg_override=None, force_cs=False):
        """
        解码 ModR/M 的寻址方式 (消费 SIB / 位移字节) 并计算地址。

        按当前地址大小选择 16 位实模式表或 32 位表。
        返回: (线性地址, 有效地址, 段基值)
        """
        if self._addr_size == 32:
            ea, seg = self._ea32(mod, rm)
        else:
            ea, seg = self._ea16(mod, rm)

        if seg_override is not None:
            seg = seg_override
        elif force_cs and seg == self.seg_regs['ds']:
            seg = self.seg_regs['cs']

        return self._linear_addr(seg, ea), ea, seg

    # 16 位实模式 ModR/M 寻址表: rm -> (基址寄存器, 变址寄存器)
    # 0=[bx+si] 1=[bx+di] 2=[bp+si] 3=[bp+di] 4=[si] 5=[di] 6=disp16/[bp] 7=[bx]
    _RM16_BASE = (3, 3, 5, 5, -1, -1, 5, 3)   # ebx=3, ebp=5
    _RM16_INDEX = (6, 7, 6, 7, 6, 7, -1, -1)  # esi=6, edi=7

    def _ea16(self, mod, rm):
        """16 位寻址: 返回 (有效地址, 默认段基值)"""
        if mod == 0 and rm == 6:
            return self._fetch_word(), self.seg_regs['ds']

        disp = 0
        if mod == 1:
            disp = self._sign_extend(self._fetch_byte(), 8)
        elif mod == 2:
            disp = self._fetch_word()

        ea = disp
        base = self._RM16_BASE[rm]
        index = self._RM16_INDEX[rm]
        if base >= 0:
            ea += self.get_reg16(base)
        if index >= 0:
            ea += self.get_reg16(index)
        ea &= 0xFFFF

        # [bp+...] 以及 mod!=0 的 [bp+disp] 默认使用 SS
        uses_bp = rm in (2, 3) or (rm == 6 and mod != 0)
        return ea, (self.seg_regs['ss'] if uses_bp else self.seg_regs['ds'])

    def _ea32(self, mod, rm):
        """32 位寻址 (含 SIB): 返回 (有效地址, 默认段基值)"""
        sib = None
        disp = 0

        if mod == 0:
            if rm == 4:
                sib = self._decode_sib()
                if sib[2] == 5:
                    disp = self._fetch_dword()
            elif rm == 5:
                disp = self._fetch_dword()
        elif mod == 1:
            disp = self._sign_extend(self._fetch_byte(), 8)
            if rm == 4:
                sib = self._decode_sib()
        elif mod == 2:
            disp = self._sign_extend(self._fetch_dword(), 32)
            if rm == 4:
                sib = self._decode_sib()

        if rm == 4 and sib is not None:
            scale, index, base = sib
            base_val = disp if (base == 5 and mod == 0) else self.get_reg32(base)
            index_val = 0 if index == 4 else self.get_reg32(index)
            ea = (base_val + index_val * (1 << scale) + disp) & 0xFFFFFFFF
        elif mod == 0 and rm == 5:
            ea = disp & 0xFFFFFFFF
        else:
            ea = (self.get_reg32(rm) + disp) & 0xFFFFFFFF

        # ebp / 无基址的 SIB 默认使用 SS
        uses_ss = (rm == 5) or (rm == 4 and sib is not None and sib[2] == 5 and mod == 0)
        return ea, (self.seg_regs['ss'] if uses_ss else self.seg_regs['ds'])

    def _read_modrm_operand(self, mod, reg, rm, size=32, seg_override=None, force_cs=False):
        """
        读取 ModR/M 操作数。

        返回: (rm_value, reg_value, rm_addr)
          - rm_value: R/M 操作数的值 (寄存器或内存)
          - reg_value: REG 字段的值
          - rm_addr: 如果是内存操作，其线性地址
        """
        # 读取 REG 字段
        if size == 32:
            reg_value = self.get_reg32(reg)
        elif size == 16:
            reg_value = self.get_reg16(reg)
        else:
            reg_value = self.get_reg8(reg)

        # 处理 R/M 字段
        if mod == 3:
            # 寄存器模式
            if size == 32:
                rm_value = self.get_reg32(rm)
            elif size == 16:
                rm_value = self.get_reg16(rm)
            else:
                rm_value = self.get_reg8(rm)
            return rm_value, reg_value, None
        else:
            # 内存模式
            linear_addr, ea, segment = self._memory_address(mod, rm, seg_override, force_cs)

            if size == 32:
                rm_value = self._read_mem32(linear_addr)
            elif size == 16:
                rm_value = self._read_mem16(linear_addr)
            else:
                rm_value = self._read_mem8(linear_addr)

            return rm_value, reg_value, linear_addr

    def _write_modrm_operand(self, mod, rm, size, value, addr=None, seg_override=None):
        """写入 ModR/M 操作数"""
        if mod == 3:
            if size == 32:
                self.set_reg32(rm, value)
            elif size == 16:
                self.set_reg16(rm, value)
            else:
                self.set_reg8(rm, value)
            return
        # 目的-only 形式 (MOV r/m,Sreg / SETcc / SMSW / SLDT 等): 必须自己取有效地址,
        # 否则 displacement 字节不会被消耗, EIP 会错位
        if addr is None:
            addr, _, _ = self._memory_address(mod, rm, seg_override)
        if size == 32:
            self._write_mem32(addr, value)
        elif size == 16:
            self._write_mem16(addr, value)
        else:
            self._write_mem8(addr, value)

    # ════════════════════════════════════════════════
    #                  栈操作
    # ════════════════════════════════════════════════

    def _push16(self, value):
        """压入 16 位值到栈"""
        self.regs['esp'] = (self.regs['esp'] - 2) & 0xFFFFFFFF
        addr = self._linear_addr(self.seg_regs['ss'], self.regs['esp'])
        self._write_mem16(addr, value & 0xFFFF)

    def _push32(self, value):
        """压入 32 位值到栈"""
        self.regs['esp'] = (self.regs['esp'] - 4) & 0xFFFFFFFF
        addr = self._linear_addr(self.seg_regs['ss'], self.regs['esp'])
        self._write_mem32(addr, value & 0xFFFFFFFF)

    def _pop16(self):
        """弹出 16 位值"""
        addr = self._linear_addr(self.seg_regs['ss'], self.regs['esp'])
        value = self._read_mem16(addr)
        self.regs['esp'] = (self.regs['esp'] + 2) & 0xFFFFFFFF
        return value

    def _pop32(self):
        """弹出 32 位值"""
        addr = self._linear_addr(self.seg_regs['ss'], self.regs['esp'])
        value = self._read_mem32(addr)
        self.regs['esp'] = (self.regs['esp'] + 4) & 0xFFFFFFFF
        return value

    # ════════════════════════════════════════════════
    #              中断处理
    # ════════════════════════════════════════════════

    def _do_interrupt(self, int_num):
        """执行软件中断"""
        if self.int_handler:
            self.int_handler(int_num, self)
            return

        # 默认: 从 IVT 获取中断处理程序地址
        ivt_addr = int_num * 4
        offset = self._read_mem16(ivt_addr)
        segment = self._read_mem16(ivt_addr + 2)

        # 压入标志和返回地址
        self._push16(self.get_flags_register())
        self._push16(self.seg_regs['cs'])
        self._push16(self.eip & 0xFFFF)

        # 跳转到中断处理程序
        self.seg_regs['cs'] = segment
        self.eip = offset
        self.eflags['if'] = 0  # 关中断
        self.eflags['tf'] = 0  # 关陷阱

    def _do_iret(self):
        """中断返回"""
        self.eip = self._pop16()
        self.seg_regs['cs'] = self._pop16()
        flags = self._pop16()
        self.set_flags_register(flags)

    # ════════════════════════════════════════════════
    #              I/O 端口
    # ════════════════════════════════════════════════

    def _io_in(self, port, size=8):
        """从 I/O 端口读入"""
        if port in self.io_ports:
            return self.io_ports[port] & ((1 << size) - 1)
        return 0xFF

    def _io_out(self, port, value, size=8):
        """向 I/O 端口写出"""
        self.io_ports[port] = value & ((1 << size) - 1)

    # ════════════════════════════════════════════════
    #           未实现指令陷阱
    # ════════════════════════════════════════════════

    def _trap_unknown(self, codes, reason=''):
        """
        记录一条未实现的指令。

        strict_unknown=True 时抛 UnknownOpcode 停机 —— 静默跳过会导致操作数
        留在指令流里, 之后每个字节都被当成 opcode。
        """
        key = ' '.join(f"{c:02X}" for c in codes)
        self.unknown_opcodes[key] = self.unknown_opcodes.get(key, 0) + 1
        if not self.strict_unknown:
            return
        base = self._linear_addr(self.seg_regs['cs'], self._insn_eip)
        raw = bytes(self.memory.read_byte((base + i) & 0xFFFFFFFF) for i in range(10))
        raise UnknownOpcode(codes, self._insn_eip, raw, reason)

    def report_unknown(self):
        """打印未实现指令统计 (按出现次数排序)"""
        if not self.unknown_opcodes:
            return
        print(f"\n[CPU] 未实现指令统计 ({len(self.unknown_opcodes)} 种):")
        for k, n in sorted(self.unknown_opcodes.items(), key=lambda kv: -kv[1]):
            print(f"   {k:<10} x{n}")

    # ════════════════════════════════════════════════
    #              主执行循环
    # ════════════════════════════════════════════════

    def step(self):
        """
        执行一条指令。

        Returns:
            bool: True 表示正常, False 表示停止
        """
        if self.halted:
            return False

        self.instruction_count += 1
        if self.instruction_count > self.max_instructions:
            print(f"[CPU] 达到指令上限 ({self.max_instructions:,}), 停止执行")
            self.halted = True
            return False

        # 保存当前 EIP (用于调试)
        saved_eip = self.eip

        try:
            self._execute_one()
        except UnknownOpcode as e:
            print(f"\n[CPU] !!! {e}")
            self.dump_state()
            self.report_unknown()
            self.halted = True
            return False
        except Exception as e:
            print(f"[CPU] 异常在 EIP=0x{saved_eip:08X}: {e}")
            print("  提示: 若前面有未实现指令, 操作数字节会残留导致后续解码错位")
            self.report_unknown()
            self.halted = True
            return False

        return True

    def run(self, max_steps=None):
        """
        连续执行指令。

        Args:
            max_steps: 最大步数, None 为无限制
        """
        limit = max_steps or self.max_instructions
        count = 0
        while not self.halted and count < limit:
            if not self.step():
                break
            count += 1
        print(f"[CPU] 执行了 {count:,} 条指令 (总计 {self.instruction_count:,})")

    def _execute_one(self):
        """取指、解码、执行一条指令"""
        self._insn_eip = self.eip
        # ── 前缀处理 ──
        seg_override = None
        rep_prefix = 0
        # 实模式默认 16 位操作数/地址; 保护模式默认 32 位
        operand_size, address_size = (16, 16) if self.mode == 'real' else (32, 32)

        while True:
            opcode = self._fetch_byte()

            # 检查前缀
            if opcode == 0x26:   # ES 段超越
                seg_override = self.seg_regs['es']
                continue
            elif opcode == 0x2E: # CS 段超越
                seg_override = self.seg_regs['cs']
                continue
            elif opcode == 0x36: # SS 段超越
                seg_override = self.seg_regs['ss']
                continue
            elif opcode == 0x3E: # DS 段超越
                seg_override = self.seg_regs['ds']
                continue
            elif opcode == 0x64: # FS 段超越
                seg_override = self.seg_regs['fs']
                continue
            elif opcode == 0x65: # GS 段超越
                seg_override = self.seg_regs['gs']
                continue
            elif opcode == 0x66: # 操作数大小切换
                operand_size = 32 if operand_size == 16 else 16
                continue
            elif opcode == 0x67: # 地址大小切换
                address_size = 32 if address_size == 16 else 16
                continue
            elif opcode == 0xF0: # LOCK
                continue
            elif opcode == 0xF2: # REPNE/REPNZ
                rep_prefix = 0xF2
                continue
            elif opcode == 0xF3: # REP/REPE/REPZ
                rep_prefix = 0xF3
                continue
            else:
                break

        # ── 指令分发 ──
        self._op_size = operand_size
        self._addr_size = address_size
        self._dispatch(opcode, operand_size, address_size, seg_override, rep_prefix)

    def _dispatch(self, opcode, op_size, addr_size, seg_ov, rep):
        """指令分发器"""
        # ── NOP / 简单指令 ──
        if opcode == 0x90:
            return  # NOP

        elif opcode == 0xF4:
            self.halted = True
            return  # HLT

        elif opcode == 0xF5:
            self.eflags['cf'] = 1 - self.eflags['cf']
            return  # CMC

        elif opcode == 0xF8:
            self.eflags['cf'] = 0; return  # CLC
        elif opcode == 0xF9:
            self.eflags['cf'] = 1; return  # STC
        elif opcode == 0xFA:
            self.eflags['if'] = 0; return  # CLI
        elif opcode == 0xFB:
            self.eflags['if'] = 1; return  # STI
        elif opcode == 0xFC:
            self.eflags['df'] = 0; return  # CLD
        elif opcode == 0xFD:
            self.eflags['df'] = 1; return  # STD

        elif opcode == 0x98:
            # CBW / CWDE
            if op_size == 16:
                al = self.regs['eax'] & 0xFF
                self.regs['eax'] = (self.regs['eax'] & 0xFFFF0000) | (self._sign_extend(al, 8) & 0xFFFF)
            else:
                ax = self.regs['eax'] & 0xFFFF
                self.regs['eax'] = self._sign_extend(ax, 16) & 0xFFFFFFFF
            return

        elif opcode == 0x99:
            # CWD / CDQ
            if op_size == 16:
                ax = self.regs['eax'] & 0xFFFF
                self.regs['edx'] = (self.regs['edx'] & 0xFFFF0000) | (0xFFFF if ax & 0x8000 else 0)
            else:
                eax = self.regs['eax']
                self.regs['edx'] = 0xFFFFFFFF if eax & 0x80000000 else 0
            return

        # ── MOV 寄存器立即数 (B0-B7: 8位, B8-BF: 16/32位) ──
        if 0xB0 <= opcode <= 0xB7:
            reg = opcode - 0xB0
            val = self._fetch_byte()
            self.set_reg8(reg, val)
            return

        if 0xB8 <= opcode <= 0xBF:
            reg = opcode - 0xB8
            if op_size == 16:
                val = self._fetch_word()
                self.set_reg16(reg, val)
            else:
                val = self._fetch_dword()
                self.set_reg32(reg, val)
            return

        # ── MOV r/m, imm8/imm16 (C6 /0, C7 /0) ──
        if opcode in (0xC6, 0xC7):
            size = 8 if opcode == 0xC6 else op_size
            mod, reg_op, rm = self._decode_modrm()
            if reg_op != 0:
                self._trap_unknown((opcode, 0xE0 | reg_op), "MOV 形式的 /reg 非法")
                return
            # 必须先算有效地址 (可能含 disp8/disp16), 再取立即数, 否则两者在指令流中会取反
            addr = None
            if mod != 3:
                addr, _, _ = self._memory_address(mod, rm, seg_ov)
            if opcode == 0xC6:
                imm = self._fetch_byte()
            elif op_size == 16:
                imm = self._fetch_word()
            else:
                imm = self._fetch_dword()
            self._write_modrm_operand(mod, rm, size, imm, addr, seg_ov)
            return

        # ── POP r/m16 (8F /0) ──
        if opcode == 0x8F:
            mod, reg_op, rm = self._decode_modrm()
            if reg_op != 0:
                self._trap_unknown((0x8F, 0xE0 | reg_op))
                return
            val = self._pop16() if op_size == 16 else self._pop32()
            addr = None
            if mod != 3:
                addr, _, _ = self._memory_address(mod, rm, seg_ov)
            self._write_modrm_operand(mod, rm, op_size, val, addr, seg_ov)
            return

        # ── PUSHA / POPA (60, 61) ──
        if opcode == 0x60:
            push = self._push16 if op_size == 16 else self._push32
            get = self.get_reg16 if op_size == 16 else self.get_reg32
            sp = get(4)  # SP 压入的是加前值
            for r in (0, 1, 2, 3, 4, 5, 6, 7):
                push(sp if r == 4 else get(r))
            return

        if opcode == 0x61:
            pop = self._pop16 if op_size == 16 else self._pop32
            vals = [pop() for _ in range(8)]  # DI,SI,BP,(SP),BX,DX,CX,AX
            for r, v in zip((7, 6, 5, 4, 3, 2, 1, 0), vals):
                if r == 4:
                    continue
                if op_size == 16:
                    self.set_reg16(r, v)
                else:
                    self.set_reg32(r, v)
            return

        # ── IMUL reg, r/m, imm (69 /r, 6B /r imm8) ──
        if opcode in (0x69, 0x6B):
            mod, reg, rm = self._decode_modrm()
            rm_val, _, _ = self._read_modrm_operand(mod, reg, rm, op_size, seg_ov)
            if opcode == 0x6B:
                imm = self._sign_extend(self._fetch_byte(), 8)
            elif op_size == 16:
                imm = self._fetch_word()
            else:
                imm = self._fetch_dword()
            result = self._sign_extend(rm_val, op_size) * self._sign_extend(imm, op_size)
            mask = (1 << op_size) - 1
            if op_size == 16:
                self.set_reg16(reg, result & mask)
            else:
                self.set_reg32(reg, result & mask)
            truncated = self._sign_extend(result & mask, op_size)
            self.eflags['cf'] = self.eflags['of'] = 0 if result == truncated else 1
            return

        # ── PUSH 寄存器 (50-57) ──
        if 0x50 <= opcode <= 0x57:
            reg = opcode - 0x50
            if op_size == 16:
                self._push16(self.get_reg16(reg))
            else:
                self._push32(self.get_reg32(reg))
            return

        # ── POP 寄存器 (58-5F) ──
        if 0x58 <= opcode <= 0x5F:
            reg = opcode - 0x58
            if op_size == 16:
                self.set_reg16(reg, self._pop16())
            else:
                self.set_reg32(reg, self._pop32())
            return

        # ── PUSH 段寄存器 (06, 0E, 16, 1E) ──
        if opcode in (0x06, 0x0E, 0x16, 0x1E):
            seg_map = {0x06: 'es', 0x0E: 'cs', 0x16: 'ss', 0x1E: 'ds'}
            self._push16(self.seg_regs[seg_map[opcode]])
            return

        # ── POP 段寄存器 (07, 17, 1F) ──
        if opcode in (0x07, 0x17, 0x1F):
            seg_map = {0x07: 'es', 0x17: 'ss', 0x1F: 'ds'}
            self.set_seg({'es': 0, 'ss': 2, 'ds': 3}[seg_map[opcode]], self._pop16())
            return

        # ── 双操作数 ALU 指令 ──
        if opcode in (0x00, 0x01, 0x02, 0x03, 0x04, 0x05):
            return self._op_add(opcode, op_size, seg_ov)
        if opcode in (0x08, 0x09, 0x0A, 0x0B, 0x0C, 0x0D):
            return self._op_or(opcode, op_size, seg_ov)
        if opcode in (0x10, 0x11, 0x12, 0x13, 0x14, 0x15):
            return self._op_adc(opcode, op_size, seg_ov)
        if opcode in (0x18, 0x19, 0x1A, 0x1B, 0x1C, 0x1D):
            return self._op_sbb(opcode, op_size, seg_ov)
        if opcode in (0x20, 0x21, 0x22, 0x23, 0x24, 0x25):
            return self._op_and(opcode, op_size, seg_ov)
        if opcode in (0x28, 0x29, 0x2A, 0x2B, 0x2C, 0x2D):
            return self._op_sub(opcode, op_size, seg_ov)
        if opcode in (0x30, 0x31, 0x32, 0x33, 0x34, 0x35):
            return self._op_xor(opcode, op_size, seg_ov)
        if opcode in (0x38, 0x39, 0x3A, 0x3B, 0x3C, 0x3D):
            return self._op_cmp(opcode, op_size, seg_ov)

        # ── MOV ──
        if opcode in (0x88, 0x89, 0x8A, 0x8B):
            return self._op_mov(opcode, op_size, seg_ov)
        if opcode == 0x8C:
            return self._op_mov_sreg(opcode, seg_ov, to_rm=True)
        if opcode == 0x8E:
            return self._op_mov_sreg(opcode, seg_ov, to_rm=False)
        if opcode in (0xA0, 0xA1, 0xA2, 0xA3):
            return self._op_mov_al_ax(opcode, op_size, seg_ov)

        # ── LEA ──
        if opcode == 0x8D:
            return self._op_lea(op_size, seg_ov)

        # ── XCHG ──
        if opcode == 0x86 or opcode == 0x87:
            return self._op_xchg(opcode, op_size, seg_ov)
        if 0x91 <= opcode <= 0x97:
            reg = opcode - 0x90
            if op_size == 16:
                a, b = self.get_reg16(0), self.get_reg16(reg)
                self.set_reg16(0, b)
                self.set_reg16(reg, a)
            else:
                a, b = self.get_reg32(0), self.get_reg32(reg)
                self.set_reg32(0, b)
                self.set_reg32(reg, a)
            return

        # ── TEST ──
        if opcode in (0x84, 0x85):
            return self._op_test(opcode, op_size, seg_ov)
        if opcode in (0xA8, 0xA9):
            if opcode == 0xA8:
                val = self._fetch_byte()
                self._calc_flags_logic(self.regs['eax'] & 0xFF & val, 8)
            else:
                if op_size == 16:
                    val = self._fetch_word()
                    self._calc_flags_logic(self.get_reg16(0) & val, 16)
                else:
                    val = self._fetch_dword()
                    self._calc_flags_logic(self.get_reg32(0) & val, 32)
            return

        # ── 组 1: 80, 81, 82, 83 (立即数 ALU) ──
        if opcode in (0x80, 0x81, 0x82, 0x83):
            return self._op_group1(opcode, op_size, seg_ov)

        # ── 组 2: 移位/循环 (C0, C1, D0, D1, D2, D3) ──
        if opcode in (0xC0, 0xC1, 0xD0, 0xD1, 0xD2, 0xD3):
            return self._op_group2(opcode, op_size, seg_ov)

        # ── 组 3: F6, F7 (TEST, NOT, NEG, MUL, IMUL, DIV, IDIV) ──
        if opcode in (0xF6, 0xF7):
            return self._op_group3(opcode, op_size, seg_ov)

        # ── 组 4: FE (INC, DEC 8位) ──
        if opcode == 0xFE:
            return self._op_group4(seg_ov)

        # ── 组 5: FF (INC, DEC, CALL, JMP, PUSH) ──
        if opcode == 0xFF:
            return self._op_group5(op_size, seg_ov)

        # ── INC/DEC 寄存器 (40-4F) ──
        if 0x40 <= opcode <= 0x47:
            reg = opcode - 0x40
            if op_size == 16:
                val = (self.get_reg16(reg) + 1) & 0xFFFF
                self.set_reg16(reg, val)
                self._calc_flags_incdec(val, val - 1, 1, 16)
            else:
                val = (self.get_reg32(reg) + 1) & 0xFFFFFFFF
                self.set_reg32(reg, val)
                self._calc_flags_incdec(val, val - 1, 1, 32)
            return
        if 0x48 <= opcode <= 0x4F:
            reg = opcode - 0x48
            if op_size == 16:
                val = (self.get_reg16(reg) - 1) & 0xFFFF
                self.set_reg16(reg, val)
                self._calc_flags_incdec(val, val + 1, -1, 16)
            else:
                val = (self.get_reg32(reg) - 1) & 0xFFFFFFFF
                self.set_reg32(reg, val)
                self._calc_flags_incdec(val, val + 1, -1, 32)
            return

        # ── 跳转指令 ──
        if opcode == 0xEB:
            # JMP short
            offset = self._sign_extend(self._fetch_byte(), 8)
            self.eip = (self.eip + offset) & 0xFFFF
            return
        if opcode == 0xE9:
            # JMP near
            if op_size == 16:
                offset = self._sign_extend(self._fetch_word(), 16)
                self.eip = (self.eip + offset) & 0xFFFF
            else:
                offset = self._fetch_dword()
                self.eip = (self.eip + self._sign_extend(offset, 32)) & 0xFFFFFFFF
            return
        if opcode == 0xEA:
            # JMP far
            offset = self._fetch_word() if op_size == 16 else self._fetch_dword()
            segment = self._fetch_word()
            self.eip = offset
            self.seg_regs['cs'] = segment
            return

        # ── 条件跳转 (短) ──
        if 0x70 <= opcode <= 0x7F:
            offset = self._sign_extend(self._fetch_byte(), 8)
            if self._check_condition(opcode - 0x70):
                self.eip = (self.eip + offset) & (0xFFFF if op_size == 16 else 0xFFFFFFFF)
            return

        # ── 条件跳转 (近, 0F 8x) ──
        if opcode == 0x0F:
            next_byte = self._fetch_byte()

            # ── 0F 00: Group 6 (系统指令) ──
            if next_byte == 0x00:
                mod, reg_op, rm = self._decode_modrm()
                # SLDT/STR/LLDT/LTR/VERR/VERW - 简化处理
                if reg_op in (0, 1, 4, 5):  # SLDT, STR, VERR, VERW
                    if reg_op in (0, 1):  # SLDT, STR - 写入值
                        self._write_modrm_operand(mod, rm, 16, 0, seg_override=seg_ov)
                    # VERR/VERW - 设置 ZF
                    self.eflags['zf'] = 1
                elif reg_op in (2, 3):  # LLDT, LTR
                    pass  # 简化: 空操作
                return

            # ── 0F 01: Group 7 (系统指令) ──
            elif next_byte == 0x01:
                mod, reg_op, rm = self._decode_modrm()
                if mod == 3:
                    if reg_op == 0:  # SGDT
                        addr = self._linear_addr(self.seg_regs['ds'], self.get_reg32(rm))
                        self._write_mem16(addr, self.gdtr['limit'])
                        self._write_mem32(addr + 2, self.gdtr['base'])
                    elif reg_op == 1:  # SIDT
                        addr = self._linear_addr(self.seg_regs['ds'], self.get_reg32(rm))
                        self._write_mem16(addr, self.idtr['limit'])
                        self._write_mem32(addr + 2, self.idtr['base'])
                    elif reg_op == 2:  # LGDT
                        addr = self._linear_addr(self.seg_regs['ds'], self.get_reg32(rm))
                        self.gdtr['limit'] = self._read_mem16(addr)
                        self.gdtr['base'] = self._read_mem32(addr + 2)
                    elif reg_op == 3:  # LIDT
                        addr = self._linear_addr(self.seg_regs['ds'], self.get_reg32(rm))
                        self.idtr['limit'] = self._read_mem16(addr)
                        self.idtr['base'] = self._read_mem32(addr + 2)
                    elif reg_op == 4:  # SMSW
                        self._write_modrm_operand(mod, rm, 16, self.cr[0] & 0xFFFF, seg_override=seg_ov)
                    elif reg_op == 6:  # LMSW
                        val, _, _ = self._read_modrm_operand(mod, 0, rm, 16, seg_ov)
                        self.cr[0] = (self.cr[0] & 0xFFFF0000) | (val & 0xFFFF)
                        if val & 1:
                            self.switch_to_protected_mode()
                    elif reg_op == 7:  # INVLPG
                        pass  # 刷新 TLB - 模拟器中无需操作
                else:
                    if reg_op == 7:  # SWAPGS (64位)
                        pass
                return

            # ── 0F 05: SYSCALL ──
            elif next_byte == 0x05:
                # 简化: 类似 INT 0x2E
                self._do_interrupt(0x2E)
                return

            # ── 0F 06: CLTS ──
            elif next_byte == 0x06:
                self.cr[0] &= ~(1 << 3)
                return

            # ── 0F 08: INVD ──
            elif next_byte == 0x08:
                return  # 空操作

            # ── 0F 09: WBINVD ──
            elif next_byte == 0x09:
                return  # 空操作

            # ── 0F 0B: UD2 ──
            elif next_byte == 0x0B:
                self._do_interrupt(6)  # #UD 异常
                return

            # ── 0F 20-23: MOV CRn/DRn ──
            elif next_byte in (0x20, 0x22):
                mod, reg, rm = self._decode_modrm()
                if next_byte == 0x20:  # MOV r32, CRn
                    cr_val = self.cr.get(reg, 0)
                    self.set_reg32(rm, cr_val)
                else:  # MOV CRn, r32
                    self.cr[reg] = self.get_reg32(rm)
                    if reg == 0:
                        if self.cr[0] & 0x80000000:
                            self.paging_enabled = True
                        else:
                            self.paging_enabled = False
                return
            elif next_byte in (0x21, 0x23):
                # DRn - 调试寄存器, 简化为空操作
                mod, reg, rm = self._decode_modrm()
                return

            # ── 0F 30: WRMSR ──
            elif next_byte == 0x30:
                return  # 简化: 空操作

            # ── 0F 31: RDTSC ──
            elif next_byte == 0x31:
                tsc = self.cycle_count
                self.regs['eax'] = tsc & 0xFFFFFFFF
                self.regs['edx'] = (tsc >> 32) & 0xFFFFFFFF
                return

            # ── 0F 32: RDMSR ──
            elif next_byte == 0x32:
                self.regs['eax'] = 0
                self.regs['edx'] = 0
                return

            # ── 0F 40-4F: CMOVcc ──
            elif 0x40 <= next_byte <= 0x4F:
                mod, reg, rm = self._decode_modrm()
                rm_val, _, _ = self._read_modrm_operand(mod, reg, rm, op_size, seg_ov)
                if self._check_condition(next_byte - 0x40):
                    if op_size == 16:
                        self.set_reg16(reg, rm_val)
                    else:
                        self.set_reg32(reg, rm_val)
                return

            # ── 0F 77: EMMS ──
            elif next_byte == 0x77:
                return  # MMX 状态清空 - 空操作

            # ── 0F 80-8F: Jcc near ──
            elif 0x80 <= next_byte <= 0x8F:
                if op_size == 16:
                    offset = self._sign_extend(self._fetch_word(), 16)
                else:
                    offset = self._fetch_dword()
                if self._check_condition(next_byte - 0x80):
                    self.eip = (self.eip + offset) & (0xFFFF if op_size == 16 else 0xFFFFFFFF)
                return

            # ── 0F 90-9F: SETcc ──
            elif 0x90 <= next_byte <= 0x9F:
                mod, reg_op, rm = self._decode_modrm()
                val = 1 if self._check_condition(next_byte - 0x90) else 0
                self._write_modrm_operand(mod, rm, 8, val, seg_override=seg_ov)
                return

            # ── 0F A0/A1: PUSH/POP FS ──
            elif next_byte == 0xA0:
                if op_size == 16:
                    self._push16(self.seg_regs['fs'])
                else:
                    self._push32(self.seg_regs['fs'])
                return
            elif next_byte == 0xA1:
                if op_size == 16:
                    self.seg_regs['fs'] = self._pop16()
                else:
                    self.seg_regs['fs'] = self._pop32() & 0xFFFF
                return

            # ── 0F A2: CPUID ──
            elif next_byte == 0xA2:
                return self._op_cpuid()

            # ── 0F A3: BT ──
            elif next_byte == 0xA3:
                return self._op_bt(op_size, seg_ov)

            # ── 0F A4/A5: SHLD ──
            elif next_byte in (0xA4, 0xA5):
                mod, reg, rm = self._decode_modrm()
                rm_val, reg_val, addr = self._read_modrm_operand(mod, reg, rm, op_size, seg_ov)
                if next_byte == 0xA4:
                    count = self._fetch_byte() & 0x1F
                else:
                    count = self.regs['ecx'] & 0x1F
                if count > 0:
                    mask = (1 << op_size) - 1
                    result = ((rm_val << count) | (reg_val >> (op_size - count))) & mask
                    self._write_modrm_operand(mod, rm, op_size, result, addr, seg_ov)
                    self._calc_flags_logic(result, op_size)
                return

            # ── 0F A8/A9: PUSH/POP GS ──
            elif next_byte == 0xA8:
                if op_size == 16:
                    self._push16(self.seg_regs['gs'])
                else:
                    self._push32(self.seg_regs['gs'])
                return
            elif next_byte == 0xA9:
                if op_size == 16:
                    self.seg_regs['gs'] = self._pop16()
                else:
                    self.seg_regs['gs'] = self._pop32() & 0xFFFF
                return

            # ── 0F AA: RSM ──
            elif next_byte == 0xAA:
                return  # 从系统管理模式恢复 - 空操作

            # ── 0F AB: BTS ──
            elif next_byte == 0xAB:
                mod, reg, rm = self._decode_modrm()
                rm_val, reg_val, addr = self._read_modrm_operand(mod, reg, rm, op_size, seg_ov)
                bit_pos = reg_val & (8 * op_size - 1)
                self.eflags['cf'] = (rm_val >> bit_pos) & 1
                rm_val |= (1 << bit_pos)
                self._write_modrm_operand(mod, rm, op_size, rm_val, addr, seg_ov)
                return

            # ── 0F AC/AD: SHRD ──
            elif next_byte in (0xAC, 0xAD):
                mod, reg, rm = self._decode_modrm()
                rm_val, reg_val, addr = self._read_modrm_operand(mod, reg, rm, op_size, seg_ov)
                if next_byte == 0xAC:
                    count = self._fetch_byte() & 0x1F
                else:
                    count = self.regs['ecx'] & 0x1F
                if count > 0:
                    mask = (1 << op_size) - 1
                    result = ((rm_val >> count) | (reg_val << (op_size - count))) & mask
                    self._write_modrm_operand(mod, rm, op_size, result, addr, seg_ov)
                    self._calc_flags_logic(result, op_size)
                return

            # ── 0F AF: IMUL r16/r32, r/m16/r/m32 ──
            elif next_byte == 0xAF:
                return self._op_imul_reg(op_size, seg_ov)

            # ── 0F B0/B1: CMPXCHG ──
            elif next_byte in (0xB0, 0xB1):
                size = 8 if next_byte == 0xB0 else op_size
                mod, reg, rm = self._decode_modrm()
                rm_val, reg_val, addr = self._read_modrm_operand(mod, reg, rm, size, seg_ov)
                acc = self.regs['eax'] & ((1 << size) - 1)
                mask = (1 << size) - 1
                if acc == rm_val:
                    self.eflags['zf'] = 1
                    self._write_modrm_operand(mod, rm, size, reg_val, addr, seg_ov)
                else:
                    self.eflags['zf'] = 0
                    if size == 8:
                        self.regs['eax'] = (self.regs['eax'] & 0xFFFFFF00) | (rm_val & 0xFF)
                    elif size == 16:
                        self.set_reg16(0, rm_val)
                    else:
                        self.set_reg32(0, rm_val)
                self._calc_flags_sub((acc - rm_val) & mask, acc, rm_val, size)
                return

            # ── 0F B3: BTR ──
            elif next_byte == 0xB3:
                mod, reg, rm = self._decode_modrm()
                rm_val, reg_val, addr = self._read_modrm_operand(mod, reg, rm, op_size, seg_ov)
                bit_pos = reg_val & (8 * op_size - 1)
                self.eflags['cf'] = (rm_val >> bit_pos) & 1
                rm_val &= ~(1 << bit_pos)
                self._write_modrm_operand(mod, rm, op_size, rm_val, addr, seg_ov)
                return

            # ── 0F B6/B7: MOVZX ──
            elif next_byte in (0xB6, 0xB7):
                return self._op_movzx(next_byte, op_size, seg_ov)

            # ── 0F BA: BT/BTS/BTR/BTC imm8 ──
            elif next_byte == 0xBA:
                return self._op_bt_group(op_size, seg_ov)

            # ── 0F BB: BTC r/m, r ──
            elif next_byte == 0xBB:
                mod, reg, rm = self._decode_modrm()
                rm_val, reg_val, addr = self._read_modrm_operand(mod, reg, rm, op_size, seg_ov)
                bit_size = 8 * op_size
                bit_pos = reg_val & (bit_size - 1)
                self.eflags['cf'] = (rm_val >> bit_pos) & 1
                rm_val ^= (1 << bit_pos)
                self._write_modrm_operand(mod, rm, op_size, rm_val, addr, seg_ov)
                return

            # ── 0F BC/BD: BSF/BSR ──
            elif next_byte == 0xBC:
                return self._op_bsf(op_size, seg_ov)
            elif next_byte == 0xBD:
                return self._op_bsr(op_size, seg_ov)

            # ── 0F BE/BF: MOVSX ──
            elif next_byte in (0xBE, 0xBF):
                return self._op_movsx(next_byte, op_size, seg_ov)

            # ── 0F B2: LSS ──
            elif next_byte == 0xB2:
                return self._op_lxds(op_size, seg_ov, 'ss')

            # ── 0F B4: LFS ──
            elif next_byte == 0xB4:
                return self._op_lxds(op_size, seg_ov, 'fs')

            # ── 0F B5: LGS ──
            elif next_byte == 0xB5:
                return self._op_lxds(op_size, seg_ov, 'gs')

            # ── 0F C0/C1: XADD ──
            elif next_byte in (0xC0, 0xC1):
                size = 8 if next_byte == 0xC0 else op_size
                mod, reg, rm = self._decode_modrm()
                rm_val, reg_val, addr = self._read_modrm_operand(mod, reg, rm, size, seg_ov)
                mask = (1 << size) - 1
                result = (rm_val + reg_val) & mask
                self._calc_flags_add(result, rm_val, reg_val, size)
                self._write_modrm_operand(mod, rm, size, result, addr, seg_ov)
                if size == 8:
                    self.set_reg8(reg, rm_val)
                elif size == 16:
                    self.set_reg16(reg, rm_val)
                else:
                    self.set_reg32(reg, rm_val)
                return

            # ── 0F FF: UD1 ──
            elif next_byte == 0xFF:
                self._do_interrupt(6)
                return

            else:
                # 未实现的双字节指令: 显式陷阱, 不静默吞掉操作数字节
                self._trap_unknown((0x0F, next_byte))
                return

        # ── CALL ──
        if opcode == 0xE8:
            if op_size == 16:
                offset = self._sign_extend(self._fetch_word(), 16)
                ret_addr = self.eip & 0xFFFF
                self._push16(ret_addr)
                self.eip = (self.eip + offset) & 0xFFFF
            else:
                offset = self._fetch_dword()
                ret_addr = self.eip & 0xFFFFFFFF
                self._push32(ret_addr)
                self.eip = (self.eip + offset) & 0xFFFFFFFF
            return

        # ── RET ──
        if opcode == 0xC3:
            if op_size == 16:
                self.eip = self._pop16()
            else:
                self.eip = self._pop32()
            return
        if opcode == 0xC2:
            imm16 = self._fetch_word()
            if op_size == 16:
                self.eip = self._pop16()
            else:
                self.eip = self._pop32()
            self.regs['esp'] = (self.regs['esp'] + imm16) & 0xFFFFFFFF
            return
        if opcode == 0xCB:
            # RETF
            if op_size == 16:
                self.eip = self._pop16()
                self.seg_regs['cs'] = self._pop16()
            else:
                self.eip = self._pop32()
                self.seg_regs['cs'] = self._pop32() & 0xFFFF
            return
        if opcode == 0xCA:
            imm16 = self._fetch_word()
            if op_size == 16:
                self.eip = self._pop16()
                self.seg_regs['cs'] = self._pop16()
            else:
                self.eip = self._pop32()
                self.seg_regs['cs'] = self._pop32() & 0xFFFF
            self.regs['esp'] = (self.regs['esp'] + imm16) & 0xFFFFFFFF
            return

        # ── INT ──
        if opcode == 0xCD:
            int_num = self._fetch_byte()
            self._do_interrupt(int_num)
            return
        if opcode == 0xCC:
            self._do_interrupt(3)  # INT 3 (断点)
            return
        if opcode == 0xCE:
            if self.eflags['of']:
                self._do_interrupt(4)  # INTO
            return
        if opcode == 0xCF:
            self._do_iret()  # IRET
            return

        # ── LOOP ──
        if opcode == 0xE0:
            # LOOPNE
            offset = self._sign_extend(self._fetch_byte(), 8)
            if op_size == 16:
                self.regs['ecx'] = (self.regs['ecx'] & 0xFFFF0000) | ((self.get_reg16(1) - 1) & 0xFFFF)
                if self.get_reg16(1) != 0 and not self.eflags['zf']:
                    self.eip = (self.eip + offset) & 0xFFFF
            else:
                self.regs['ecx'] = (self.regs['ecx'] - 1) & 0xFFFFFFFF
                if self.regs['ecx'] != 0 and not self.eflags['zf']:
                    self.eip = (self.eip + offset) & 0xFFFFFFFF
            return
        if opcode == 0xE1:
            # LOOPE
            offset = self._sign_extend(self._fetch_byte(), 8)
            if op_size == 16:
                self.regs['ecx'] = (self.regs['ecx'] & 0xFFFF0000) | ((self.get_reg16(1) - 1) & 0xFFFF)
                if self.get_reg16(1) != 0 and self.eflags['zf']:
                    self.eip = (self.eip + offset) & 0xFFFF
            else:
                self.regs['ecx'] = (self.regs['ecx'] - 1) & 0xFFFFFFFF
                if self.regs['ecx'] != 0 and self.eflags['zf']:
                    self.eip = (self.eip + offset) & 0xFFFFFFFF
            return
        if opcode == 0xE2:
            # LOOP
            offset = self._sign_extend(self._fetch_byte(), 8)
            if op_size == 16:
                self.regs['ecx'] = (self.regs['ecx'] & 0xFFFF0000) | ((self.get_reg16(1) - 1) & 0xFFFF)
                if self.get_reg16(1) != 0:
                    self.eip = (self.eip + offset) & 0xFFFF
            else:
                self.regs['ecx'] = (self.regs['ecx'] - 1) & 0xFFFFFFFF
                if self.regs['ecx'] != 0:
                    self.eip = (self.eip + offset) & 0xFFFFFFFF
            return
        if opcode == 0xE3:
            # JCXZ/JECXZ
            offset = self._sign_extend(self._fetch_byte(), 8)
            if op_size == 16:
                if self.get_reg16(1) == 0:
                    self.eip = (self.eip + offset) & 0xFFFF
            else:
                if self.regs['ecx'] == 0:
                    self.eip = (self.eip + offset) & 0xFFFFFFFF
            return

        # ── PUSH/POP 立即数 / PUSHF / POPF ──
        if opcode == 0x6A:
            imm = self._sign_extend(self._fetch_byte(), 8)
            if op_size == 16:
                self._push16(imm & 0xFFFF)
            else:
                self._push32(imm & 0xFFFFFFFF)
            return
        if opcode == 0x68:
            if op_size == 16:
                self._push16(self._fetch_word())
            else:
                self._push32(self._fetch_dword())
            return
        if opcode == 0x9C:
            if op_size == 16:
                self._push16(self.get_flags_register() & 0xFFFF)
            else:
                self._push32(self.get_flags_register())
            return
        if opcode == 0x9D:
            if op_size == 16:
                self.set_flags_register(self._pop16())
            else:
                self.set_flags_register(self._pop32())
            return

        # ── I/O ──
        if opcode == 0xE4:
            port = self._fetch_byte()
            self.regs['eax'] = (self.regs['eax'] & 0xFFFFFF00) | self._io_in(port, 8)
            return
        if opcode == 0xE5:
            port = self._fetch_byte()
            if op_size == 16:
                self.regs['eax'] = (self.regs['eax'] & 0xFFFF0000) | self._io_in(port, 16)
            else:
                self.regs['eax'] = self._io_in(port, 32)
            return
        if opcode == 0xE6:
            port = self._fetch_byte()
            self._io_out(port, self.regs['eax'] & 0xFF, 8)
            return
        if opcode == 0xE7:
            port = self._fetch_byte()
            if op_size == 16:
                self._io_out(port, self.regs['eax'] & 0xFFFF, 16)
            else:
                self._io_out(port, self.regs['eax'], 32)
            return
        if opcode == 0xEC:
            port = self.regs['edx'] & 0xFFFF
            self.regs['eax'] = (self.regs['eax'] & 0xFFFFFF00) | self._io_in(port, 8)
            return
        if opcode == 0xED:
            port = self.regs['edx'] & 0xFFFF
            if op_size == 16:
                self.regs['eax'] = (self.regs['eax'] & 0xFFFF0000) | self._io_in(port, 16)
            else:
                self.regs['eax'] = self._io_in(port, 32)
            return
        if opcode == 0xEE:
            port = self.regs['edx'] & 0xFFFF
            self._io_out(port, self.regs['eax'] & 0xFF, 8)
            return
        if opcode == 0xEF:
            port = self.regs['edx'] & 0xFFFF
            if op_size == 16:
                self._io_out(port, self.regs['eax'] & 0xFFFF, 16)
            else:
                self._io_out(port, self.regs['eax'], 32)
            return

        # ── 字符串操作 ──
        if opcode in (0xA4, 0xA5):
            return self._op_movs(opcode, op_size, rep)
        if opcode in (0xA6, 0xA7):
            return self._op_cmps(opcode, op_size, rep)
        if opcode in (0xAE, 0xAF):
            return self._op_scas(opcode, op_size, rep)
        if opcode in (0xAC, 0xAD):
            return self._op_lods(opcode, op_size, rep)
        if opcode in (0xAA, 0xAB):
            return self._op_stos(opcode, op_size, rep)

        # ── XLAT ──
        if opcode == 0xD7:
            base = self.regs['ebx'] & 0xFFFF
            idx = self.regs['eax'] & 0xFF
            addr = self._linear_addr(seg_ov or self.seg_regs['ds'], base + idx)
            self.regs['eax'] = (self.regs['eax'] & 0xFFFFFF00) | self._read_mem8(addr)
            return

        # ── ENTER / LEAVE ──
        if opcode == 0xC8:
            alloc_size = self._fetch_word()
            nesting = self._fetch_byte()
            self._push16(self.regs['ebp'] & 0xFFFF)
            frame_temp = self.regs['esp']
            if nesting > 0:
                for i in range(1, nesting):
                    self.regs['ebp'] = (self.regs['ebp'] - 2) & 0xFFFF
                    self._push16(self.regs['ebp'] & 0xFFFF)
                self._push16(frame_temp & 0xFFFF)
            self.regs['ebp'] = frame_temp & 0xFFFF
            self.regs['esp'] = (self.regs['esp'] - alloc_size) & 0xFFFFFFFF
            return
        if opcode == 0xC9:
            self.regs['esp'] = self.regs['ebp']
            if op_size == 16:
                self.regs['ebp'] = self._pop16()
            else:
                self.regs['ebp'] = self._pop32()
            return

        # ── LDS / LES ──
        if opcode == 0xC4:
            return self._op_lxds(op_size, seg_ov, 'es')
        if opcode == 0xC5:
            return self._op_lxds(op_size, seg_ov, 'ds')

        # ── SAHF / LAHF ──
        if opcode == 0x9E:
            # SAHF: AH -> FLAGS (SF, ZF, AF, PF, CF)
            ah = (self.regs['eax'] >> 8) & 0xFF
            self.eflags['cf'] = (ah >> 0) & 1
            self.eflags['pf'] = (ah >> 2) & 1
            self.eflags['af'] = (ah >> 4) & 1
            self.eflags['zf'] = (ah >> 6) & 1
            self.eflags['sf'] = (ah >> 7) & 1
            return
        if opcode == 0x9F:
            # LAHF: FLAGS -> AH
            ah = 0x02  # bit 1 always set
            if self.eflags['cf']: ah |= 0x01
            if self.eflags['pf']: ah |= 0x04
            if self.eflags['af']: ah |= 0x10
            if self.eflags['zf']: ah |= 0x40
            if self.eflags['sf']: ah |= 0x80
            self.regs['eax'] = (self.regs['eax'] & 0xFFFF00FF) | (ah << 8)
            return

        # ── BCD 指令 ──
        if opcode == 0x27:
            # DAA: Decimal Adjust after Addition
            al = self.regs['eax'] & 0xFF
            old_al = al
            old_cf = self.eflags['cf']
            self.eflags['cf'] = 0
            if (al & 0x0F) > 9 or self.eflags['af']:
                al = (al + 6) & 0xFF
                self.eflags['af'] = 1
            else:
                self.eflags['af'] = 0
            if old_al > 0x99 or old_cf:
                al = (al + 0x60) & 0xFF
                self.eflags['cf'] = 1
            else:
                self.eflags['cf'] = 0
            self.regs['eax'] = (self.regs['eax'] & 0xFFFFFF00) | al
            self._calc_flags_shift(al, 8)   # 仅 ZF/SF/PF, 保留上面算好的 CF/AF
            return
        if opcode == 0x2F:
            # DAS: Decimal Adjust after Subtraction
            al = self.regs['eax'] & 0xFF
            old_al = al
            old_cf = self.eflags['cf']
            self.eflags['cf'] = 0
            if (al & 0x0F) > 9 or self.eflags['af']:
                al = (al - 6) & 0xFF
                self.eflags['af'] = 1
            else:
                self.eflags['af'] = 0
            if old_al > 0x99 or old_cf:
                al = (al - 0x60) & 0xFF
                self.eflags['cf'] = 1
            else:
                self.eflags['cf'] = 0
            self.regs['eax'] = (self.regs['eax'] & 0xFFFFFF00) | al
            self._calc_flags_shift(al, 8)   # 仅 ZF/SF/PF, 保留上面算好的 CF/AF
            return
        if opcode == 0x37:
            # AAA: ASCII Adjust after Addition
            al = self.regs['eax'] & 0xFF
            ah = (self.regs['eax'] >> 8) & 0xFF
            if (al & 0x0F) > 9 or self.eflags['af']:
                al = (al + 6) & 0xFF
                ah = (ah + 1) & 0xFF
                self.eflags['af'] = 1
                self.eflags['cf'] = 1
            else:
                self.eflags['af'] = 0
                self.eflags['cf'] = 0
            al = al & 0x0F
            self.regs['eax'] = (self.regs['eax'] & 0xFFFF0000) | (ah << 8) | al
            return
        if opcode == 0x3F:
            # AAS: ASCII Adjust after Subtraction
            al = self.regs['eax'] & 0xFF
            ah = (self.regs['eax'] >> 8) & 0xFF
            if (al & 0x0F) > 9 or self.eflags['af']:
                al = (al - 6) & 0xFF
                ah = (ah - 1) & 0xFF
                self.eflags['af'] = 1
                self.eflags['cf'] = 1
            else:
                self.eflags['af'] = 0
                self.eflags['cf'] = 0
            al = al & 0x0F
            self.regs['eax'] = (self.regs['eax'] & 0xFFFF0000) | (ah << 8) | al
            return
        if opcode == 0xD4:
            # AAM: ASCII Adjust after Multiply
            imm = self._fetch_byte()
            if imm == 0:
                self._do_interrupt(0)
                return
            al = self.regs['eax'] & 0xFF
            ah = al // imm
            al = al % imm
            self.regs['eax'] = (self.regs['eax'] & 0xFFFF0000) | (ah << 8) | al
            self._calc_flags_logic(self.regs['eax'] & 0xFF, 8)
            return
        if opcode == 0xD5:
            # AAD: ASCII Adjust before Division
            imm = self._fetch_byte()
            al = self.regs['eax'] & 0xFF
            ah = (self.regs['eax'] >> 8) & 0xFF
            al = (ah * imm + al) & 0xFF
            self.regs['eax'] = (self.regs['eax'] & 0xFFFF0000) | al
            self._calc_flags_logic(al, 8)
            return

        # ── 杂项缺失指令 ──
        if opcode == 0x9B:
            return  # FWAIT - 空操作
        if opcode == 0xD6:
            return  # SALC (未文档化) - 某些实现设为 AL=CF?FF
        if opcode == 0xF1:
            return  # INT1/ICEBP

        # ── 未实现指令 ──
        self._trap_unknown((opcode,))

    # ════════════════════════════════════════════════
    #            ALU 操作实现
    # ════════════════════════════════════════════════

    def _decode_alu_operands(self, opcode, op_size, seg_ov):
        """
        解码 ALU 双操作数指令。
        返回: (dst_val, src_val, modrm_info, size, dst_is_rm)
          dst_is_rm=True: 目标是 r/m (写回 r/m)
          dst_is_rm=False: 目标是 reg (写回 reg)
        """
        size = 8 if opcode % 2 == 0 else op_size

        if opcode & 4:
            # 立即数到 AL/AX/EAX (opcodes x4, x5, xC, xD) - 无 ModR/M
            if size == 8:
                imm = self._fetch_byte()
                return self.regs['eax'] & 0xFF, imm, None, 8, True
            else:
                if op_size == 16:
                    imm = self._fetch_word()
                else:
                    imm = self._fetch_dword()
                dst = self.get_reg16(0) if size == 16 else self.get_reg32(0)
                return dst, imm, None, size, True
        else:
            # ModR/M 形式 (opcodes x0, x1, x2, x3)
            # bit1 = d: d=0 → op r/m, reg (目标 r/m); d=1 → op reg, r/m (目标 reg)
            direction = (opcode >> 1) & 1
            mod, reg, rm = self._decode_modrm()
            rm_val, reg_val, addr = self._read_modrm_operand(mod, reg, rm, size, seg_ov)
            info = (mod, reg, rm, addr)
            if direction == 0:
                return rm_val, reg_val, info, size, True
            return reg_val, rm_val, info, size, False

    def _write_alu_result(self, result, dst_is_rm, modrm_info, size, seg_ov):
        """写入 ALU 结果"""
        if modrm_info is None:
            # 立即数形式: 目标固定是 AL/AX/EAX (reg index 0)
            if size == 8:
                self.regs['eax'] = (self.regs['eax'] & 0xFFFFFF00) | (result & 0xFF)
            elif size == 16:
                self.set_reg16(0, result)
            else:
                self.set_reg32(0, result)
        elif dst_is_rm:
            mod, reg, rm, addr = modrm_info
            self._write_modrm_operand(mod, rm, size, result, addr, seg_ov)
        else:
            mod, reg, rm, addr = modrm_info
            if size == 8:
                self.set_reg8(reg, result)
            elif size == 16:
                self.set_reg16(reg, result)
            else:
                self.set_reg32(reg, result)

    def _op_add(self, opcode, op_size, seg_ov):
        dst, src, modrm_info, size, dst_is_rm = self._decode_alu_operands(opcode, op_size, seg_ov)
        mask = (1 << size) - 1
        result = (dst + src) & mask
        self._calc_flags_add(result, dst, src, size)
        self._write_alu_result(result, dst_is_rm, modrm_info, size, seg_ov)

    def _op_adc(self, opcode, op_size, seg_ov):
        dst, src, modrm_info, size, dst_is_rm = self._decode_alu_operands(opcode, op_size, seg_ov)
        mask = (1 << size) - 1
        cf = self.eflags['cf']
        result = (dst + src + cf) & mask
        self._calc_flags_add(result, dst, src + cf, size)
        self._write_alu_result(result, dst_is_rm, modrm_info, size, seg_ov)

    def _op_or(self, opcode, op_size, seg_ov):
        dst, src, modrm_info, size, dst_is_rm = self._decode_alu_operands(opcode, op_size, seg_ov)
        mask = (1 << size) - 1
        result = (dst | src) & mask
        self._calc_flags_logic(result, size)
        self._write_alu_result(result, dst_is_rm, modrm_info, size, seg_ov)

    def _op_sbb(self, opcode, op_size, seg_ov):
        dst, src, modrm_info, size, dst_is_rm = self._decode_alu_operands(opcode, op_size, seg_ov)
        mask = (1 << size) - 1
        cf = self.eflags['cf']
        result = (dst - src - cf) & mask
        self._calc_flags_sub(result, dst, src + cf, size)
        self._write_alu_result(result, dst_is_rm, modrm_info, size, seg_ov)

    def _op_and(self, opcode, op_size, seg_ov):
        dst, src, modrm_info, size, dst_is_rm = self._decode_alu_operands(opcode, op_size, seg_ov)
        mask = (1 << size) - 1
        result = (dst & src) & mask
        self._calc_flags_logic(result, size)
        self._write_alu_result(result, dst_is_rm, modrm_info, size, seg_ov)

    def _op_sub(self, opcode, op_size, seg_ov):
        dst, src, modrm_info, size, dst_is_rm = self._decode_alu_operands(opcode, op_size, seg_ov)
        mask = (1 << size) - 1
        result = (dst - src) & mask
        self._calc_flags_sub(result, dst, src, size)
        self._write_alu_result(result, dst_is_rm, modrm_info, size, seg_ov)

    def _op_xor(self, opcode, op_size, seg_ov):
        dst, src, modrm_info, size, dst_is_rm = self._decode_alu_operands(opcode, op_size, seg_ov)
        mask = (1 << size) - 1
        result = (dst ^ src) & mask
        self._calc_flags_logic(result, size)
        self._write_alu_result(result, dst_is_rm, modrm_info, size, seg_ov)

    def _op_cmp(self, opcode, op_size, seg_ov):
        dst, src, modrm_info, size, dst_is_rm = self._decode_alu_operands(opcode, op_size, seg_ov)
        mask = (1 << size) - 1
        result = (dst - src) & mask
        self._calc_flags_sub(result, dst, src, size)
        # CMP 不写回结果

    def _op_test(self, opcode, op_size, seg_ov):
        size = 8 if opcode == 0x84 else op_size
        mod, reg, rm = self._decode_modrm()
        rm_val, reg_val, addr = self._read_modrm_operand(mod, reg, rm, size, seg_ov)
        result = rm_val & reg_val
        self._calc_flags_logic(result, size)

    # ── MOV ──
    def _op_mov(self, opcode, op_size, seg_ov):
        size = 8 if opcode in (0x88, 0x8A) else op_size
        mod, reg, rm = self._decode_modrm()
        rm_val, reg_val, addr = self._read_modrm_operand(mod, reg, rm, size, seg_ov)

        if opcode in (0x88, 0x89):
            # MOV r/m, reg
            self._write_modrm_operand(mod, rm, size, reg_val, addr, seg_ov)
        else:
            # MOV reg, r/m
            if size == 8:
                self.set_reg8(reg, rm_val)
            elif size == 16:
                self.set_reg16(reg, rm_val)
            else:
                self.set_reg32(reg, rm_val)

    def _op_mov_sreg(self, opcode, seg_ov, to_rm):
        mod, reg, rm = self._decode_modrm()
        if to_rm:
            # MOV r/m16, Sreg
            val = self.get_seg(reg)
            self._write_modrm_operand(mod, rm, 16, val, seg_override=seg_ov)
        else:
            # MOV Sreg, r/m16
            rm_val, _, addr = self._read_modrm_operand(mod, 0, rm, 16, seg_ov)
            self.set_seg(reg, rm_val)

    def _op_mov_al_ax(self, opcode, op_size, seg_ov):
        if op_size == 16:
            addr_lo = self._fetch_word()
        else:
            addr_lo = self._fetch_dword()
        linear = self._linear_addr(seg_ov or self.seg_regs['ds'], addr_lo)

        if opcode == 0xA0:
            self.regs['eax'] = (self.regs['eax'] & 0xFFFFFF00) | self._read_mem8(linear)
        elif opcode == 0xA1:
            if op_size == 16:
                self.set_reg16(0, self._read_mem16(linear))
            else:
                self.set_reg32(0, self._read_mem32(linear))
        elif opcode == 0xA2:
            self._write_mem8(linear, self.regs['eax'] & 0xFF)
        elif opcode == 0xA3:
            if op_size == 16:
                self._write_mem16(linear, self.get_reg16(0))
            else:
                self._write_mem32(linear, self.get_reg32(0))

    def _op_lea(self, op_size, seg_ov):
        mod, reg, rm = self._decode_modrm()
        # LEA: 只计算有效地址, 不访问内存; 地址宽度由地址大小前缀决定
        if mod == 3:
            ea = self.get_reg32(rm)
        else:
            _, ea, _ = self._memory_address(mod, rm, seg_ov)

        if op_size == 16:
            self.set_reg16(reg, ea)
        else:
            self.set_reg32(reg, ea)

    def _op_xchg(self, opcode, op_size, seg_ov):
        size = 8 if opcode == 0x86 else op_size
        mod, reg, rm = self._decode_modrm()
        rm_val, reg_val, addr = self._read_modrm_operand(mod, reg, rm, size, seg_ov)
        if size == 8:
            self.set_reg8(reg, rm_val)
            self._write_modrm_operand(mod, rm, size, reg_val, addr, seg_ov)
        elif size == 16:
            self.set_reg16(reg, rm_val)
            self._write_modrm_operand(mod, rm, size, reg_val, addr, seg_ov)
        else:
            self.set_reg32(reg, rm_val)
            self._write_modrm_operand(mod, rm, size, reg_val, addr, seg_ov)

    # ── 组 1: 立即数 ALU ──
    def _op_group1(self, opcode, op_size, seg_ov):
        size = 8 if opcode in (0x80, 0x82) else op_size
        mod, reg_op, rm = self._decode_modrm()
        rm_val, _, addr = self._read_modrm_operand(mod, reg_op, rm, size, seg_ov)

        if opcode == 0x83:
            imm = self._sign_extend(self._fetch_byte(), 8)
        elif size == 8:
            imm = self._fetch_byte()
        elif op_size == 16:
            imm = self._fetch_word()
        else:
            imm = self._fetch_dword()

        mask = (1 << size) - 1
        rm_val &= mask
        imm &= mask

        if reg_op == 0:   # ADD
            result = (rm_val + imm) & mask
            self._calc_flags_add(result, rm_val, imm, size)
            self._write_modrm_operand(mod, rm, size, result, addr, seg_ov)
        elif reg_op == 1: # OR
            result = (rm_val | imm) & mask
            self._calc_flags_logic(result, size)
            self._write_modrm_operand(mod, rm, size, result, addr, seg_ov)
        elif reg_op == 2: # ADC
            cf = self.eflags['cf']
            result = (rm_val + imm + cf) & mask
            self._calc_flags_add(result, rm_val, imm + cf, size)
            self._write_modrm_operand(mod, rm, size, result, addr, seg_ov)
        elif reg_op == 3: # SBB
            cf = self.eflags['cf']
            result = (rm_val - imm - cf) & mask
            self._calc_flags_sub(result, rm_val, imm + cf, size)
            self._write_modrm_operand(mod, rm, size, result, addr, seg_ov)
        elif reg_op == 4: # AND
            result = (rm_val & imm) & mask
            self._calc_flags_logic(result, size)
            self._write_modrm_operand(mod, rm, size, result, addr, seg_ov)
        elif reg_op == 5: # SUB
            result = (rm_val - imm) & mask
            self._calc_flags_sub(result, rm_val, imm, size)
            self._write_modrm_operand(mod, rm, size, result, addr, seg_ov)
        elif reg_op == 6: # XOR
            result = (rm_val ^ imm) & mask
            self._calc_flags_logic(result, size)
            self._write_modrm_operand(mod, rm, size, result, addr, seg_ov)
        elif reg_op == 7: # CMP
            result = (rm_val - imm) & mask
            self._calc_flags_sub(result, rm_val, imm, size)

    # ── 组 2: 移位/循环 ──
    def _op_group2(self, opcode, op_size, seg_ov):
        size = 8 if opcode in (0xC0, 0xD0, 0xD2) else op_size
        mod, reg_op, rm = self._decode_modrm()
        rm_val, _, addr = self._read_modrm_operand(mod, reg_op, rm, size, seg_ov)

        if opcode in (0xC0, 0xC1):
            count = self._fetch_byte() & 0x1F
        elif opcode in (0xD0, 0xD1):
            count = 1
        else:
            count = self.regs['ecx'] & 0x1F

        if count == 0:
            return

        mask = (1 << size) - 1
        sign_bit = 1 << (size - 1)
        rm_val &= mask
        result = rm_val

        for _ in range(count):
            if reg_op == 0:   # ROL
                high = (result >> (size - 1)) & 1
                result = ((result << 1) | high) & mask
                self.eflags['cf'] = high
                if count == 1:
                    self.eflags['of'] = high ^ ((result >> (size - 1)) & 1)
            elif reg_op == 1: # ROR
                low = result & 1
                result = ((result >> 1) | (low << (size - 1))) & mask
                self.eflags['cf'] = low
                if count == 1:
                    self.eflags['of'] = ((result >> (size - 1)) ^ (result >> (size - 2))) & 1
            elif reg_op == 2: # RCL
                old_cf = self.eflags['cf']
                self.eflags['cf'] = (result >> (size - 1)) & 1
                result = ((result << 1) | old_cf) & mask
                if count == 1:
                    self.eflags['of'] = self.eflags['cf'] ^ ((result >> (size - 1)) & 1)
            elif reg_op == 3: # RCR
                old_cf = self.eflags['cf']
                self.eflags['cf'] = result & 1
                result = ((result >> 1) | (old_cf << (size - 1))) & mask
                if count == 1:
                    self.eflags['of'] = ((result >> (size - 1)) ^ old_cf) & 1
            elif reg_op == 4: # SHL/SAL
                self.eflags['cf'] = (result >> (size - 1)) & 1
                result = (result << 1) & mask
                if count == 1:
                    self.eflags['of'] = (result >> (size - 1)) & 1 ^ self.eflags['cf']
            elif reg_op == 5: # SHR
                self.eflags['cf'] = result & 1
                result = (result >> 1) & mask
                if count == 1:
                    self.eflags['of'] = (result >> (size - 1)) & 1
            elif reg_op == 6: # SAL (same as SHL)
                self.eflags['cf'] = (result >> (size - 1)) & 1
                result = (result << 1) & mask
                if count == 1:
                    self.eflags['of'] = (result >> (size - 1)) & 1 ^ self.eflags['cf']
            elif reg_op == 7: # SAR
                self.eflags['cf'] = result & 1
                sign = result & sign_bit
                result = ((result >> 1) | sign) & mask

        self._calc_flags_shift(result, size)
        self._write_modrm_operand(mod, rm, size, result, addr, seg_ov)

    # ── 组 3: TEST/NOT/NEG/MUL/IMUL/DIV/IDIV ──
    def _op_group3(self, opcode, op_size, seg_ov):
        size = 8 if opcode == 0xF6 else op_size
        mod, reg_op, rm = self._decode_modrm()
        rm_val, _, addr = self._read_modrm_operand(mod, reg_op, rm, size, seg_ov)
        mask = (1 << size) - 1
        rm_val &= mask

        if reg_op in (0, 1):  # TEST (/1 为 undocumented 别名)
            imm = self._fetch_byte() if size == 8 else (self._fetch_word() if op_size == 16 else self._fetch_dword())
            result = rm_val & (imm & mask)
            self._calc_flags_logic(result, size)

        elif reg_op == 2:  # NOT
            result = (~rm_val) & mask
            self._write_modrm_operand(mod, rm, size, result, addr, seg_ov)

        elif reg_op == 3:  # NEG
            result = (0 - rm_val) & mask
            self._calc_flags_sub(result, 0, rm_val, size)
            self._write_modrm_operand(mod, rm, size, result, addr, seg_ov)

        elif reg_op == 4:  # MUL (无符号乘法)
            if size == 8:
                al = self.regs['eax'] & 0xFF
                result = al * rm_val
                self.regs['eax'] = (self.regs['eax'] & 0xFFFF0000) | (result & 0xFFFF)
                self.eflags['cf'] = 1 if result > 0xFF else 0
                self.eflags['of'] = self.eflags['cf']
            elif size == 16:
                ax = self.get_reg16(0)
                result = ax * rm_val
                self.set_reg16(0, result & 0xFFFF)
                self.set_reg16(2, (result >> 16) & 0xFFFF)
                self.eflags['cf'] = 1 if (result >> 16) else 0
                self.eflags['of'] = self.eflags['cf']
            else:
                eax = self.regs['eax']
                result = eax * rm_val
                self.regs['eax'] = result & 0xFFFFFFFF
                self.regs['edx'] = (result >> 32) & 0xFFFFFFFF
                self.eflags['cf'] = 1 if (result >> 32) else 0
                self.eflags['of'] = self.eflags['cf']
            self.eflags['zf'] = 1 if result == 0 else 0

        elif reg_op == 5:  # IMUL (有符号乘法)
            if size == 8:
                a = self._sign_extend(self.regs['eax'] & 0xFF, 8)
                b = self._sign_extend(rm_val, 8)
                result = a * b
                self.regs['eax'] = (self.regs['eax'] & 0xFFFF0000) | (result & 0xFFFF)
                self.eflags['cf'] = 1 if result != (result & 0xFF) else 0
            elif size == 16:
                a = self._sign_extend(self.get_reg16(0), 16)
                b = self._sign_extend(rm_val, 16)
                result = a * b
                self.set_reg16(0, result & 0xFFFF)
                self.set_reg16(2, (result >> 16) & 0xFFFF)
                self.eflags['cf'] = 1 if result != self._sign_extend(result & 0xFFFF, 16) else 0
            else:
                a = self._sign_extend(self.regs['eax'], 32)
                b = self._sign_extend(rm_val, 32)
                result = a * b
                self.regs['eax'] = result & 0xFFFFFFFF
                self.regs['edx'] = (result >> 32) & 0xFFFFFFFF
                self.eflags['cf'] = 1 if result != self._sign_extend(result & 0xFFFFFFFF, 32) else 0
            self.eflags['of'] = self.eflags['cf']

        elif reg_op == 6:  # DIV
            if size == 8:
                dividend = self.regs['eax'] & 0xFFFF
                divisor = rm_val
                if divisor == 0:
                    self._do_interrupt(0)
                    return
                quotient = dividend // divisor
                remainder = dividend % divisor
                self.regs['eax'] = (self.regs['eax'] & 0xFFFF0000) | ((remainder & 0xFF) << 8) | (quotient & 0xFF)
            elif size == 16:
                dividend = ((self.get_reg16(2) << 16) | self.get_reg16(0)) & 0xFFFFFFFF
                divisor = rm_val
                if divisor == 0:
                    self._do_interrupt(0)
                    return
                quotient = dividend // divisor
                remainder = dividend % divisor
                self.set_reg16(0, quotient & 0xFFFF)
                self.set_reg16(2, remainder & 0xFFFF)
            else:
                dividend = ((self.regs['edx'] << 32) | self.regs['eax']) & 0xFFFFFFFFFFFFFFFF
                divisor = rm_val
                if divisor == 0:
                    self._do_interrupt(0)
                    return
                quotient = dividend // divisor
                remainder = dividend % divisor
                self.regs['eax'] = quotient & 0xFFFFFFFF
                self.regs['edx'] = remainder & 0xFFFFFFFF

        elif reg_op == 7:  # IDIV
            if size == 8:
                dividend = self._sign_extend(self.regs['eax'] & 0xFFFF, 16)
                divisor = self._sign_extend(rm_val, 8)
                if divisor == 0:
                    self._do_interrupt(0)
                    return
                quotient, remainder = self._trunc_div(dividend, divisor)
                if not (-128 <= quotient <= 127):
                    self._do_interrupt(0)
                    return
                self.regs['eax'] = (self.regs['eax'] & 0xFFFF0000) | ((remainder & 0xFF) << 8) | (quotient & 0xFF)
            elif size == 16:
                dividend_raw = ((self.get_reg16(2) << 16) | self.get_reg16(0)) & 0xFFFFFFFF
                dividend = self._sign_extend(dividend_raw, 32)
                divisor = self._sign_extend(rm_val, 16)
                if divisor == 0:
                    self._do_interrupt(0)
                    return
                quotient, remainder = self._trunc_div(dividend, divisor)
                if not (-32768 <= quotient <= 32767):
                    self._do_interrupt(0)
                    return
                self.set_reg16(0, quotient & 0xFFFF)
                self.set_reg16(2, remainder & 0xFFFF)
            else:
                dividend_raw = ((self.regs['edx'] << 32) | self.regs['eax']) & 0xFFFFFFFFFFFFFFFF
                dividend = self._sign_extend(dividend_raw, 64)
                divisor = self._sign_extend(rm_val, 32)
                if divisor == 0:
                    self._do_interrupt(0)
                    return
                quotient, remainder = self._trunc_div(dividend, divisor)
                self.regs['eax'] = quotient & 0xFFFFFFFF
                self.regs['edx'] = remainder & 0xFFFFFFFF
                if not (-2147483648 <= quotient <= 2147483647):
                    self._do_interrupt(0)
                    return

        else:
            self._trap_unknown((opcode, 0xE0 | reg_op), f"组3 /{reg_op}")

    @staticmethod
    def _trunc_div(a, b):
        """向零取整的有符号除法 (x86 IDIV 语义)"""
        q = abs(a) // abs(b)
        if (a < 0) != (b < 0):
            q = -q
        return q, a - q * b

    # ── 组 4: INC/DEC 8位 ──
    def _op_group4(self, seg_ov):
        mod, reg_op, rm = self._decode_modrm()
        rm_val, _, addr = self._read_modrm_operand(mod, reg_op, rm, 8, seg_ov)
        mask = 0xFF
        if reg_op == 0:  # INC
            result = (rm_val + 1) & mask
            self._calc_flags_incdec(result, rm_val, 1, 8)
        elif reg_op == 1:  # DEC
            result = (rm_val - 1) & mask
            self._calc_flags_incdec(result, rm_val, -1, 8)
        else:
            return
        self._write_modrm_operand(mod, rm, 8, result, addr, seg_ov)

    # ── 组 5: INC/DEC/CALL/JMP/PUSH ──
    def _op_group5(self, op_size, seg_ov):
        mod, reg_op, rm = self._decode_modrm()
        # FF /3 (call far) 与 FF /5 (jmp far) 的内存形式默认段是 CS
        force_cs = reg_op in (3, 5)
        rm_val, _, addr = self._read_modrm_operand(mod, reg_op, rm, op_size, seg_ov, force_cs)
        mask = (1 << op_size) - 1

        if reg_op in (3, 5) and addr is None:
            self._trap_unknown((0xFF, 0xE0 | reg_op), '寄存器形式的远调用/远转移非法')
            return

        if reg_op == 0:  # INC
            result = (rm_val + 1) & mask
            self._calc_flags_incdec(result, rm_val, 1, op_size)
            self._write_modrm_operand(mod, rm, op_size, result, addr, seg_ov)
        elif reg_op == 1:  # DEC
            result = (rm_val - 1) & mask
            self._calc_flags_incdec(result, rm_val, -1, op_size)
            self._write_modrm_operand(mod, rm, op_size, result, addr, seg_ov)
        elif reg_op == 2:  # CALL near
            if op_size == 16:
                self._push16(self.eip & 0xFFFF)
            else:
                self._push32(self.eip & 0xFFFFFFFF)
            self.eip = rm_val & mask
        elif reg_op == 3:  # CALL far
            # addr 处有 offset, 后面是 segment
            if op_size == 16:
                new_offset = self._read_mem16(addr)
                new_segment = self._read_mem16(addr + 2)
                self._push16(self.seg_regs['cs'])
                self._push16(self.eip & 0xFFFF)
            else:
                new_offset = self._read_mem32(addr)
                new_segment = self._read_mem16(addr + 4)
                self._push32(self.seg_regs['cs'])
                self._push32(self.eip & 0xFFFFFFFF)
            self.seg_regs['cs'] = new_segment
            self.eip = new_offset
        elif reg_op == 4:  # JMP near
            self.eip = rm_val & mask
        elif reg_op == 5:  # JMP far
            if op_size == 16:
                new_offset = self._read_mem16(addr)
                new_segment = self._read_mem16(addr + 2)
            else:
                new_offset = self._read_mem32(addr)
                new_segment = self._read_mem16(addr + 4)
            self.seg_regs['cs'] = new_segment
            self.eip = new_offset
        elif reg_op == 6:  # PUSH
            if op_size == 16:
                self._push16(rm_val & 0xFFFF)
            else:
                self._push32(rm_val & 0xFFFFFFFF)

    # ── 字符串操作 ──
    def _op_movs(self, opcode, op_size, rep):
        size = 1 if opcode == 0xA4 else (2 if op_size == 16 else 4)
        def do_one():
            src_addr = self._linear_addr(self.seg_regs['ds'], self.regs['esi'] & 0xFFFF)
            dst_addr = self._linear_addr(self.seg_regs['es'], self.regs['edi'] & 0xFFFF)
            if size == 1:
                self._write_mem8(dst_addr, self._read_mem8(src_addr))
            elif size == 2:
                self._write_mem16(dst_addr, self._read_mem16(src_addr))
            else:
                self._write_mem32(dst_addr, self._read_mem32(src_addr))
            delta = size if not self.eflags['df'] else -size
            self.regs['esi'] = (self.regs['esi'] + delta) & (0xFFFF if op_size == 16 else 0xFFFFFFFF)
            self.regs['edi'] = (self.regs['edi'] + delta) & (0xFFFF if op_size == 16 else 0xFFFFFFFF)

        if rep == 0xF3:
            count = self.get_reg16(1) if op_size == 16 else self.regs['ecx']
            for _ in range(count):
                do_one()
            if op_size == 16:
                self.set_reg16(1, 0)
            else:
                self.regs['ecx'] = 0
        else:
            do_one()

    def _op_stos(self, opcode, op_size, rep):
        size = 1 if opcode == 0xAA else (2 if op_size == 16 else 4)
        def do_one():
            dst_addr = self._linear_addr(self.seg_regs['es'], self.regs['edi'] & 0xFFFF)
            if size == 1:
                self._write_mem8(dst_addr, self.regs['eax'] & 0xFF)
            elif size == 2:
                self._write_mem16(dst_addr, self.get_reg16(0))
            else:
                self._write_mem32(dst_addr, self.get_reg32(0))
            delta = size if not self.eflags['df'] else -size
            self.regs['edi'] = (self.regs['edi'] + delta) & (0xFFFF if op_size == 16 else 0xFFFFFFFF)

        if rep:
            count = self.get_reg16(1) if op_size == 16 else self.regs['ecx']
            for _ in range(count):
                do_one()
            if op_size == 16:
                self.set_reg16(1, 0)
            else:
                self.regs['ecx'] = 0
        else:
            do_one()

    def _op_lods(self, opcode, op_size, rep):
        size = 1 if opcode == 0xAC else (2 if op_size == 16 else 4)
        def do_one():
            src_addr = self._linear_addr(self.seg_regs['ds'], self.regs['esi'] & 0xFFFF)
            if size == 1:
                self.regs['eax'] = (self.regs['eax'] & 0xFFFFFF00) | self._read_mem8(src_addr)
            elif size == 2:
                self.set_reg16(0, self._read_mem16(src_addr))
            else:
                self.set_reg32(0, self._read_mem32(src_addr))
            delta = size if not self.eflags['df'] else -size
            self.regs['esi'] = (self.regs['esi'] + delta) & (0xFFFF if op_size == 16 else 0xFFFFFFFF)

        if rep == 0xF3:
            count = self.get_reg16(1) if op_size == 16 else self.regs['ecx']
            for _ in range(count):
                do_one()
            if op_size == 16:
                self.set_reg16(1, 0)
            else:
                self.regs['ecx'] = 0
        else:
            do_one()

    def _op_cmps(self, opcode, op_size, rep):
        size = 1 if opcode == 0xA6 else (2 if op_size == 16 else 4)
        def do_one():
            src_addr = self._linear_addr(self.seg_regs['ds'], self.regs['esi'] & 0xFFFF)
            dst_addr = self._linear_addr(self.seg_regs['es'], self.regs['edi'] & 0xFFFF)
            if size == 1:
                a, b = self._read_mem8(src_addr), self._read_mem8(dst_addr)
                self._calc_flags_sub((a - b) & 0xFF, a, b, 8)
            elif size == 2:
                a, b = self._read_mem16(src_addr), self._read_mem16(dst_addr)
                self._calc_flags_sub((a - b) & 0xFFFF, a, b, 16)
            else:
                a, b = self._read_mem32(src_addr), self._read_mem32(dst_addr)
                self._calc_flags_sub((a - b) & 0xFFFFFFFF, a, b, 32)
            delta = size if not self.eflags['df'] else -size
            self.regs['esi'] = (self.regs['esi'] + delta) & (0xFFFF if op_size == 16 else 0xFFFFFFFF)
            self.regs['edi'] = (self.regs['edi'] + delta) & (0xFFFF if op_size == 16 else 0xFFFFFFFF)
            return self.eflags['zf']

        if rep:
            count = self.get_reg16(1) if op_size == 16 else self.regs['ecx']
            for _ in range(count):
                zf = do_one()
                if rep == 0xF3 and not zf:
                    break  # REPE: stop if not equal
                if rep == 0xF2 and zf:
                    break  # REPNE: stop if equal
            remaining = count - (_ + 1)
            if op_size == 16:
                self.set_reg16(1, remaining)
            else:
                self.regs['ecx'] = remaining
        else:
            do_one()

    def _op_scas(self, opcode, op_size, rep):
        size = 1 if opcode == 0xAE else (2 if op_size == 16 else 4)
        def do_one():
            dst_addr = self._linear_addr(self.seg_regs['es'], self.regs['edi'] & 0xFFFF)
            if size == 1:
                a = self.regs['eax'] & 0xFF
                b = self._read_mem8(dst_addr)
                self._calc_flags_sub((a - b) & 0xFF, a, b, 8)
            elif size == 2:
                a = self.get_reg16(0)
                b = self._read_mem16(dst_addr)
                self._calc_flags_sub((a - b) & 0xFFFF, a, b, 16)
            else:
                a = self.get_reg32(0)
                b = self._read_mem32(dst_addr)
                self._calc_flags_sub((a - b) & 0xFFFFFFFF, a, b, 32)
            delta = size if not self.eflags['df'] else -size
            self.regs['edi'] = (self.regs['edi'] + delta) & (0xFFFF if op_size == 16 else 0xFFFFFFFF)
            return self.eflags['zf']

        if rep:
            count = self.get_reg16(1) if op_size == 16 else self.regs['ecx']
            for i in range(count):
                zf = do_one()
                if rep == 0xF3 and not zf:
                    remaining = count - i - 1
                    if op_size == 16:
                        self.set_reg16(1, remaining)
                    else:
                        self.regs['ecx'] = remaining
                    return
                if rep == 0xF2 and zf:
                    remaining = count - i - 1
                    if op_size == 16:
                        self.set_reg16(1, remaining)
                    else:
                        self.regs['ecx'] = remaining
                    return
            if op_size == 16:
                self.set_reg16(1, 0)
            else:
                self.regs['ecx'] = 0
        else:
            do_one()

    # ── 条件跳转 ──
    def _check_condition(self, cond):
        """检查条件码"""
        if cond == 0x0: return self.eflags['of'] == 1           # JO
        if cond == 0x1: return self.eflags['of'] == 0           # JNO
        if cond == 0x2: return self.eflags['cf'] == 1           # JB/JC
        if cond == 0x3: return self.eflags['cf'] == 0           # JNB/JNC
        if cond == 0x4: return self.eflags['zf'] == 1           # JZ/JE
        if cond == 0x5: return self.eflags['zf'] == 0           # JNZ/JNE
        if cond == 0x6: return self.eflags['cf'] == 1 or self.eflags['zf'] == 1  # JBE
        if cond == 0x7: return self.eflags['cf'] == 0 and self.eflags['zf'] == 0 # JA
        if cond == 0x8: return self.eflags['sf'] == 1           # JS
        if cond == 0x9: return self.eflags['sf'] == 0           # JNS
        if cond == 0xA: return self.eflags['pf'] == 1           # JP/JPE
        if cond == 0xB: return self.eflags['pf'] == 0           # JNP/JPO
        if cond == 0xC: return self.eflags['sf'] != self.eflags['of']  # JL
        if cond == 0xD: return self.eflags['sf'] == self.eflags['of']  # JGE
        if cond == 0xE:  # JLE
            return self.eflags['zf'] == 1 or (self.eflags['sf'] != self.eflags['of'])
        if cond == 0xF:  # JG
            return self.eflags['zf'] == 0 and (self.eflags['sf'] == self.eflags['of'])
        return False

    # ── 扩展指令 (0F xx) ──
    def _op_movzx(self, next_byte, op_size, seg_ov):
        mod, reg, rm = self._decode_modrm()
        if next_byte == 0xB6:  # MOVZX r16/r32, r/m8
            rm_val, _, addr = self._read_modrm_operand(mod, reg, rm, 8, seg_ov)
            if op_size == 16:
                self.set_reg16(reg, rm_val & 0xFF)
            else:
                self.set_reg32(reg, rm_val & 0xFF)
        else:  # 0xB7: MOVZX r16/r32, r/m16
            rm_val, _, addr = self._read_modrm_operand(mod, reg, rm, 16, seg_ov)
            if op_size == 16:
                self.set_reg16(reg, rm_val & 0xFFFF)
            else:
                self.set_reg32(reg, rm_val & 0xFFFF)

    def _op_movsx(self, next_byte, op_size, seg_ov):
        mod, reg, rm = self._decode_modrm()
        if next_byte == 0xBE:  # MOVSX r16/r32, r/m8
            rm_val, _, addr = self._read_modrm_operand(mod, reg, rm, 8, seg_ov)
            extended = self._sign_extend(rm_val, 8)
            if op_size == 16:
                self.set_reg16(reg, extended & 0xFFFF)
            else:
                self.set_reg32(reg, extended & 0xFFFFFFFF)
        else:  # 0xBF: MOVSX r16/r32, r/m16
            rm_val, _, addr = self._read_modrm_operand(mod, reg, rm, 16, seg_ov)
            extended = self._sign_extend(rm_val, 16)
            if op_size == 16:
                self.set_reg16(reg, extended)
            else:
                self.set_reg32(reg, extended & 0xFFFFFFFF)

    def _op_imul_reg(self, op_size, seg_ov):
        """0F AF: IMUL reg, r/m (有符号, 双操作数, 无立即数)"""
        mod, reg, rm = self._decode_modrm()
        rm_val, _, _ = self._read_modrm_operand(mod, reg, rm, op_size, seg_ov)
        mask = (1 << op_size) - 1
        a = self._sign_extend(self.get_reg32(reg) & mask, op_size)
        b = self._sign_extend(rm_val & mask, op_size)
        result = a * b
        if op_size == 16:
            self.set_reg16(reg, result & 0xFFFF)
        else:
            self.set_reg32(reg, result & 0xFFFFFFFF)
        # 高位被丢弃 => CF/OF 置位 (80386 语义)
        truncated = (result < (1 << (op_size - 1))) and (result >= -(1 << (op_size - 1)))
        self.eflags['cf'] = 0 if truncated else 1
        self.eflags['of'] = self.eflags['cf']

    def _op_bt_group(self, op_size, seg_ov):
        mod, reg_op, rm = self._decode_modrm()
        rm_val, _, addr = self._read_modrm_operand(mod, reg_op, rm, op_size, seg_ov)
        imm = self._fetch_byte()
        bit_pos = imm & (8 * op_size - 1)
        bit = (rm_val >> bit_pos) & 1

        if reg_op == 4:    # BT
            self.eflags['cf'] = bit
        elif reg_op == 5:  # BTS
            self.eflags['cf'] = bit
            rm_val |= (1 << bit_pos)
            self._write_modrm_operand(mod, rm, op_size, rm_val, addr, seg_ov)
        elif reg_op == 6:  # BTR
            self.eflags['cf'] = bit
            rm_val &= ~(1 << bit_pos)
            self._write_modrm_operand(mod, rm, op_size, rm_val, addr, seg_ov)
        elif reg_op == 7:  # BTC
            self.eflags['cf'] = bit
            rm_val ^= (1 << bit_pos)
            self._write_modrm_operand(mod, rm, op_size, rm_val, addr, seg_ov)

    def _op_bt(self, op_size, seg_ov):
        mod, reg, rm = self._decode_modrm()
        rm_val, reg_val, addr = self._read_modrm_operand(mod, reg, rm, op_size, seg_ov)
        bit_pos = reg_val & (8 * op_size - 1)
        self.eflags['cf'] = (rm_val >> bit_pos) & 1

    def _op_bsf(self, op_size, seg_ov):
        mod, reg, rm = self._decode_modrm()
        rm_val, _, _ = self._read_modrm_operand(mod, reg, rm, op_size, seg_ov)
        mask = (1 << op_size) - 1
        rm_val &= mask
        if rm_val == 0:
            self.eflags['zf'] = 1
        else:
            self.eflags['zf'] = 0
            pos = 0
            while not (rm_val & (1 << pos)):
                pos += 1
            if op_size == 16:
                self.set_reg16(reg, pos)
            else:
                self.set_reg32(reg, pos)

    def _op_bsr(self, op_size, seg_ov):
        mod, reg, rm = self._decode_modrm()
        rm_val, _, _ = self._read_modrm_operand(mod, reg, rm, op_size, seg_ov)
        mask = (1 << op_size) - 1
        rm_val &= mask
        if rm_val == 0:
            self.eflags['zf'] = 1
        else:
            self.eflags['zf'] = 0
            pos = op_size - 1
            while not (rm_val & (1 << pos)):
                pos -= 1
            if op_size == 16:
                self.set_reg16(reg, pos)
            else:
                self.set_reg32(reg, pos)

    def _op_cpuid(self):
        """CPUID 指令"""
        eax_in = self.regs['eax']
        if eax_in == 0:
            self.regs['eax'] = 1  # 最大支持功能号
            self.regs['ebx'] = 0x756E6547  # "Genu"
            self.regs['edx'] = 0x49656E69  # "ineI"
            self.regs['ecx'] = 0x6C65746E  # "ntel"
        elif eax_in == 1:
            self.regs['eax'] = 0x00000480  # 模拟 i486
            self.regs['ebx'] = 0
            self.regs['ecx'] = 0
            self.regs['edx'] = 0x008001FF  # 基本特性
        else:
            self.regs['eax'] = 0
            self.regs['ebx'] = 0
            self.regs['ecx'] = 0
            self.regs['edx'] = 0

    def _op_lxds(self, op_size, seg_ov, seg_name):
        mod, reg, rm = self._decode_modrm()
        rm_val, _, addr = self._read_modrm_operand(mod, reg, rm, op_size, seg_ov)
        if op_size == 16:
            self.set_reg16(reg, rm_val)
            self.seg_regs[seg_name] = self._read_mem16(addr + 2)
        else:
            self.set_reg32(reg, rm_val)
            self.seg_regs[seg_name] = self._read_mem16(addr + 4)

    # ════════════════════════════════════════════════
    #                  调试接口
    # ════════════════════════════════════════════════

    def dump_state(self):
        """打印 CPU 状态"""
        print("═══ CPU 状态 ═══")
        print(f"  EIP = 0x{self.eip:08X}   EFLAGS = 0x{self.get_flags_register():08X}")
        print(f"  EAX = 0x{self.regs['eax']:08X}   EBX = 0x{self.regs['ebx']:08X}")
        print(f"  ECX = 0x{self.regs['ecx']:08X}   EDX = 0x{self.regs['edx']:08X}")
        print(f"  ESI = 0x{self.regs['esi']:08X}   EDI = 0x{self.regs['edi']:08X}")
        print(f"  EBP = 0x{self.regs['ebp']:08X}   ESP = 0x{self.regs['esp']:08X}")
        print(f"  CS=0x{self.seg_regs['cs']:04X} DS=0x{self.seg_regs['ds']:04X} "
              f"ES=0x{self.seg_regs['es']:04X} SS=0x{self.seg_regs['ss']:04X} "
              f"FS=0x{self.seg_regs['fs']:04X} GS=0x{self.seg_regs['gs']:04X}")
        flags_str = ""
        for name in ['cf', 'pf', 'af', 'zf', 'sf', 'tf', 'if', 'df', 'of']:
            flags_str += f"{name}={self.eflags[name]} "
        print(f"  标志: {flags_str}")
        print(f"  指令计数: {self.instruction_count:,}")
        print(f"  状态: {'已停止' if self.halted else '运行中'}")

    def disassemble_at(self, addr, count=10):
        """简单反汇编 (调试用)"""
        saved_eip = self.eip
        saved_cs = self.seg_regs['cs']
        self.seg_regs['cs'] = (addr >> 4) & 0xFFFF
        self.eip = addr & 0xFFFF

        for i in range(count):
            instr_addr = self._linear_addr(self.seg_regs['cs'], self.eip)
            opcode = self._fetch_byte()
            print(f"  0x{instr_addr:08X}: 0x{opcode:02X}")

        self.eip = saved_eip
        self.seg_regs['cs'] = saved_cs

    # ════════════════════════════════════════════════
    #              模式切换
    # ════════════════════════════════════════════════

    def switch_to_protected_mode(self):
        """切换到 32 位保护模式"""
        self.mode = 'protected'
        self.default_op_size = 32
        # 设置 CR0 的 PE 位
        self.cr[0] |= 0x1
        print(f"[CPU] 切换到保护模式 (32-bit)")

    def switch_to_real_mode(self):
        """切换到 16 位实模式"""
        self.mode = 'real'
        self.default_op_size = 16
        self.cr[0] &= ~0x1
        self.paging_enabled = False
        print(f"[CPU] 切换到实模式 (16-bit)")

    def switch_to_long_mode(self):
        """切换到 64 位长模式"""
        if self.mode != 'protected':
            print("[CPU] 错误: 必须先进入保护模式")
            return False
        self.mode = 'long'
        self.default_op_size = 32  # 64位模式下默认仍是32位, REX.W 切换到64
        self.cr[4] |= 0x20  # PAE
        self.cr[0] |= 0x80000000  # PG
        self.paging_enabled = True
        print(f"[CPU] 切换到长模式 (64-bit)")

    def get_effective_op_size(self, prefix_66=False):
        """获取有效操作数大小"""
        if self.mode == 'long':
            return 64 if prefix_66 else 32  # 简化: REX.W 处理
        base = self.default_op_size
        if prefix_66:
            return 32 if base == 16 else 16
        return base

    # ════════════════════════════════════════════════
    #           64 位寄存器访问
    # ════════════════════════════════════════════════

    def get_reg64(self, idx):
        """获取 64 位寄存器"""
        names = ['rax', 'rcx', 'rdx', 'rbx', 'rsp', 'rbp', 'rsi', 'rdi']
        if idx < 8:
            return self.regs64[names[idx]]
        elif idx < 16:
            return self.regs64[f'r{idx}']
        return 0

    def set_reg64(self, idx, value):
        """设置 64 位寄存器"""
        names = ['rax', 'rcx', 'rdx', 'rbx', 'rsp', 'rbp', 'rsi', 'rdi']
        value = value & 0xFFFFFFFFFFFFFFFF
        if idx < 8:
            self.regs64[names[idx]] = value
            # 同步到 32 位寄存器
            self.regs[names[idx]] = value & 0xFFFFFFFF
        elif idx < 16:
            self.regs64[f'r{idx}'] = value

    def sync_regs_64_to_32(self):
        """将 64 位寄存器同步到 32 位视图"""
        for name in ['eax', 'ecx', 'edx', 'ebx', 'esp', 'ebp', 'esi', 'edi']:
            r64_name = 'r' + name[1:]  # eax -> rax, etc.
            if r64_name in self.regs64:
                self.regs[name] = self.regs64[r64_name] & 0xFFFFFFFF

    def sync_regs_32_to_64(self):
        """将 32 位寄存器同步到 64 位视图"""
        for name in ['eax', 'ecx', 'edx', 'ebx', 'esp', 'ebp', 'esi', 'edi']:
            r64_name = 'r' + name[1:]
            if r64_name in self.regs64:
                # 32位写操作在64位模式下清零高32位
                self.regs64[r64_name] = self.regs[name] & 0xFFFFFFFF
