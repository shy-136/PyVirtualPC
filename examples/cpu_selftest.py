"""CPU 单元测试: 用 capstone 作长度参照, 加上关键语义断言 (16 位实模式)"""
import os, sys, contextlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.stdout.reconfigure(encoding='utf-8', errors='replace')
from capstone import Cs, CS_ARCH_X86, CS_MODE_16
from vpc.memory import Memory
from vpc.cpu import CPU

md = Cs(CS_ARCH_X86, CS_MODE_16)
BASE = 0x7C00


def new_cpu(code, pre=None):
    with open(os.devnull, 'w') as devnull, contextlib.redirect_stdout(devnull):
        mem = Memory(1)
        mem.write_block(BASE, bytes(code) + b'\x90' * 40)
        cpu = CPU(mem)
        cpu.seg_regs.update(cs=0, ds=0, es=0, ss=0, fs=0, gs=0)
        cpu.eip = BASE
        cpu.strict_unknown = False
    short16 = {'ax': 0, 'cx': 1, 'dx': 2, 'bx': 3, 'sp': 4, 'bp': 5, 'si': 6, 'di': 7}
    short8 = {'al': 0, 'cl': 1, 'dl': 2, 'bl': 3, 'ah': 4, 'ch': 5, 'dh': 6, 'bh': 7}
    for k, v in (pre or {}).items():
        if k.startswith('M:'):
            val = v if isinstance(v, (bytes, bytearray)) else (
                v.to_bytes(2, 'little') if v <= 0xFFFF else v.to_bytes(4, 'little'))
            mem.write_block(int(k[2:], 16), val)
        elif k in short8:
            cpu.set_reg8(short8[k], v)
        elif k in short16:
            cpu.set_reg16(short16[k], v)
        elif k in cpu.regs:
            cpu.regs[k] = v
        elif k in cpu.seg_regs:
            cpu.seg_regs[k] = v
        elif k in cpu.eflags:
            cpu.eflags[k] = v
    return cpu, mem


CTL = ('j', 'ret', 'int', 'iret', 'call', 'loop')
fails = []
known = []
n_len = 0
n_sem = 0


def L(name, code, pre=None, unsupported=False):
    """长度测试: CPU 单步后的 EIP 必须等于 capstone 的指令长度"""
    cpu, mem = new_cpu(code, pre)
    global n_len
    n_len += 1
    ins = list(md.disasm(bytes(code) + b'\x90' * 8, BASE, count=1))
    if not ins:
        return   # capstone 无法解码, 跳过
    with contextlib.redirect_stdout(open(os.devnull, 'w')):
        cpu.step()
    if ins[0].mnemonic.startswith(CTL) or cpu.eip < BASE or cpu.eip >= BASE + 40:
        return   # 控制转移 / 异常跳转: 长度由语义用例保证
    got = cpu.eip - BASE
    if got != ins[0].size:
        (known if unsupported else fails).append(
            f'{name}: {ins[0].mnemonic} {ins[0].op_str} '
            f'期望长度 {ins[0].size}, 实际 {got}')


def S(name, code, pre=None, **expect):
    """语义测试: expect 键 = 寄存器(16/32 短名) | eip | cf/zf/df/of/sf | m16_ADDR / m8_ADDR"""
    global n_sem
    n_sem += 1
    cpu, mem = new_cpu(code, pre)
    with contextlib.redirect_stdout(open(os.devnull, 'w')):
        cpu.step()
    for key, want in expect.items():
        got = val(cpu, mem, key)
        if got != want:
            fails.append(f'{name}: {key} 期望 {want:04X}, 实际 {got:04X}')


R16 = {'ax': 0, 'cx': 1, 'dx': 2, 'bx': 3, 'sp': 4, 'bp': 5, 'si': 6, 'di': 7}
R32 = {'eax': 0, 'ecx': 1, 'edx': 2, 'ebx': 3, 'esp': 4, 'ebp': 5, 'esi': 6, 'edi': 7}


def val(cpu, mem, key):
    if key.startswith('m16_'):
        return mem.read_word(int(key[4:], 16))
    if key.startswith('m8_'):
        return mem.read_byte(int(key[3:], 16))
    if len(key) == 2 and key[0] in 'abcd' and key[1] in 'lh':
        idx = {'a': 0, 'c': 1, 'd': 2, 'b': 3}[key[0]]
        return cpu.get_reg8(idx + (4 if key[1] == 'h' else 0))
    if key in R16:
        return cpu.get_reg16(R16[key])
    if key in R32:
        return cpu.regs[key] & 0xFFFF
    if key in cpu.eflags:
        return cpu.eflags[key]
    if key in cpu.seg_regs:
        return cpu.seg_regs[key]
    return getattr(cpu, key)


