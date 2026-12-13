"""
生成可引导的 FAT12 软盘镜像 (1.44 MB)
========================================
创建一个标准的 MS-DOS 格式软盘镜像, 包含:
  - FAT12 引导扇区
  - 两个 FAT 表
  - 根目录
  - 数据区
  - 一个简单的 "内核" 程序 (IO.SYS 替代)

用法:
  python tools/make_dos_floppy.py                    # 生成默认测试软盘
  python tools/make_dos_floppy.py --output dos.img   # 指定输出文件
"""

import struct
import os
import sys


def make_fat12_boot_sector():
    """
    创建 FAT12 引导扇区 (512 字节)
    使用精确的汇编偏移, 字符串放在引导扇区末尾
    """
    boot = bytearray(512)

    # ── JMP 引导代码 ──
    boot[0] = 0xEB        # JMP SHORT
    boot[1] = 0x3C        # 跳转到 0x3E (跳过 BPB)
    boot[2] = 0x90        # NOP

    # ── OEM 名称 ──
    boot[3:11] = b'MSDOS5.0'

    # ── BIOS 参数块 (BPB) ──
    struct.pack_into('<H', boot, 11, 512)    # 每扇区字节数
    boot[13] = 1                              # 每簇扇区数
    struct.pack_into('<H', boot, 14, 1)       # 保留扇区数
    boot[16] = 2                              # FAT 表数量
    struct.pack_into('<H', boot, 17, 224)     # 根目录项数
    struct.pack_into('<H', boot, 19, 2880)    # 总扇区数
    boot[21] = 0xF0                           # 介质描述符
    struct.pack_into('<H', boot, 22, 9)       # 每 FAT 扇区数
    struct.pack_into('<H', boot, 24, 18)      # 每磁道扇区数
    struct.pack_into('<H', boot, 26, 2)       # 磁头数
    struct.pack_into('<I', boot, 28, 0)       # 隐藏扇区数
    struct.pack_into('<I', boot, 32, 0)       # 大扇区总数

    # ── 扩展引导记录 ──
    boot[36] = 0x00
    boot[37] = 0x00
    boot[38] = 0x29
    struct.pack_into('<I', boot, 39, 0x12345678)
    boot[43:54] = b'NO NAME    '
    boot[54:62] = b'FAT12   '

    # ── 引导代码 (从偏移 62 开始) ──
    # 策略: 先写代码, 再写字符串, 避免代码写入覆盖字符串
    p = 62  # 当前写入位置

    # 预留字符串位置 (稍后写入)
    STR1_OFF = 0x180
    STR2_OFF = 0x1A8
    STR3_OFF = 0x1C4
    STR1 = 0x7C00 + STR1_OFF  # 0x7D80
    STR2 = 0x7C00 + STR2_OFF  # 0x7DA8
    STR3 = 0x7C00 + STR3_OFF  # 0x7DC4

    # 现在写代码 (从偏移 62 开始, 即 0x7C00+62=0x7C3E)
    p = 62  # 当前写入位置

    # --- 设置段寄存器 ---
    # FA              CLI
    # 31 C0           XOR AX, AX
    # 8E D0           MOV SS, AX
    # BC 00 7C        MOV SP, 0x7C00
    # FB              STI
    # 8E D8           MOV DS, AX
    # 8E C0           MOV ES, AX
    boot[p:p+13] = bytes([
        0xFA,
        0x31, 0xC0,
        0x8E, 0xD0,
        0xBC, 0x00, 0x7C,
        0xFB,
        0x8E, 0xD8,
        0x8E, 0xC0,
    ])
    p += 13

    # --- 清屏 INT 10h AH=06h ---
    # B4 06           MOV AH, 06h
    # B0 00           MOV AL, 00h
    # B9 00 00        MOV CX, 0000h
    # BA 18 4F        MOV DX, 184Fh
    # BB 07 00        MOV BX, 0007h
    # CD 10           INT 10h
    boot[p:p+15] = bytes([
        0xB4, 0x06,
        0xB0, 0x00,
        0xB9, 0x00, 0x00,
        0xBA, 0x18, 0x4F,
        0xBB, 0x07, 0x00,
        0xCD, 0x10,
    ])
    p += 15

    # --- 设置光标 (0,0) INT 10h AH=02h ---
    # B4 02           MOV AH, 02h
    # BA 00 00        MOV DX, 0000h
    # BB 00 00        MOV BX, 0000h
    # CD 10           INT 10h
    boot[p:p+10] = bytes([
        0xB4, 0x02,
        0xBA, 0x00, 0x00,
        0xBB, 0x00, 0x00,
        0xCD, 0x10,
    ])
    p += 10
    # print_str 子程序: 循环 LODSB / CMP AL,0 / JZ done / MOV AH,0Eh / INT 10h / JMP loop
    # 内联方式:

    # MOV SI, STR1
    boot[p] = 0xBE
    struct.pack_into('<H', boot, p+1, STR1)
    p += 3

    # print_str1_loop:
    ps1_loop = p
    # AC              LODSB
    # 3C 00           CMP AL, 0
    boot[p:p+3] = bytes([0xAC, 0x3C, 0x00])
    p += 3
    # 74 xx           JZ end1 (需要计算偏移)
    jz1_pos = p
    boot[p] = 0x74
    p += 2  # 先跳过, 后面填偏移
    # B4 0E           MOV AH, 0Eh
    # BB 0F 00        MOV BX, 000Fh
    # CD 10           INT 10h
    boot[p:p+7] = bytes([0xB4, 0x0E, 0xBB, 0x0F, 0x00, 0xCD, 0x10])
    p += 7
    # EB xx           JMP print_str1_loop
    boot[p] = 0xEB
    boot[p+1] = (ps1_loop - (p + 2)) & 0xFF  # 相对偏移
    p += 2
    # end1:
    ps1_end = p
    # 回填 JZ 偏移
    boot[jz1_pos + 1] = (ps1_end - (jz1_pos + 2)) & 0xFF

    # --- 打印换行 ---
    # B4 0E   MOV AH, 0Eh
    # B0 0D   MOV AL, 0Dh (CR)
    # BB 0F00 MOV BX, 000Fh
    # CD 10   INT 10h
    # B0 0A   MOV AL, 0Ah (LF)
    # CD 10   INT 10h
    boot[p:p+12] = bytes([
        0xB4, 0x0E, 0xB0, 0x0D, 0xBB, 0x0F, 0x00, 0xCD, 0x10,
        0xB0, 0x0A, 0xCD, 0x10,
    ])
    # 上面是 13 字节, 修正
    p += 12
    # 少了一个字节, 重新来
    p -= 12
    boot[p:p+13] = bytes([
        0xB4, 0x0E, 0xB0, 0x0D, 0xBB, 0x0F, 0x00, 0xCD, 0x10,
        0xB0, 0x0A, 0xCD, 0x10,
    ])
    p += 13

    # --- 打印 msg2 ---
    boot[p] = 0xBE
    struct.pack_into('<H', boot, p+1, STR2)
    p += 3

    ps2_loop = p
    boot[p:p+3] = bytes([0xAC, 0x3C, 0x00])
    p += 3
    jz2_pos = p
    boot[p] = 0x74
    p += 2
    boot[p:p+7] = bytes([0xB4, 0x0E, 0xBB, 0x0F, 0x00, 0xCD, 0x10])
    p += 7
    boot[p] = 0xEB
    boot[p+1] = (ps2_loop - (p + 2)) & 0xFF
    p += 2
    ps2_end = p
    boot[jz2_pos + 1] = (ps2_end - (jz2_pos + 2)) & 0xFF

    # --- 尝试读取磁盘扇区 (INT 13h AH=02h) ---
    # IO.SYS 位于 LBA 33 = 柱面0, 磁头1, 扇区16
    # 读取 10 个扇区 (5120 字节) 到 ES:BX=0x0000:0x0500
    # B4 02           MOV AH, 02h
    # B0 0A           MOV AL, 0Ah (10个扇区)
    # BB 00 05        MOV BX, 0x0500
    # B1 10           MOV CL, 10h (扇区16)
    # B5 00           MOV CH, 00h (柱面0)
    # B6 01           MOV DH, 01h (磁头1)
    # B2 00           MOV DL, 00h (驱动器A:)
    # CD 13           INT 13h
    # 72 xx           JC no_disk
    boot[p:p+17] = bytes([
        0xB4, 0x02,
        0xB0, 0x0A,
        0xBB, 0x00, 0x05,
        0xB1, 0x10,
        0xB5, 0x00,
        0xB6, 0x01,
        0xB2, 0x00,
        0xCD, 0x13,
    ])
    p += 17
    jc_pos = p
    boot[p] = 0x72
    p += 2  # 偏移后面填

    # --- 检查读到的数据是否有有效 JMP ---
    # 80 3E 00 05 EB   CMP byte [0x0500], 0xEB
    # 74 04            JZ +4 (jump_to_kernel)
    # 80 3E 00 05 E9   CMP byte [0x0500], 0xE9
    # 75 xx            JNZ no_kernel
    boot[p:p+14] = bytes([
        0x80, 0x3E, 0x00, 0x05, 0xEB,
        0x74, 0x04,
        0x80, 0x3E, 0x00, 0x05, 0xE9,
        0x75, 0x00,  # JNZ 偏移后面填
    ])
    jnz_pos = p + 13
    p += 14

    # --- jump_to_kernel: JMP FAR 0x0000:0x0500 ---
    boot[p:p+5] = bytes([0xEA, 0x00, 0x05, 0x00, 0x00])
    p += 5

    # no_kernel: (JNZ target)
    no_kernel = p
    boot[jnz_pos] = (no_kernel - (jnz_pos + 1)) & 0xFF

    # no_disk: (JC target)
    no_disk = p
    boot[jc_pos + 1] = (no_disk - (jc_pos + 2)) & 0xFF

    # --- 打印 msg3 ("No OS found") ---
    boot[p] = 0xBE
    struct.pack_into('<H', boot, p+1, STR3)
    p += 3

    ps3_loop = p
    boot[p:p+3] = bytes([0xAC, 0x3C, 0x00])
    p += 3
    jz3_pos = p
    boot[p] = 0x74
    p += 2
    boot[p:p+7] = bytes([0xB4, 0x0E, 0xBB, 0x0F, 0x00, 0xCD, 0x10])
    p += 7
    boot[p] = 0xEB
    boot[p+1] = (ps3_loop - (p + 2)) & 0xFF
    p += 2
    ps3_end = p
    boot[jz3_pos + 1] = (ps3_end - (jz3_pos + 2)) & 0xFF

    # --- 等待按键 INT 16h AH=00h ---
    boot[p:p+4] = bytes([0xB4, 0x00, 0xCD, 0x16])
    p += 4

    # --- 停机循环 ---
    # F4        HLT
    # EB FE     JMP $ (无限循环)
    boot[p:p+3] = bytes([0xF4, 0xEB, 0xFE])
    p += 3

    # 检查代码是否超过字符串区域
    print(f"[调试] 代码结束位置: p={p} (0x{p:X}), 字符串起始: STR1OFF={STR1_OFF} (0x{STR1_OFF:X})")
    if p > STR1_OFF:
        print(f"警告: 代码太长 ({p} 字节), 超过字符串区域 ({STR1_OFF})")

    # 现在写入字符串 (在代码之后, 避免被覆盖)
    msg1 = b"PyVirtualPC FAT12 Boot OK!\r\n\0"
    msg2 = b"Loading MS-DOS...\r\n\0"
    msg3 = b"No OS found. Halted.\r\n\0"
    boot[STR1_OFF:STR1_OFF+len(msg1)] = msg1
    boot[STR2_OFF:STR2_OFF+len(msg2)] = msg2
    boot[STR3_OFF:STR3_OFF+len(msg3)] = msg3
    print(f"[调试] 字符串写入后 boot[0x180]: 0x{boot[0x180]:02X}")

    # 引导签名
    boot[0x1FE] = 0x55
    boot[0x1FF] = 0xAA

    # 确保引导扇区恰好是 512 字节
    if len(boot) > 512:
        print(f"警告: 引导扇区大小 {len(boot)} 字节, 截断为 512")
        boot = boot[:512]
    elif len(boot) < 512:
        boot.extend(b'\x00' * (512 - len(boot)))

    return bytes(boot)


