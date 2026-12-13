"""
调试内核加载后的执行
"""
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vpc.vm import VirtualMachine


def main():
    floppy_path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        'dos_floppy.img'
    )

    config = {
        'memory_mb': 64,
        'disk_path': os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'disk_image'),
        'disk_size_mb': 512,
        'floppy_path': floppy_path,
        'use_gpu': True,
        'max_instructions': 100_000,
    }

    vm = VirtualMachine(config)
    vm.bios.post()
    boot_info = vm.bios.boot()
    if not boot_info:
        print("No bootable device!")
        return

    vm.cpu.eip = 0x7C00
    vm.cpu.seg_regs['cs'] = 0x0000
    vm.cpu.seg_regs['ds'] = 0x0000
    vm.cpu.seg_regs['es'] = 0x0000
    vm.cpu.seg_regs['ss'] = 0x0000
    vm.cpu.regs['esp'] = 0x7C00

    # Run until we hit the JMP FAR to kernel (look for EA 00 05 00 00)
    print("=== Running boot sector until kernel jump ===")
    for i in range(10000):
        cpu = vm.cpu
        eip = cpu.eip
        cs = cpu.seg_regs['cs']
        linear = (cs << 4) + eip

        # Check for JMP FAR 0x0000:0x0500 (EA 00 05 00 00)
        raw = bytes([cpu.memory.read_byte(linear + j) for j in range(5)])
        if raw == bytes([0xEA, 0x00, 0x05, 0x00, 0x00]):
            print(f"[{i}] Found JMP FAR 0x0000:0x0500 at CS:IP={cs:04X}:{eip:04X}")
            cpu.step()  # Execute the jump
            print(f"After jump: CS:IP={cpu.seg_regs['cs']:04X}:{cpu.eip:04X}")
            break

        if cpu.halted:
            print(f"CPU HALTED at instruction {i}")
            break

        cpu.step()

    # Now trace kernel execution
    print("\n=== TRACING KERNEL EXECUTION (first 100 instructions) ===\n")
    for i in range(100):
        cpu = vm.cpu
        eip = cpu.eip
        cs = cpu.seg_regs['cs']
        ds = cpu.seg_regs['ds']
        eax = cpu.regs['eax']
        ebx = cpu.regs['ebx']
        ecx = cpu.regs['ecx']
        edx = cpu.regs['edx']
        esi = cpu.regs['esi']
        edi = cpu.regs['edi']
        esp = cpu.regs['esp']

        linear = (cs << 4) + eip
        raw = bytes([cpu.memory.read_byte(linear + j) for j in range(min(15, 15))])
        hex_bytes = ' '.join(f'{b:02X}' for b in raw[:8])

        print(f"[K{i:3d}] CS:IP={cs:04X}:{eip:04X}  "
              f"EAX={eax:08X} EBX={ebx:08X} ECX={ecx:08X} EDX={edx:08X}  "
              f"SI={esi:04X} DI={edi:04X} SP={esp:04X}  "
              f"DS={ds:04X}  [{hex_bytes}]")

        if cpu.halted:
            print("CPU HALTED")
            break

        try:
            cpu.step()
        except Exception as ex:
            print(f"EXCEPTION: {ex}")
            import traceback
            traceback.print_exc()
            break

    # Dump screen
    print("\n=== SCREEN CONTENT ===")
    content = vm.gpu.get_text_content()
    print(content)

    # Dump kernel memory
    print("\n=== KERNEL AT 0x0500 (first 64 bytes) ===")
    k = bytes([vm.memory.read_byte(0x0500 + i) for i in range(64)])
    for i in range(0, 64, 16):
        hex_str = ' '.join(f'{b:02X}' for b in k[i:i+16])
        ascii_str = ''.join(chr(b) if 32 <= b < 127 else '.' for b in k[i:i+16])
        print(f"  {0x0500+i:05X}: {hex_str}  {ascii_str}")


if __name__ == '__main__':
    main()
