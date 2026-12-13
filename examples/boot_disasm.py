"""跟踪真实 DOS 引导扇区的一次引导尝试: 指令流 + INT 13h 细节, 遇到 INT 19h 重启即停"""
import os, sys
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.stdout.reconfigure(encoding='utf-8', errors='replace')
from vpc.vm import VirtualMachine

IMG = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, '..', 'floppy_images', 'dos33.img')
MAXSTEP = int(sys.argv[2]) if len(sys.argv) > 2 else 1200
QUIET = '--quiet' in sys.argv

vm = VirtualMachine({
    'memory_mb': 16,
    'disk_path': os.path.join(HERE, '..', 'disk_image'),
    'floppy_path': IMG,
    'use_gpu': False,
})
cpu = vm.cpu
bios_int = vm.bios.handle_interrupt
reboot = {'again': False}


def reg16(v):
    return v & 0xFFFF


def handler(num, c):
    ah = (c.regs['eax'] >> 8) & 0xFF
    al = c.regs['eax'] & 0xFF
    print(f"  >>> INT {num:02X}h AH={ah:02X} AL={al:02X} "
          f"CX={reg16(c.regs['ecx']):04X} DX={reg16(c.regs['edx']):04X} "
          f"BX={reg16(c.regs['ebx']):04X} ES={c.seg_regs['es']:04X}")
    if num == 13 and ah == 2 and not QUIET:
        print(f"  [INT13.02] CH={c.regs['ecx'] >> 8 & 0xFF:02X} CL={c.regs['ecx'] & 0xFF:02X} "
              f"DH={c.regs['edx'] >> 8 & 0xFF:02X} DL={c.regs['edx'] & 0xFF:02X} AL={al:02X} "
              f"ES:BX={c.seg_regs['es']:04X}:{reg16(c.regs['ebx']):04X} "
              f"-> 线性 {(c.seg_regs['es'] << 4) + reg16(c.regs['ebx']):06X}")
    elif num == 13 and not QUIET:
        print(f"  [INT13.{ah:02X}] DL={c.regs['edx'] & 0xFF:02X}")
    elif num == 19:
        reboot['again'] = True
        print("  [INT 19h] 引导失败 -> 重启")    elif num == 16 and not QUIET:
        print("  [INT 16h] 等待按键 (DOS 提示按任意键重启)")
    elif num == 10 and not QUIET:
        print(f"  [INT10.{ah:02X}] AL={al:02X}")
    r = bios_int(num, c)
    if num == 13 and ah == 2 and not QUIET:
        print(f"           CF={c.eflags['cf']} AL回={c.regs['eax'] & 0xFF:02X}")
    return r


cpu.int_handler = handler

vm.bios.post()
if not vm.bios.boot():
    sys.exit("无引导设备")
cpu.eip = 0x7C00
for s in ('cs', 'ds', 'es', 'ss'):
    cpu.seg_regs[s] = 0
cpu.regs['esp'] = 0x7C00
cpu.strict_unknown = '--loose' in sys.argv

trace = []
while not cpu.halted and cpu.instruction_count < MAXSTEP and not reboot['again']:
    ip = cpu.eip
    lin = (cpu.seg_regs['cs'] << 4) + ip
    raw = bytes(vm.memory.read_byte((lin + i) & 0xFFFFF) for i in range(8))
    trace.append((cpu.seg_regs['cs'], ip, raw))
    if not cpu.step():
        break

print("\n-- 指令流 --")
if cpu.unknown_opcodes:
    print("  未实现指令:", cpu.unknown_opcodes)
for cs, ip, raw in trace:
    print(f"  {cs:04X}:{ip:04X}  {raw[:6].hex(' ')}")

print("\n-- 关键内存 --")
img = open(IMG, 'rb').read(512)
cur = bytes(vm.memory.read_byte(0x7C00 + i) for i in range(512))
diffs = [(i, img[i], cur[i]) for i in range(512) if img[i] != cur[i]]
print(f"  引导扇区相对镜像改动 {len(diffs)} 处: " +
      ', '.join(f"0x{i:02X}:{a:02X}->{b:02X}" for i, a, b in diffs[:20]))
for base, n in ((0x00E0, 11), (0x7C20, 32), (0x7C40, 32), (0x0700, 32)):
    b = bytes(vm.memory.read_byte(base + i) for i in range(n))
    print(f"  {base:05X}: {b.hex(' ')}")

print("\n-- 屏幕 --")
for line in vm.gpu.get_text_content().splitlines():
    if line.strip():
        print("  |" + line[:78])