def make_fat12_tables():
    """创建 FAT12 文件分配表"""
    # 每个 FAT 表 9 个扇区 = 4608 字节
    fat = bytearray(4608)

    # FAT12 前两个条目是保留的
    # 媒体描述符
    fat[0] = 0xF0
    fat[1] = 0xFF
    fat[2] = 0xFF

    # 簇 2 = IO.SYS (假设占 10 个簇)
    # 簇 2->3->4->5->6->7->8->9->10->11->EOF
    # FAT12 编码: 每 12 位一个条目
    # 簇 2 = 3, 簇 3 = 4, ..., 簇 11 = 0xFFF (EOF)
    entries = [0xFF0, 0xFFF, 3, 4, 5, 6, 7, 8, 9, 10, 11, 0xFFF]
    for i in range(2, 12):
        set_fat12_entry(fat, i, entries[i] if i < len(entries) else 0xFFF)

    return bytes(fat)


def set_fat12_entry(fat, cluster, value):
    """设置 FAT12 条目"""
    offset = cluster + (cluster // 2)
    if cluster % 2 == 0:
        fat[offset] = value & 0xFF
        fat[offset + 1] = (fat[offset + 1] & 0xF0) | ((value >> 8) & 0x0F)
    else:
        fat[offset] = (fat[offset] & 0x0F) | ((value << 4) & 0xF0)
        fat[offset + 1] = (value >> 4) & 0xFF


def make_root_dir():
    """创建根目录 (14 个扇区 = 224 个目录项)"""
    root = bytearray(14 * 512)

    # 第一个目录项: IO.SYS
    # 文件名 (8.3 格式)
    root[0:8] = b'IO      '
    root[8:11] = b'SYS'
    root[11] = 0x20       # 属性: 归档
    # 保留字节
    root[12:14] = b'\x00\x00'
    # 创建时间
    root[14:16] = b'\x00\x00'
    # 创建日期
    root[16:18] = b'\x00\x00'
    # 起始簇号 = 2
    struct.pack_into('<H', root, 26, 2)
    # 文件大小 (假设 5120 字节 = 10 个扇区)
    struct.pack_into('<I', root, 28, 5120)

    # 第二个目录项: MSDOS.SYS
    root[32:40] = b'MSDOS   '
    root[40:43] = b'SYS'
    root[43] = 0x20
    struct.pack_into('<H', root, 58, 12)  # 起始簇 = 12
    struct.pack_into('<I', root, 60, 1024)

    # 第三个目录项: COMMAND.COM
    root[64:72] = b'COMMAND '
    root[72:75] = b'COM'
    root[75] = 0x20
    struct.pack_into('<H', root, 90, 13)  # 起始簇 = 13
    struct.pack_into('<I', root, 92, 2048)

    return bytes(root)


def make_io_sys():
    """
    创建一个简单的 IO.SYS 替代程序 (内核)
    使用 BIOS INT 10h 进行屏幕输出 (DOS 尚未加载, 不能用 INT 21h)
    内核被加载到 0x0000:0x0500 并跳转执行
    """
    kernel = bytearray(5120)  # 10 个扇区 = 5120 字节

    # 内核入口在 0x0500, 使用偏移 0
    p = 0

    # --- 设置段寄存器 ---
    # CLI; XOR AX,AX; MOV DS,AX; MOV ES,AX; MOV SS,AX; MOV SP,0x7C00; STI
    kernel[p:p+13] = bytes([
        0xFA,                   # CLI
        0x31, 0xC0,             # XOR AX, AX
        0x8E, 0xD8,             # MOV DS, AX
        0x8E, 0xC0,             # MOV ES, AX
        0x8E, 0xD0,             # MOV SS, AX
        0xBC, 0x00, 0x7C,       # MOV SP, 0x7C00
        0xFB,                   # STI
    ])
    p += 13

    # --- 清屏 (INT 10h AH=06h) ---
    kernel[p:p+15] = bytes([
        0xB4, 0x06,             # MOV AH, 06h
        0xB0, 0x00,             # MOV AL, 00h
        0xB9, 0x00, 0x00,       # MOV CX, 0000h
        0xBA, 0x18, 0x4F,       # MOV DX, 184Fh
        0xBB, 0x07, 0x00,       # MOV BX, 0007h
        0xCD, 0x10,             # INT 10h
    ])
    p += 15

    # --- 设置光标 (0,0) ---
    kernel[p:p+10] = bytes([
        0xB4, 0x02,             # MOV AH, 02h
        0xBA, 0x00, 0x00,       # MOV DX, 0000h
        0xBB, 0x00, 0x00,       # MOV BX, 0000h
        0xCD, 0x10,             # INT 10h
    ])
    p += 10

    # --- 打印字符串的子程序 (使用 LODSB + INT 10h AH=0Eh) ---
    # 我们把所有字符串放在内核数据区, 用 print_str_at 子程序打印

    # 先跳过字符串数据, 放一个 JMP 到主逻辑
    # 字符串区域从偏移 0x100 开始
    STR_AREA = 0x100

    # JMP 到主逻辑 (跳过字符串区)
    # 主逻辑从 STR_AREA 后面的对齐位置开始
    # 先计算需要多少字符串空间
    msg_dos    = b"\r\n=== PyVirtualPC MS-DOS ===\r\n\0"
    msg_welcome= b"Welcome! Type 'help' for commands.\r\n\0"
    msg_prompt = b"A:\\>\0"
    msg_unknown= b"Unknown command\r\n\0"
    msg_help   = b"Commands: help, ver, dir, cls, mem, reboot\r\n\0"
    msg_ver    = b"PyVirtualPC MS-DOS v1.0 [80386]\r\n\0"
    msg_mem    = b"Memory: 640 KB conventional\r\n\0"
    msg_reboot = b"Rebooting...\r\n\0"
    msg_dir    = b" Volume: PYVPC\r\n IO.SYS       5120  2024-01-01\r\n MSDOS.SYS    1024  2024-01-01\r\n COMMAND.COM  2048  2024-01-01\r\n\0"

    all_strings = [msg_dos, msg_welcome, msg_prompt, msg_unknown,
                   msg_help, msg_ver, msg_mem, msg_reboot, msg_dir]
    total_str = sum(len(s) for s in all_strings)

    # 主逻辑从字符串区之后开始
    MAIN_CODE = STR_AREA + total_str + 16  # 留点余量并对齐

    # JMP MAIN_CODE (相对跳转)
    jmp_offset = MAIN_CODE - (p + 2)  # EB xx 相对偏移是从下一条指令开始算
    kernel[p] = 0xEB
    kernel[p+1] = jmp_offset & 0xFF
    p += 2

    # --- 字符串数据区 ---
    p = STR_AREA
    str_addrs = []
    for s in all_strings:
        str_addrs.append(0x0500 + p)  # 内存地址 = 加载地址 + 偏移
        kernel[p:p+len(s)] = s
        p += len(s)

    # --- 主逻辑 ---
    p = MAIN_CODE

    # 打印 msg_dos (字符串 0)
    # MOV SI, str_addr; CALL print_str
    print_str_addr = 0x0500 + MAIN_CODE + 200  # 预留空间给 print_str 子程序
    # 先放 print_str 子程序
    sub_start = p

    # print_str: LODSB / CMP AL,0 / JZ end / MOV AH,0Eh / INT 10h / JMP loop / RET
    # 用内联方式, 每次展开

    def emit_print_str(si_addr):
        """在当前位置 p 生成打印字符串的代码"""
        nonlocal p
        # MOV SI, addr
        kernel[p] = 0xBE
        struct.pack_into('<H', kernel, p+1, si_addr & 0xFFFF)
        p += 3
        # loop:
        loop = p
        kernel[p] = 0xAC  # LODSB
        p += 1
        kernel[p] = 0x3C; kernel[p+1] = 0x00  # CMP AL, 0
        p += 2
        jz_pos = p
        kernel[p] = 0x74; p += 2  # JZ end (backpatch)
        # MOV AH, 0Eh; MOV BX, 000Fh; INT 10h
        kernel[p:p+7] = bytes([0xB4, 0x0E, 0xBB, 0x0F, 0x00, 0xCD, 0x10])
        p += 7
        # JMP loop
        kernel[p] = 0xEB
        kernel[p+1] = (loop - (p + 2)) & 0xFF
        p += 2
        # end:
        end = p
        kernel[jz_pos + 1] = (end - (jz_pos + 2)) & 0xFF

    def emit_print_cr_lf():
        """打印 CR+LF"""
        nonlocal p
        # MOV AH, 0Eh; MOV AL, 0Dh; MOV BX, 000Fh; INT 10h
        kernel[p:p+9] = bytes([
            0xB4, 0x0E, 0xB0, 0x0D, 0xBB, 0x0F, 0x00, 0xCD, 0x10,
        ])
        p += 9
        # MOV AH, 0Eh; MOV AL, 0Ah; INT 10h
        kernel[p:p+6] = bytes([
            0xB4, 0x0E, 0xB0, 0x0A, 0xCD, 0x10,
        ])
        p += 6

    # 打印 "=== PyVirtualPC MS-DOS ==="
    emit_print_str(str_addrs[0])
    # 打印 "Welcome! Type 'help'..."
    emit_print_str(str_addrs[1])

    # === 命令循环 ===
    prompt_loop = p
    # 打印 "A:\\>"
    emit_print_str(str_addrs[2])

    # 读字符 INT 16h AH=00h
    kernel[p:p+4] = bytes([0xB4, 0x00, 0xCD, 0x16])
    p += 4

    # AL = 输入字符
    # 检查 Enter (0x0D)
    kernel[p:p+2] = bytes([0x3C, 0x0D])  # CMP AL, 0Dh
    p += 2
    jz_enter = p
    kernel[p] = 0x74; p += 2  # JZ handle_enter (backpatch)

    # 检查 'h' (0x68) 或 'H' (0x48)
    kernel[p:p+2] = bytes([0x3C, 0x68])  # CMP AL, 'h'
    p += 2
    je_help = p
    kernel[p] = 0x74; p += 2  # JZ handle_help

    kernel[p:p+2] = bytes([0x3C, 0x48])  # CMP AL, 'H'
    p += 2
    je_help2 = p
    kernel[p] = 0x74; p += 2

    # 检查 'v' (ver)
    kernel[p:p+2] = bytes([0x3C, 0x76])  # CMP AL, 'v'
    p += 2
    je_ver = p
    kernel[p] = 0x74; p += 2

    # 检查 'd' (dir)
    kernel[p:p+2] = bytes([0x3C, 0x64])
    p += 2
    je_dir = p
    kernel[p] = 0x74; p += 2

    # 检查 'c' (cls)
    kernel[p:p+2] = bytes([0x3C, 0x63])
    p += 2
    je_cls = p
    kernel[p] = 0x74; p += 2

    # 检查 'm' (mem)
    kernel[p:p+2] = bytes([0x3C, 0x6D])
    p += 2
    je_mem = p
    kernel[p] = 0x74; p += 2

    # 检查 'r' (reboot)
    kernel[p:p+2] = bytes([0x3C, 0x72])
    p += 2
    je_reboot = p
    kernel[p] = 0x74; p += 2

    # 未知命令
    emit_print_cr_lf()
    emit_print_str(str_addrs[3])  # "Unknown command"
    # JMP prompt_loop
    kernel[p] = 0xEB
    kernel[p+1] = (prompt_loop - (p + 2)) & 0xFF
    p += 2

    # --- handle_enter ---
    handle_enter = p
    kernel[jz_enter + 1] = (handle_enter - (jz_enter + 2)) & 0xFF
    emit_print_cr_lf()
    kernel[p] = 0xEB
    kernel[p+1] = (prompt_loop - (p + 2)) & 0xFF
    p += 2

    # --- handle_help ---
    handle_help = p
    kernel[je_help + 1] = (handle_help - (je_help + 2)) & 0xFF
    kernel[je_help2 + 1] = (handle_help - (je_help2 + 2)) & 0xFF
    emit_print_cr_lf()
    emit_print_str(str_addrs[4])  # help text
    kernel[p] = 0xEB
    kernel[p+1] = (prompt_loop - (p + 2)) & 0xFF
    p += 2

    # --- handle_ver ---
    handle_ver = p
    kernel[je_ver + 1] = (handle_ver - (je_ver + 2)) & 0xFF
    emit_print_cr_lf()
    emit_print_str(str_addrs[5])  # ver text
    kernel[p] = 0xEB
    kernel[p+1] = (prompt_loop - (p + 2)) & 0xFF
    p += 2

    # --- handle_dir ---
    handle_dir = p
    kernel[je_dir + 1] = (handle_dir - (je_dir + 2)) & 0xFF
    emit_print_cr_lf()
    emit_print_str(str_addrs[8])  # dir text
    kernel[p] = 0xEB
    kernel[p+1] = (prompt_loop - (p + 2)) & 0xFF
    p += 2

    # --- handle_cls ---
    handle_cls = p
    kernel[je_cls + 1] = (handle_cls - (je_cls + 2)) & 0xFF
    # 清屏
    kernel[p:p+15] = bytes([
        0xB4, 0x06, 0xB0, 0x00, 0xB9, 0x00, 0x00,
        0xBA, 0x18, 0x4F, 0xBB, 0x07, 0x00, 0xCD, 0x10,
    ])
    p += 15
    # 设置光标 (0,0)
    kernel[p:p+10] = bytes([
        0xB4, 0x02, 0xBA, 0x00, 0x00, 0xBB, 0x00, 0x00, 0xCD, 0x10,
    ])
    p += 10
    kernel[p] = 0xEB
    kernel[p+1] = (prompt_loop - (p + 2)) & 0xFF
    p += 2

    # --- handle_mem ---
    handle_mem = p
    kernel[je_mem + 1] = (handle_mem - (je_mem + 2)) & 0xFF
    emit_print_cr_lf()
    emit_print_str(str_addrs[6])  # mem text
    kernel[p] = 0xEB
    kernel[p+1] = (prompt_loop - (p + 2)) & 0xFF
    p += 2

    # --- handle_reboot ---
    handle_reboot = p
    kernel[je_reboot + 1] = (handle_reboot - (je_reboot + 2)) & 0xFF
    emit_print_cr_lf()
    emit_print_str(str_addrs[7])  # reboot text
    # 跳转到 0xFFFF:0x0000 重启 (BIOS 入口)
    kernel[p:p+5] = bytes([0xEA, 0x00, 0x00, 0xFF, 0xFF])
    p += 5

    # 检查是否超出范围
    if p > 5120:
        print(f"警告: IO.SYS 代码太大 ({p} 字节, 上限 5120)")

    return bytes(kernel)


def make_command_com():
    """创建简单的 COMMAND.COM"""
    cmd = bytearray()
    cmd += bytes([0xEB, 0x3E, 0x90])  # JMP + NOP
    cmd += b'MSDOS5.0'
    while len(cmd) < 0x3E:
        cmd += b'\x00'

    # 简单命令处理器
    code = bytearray()
    code += bytes([0xFA, 0x31, 0xC0, 0x8E, 0xD8, 0x8E, 0xC0, 0xFB])

    msg = b"COMMAND.COM loaded\r\n$"
    for b in msg:
        code += bytes([0xB4, 0x02, 0xB2, b, 0xCD, 0x21])

    code += bytes([0xF4, 0xEB, 0xFD])  # HLT + JMP

    while len(cmd) + len(code) < 2048:
        code += b'\x90'
    cmd += code[:2048 - len(cmd)]

    return bytes(cmd)


def make_msdos_sys():
    """创建简单的 MSDOS.SYS"""
    sys_file = bytearray()
    sys_file += bytes([0xEB, 0x3E, 0x90])
    sys_file += b'MSDOS5.0'
    while len(sys_file) < 1024:
        sys_file += b'\x00'
    return bytes(sys_file)


def make_floppy_image(output_path):
    """生成完整的 1.44MB FAT12 软盘镜像"""
    print(f"[工具] 生成 FAT12 软盘镜像: {output_path}")

    # 1.44MB = 2880 扇区 = 1474560 字节
    image = bytearray(1474560)

    # 扇区布局:
    # 扇区 0:     引导扇区
    # 扇区 1-9:   FAT1 (9 扇区)
    # 扇区 10-18: FAT2 (9 扇区)
    # 扇区 19-32: 根目录 (14 扇区)
    # 扇区 33+:   数据区

    # 写入引导扇区
    boot_sector = make_fat12_boot_sector()
    image[0:512] = boot_sector

    # 写入 FAT1
    fat = make_fat12_tables()
    image[512:512 + len(fat)] = fat

    # 写入 FAT2 (副本)
    image[512 * 10:512 * 10 + len(fat)] = fat

    # 写入根目录
    root = make_root_dir()
    image[512 * 19:512 * 19 + len(root)] = root

    # 写入 IO.SYS (数据区, 从扇区 33 开始)
    io_sys = make_io_sys()
    io_offset = 512 * 33
    image[io_offset:io_offset + len(io_sys)] = io_sys

    # 写入 MSDOS.SYS (从簇 12 开始 = 扇区 33 + 10 = 43)
    msdos_sys = make_msdos_sys()
    msdos_offset = 512 * 43
    image[msdos_offset:msdos_offset + len(msdos_sys)] = msdos_sys

    # 写入 COMMAND.COM (从簇 13 开始 = 扇区 43 + 2 = 45)
    command_com = make_command_com()
    cmd_offset = 512 * 45
    image[cmd_offset:cmd_offset + len(command_com)] = command_com

    # 写入文件
    with open(output_path, 'wb') as f:
        f.write(image)

    print(f"[工具] 软盘镜像已生成: {len(image):,} 字节 (1.44 MB)")
    print(f"[工具] 引导扇区签名: 0x{image[0x1FE]:02X}{image[0x1FF]:02X}")
    print(f"[工具] 文件系统: FAT12")
    print(f"[工具] 包含文件: IO.SYS, MSDOS.SYS, COMMAND.COM")

    return output_path


if __name__ == '__main__':
    output = sys.argv[1] if len(sys.argv) > 1 else 'dos_floppy.img'
    make_floppy_image(output)
