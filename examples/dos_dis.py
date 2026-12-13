"""反汇编真实 DOS 引导扇区 / 内核高段代码 (用 capstone 作参照, 校验自研 CPU)"""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.stdout.reconfigure(encoding='utf-8', errors='replace')
from capstone import Cs, CS_ARCH_X86, CS_MODE_16

IMG = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, '..', 'floppy_images', 'dos33.img')

data = open(IMG, 'rb').read()


def dis(buf, origin, start, end, label=''):
    md = Cs(CS_ARCH_X86, CS_MODE_16)
    md.detail = False
    print(f"\n===== {label} {start:04X}-{end:04X} (线性 {origin+start:05X}) =====")
    chunk = buf[start:end]
    for ins in md.disasm(chunk, origin + start):
        off = ins.address - origin
        print(f"  {off:04X}  {ins.bytes.hex(' '):<20} {ins.mnemonic} {ins.op_str}")


if __name__ == '__main__':
    # 引导扇区偏移 0x135 起是 LBA->CHS 与 INT13h 读取例程
    dis(data, 0x7C00, int(sys.argv[2], 16) if len(sys.argv) > 2 else 0x135,
        int(sys.argv[3], 16) if len(sys.argv) > 3 else 0x1BF, 'dos33 引导扇区')
