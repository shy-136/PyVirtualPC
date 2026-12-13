# PyVirtualPC

**用 Python 模拟一台完整的 x86 32 位计算机**

## 项目简介

PyVirtualPC 是一个纯 Python 实现的 x86 32 位计算机模拟器，模拟了真实 PC 的核心硬件组件：

| 组件 | 模拟内容 | 说明 |
|------|---------|------|
| CPU | Intel 80386 指令集子集 | 32 位实模式 + 16 位兼容 |
| 内存 | 可配置 RAM (默认 128 MB) | 含 VGA 显存和 BIOS ROM 区域 |
| 硬盘 | 文件夹模拟物理磁盘 | MBR + 分区表 + 扇区读写 |
| 显卡 | VGA 兼容 | 文本模式 80x25 + 图形模式 |
| BIOS | 基础中断服务 | INT 10h/13h/15h/16h/1Ah/21h |
| 光驱 | ISO 9660 读取 | 支持 El Torito 可引导光盘 |

## 目标配置 (Windows XP 兼容)

```
CPU:    x86 32-bit (模拟 233 MHz+)
内存:   128 MB (XP 最低 64 MB)
硬盘:   2 GB  (XP 最低 1.5 GB)
显卡:   VGA   (640x480x16色)
```

## 快速开始

```bash
# 运行内置演示
python main.py --demo

# 指定 ISO 文件引导
python main.py --iso path/to/image.iso

# 自定义配置
python main.py --memory 256 --disk-size 4096

# 交互调试模式
python main.py --interactive

# 查看帮助
python main.py --help
```

## 项目结构

```
PyVirtualPC/
├── main.py              # 主入口
├── config.py            # 硬件配置参数
├── requirements.txt     # 依赖
├── vpc/                 # 核心模拟模块
│   ├── __init__.py
│   ├── cpu.py           # x86 CPU (指令解码 + 执行)
│   ├── memory.py        # 物理内存模拟
│   ├── disk.py          # 磁盘控制器 (文件夹模拟)
│   ├── gpu.py           # VGA 显卡
│   ├── bios.py          # BIOS 中断服务
│   ├── iso_reader.py    # ISO 9660 光盘读取
│   └── vm.py            # 虚拟机协调器
├── disk_image/          # 磁盘映像文件夹
├── tests/               # 测试
└── examples/            # 示例程序
```

## CPU 指令支持

### 已实现的指令类别

- **数据传送**: MOV, PUSH, POP, XCHG, LEA, LDS, LES, CBW, CWDE, CWD, CDQ
- **算术运算**: ADD, ADC, SUB, SBB, INC, DEC, NEG, CMP, MUL, IMUL, DIV, IDIV
- **逻辑运算**: AND, OR, XOR, NOT, TEST
- **移位循环**: SHL, SHR, SAR, ROL, ROR, RCL, RCR
- **控制转移**: JMP, Jcc (全部条件码), CALL, RET, RETF, IRET, LOOP, INT
- **字符串操作**: MOVS, CMPS, SCAS, LODS, STOS (含 REP 前缀)
- **标志操作**: CLC, STC, CMC, CLD, STD, CLI, STI, PUSHF, POPF
- **I/O**: IN, OUT (直接和 DX 间接)
- **扩展**: MOVZX, MOVSX, BSF, BSR, BT, BTS, BTR, BTC, CPUID, ENTER, LEAVE, XLAT

### 寻址模式

- 寄存器寻址
- 立即数寻址
- 直接内存寻址
- 寄存器间接寻址
- 基址变址寻址 (含 SIB 字节)
- 段超越前缀

## BIOS 中断

| 中断 | 功能 | 状态 |
|------|------|------|
| INT 10h | 视频服务 | 模式设置, TTY, 光标, 滚动 |
| INT 12h | 内存大小 | 返回常规内存 KB |
| INT 13h | 磁盘服务 | 读/写扇区, 重置, 参数 |
| INT 15h | 系统服务 | 内存映射, 等待 |
| INT 16h | 键盘服务 | 按键检测 |
| INT 1Ah | 时钟服务 | 系统计时器, RTC |
| INT 21h | DOS 服务 | 字符输出, 字符串, 退出 |

## 磁盘模拟

磁盘使用一个文件夹来模拟物理硬盘：

- 磁盘映像文件 (`disk.img`) 存储所有扇区数据
- 支持 MBR 分区表
- 扇区级读写 (512 字节/扇区)
- 内置缓存机制提高性能
- 关机时自动保存脏数据

## 注意事项

1. **性能**: 纯 Python 模拟，速度远慢于真实硬件。运行 Windows XP 需要极高的耐心。
2. **指令集**: 仅实现了常用指令子集，复杂程序可能需要补充指令。
3. **保护模式**: 当前主要支持实模式，保护模式切换需要额外工作。
4. **图形**: 安装 pygame 可获得图形窗口输出，否则仅支持文本模式。

## 开发计划

- [ ] 完善保护模式支持 (GDT, IDT, 分页)
- [ ] 添加 FPU (x87) 模拟
- [ ] 实现 DMA 控制器
- [ ] 完善键盘/鼠标输入
- [ ] 添加声卡模拟 (Sound Blaster)
- [ ] 网络支持 (NE2000)
- [ ] 性能优化 (JIT 编译)

## 许可

本项目仅供学习和研究使用。
