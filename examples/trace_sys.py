"""跟踪 IO.SYS 第一阶段(0000:7000)的加载循环, 抓出 INT 13h 前后的指令流与寄存器"""
import os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.stdout.reconfigure(encoding='utf-8', errors='replace')
from vpc.vm import VirtualMachine

IMG = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, '..', 'floppy_images', 'dos33.img')
MAXSTEP = int(sys.argv[2]) if len(sys.argv) > 2 else 30000

vm = VirtualMachine({'memory_mb': 16,
                     'disk_path': os.path.join(HERE, '..', 'disk_image'),
                     'floppy_path': IMG, 'use_gpu': False})
cpu = vm.cpu
bios_int = vm.bios.handle_interrupt

reads = []


def handler(num, c):
    if num == 0x13:
        ah = (c.regs['eax'] >> 8) & 0xFF
        ch = (c.regs['ecx'] >> 8) & 0xFF
        cl = c.regs['ecx'] & 0xFF
        dh = (c.regs['edx'] >> 8) & 0xFF
        dl = c.regs['edx'] & 0xFF
        al = c.regs['eax'] & 0xFF
        es = c.seg_regs['es']
        bx = c.regs['ebx'] & 0xFFFF
        lba = vm.floppy.chs_to_lba(ch, dh, cl) if ah == 2 else -1
        reads.append((len(reads), ah, dl, ch, cl, dh, al, es, bx, lba))
        bios_int(num, c)
        reads[-1] = reads[-1] + (c.eflags['cf'], lba)
    else:
        bios_int(num, c)


cpu.int_handler = handler
vm.bios.post()
vm.bios.boot()
cpu.eip = 0x7C00
for s in ('cs', 'ds', 'es', 'ss'):
    cpu.seg_regs[s] = 0
cpu.regs['esp'] = 0x7C00
cpu.strict_unknown = '--loose' not in sys.argv

log = []          # 环形: 最近若干条指令
stop_read_idx = int(sys.argv[3]) if len(sys.argv) > 3 else 0
recording = True

while not cpu.halted and cpu.instruction_count < MAXSTEP:
    ip = cpu.eip
    cs = cpu.seg_regs['cs']
    lin = ((cs << 4) + ip) & 0xFFFFF
    raw = bytes(vm.memory.read_byte(lin + i) for i in range(10))
    log.append((cs, ip, raw, dict(
        ax=cpu.regs['eax'] & 0xFFFF, bx=cpu.regs['ebx'] & 0xFFFF,
        cx=cpu.regs['ecx'] & 0xFFFF, dx=cpu.regs['edx'] & 0xFFFF,
        si=cpu.regs['esi'] & 0xFFFF, di=cpu.regs['edi'] & 0xFFFF,
        sp=cpu.regs['esp'] & 0xFFFF, bp=cpu.regs['ebp'] & 0xFFFF,
        ds=cpu.seg_regs['ds'], es=cpu.seg_regs['es'], ss=cpu.seg_regs['ss'],
        cf=cpu.eflags['cf'], zf=cpu.eflags['zf'], of=cpu.eflags['of'])))
    if len(log) > 4000:
        del log[:2000]
    if stop_read_idx and len(reads) >= stop_read_idx:
        break
    if not cpu.step():
        break

print(f"\n共 {cpu.instruction_count} 条指令")
print("读扇区序列 (idx AH DL CH CL DH AL ES BX -> LBA CF):")
for r in reads[-8:]:
    print("  ", r)
print(f"\n-- 最近 1500 条指令 --")
for cs, ip, raw, rg in log[-1500:]:
    print(f"  {cs:04X}:{ip:04X} {raw[:6].hex(' ')}  "
          f"AX={rg['ax']:04X} BX={rg['bx']:04X} CX={rg['cx']:04X} DX={rg['dx']:04X} "
          f"SI={rg['si']:04X} DI={rg['di']:04X} BP={rg['bp']:04X} SP={rg['sp']:04X} "
          f"DS={rg['ds']:04X} ES={rg['es']:04X} SS={rg['ss']:04X} "
          f"CF={rg['cf']} ZF={rg['zf']}")

print("\n-- 引导扇区变量区 7C00-7C50 --")
b = bytes(vm.memory.read_byte(0x7C00 + i) for i in range(0x50))
for i in range(0, 0x50, 16):
    print(f"  {0x7C00+i:05X}: " + ' '.join(f'{x:02X}' for x in b[i:i+16]))
if cpu.unknown_opcodes:
    print("未实现指令:", cpu.unknown_opcodes)