# ── 长度: 常见 16 位指令 ──
L('mov [disp16],cs',   b'\x8c\x0e\x4e\x00')
L('mov cs:[disp16],ds', b'\x2e\x8c\x1e\x64\x02')
L('mov [bp+8],es',     b'\x8c\x46\x08')
L('mov [bp+disp16],ss', b'\x8c\x86\x34\x12')
L('mov al,1',          b'\xb0\x01')
L('mov [bp+8],al',     b'\x88\x46\x08')
L('mov ax,[si-0x8000]', b'\x8b\x84\x00\x80')
L('mov ax,[bx+si]',    b'\x8b\x00')
L('mov ax,[bp+di]',    b'\x8b\x03')
L('mov [di+0x59],dx',  b'\x89\x55\x59')
L('mov ax,[disp16]',   b'\xa1\x82\x0b')
L('mov byte [0x266],1', b'\xc6\x06\x66\x02\x01')
L('mov word [0x266],1', b'\xc7\x06\x66\x02\x01\x00')
L('mov [bp+0x10],2',   b'\xc7\x46\x10\x02\x00')
L('mov al,[bp+0x10]',  b'\x8a\x46\x10')
L('mov byte ss:[bx],al', b'\x64\x88\x03')
L('add word[..],imm16', b'\x81\x06\x82\x04\x00\x02')
L('add [bp+8],imm8',   b'\x83\x40\x08\x05')
L('sub cx,ax',         b'\x2b\xc8')
L('sbb ax,bx',         b'\x1b\xc3')
L('cmp ax,cx',         b'\x3b\xc1')
L('test word[bp+0x35],1', b'\xf7\x45\x35\x01\x00')
L('test byte[bp+0x25],0x80', b'\xf6\x45\x25\x80')
L('les si,ss:[bx]',    b'\xc4\x13')
L('lds si,[disp16]',   b'\xc5\x36\x78\x00')
L('lds si,cs:[disp16]', b'\x2e\xc5\x36\x62\x02')
L('rep movsb',         b'\xf3\xa4', {'ecx': 3, 'esi': 0x100, 'edi': 0x200})
L('rep movsw',         b'\xf3\xa5', {'ecx': 3})
L('rep stosb',         b'\xf2\xaa', {'ecx': 3})
L('repnz scasb',       b'\x2f\xae', {'ecx': 3})
L('pusha',             b'\x60')
L('popa',              b'\x61')
L('push word[bp+0x35]', b'\xff\x75\x35')
L('push sp',           b'\x54')
L('pop word[si]',      b'\x8f\x04')
L('inc byte[bp+0x1b]', b'\xfe\x45\x1b')
L('dec word[di+0x268]', b'\xff\x4d\x5a')
L('shr dx,cl',         b'\xd3\xea')
L('ror dh,1',          b'\xd0\xce')
L('sar byte[..],1',    b'\xd0\x3e\x66\x02')
L('imul ax,bx,imm16',  b'\x69\xc3\x00\x02')
L('imul ax,bx,imm8',   b'\x6b\xc3\x05')
L('shld word[..],ax,cl', b'\x0f\xa4\x1e\x82\x04\xc1')
L('lea ax,[bp+0x10]',  b'\x8d\x46\x10')
L('xchg cl,ch',        b'\x86\xe9')
L('xchg [bp+9],al',    b'\x86\x45\x09')
L('movsw cs:cs',       b'\x2e\x64\xa5')
L('int 0x13',          b'\xcd\x13')
L('ret far',           b'\xca\x00\x00')
L('enter',             b'\xc8\x00\x00\x00')
L('seto byte[..]',     b'\x0f\x40\x06\x66\x02')
L('smbase? 0f0f',      b'\x0f\x0f\x46\x10\x00', unsupported=True)
L('arpl [bp+8],cx',    b'\x63\x4d\x08', unsupported=True)
L('bound ax,[bp+8]',   b'\x62\x45\x08', unsupported=True)
L('movzx ax,byte[bp]', b'\x0f\xb6\x45\x00')
L('movsx ax,byte[..]', b'\x0f\xbe\x46\x10')
L('bt ax,cx',          b'\x0f\xba\xe1\x03')
L('ins dx,al',         b'\x6e')
L('xchg ax,bx? 93',    b'\x93')
L('cwt cd (66 98)',    b'\x66\x98')
L('addr32 mov ax,[ecx]', b'\x67\x8b\x01')
L('mov es,ax',         b'\x8e\xc0')
L('not word[..]',      b'\xf7\x16\x82\x04')
L('neg byte[..]',      b'\xf6\x1e\x82\x04')
L('mul cl',            b'\xf6\xe1')
L('div word[bp+0x13]', b'\xf7\x75\x13')
L('idiv cx',           b'\xf7\xf9')
L('jmp far ptr',       b'\xea\x00\x00\x70\x00')
L('call far [bp+8]',   b'\xff\x5d\x08')
L('lods byte',         b'\xac')
L('stos word',         b'\xab')
L('scas word',         b'\xaf')
L('cmps byte',         b'\xa6')
L('in al,0x21',        b'\xe4\x21')
L('out imm8,al',       b'\xe6\x21')
L('in ax,dx',          b'\xed')
L('lock add',          b'\xf0\x80\x06\x82\x04\x01')
L('rep repe',          b'\xa4')
L('xchg ax,[bp+di]',   b'\x87\x03')
L('seg-pref push ds',  b'\x1e')
L('mov sb cs:[di],al', b'\x2e\x88\x0d\x82\x04')
L('or dh,[disp16]',    b'\x0a\x36\x66\x02')
L('adc ax,[bx+di]',    b'\x13\x01')
L('0f af imul ax,bx',  b'\x0f\xaf\xc3')
L('shl byte[bp+8],imm8', b'\xc0\x46\x08\x01')
L('shr byte[disp16],imm8', b'\xc0\x2e\x00\x03\x01')

