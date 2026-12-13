"""记录真实 DOS 引导执行流, 用 capstone 逐条反汇编, 并监视引导代码区 7C00-7E00 被谁改写"""
import os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.stdout.reconfigure(encoding='utf-8', errors='replace')
from capstone import Cs, CS_ARCH_X86, CS_MODE_16
from vpc.vm import VirtualMachine

IMG = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, '..', 'floppy_images', 'dos33.img')
MAXSTEP = int(sys.argv[2]) if len(sys.argv) > 2 else 200000
TAIL = int(sys.argv[3]) if len(sys.argv) > 3 else 120
LOOSE = '--loose' in sys.argv

md = Cs(CS_ARCH_X86, CS_MODE_16)

vm = VirtualMachine({'memory_mb': 16,
                     'disk_path': os.path.join(HERE, '..', 'disk_image'),
                     'floppy_path': IMG, 'use_gpu': False})
cpu = vm.cpu
bios_int = vm.bios.handle_interrupt

events = []           # 改写引导区的事件: (第几条指令, CS:IP, 线性地址, 旧值, 新值)
reads = []            # INT 13h 读请求
from collections import Counter
ints = Counter()      # 中断调用统计
WATCH = ((0x7C00, 0x7E00), (0x0400, 0x0600))
STOP_BAD = '--stopbad' in sys.argv
stop = {'bad': False}


def run_hook(num, c):
    ints[num] += 1
    if num == 0x19 and c.instruction_count > 500:
        stop['bad'] = True
    if num == 0x13 and ((c.regs['eax'] >> 8) & 0xFF) == 2:
        ah = (c.regs['eax'] >> 8) & 0xFF
        ch = (c.regs['ecx'] >> 8) & 0xFF
        cl = c.regs['ecx'] & 0xFF
        dh = (c.regs['edx'] >> 8) & 0xFF
        dl = c.regs['edx'] & 0xFF
        al = c.regs['eax'] & 0xFF
        lba = vm.floppy.chs_to_lba(ch, dh, cl) if dl < 0x80 else -1
        reads.append((c.instruction_count, ch, cl, dh, dl, al,
                      c.seg_regs['es'], c.regs['ebx'] & 0xFFFF, lba,
                      (c.regs['eax'] >> 8) & 0xFF, c.eflags['cf']))
        if STOP_BAD and dl < 0x80 and (al == 0 or lba + al > vm.floppy.sector_count):
            stop['bad'] = True
    return bios_int(num, c)


cpu.int_handler = run_hook

_orig_write = vm.memory.write_byte


def traced_write(addr, value):
    a = addr & 0xFFFFFFFF
    if any(lo <= a < hi for lo, hi in WATCH) and value != vm.memory.read_byte(a):
        events.append((cpu.instruction_count, f"{cpu.seg_regs['cs']:04X}:{cpu.eip:04X}",
                       a, vm.memory.read_byte(a), value & 0xFF))
    _orig_write(addr, value)


vm.memory.write_byte = traced_write

vm.bios.post()
vm.bios.boot()
cpu.eip = 0x7C00
for s in ('cs', 'ds', 'es', 'ss'):
    cpu.seg_regs[s] = 0
cpu.regs['esp'] = 0x7C00
cpu.strict_unknown = not LOOSE

log = []
while not cpu.halted and cpu.instruction_count < MAXSTEP:
    ip = cpu.eip
    cs = cpu.seg_regs['cs']
    lin = ((cs << 4) + ip) & 0xFFFFF
    raw = bytes(vm.memory.read_byte(lin + i) for i in range(12))
    log.append((cs, ip, raw, dict(
        n=cpu.instruction_count,
        ax=cpu.regs['eax'] & 0xFFFF, bx=cpu.regs['ebx'] & 0xFFFF,
        cx=cpu.regs['ecx'] & 0xFFFF, dx=cpu.regs['edx'] & 0xFFFF,
        si=cpu.regs['esi'] & 0xFFFF, di=cpu.regs['edi'] & 0xFFFF,
        sp=cpu.regs['esp'] & 0xFFFF, bp=cpu.regs['ebp'] & 0xFFFF,
        ds=cpu.seg_regs['ds'], es=cpu.seg_regs['es'], ss=cpu.seg_regs['ss'],
        cf=cpu.eflags['cf'], zf=cpu.eflags['zf'], df=cpu.eflags['df'])))
    if len(log) > 60000:
        del log[:30000]
    if stop['bad']:
        print(f"  !! 在 #{cpu.instruction_count} 处停在异常中断")
        break
    if not cpu.step():
        break

