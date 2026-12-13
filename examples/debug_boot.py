"""
调试软盘引导 - 追踪前 N 条指令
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
        'max_instructions': 500_000,
    }

    vm = VirtualMachine(config)

    # Run POST and boot
    vm.bios.post()
    boot_info = vm.bios.boot()
    if not boot_info:
        print("No bootable device!")
        return

    # Set CPU initial state
    vm.cpu.eip = 0x7C00
    vm.cpu.seg_regs['cs'] = 0x0000
    vm.cpu.seg_regs['ds'] = 0x0000
    vm.cpu.seg_regs['es'] = 0x0000
    vm.cpu.seg_regs['ss'] = 0x0000
    vm.cpu.regs['esp'] = 0x7C00

    # Trace first 30 instructions only (brief)
    print("\n=== TRACING FIRST 30 INSTRUCTIONS ===\n")
    for i in range(30):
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

        # Read the bytes at CS:EIP
        linear = (cs << 4) + eip
        raw = bytes([cpu.memory.read_byte(linear + j) for j in range(min(15, 15))])
        hex_bytes = ' '.join(f'{b:02X}' for b in raw[:8])

        print(f"[{i:4d}] CS:IP={cs:04X}:{eip:04X}  "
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
            break

    # Continue running until halt or limit
    print("\n=== CONTINUING EXECUTION ===")
    vm.running = True
    vm.cpu.halted = False
    try:
        while vm.running and not vm.cpu.halted:
            vm.cpu.step()
    except Exception as ex:
        print(f"Exception: {ex}")

    # Dump screen content
    print("\n=== SCREEN CONTENT ===")
    content = vm.gpu.get_text_content()
    print(repr(content))
    print("\n=== SCREEN (formatted) ===")
    print(content)

    # Dump memory at 0x0500 (loaded kernel)
    print("\n=== MEMORY AT 0x0500 (kernel entry) ===")
    k = bytes([vm.memory.read_byte(0x0500 + i) for i in range(32)])
    print(' '.join(f'{b:02X}' for b in k))

    print(f"\nTotal instructions: {vm.cpu.instruction_count}")
    print(f"CPU halted: {vm.cpu.halted}")
    print(f"Final EIP: 0x{vm.cpu.eip:08X}")


if __name__ == '__main__':
    main()
