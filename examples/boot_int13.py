"""只记录真实 DOS 引导扇区发出的中断序列, 并抓出 INT 13h AH=02 的读数"""
import os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.stdout.reconfigure(encoding='utf-8', errors='replace')
from vpc.vm import VirtualMachine

IMG = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, '..', 'floppy_images', 'dos33.img')
MAXSTEP = int(sys.argv[2]) if len(sys.argv) > 2 else 20000

vm = VirtualMachine({
    'memory_mb': 16,
    'disk_path': os.path.join(HERE, '..', 'disk_image'),
    'floppy_path': IMG,
    'use_gpu': False,
})
cpu = vm.cpu
bios_int = vm.bios.handle_interrupt
state = {'fails': 0, 'reads': 0, 'done': False}


def handler(num, c):
    ah = (c.regs['eax'] >> 8) & 0xFF
    al = c.regs['eax'] & 0xFF
    if num == 0x19:
        print(f"  !! INT 19h  (第 {state['fails']} 次重启), 已执行 {c.instruction_count} 条指令")
        state['fails'] += 1
        if state['fails'] >= 1:
            state['done'] = True
    elif num == 0x16:
        print(f"  !! INT 16h AH={ah:02X} 等待按键 -> 说明已打印错误信息")
        if ah == 0:
            state['done'] = True
    elif num == 0x13:
        ch = (c.regs['ecx'] >> 8) & 0xFF
        cl = c.regs['ecx'] & 0xFF
        dh = (c.regs['edx'] >> 8) & 0xFF
        dl = c.regs['edx'] & 0xFF
        es = c.seg_regs['es']
        bx = c.regs['ebx'] & 0xFFFF
        dest = (es << 4) + bx
        print(f"  INT 13h AH={ah:02X} DL={dl:02X} CH={ch:02X} CL={cl:02X} DH={dh:02X} "
              f"AL={al:02X} ES:BX={es:04X}:{bx:04X} -> {dest:06X}", end='')
        if ah == 2:
            state['reads'] += 1
        bios_int(num, c)
        lba = -1
        if ah == 2 and vm.floppy:
            lba = vm.floppy.chs_to_lba(ch, dh, cl)
        print(f"  | CF={c.eflags['cf']} AH={((c.regs['eax'] >> 8) & 0xFF):02X} "
              f"AL={c.regs['eax'] & 0xFF:02X} LBA={lba}")
        if ah == 2 and 0 <= lba < vm.floppy.sector_count:
            sec = vm.floppy.read_sector(lba)[:16]
            head = bytes(vm.memory.read_byte(dest + i) for i in range(16))
            match = '一致' if sec == head else '不一致!'
            print(f"     目标缓冲 {dest:06X}: {head.hex(' ')}   镜像 {lba}: {sec.hex(' ')}  {match}")
        return None
    elif num == 0x10:
        print(f"  INT 10h AH={ah:02X} AL={al:02X}")
    else:
        print(f"  INT {num:02X}h AH={ah:02X} AL={al:02X}")
    return bios_int(num, c)


cpu.int_handler = handler

vm.bios.post()
if not vm.bios.boot():
    sys.exit("无引导设备")
cpu.eip = 0x7C00
for s in ('cs', 'ds', 'es', 'ss'):
    cpu.seg_regs[s] = 0
cpu.regs['esp'] = 0x7C00
cpu.strict_unknown = '--loose' not in sys.argv

first_fail = None
while not cpu.halted and cpu.instruction_count < MAXSTEP and not state['done']:
    if not cpu.step():
        break

print(f"\n共 {cpu.instruction_count} 条指令, INT13.02 读扇区 {state['reads']} 次")
print("屏幕:")
for line in vm.gpu.get_text_content().splitlines():
    if line.strip():
        print("  |" + line[:78])
if cpu.unknown_opcodes:
    print("未实现指令:", cpu.unknown_opcodes)
