"""检查软盘镜像: FAT12 引导扇区 / BPB / 根目录 / FAT"""
import struct, sys
sys.stdout.reconfigure(encoding='utf-8', errors='replace')

def u16(b, o): return struct.unpack_from('<H', b, o)[0]
def u32(b, o): return struct.unpack_from('<I', b, o)[0]

def inspect(path):
    data = open(path, 'rb').read()
    b = data[:512]
    print('=' * 60)
    print(f"{path}  ({len(data)} bytes = {len(data)//512} sectors)")
    print(f"  JMP {b[0]:02X} {b[1]:02X} {b[2]:02X}   OEM {b[3:11]!r}")
    byts = u16(b, 11); spc = b[13]; res = u16(b, 14); nfat = b[16]
    rootent = u16(b, 17); totsec = u16(b, 19) or u32(b, 32)
    media = b[21]; fatsz = u16(b, 22) or u32(b, 36)
    spt = u16(b, 24); heads = u16(b, 26); hidd = u32(b, 28)
    print(f"  BytsPerSec={byts} SecPerClus={spc} RsvdSec={res} Fats={nfat} RootEnt={rootent}")
    print(f"  TotSec={totsec} Media={media:02X} FatSize={fatsz} SecPerTrk={spt} Heads={heads} Hidden={hidd}")
    print(f"  Signature={b[510]:02X}:{b[511]:02X}  {'OK' if b[510:512]==bytes([0x55,0xAA]) else 'MISSING'}")
    if byts != 512 or media not in (0xF0, 0xF9):
        print("  !! 非标准软盘参数"); return
    root_lba = res + nfat * fatsz
    data_lba = root_lba + (rootent * 32 + 511) // 512
    print(f"  root dir LBA={root_lba}, data LBA={data_lba}")
    fat = data[byts:byts + fatsz * byts]
    def fatent(n):
        off = n + (n >> 1)
        v = fat[off] | (fat[off + 1] << 8)
        return (v & 0x0FFF) if (n & 1) else (v & 0x0FFF) if False else ((v >> 4) & 0xFFF if (n & 1) else (v & 0xFFF))
    print(f"  FAT[0]={fatent(0):03X} FAT[1]={fatent(1):03X} FAT[2]={fatent(2):03X} FAT[3]={fatent(3):03X}")
    print("  -- 根目录 --")
    root_base = root_lba * byts
    files = []
    for i in range(rootent):
        e = data[root_base + i * 32: root_base + i * 32 + 32]
        if e[0] == 0x00: break
        if e[0] == 0xE5 or e[11] == 0x0F: continue
        name = e[0:8].rstrip(b' ').decode('ascii', 'replace')
        ext = e[8:11].rstrip(b' ').decode('ascii', 'replace')
        clus = u16(e, 26); size = u32(e, 28)
        files.append((name, ext, clus, size, e[11]))
        print(f"   {name:<11}.{ext:<4} clus={clus:<5} size={size:<9} attr={e[11]:02X}")
    print(f"  ({len(files)} 个条目)")

for p in sys.argv[1:]:
    inspect(p)