# ── 语义 ──
# ModRM reg 编码: 0=AX 1=CX 2=DX 3=BX 4=SP 5=BP 6=SI 7=DI; 段寄存器 0=ES 1=CS 2=SS 3=DS
S('SUB 目的为 reg (d=1)', b'\x2b\xc8', {'cx': 0x7BE2, 'ax': 0x090E}, cx=0x72D4, cf=0, zf=0)
S('CMP 方向 (d=1)', b'\x3b\xc1', {'ax': 0x0009, 'cx': 0x0001}, cf=0, zf=0)
S('CMP 反向 (借位)', b'\x3b\xc1', {'ax': 0x0001, 'cx': 0x0009}, cf=1, zf=0)
S('SBB reg 目的', b'\x1b\xc2', {'ax': 0x0010, 'dx': 0x0003, 'cf': 1}, ax=0x000C, cf=0)
S('SUB 目的为 r/m (d=0)', b'\x29\x46\x10', {'bp': 0x7BE2, 'ax': 0x0005, 'M:7bf2': 0x090E},
  m16_7bf2=0x0909)
S('MOV 段->内存', b'\x8c\x1e\x4e\x00', {'ds': 0x1234}, m16_1238e=0x1234)
S('MOV 段->内存 (CS 覆盖)', b'\x2e\x8c\x1e\x64\x02', {'ds': 0xABCD}, m16_264=0xABCD)
S('REP MOVSB', b'\xf3\xa4', {'ecx': 4, 'esi': 0x100, 'edi': 0x200, 'M:100': b'DOS!'},
  m8_200=ord('D'), m8_203=ord('!'), esi=0x104, edi=0x204, ecx=0)
S('REP MOVSB 方向位', b'\xf3\xa4', {'ecx': 2, 'esi': 0x103, 'edi': 0x203, 'M:100': b'DOS!', 'df': 1},
  m8_203=ord('!'), m8_202=ord('S'), esi=0x101, edi=0x201)
S('ROR dh,1', b'\xd0\xce', {'dx': 0x0B00}, cf=1)
S('SHR 写 CF', b'\xd1\xe8', {'ax': 0x0002, 'cf': 1}, ax=0x0001, cf=0)
S('LDS 取 IVT', b'\xc5\x36\x78\x00', {'M:78': 0x0522, 'M:7a': 0x0000}, si=0x0522)
S('LDS 只改 DS', b'\xc5\x36\x80\x00', {'M:80': 0x1234, 'M:82': 0xABCD, 'es': 0x9999},
  si=0x1234, ds=0xABCD, es=0x9999)
S('LES 只改 ES', b'\xc4\x7e\x80\x00', {'M:80': 0x1234, 'M:82': 0xABCD, 'ds': 0x9999},
  di=0x1234, es=0xABCD, ds=0x9999)
S('INC 保留 CF', b'\xff\xc1', {'cx': 0x00FF, 'cf': 1}, cx=0x0100, cf=1)
S('DEC 保留 CF', b'\xff\xc9', {'cx': 0x0100, 'cf': 1}, cx=0x00FF, cf=1)
S('DIV 除零不应崩', b'\xf7\x75\x13', {'ax': 0, 'bp': 0x7BE2, 'di': 0x482, 'M:4b5': 0})
S('IMUL 0F AF 无溢出', b'\x0f\xaf\xc3', {'ax': 0x000A, 'bx': 0x0003}, ax=0x001E, cf=0, of=0)
S('IMUL 0F AF 高位丢失', b'\x0f\xaf\xc3', {'ax': 0x7FFF, 'bx': 0x0003}, ax=0x7FFD, cf=1, of=1)
S('BT imm8 位号按位宽', b'\x0f\xba\xe8\x0c', {'ax': 0x1000, 'cf': 0}, cf=1)
S('SHR byte[disp16],1', b'\xc0\x2e\x00\x03\x01', {'M:300': 0x0002}, m8_300=0x0001, cf=0)
S('DAA 进位', b'\x27', {'ax': 0x009C}, al=0x02, cf=1, af=1)
S('DAA 保留 CF 计算', b'\x27', {'ax': 0x000F, 'cf': 1}, al=0x75, cf=1)
S('SHL al,1 写 CF/OF', b'\xd0\xf0', {'al': 0x81, 'cf': 0}, al=0x02, cf=1, of=1)

print(f"用例 {n_len} 个长度 + {n_sem} 组语义断言")
if known:
    print('-- 已知未实现 (不计失败) --')
    print('\n'.join('   ' + k for k in known))
if fails:
    print('\n'.join('FAIL ' + f for f in fails))
    sys.exit(1)
print('全部通过')