print(f"\n共 {cpu.instruction_count} 条指令, INT13 读 {len(reads)} 次, 引导区改写事件 {len(events)} 个")
print("中断统计:", ', '.join(f"INT{n:02X}h x{v}" for n, v in sorted(ints.items())))
if cpu.unknown_opcodes:
    print("未实现指令:", cpu.unknown_opcodes)

print("\n-- INT 13h 读请求 (#指令 CH CL DH DL AL ES:BX -> LBA, AH回 CF) 最后 24 次 --")
for r in reads[-24:]:
    print(f"  #{r[0]:7d}  CH={r[1]:02X} CL={r[2]:02X} DH={r[3]:02X} DL={r[4]:02X} AL={r[5]:02X} "
          f"{r[6]:04X}:{r[7]:04X} -> LBA {r[8]}   CF={r[10]}")
lb = [r[8] for r in reads]
uniq = []
for v in lb:
    if not uniq or uniq[-1] != v:
        uniq.append(v)
print(f"  LBA 变化次数 {len(uniq)}, 最近 30 个: {uniq[-30:]}")

print(f"\n-- 引导区 7C00-7E00 改写事件 (最后 20 个) --")
for e in events[-20:]:
    print(f"  #{e[0]:6d}  {e[1]}  -> {e[2]:05X}: {e[3]:02X} -> {e[4]:02X}")

print(f"\n-- 最后 {TAIL} 条指令 (capstone 反汇编) --")
_rng = [a for a in sys.argv if a.startswith('--range=')]
if _rng:
    lo, hi = (int(x) for x in _rng[0].split('=')[1].split(','))
    window = [e for e in log if lo <= e[3]['n'] <= hi]
else:
    window = log[-TAIL:]
for cs, ip, raw, rg in window:
    ins = list(md.disasm(raw, (cs << 4) + ip, count=1))
    text = f"{ins[0].mnemonic} {ins[0].op_str}".strip() if ins else '??'
    print(f"  {cs:04X}:{ip:04X} {raw[:ins[0].size if ins else 6].hex(' '):<18} {text:<28}"
          f"AX={rg['ax']:04X} BX={rg['bx']:04X} CX={rg['cx']:04X} DX={rg['dx']:04X} "
          f"SI={rg['si']:04X} DI={rg['di']:04X} BP={rg['bp']:04X} DS={rg['ds']:04X} "
          f"ES={rg['es']:04X} F=c{rg['cf']}z{rg['zf']}d{rg['df']}")

CTL = ('j', 'ret', 'int', 'iret', 'loop', 'call', 'lcall', 'ljmp', 'jmp', 'lodis', 'sret', 'bt')
print(f"\n-- 译码长度自检: 本 CPU 的下一条 IP 与 capstone 长度不符之处 --")
bad = 0
for i in range(len(log) - 1):
    cs, ip, raw, _ = log[i]
    ncs, nip, _, _ = log[i + 1]
    ins = list(md.disasm(raw, (cs << 4) + ip, count=1))
    if not ins:
        continue
    m = ins[0].mnemonic
    if m.startswith(CTL):
        continue
    exp = (ip + ins[0].size) & 0xFFFF
    if ncs == cs and nip != exp:
        print(f"  #{i:6d} {cs:04X}:{ip:04X} {ins[0].bytes.hex(' ')}  {m} {ins[0].op_str}"
              f"   期望下条 {cs:04X}:{exp:04X}, 实际 {ncs:04X}:{nip:04X}")
        bad += 1
        if bad > 40:
            break
print("  无不符" if bad == 0 else f"  共 {bad} 处 (上面显示前 40)")

print("\n-- 屏幕 --")
try:
    for line in vm.gpu.get_text_content().splitlines():
        if line.strip():
            print("  |" + line[:78])
except Exception as e:
    print("  (无法读取屏幕)", e)
