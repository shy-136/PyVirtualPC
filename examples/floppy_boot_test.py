"""
从软盘镜像启动 MS-DOS 测试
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

    if not os.path.exists(floppy_path):
        print(f"错误: 软盘镜像不存在: {floppy_path}")
        print("请先运行: python tools/make_dos_floppy.py")
        return

    config = {
        'memory_mb': 64,
        'disk_path': os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'disk_image'),
        'disk_size_mb': 512,
        'floppy_path': floppy_path,
        'use_gpu': True,
        'max_instructions': 1_000_000,
    }

    vm = VirtualMachine(config)
    vm.power_on()

    # Dump screen content after boot
    print("\n" + "=" * 60)
    print("  SCREEN CONTENT")
    print("=" * 60)
    content = vm.gpu.get_text_content()
    print(content)
    print("=" * 60)


if __name__ == '__main__':
    main()
