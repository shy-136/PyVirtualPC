"""引导真实 DOS 镜像并统计: 中断调用、EIP 热点、屏幕内容"""
import os, sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from vpc.vm import VirtualMachine

IMG = sys.argv[1] if len(sys.argv) > 1 else 'floppy_images/dos33.img'
LIMIT = int(sys.argv[2]) if len(sys.argv) > 2 else 200_000

vm = VirtualMachine({
    'memory_mb': 16,
    'disk_path': os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'disk_image'),
    'floppy_path': IMG,
    'use_gpu': False,
    'max_instructions': LIMIT,
})

bios_handler = vm.bios.handle_interrupt
ints = Counter()


def traced_handler(int_num, cpu):
    ah = (cpu.regs['eax'] >> 8) & 0xFF
    ints[f"INT {int_num:02X}h AH={ah:02X}"] += 1
    return bios_handler(int_num, cpu)


vm.cpu.int_handler = traced_handler

vm.bios.post()
info = vm.bios.boot()
if not info:
    print("没有可引导设备")
    sys.exit(1)
cpu = vm.cpu
cpu.eip = 0x7C00
for s in ('cs', 'ds', 'es', 'ss'):
    cpu.seg_regs[s] = 0x0000
cpu.regs['esp'] = 0x7C00

hot = Counter()
while not cpu.halted and cpu.instruction_count < LIMIT:
    before = cpu.eip
    if not cpu.step():
        break
    hot[before] += 1

print("\n" + "=" * 60)
print(f"执行指令: {cpu.instruction_count:,}  状态: {'停止' if cpu.halted else '运行中'}")
print(f"最终 CS:IP = {cpu.seg_regs['cs']:04X}:{cpu.eip:08X}")
print("\n-- EIP 热点 (前 15) --")
for addr, n in hot.most_common(15):
    seg = (addr >> 4)
    print(f"  {seg:04X}:{addr & 0xFFFF:04X} (线性 {addr:08X}) x{n}")

print("\n-- 中断调用统计 --")
for k, n in ints.most_common(20):
    print(f"  {k} x{n}")

print("\n-- 屏幕 --")
for line in vm.gpu.get_text_content().splitlines():
    if line.strip():
        print("  |" + line[:78])

print("\n-- 内存 0x0500 附近 DOS 系统区 --")
for base in (0x0040, 0x0700, 0x8000):
    data = bytes(vm.memory.read_byte(base + i) for i in range(16))
    print(f"  {base:04X}: {data.hex(' ')}")
