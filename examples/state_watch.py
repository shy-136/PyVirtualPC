"""跟踪 IO.SYS 执行期间 ES/BX/DS 等状态的变化点, 定位缓冲区指针为何变成 0000:0000"""
import os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.stdout.reconfigure(encoding='utf-8', errors='replace')
from capstone import Cs, CS_ARCH_X86, CS_MODE_16
from vpc.vm import VirtualMachine

IMG = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, '..', 'floppy_images', 'dos33.img')
MAXSTEP = int(sys.argv[2]) if len(sys.argv) > 2 else 100000
FROM = int(sys.argv[3]) if len(sys.argv) > 3 else 5000
md = Cs(CS_ARCH_X86, CS_MODE_16)
WATCH = ('es', 'bx', 'bp', 'di', 'sp')

vm = VirtualMachine({'memory_mb': 16,
                     'disk_path': os.path.join(HERE, '..', 'disk_image'),
                     'floppy_path': IMG, 'use_gpu': False})
cpu = vm.cpu
vm.bios.post()
vm.bios.boot()
cpu.eip = 0x7C00
for s in ('cs', 'ds', 'es', 'ss'):
    cpu.seg_regs[s] = 0
cpu.regs['esp'] = 0x7C00
cpu.strict_unknown = False

prev = None
while not cpu.halted and cpu.instruction_count < MAXSTEP:
    ip, cs = cpu.eip, cpu.seg_regs['cs']
    lin = ((cs << 4) + ip) & 0xFFFFF
    raw = bytes(vm.memory.read_byte(lin + i) for i in range(12))
    cur = dict(n=cpu.instruction_count, cs=cs, ip=ip,
               es=cpu.seg_regs['es'], ds=cpu.seg_regs['ds'], ss=cpu.seg_regs['ss'],
               bx=cpu.regs['ebx'] & 0xFFFF, si=cpu.regs['esi'] & 0xFFFF,
               di=cpu.regs['edi'] & 0xFFFF, bp=cpu.regs['ebp'] & 0xFFFF,
               ax=cpu.regs['eax'] & 0xFFFF, sp=cpu.regs['esp'] & 0xFFFF)
    if cpu.instruction_count >= FROM and prev and any(cur[k] != prev[k] for k in WATCH):
        changed = [f'{k}={prev[k]:04X}->{cur[k]:04X}' for k in WATCH
                   if cur[k] != prev[k]]
        ins = list(md.disasm(prev['raw'], prev['ip'], count=1))
        txt = f'{ins[0].mnemonic} {ins[0].op_str}' if ins else '?'
        print(f'#{prev["n"]:6} {prev["cs"]:04X}:{prev["ip"]:04X} {prev["raw"][:6].hex(" ")}  {txt:<34} '
              + ' '.join(changed))
    cur['raw'] = raw
    prev = cur
    if not cpu.step():
        break

print('未实现指令:', cpu.unknown_opcodes)
