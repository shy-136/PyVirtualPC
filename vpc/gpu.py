"""
显卡模拟模块 - GPU / VGA Graphics Simulation
=============================================
模拟 VGA 兼容显卡，支持:
  - 文本模式 (80x25, 16色)
  - 图形模式 (320x200x256, 640x480x16)
  - 帧缓冲区
  - 基本 VGA 寄存器
  - 窗口显示 (pygame 或终端)

VGA 显存布局:
  文本模式: 0xB8000
    每个字符 2 字节: [ASCII码] [属性(前景色|背景色<<4)]
  图形模式: 0xA0000
    每个像素 1 字节 (256色) 或 4 位平面 (16色)
"""

import struct
import os
import sys


# VGA 16 色调色板 (R, G, B)
VGA_PALETTE_16 = [
    (0x00, 0x00, 0x00),  # 0: 黑
    (0x00, 0x00, 0xAA),  # 1: 蓝
    (0x00, 0xAA, 0x00),  # 2: 绿
    (0x00, 0xAA, 0xAA),  # 3: 青
    (0xAA, 0x00, 0x00),  # 4: 红
    (0xAA, 0x00, 0xAA),  # 5: 紫
    (0xAA, 0x55, 0x00),  # 6: 棕
    (0xAA, 0xAA, 0xAA),  # 7: 浅灰
    (0x55, 0x55, 0x55),  # 8: 深灰
    (0x55, 0x55, 0xFF),  # 9: 浅蓝
    (0x55, 0xFF, 0x55),  # A: 浅绿
    (0x55, 0xFF, 0xFF),  # B: 浅青
    (0xFF, 0x55, 0x55),  # C: 浅红
    (0xFF, 0x55, 0xFF),  # D: 浅紫
    (0xFF, 0xFF, 0x55),  # E: 黄
    (0xFF, 0xFF, 0xFF),  # F: 白
]

# 标准 VGA 256 色调色板 (简化版 - 6x6x6 色立方 + 灰度)
def _generate_256_palette():
    """生成 256 色调色板"""
    palette = []
    # 0-15: 标准 16 色
    palette.extend(VGA_PALETTE_16)
    # 16-231: 6x6x6 色立方
    for r in range(6):
        for g in range(6):
            for b in range(6):
                palette.append((r * 51, g * 51, b * 51))
    # 232-255: 灰度渐变
    for i in range(24):
        v = int(i * 255 / 23)
        palette.append((v, v, v))
    return palette

VGA_PALETTE_256 = _generate_256_palette()


class GPU:
    """VGA 兼容显卡模拟器"""

    # 显示模式
    MODE_TEXT_80x25 = 0x03      # 文本模式 80x25, 16色
    MODE_GRAPHICS_320x200 = 0x13  # 图形模式 320x200, 256色
    MODE_GRAPHICS_640x480 = 0x12  # 图形模式 640x480, 16色

    # VGA 显存地址
    TEXT_MEM_ADDR = 0xB8000
    GRAPHIC_MEM_ADDR = 0xA0000

    def __init__(self, memory, use_pygame=True):
        """
        初始化 GPU。

        Args:
            memory: Memory 实例
            use_pygame: 是否使用 pygame 显示窗口
        """
        self.memory = memory
        self.mode = self.MODE_TEXT_80x25
        self.current_page = 0

        # 文本模式状态
        self.cursor_x = 0
        self.cursor_y = 0
        self.cursor_visible = True
        self.current_attr = 0x07  # 浅灰 on 黑

        # 图形模式状态
        self.palette = list(VGA_PALETTE_256)

        # 帧缓冲 (用于截图和导出)
        self.framebuffer = None
        self.fb_width = 0
        self.fb_height = 0

        # pygame 窗口
        self.use_pygame = use_pygame
        self.screen = None
        self.pygame_available = False

        if use_pygame:
            self._init_pygame()

        # 设置初始文本模式
        self.set_mode(self.MODE_TEXT_80x25)
        print(f"[显卡] VGA 显卡初始化完成 (pygame={'可用' if self.pygame_available else '不可用'})")

    def _init_pygame(self):
        """尝试初始化 pygame"""
        try:
            import pygame
            pygame.init()
            self.pygame_available = True
        except ImportError:
            self.pygame_available = False
            print("[显卡] pygame 未安装，图形输出将仅限终端模式")

    def set_mode(self, mode):
        """
        设置显示模式 (INT 10h, AH=00h)

        Args:
            mode: VGA 模式号
        """
        self.mode = mode

        if mode == self.MODE_TEXT_80x25:
            self.text_cols = 80
            self.text_rows = 25
            self.char_width = 8
            self.char_height = 16
            self.pixel_width = self.text_cols * self.char_width
            self.pixel_height = self.text_rows * self.char_height
            print(f"[显卡] 切换到文本模式: {self.text_cols}x{self.text_rows}")
        elif mode == self.MODE_GRAPHICS_320x200:
            self.pixel_width = 320
            self.pixel_height = 200
            self.bpp = 8  # 256 色
            print(f"[显卡] 切换到图形模式: 320x200x256")
        elif mode == self.MODE_GRAPHICS_640x480:
            self.pixel_width = 640
            self.pixel_height = 480
            self.bpp = 4  # 16 色
            print(f"[显卡] 切换到图形模式: 640x480x16")

        # 创建帧缓冲
        self.framebuffer = bytearray(self.pixel_width * self.pixel_height * 4)  # RGBA
        self.fb_width = self.pixel_width
        self.fb_height = self.pixel_height

        # 更新 pygame 窗口
        if self.pygame_available:
            self.screen = pygame.display.set_mode(
                (self.pixel_width, self.pixel_height),
                pygame.RESIZABLE
            )
            pygame.display.set_caption("PyVirtualPC - VGA Display")

    def write_text(self, char, attr=None, x=None, y=None):
        """
        在文本模式写入字符。

        Args:
            char: 字符 (ASCII 码或字符)
            attr: 属性字节 (前景色 | 背景色<<4)，None 使用当前属性
            x, y: 光标位置，None 使用当前光标
        """
        if self.mode != self.MODE_TEXT_80x25:
            return

        if isinstance(char, str):
            char = ord(char[0]) if char else 0x20

        if attr is None:
            attr = self.current_attr
        if x is None:
            x = self.cursor_x
        if y is None:
            y = self.cursor_y

        # 写入 VGA 文本显存
        offset = (y * self.text_cols + x) * 2
        vga_offset = self.TEXT_MEM_ADDR + offset - 0xA0000  # 相对 VGA 起始

        # 写入内存的 VGA 区域
        if 0 <= vga_offset < len(self.memory.vga_memory) - 1:
            self.memory.vga_memory[vga_offset] = char & 0xFF
            self.memory.vga_memory[vga_offset + 1] = attr & 0xFF

        # 更新光标
        self.cursor_x = x + 1
        if self.cursor_x >= self.text_cols:
            self.cursor_x = 0
            self.cursor_y += 1
        if self.cursor_y >= self.text_rows:
            self.scroll_up()
            self.cursor_y = self.text_rows - 1

    def scroll_up(self, lines=1):
        """向上滚动屏幕"""
        if self.mode != self.MODE_TEXT_80x25:
            return

        # 移动显存内容
        for row in range(self.text_rows - lines):
            src_offset = (row + lines) * self.text_cols * 2
            dst_offset = row * self.text_cols * 2
            for col in range(self.text_cols * 2):
                src_addr = self.TEXT_MEM_ADDR + src_offset + col - 0xA0000
                dst_addr = self.TEXT_MEM_ADDR + dst_offset + col - 0xA0000
                if (0 <= src_addr < len(self.memory.vga_memory) and
                    0 <= dst_addr < len(self.memory.vga_memory)):
                    self.memory.vga_memory[dst_addr] = self.memory.vga_memory[src_addr]

        # 清空最后一行
        last_row_offset = (self.text_rows - lines) * self.text_cols * 2
        for col in range(self.text_cols):
            offset = last_row_offset + col * 2
            addr = self.TEXT_MEM_ADDR + offset - 0xA0000
            if 0 <= addr < len(self.memory.vga_memory) - 1:
                self.memory.vga_memory[addr] = 0x20      # 空格
                self.memory.vga_memory[addr + 1] = 0x07   # 属性

    def write_string(self, text, attr=None, x=None, y=None):
        """写入字符串"""
        for ch in text:
            self.write_text(ch, attr, x, y)
            if x is not None:
                x += 1
                if x >= self.text_cols:
                    x = 0
                    if y is not None:
                        y += 1

    def set_cursor_pos(self, x, y):
        """设置光标位置 (INT 10h, AH=02h)"""
        self.cursor_x = x
        self.cursor_y = y

    def get_cursor_pos(self):
        """获取光标位置"""
        return (self.cursor_x, self.cursor_y)

    def set_pixel(self, x, y, color_index):
        """在图形模式设置像素"""
        if self.mode == self.MODE_GRAPHICS_320x200:
            offset = y * 320 + x
            vga_addr = self.GRAPHIC_MEM_ADDR + offset - 0xA0000
            if 0 <= vga_addr < len(self.memory.vga_memory):
                self.memory.vga_memory[vga_addr] = color_index & 0xFF
        elif self.mode == self.MODE_GRAPHICS_640x480:
            # 16 色模式: 每字节 2 像素
            offset = y * 320 + x // 2
            vga_addr = self.GRAPHIC_MEM_ADDR + offset - 0xA0000
            if 0 <= vga_addr < len(self.memory.vga_memory):
                if x % 2 == 0:
                    self.memory.vga_memory[vga_addr] = (
                        (self.memory.vga_memory[vga_addr] & 0x0F) |
                        ((color_index & 0x0F) << 4)
                    )
                else:
                    self.memory.vga_memory[vga_addr] = (
                        (self.memory.vga_memory[vga_addr] & 0xF0) |
                        (color_index & 0x0F)
                    )

    def get_pixel(self, x, y):
        """获取像素颜色"""
        if self.mode == self.MODE_GRAPHICS_320x200:
            offset = y * 320 + x
            vga_addr = self.GRAPHIC_MEM_ADDR + offset - 0xA0000
            if 0 <= vga_addr < len(self.memory.vga_memory):
                return self.memory.vga_memory[vga_addr]
        return 0

    def render_frame(self):
        """将显存内容渲染到帧缓冲"""
        if self.mode == self.MODE_TEXT_80x25:
            self._render_text_mode()
        elif self.mode in (self.MODE_GRAPHICS_320x200, self.MODE_GRAPHICS_640x480):
            self._render_graphics_mode()

    def _render_text_mode(self):
        """文本模式渲染"""
        if not self.framebuffer:
            return

        for row in range(self.text_rows):
            for col in range(self.text_cols):
                offset = (row * self.text_cols + col) * 2
                vga_addr = self.TEXT_MEM_ADDR + offset - 0xA0000
                if 0 <= vga_addr < len(self.memory.vga_memory) - 1:
                    char = self.memory.vga_memory[vga_addr]
                    attr = self.memory.vga_memory[vga_addr + 1]
                else:
                    char = 0x20
                    attr = 0x07

                fg = attr & 0x0F
                bg = (attr >> 4) & 0x0F
                fg_color = VGA_PALETTE_16[fg]
                bg_color = VGA_PALETTE_16[bg]

                # 填充字符区域 (简化: 整个字符块用同一颜色)
                for py in range(self.char_height):
                    for px in range(self.char_width):
                        x = col * self.char_width + px
                        y = row * self.char_height + py
                        if x < self.fb_width and y < self.fb_height:
                            fb_offset = (y * self.fb_width + x) * 4
                            # 简单判断: 字符中心区域用前景色，边缘用背景色
                            if 1 <= px < self.char_width - 1 and 2 <= py < self.char_height - 2:
                                color = fg_color
                            else:
                                color = bg_color
                            self.framebuffer[fb_offset] = color[0]
                            self.framebuffer[fb_offset + 1] = color[1]
                            self.framebuffer[fb_offset + 2] = color[2]
                            self.framebuffer[fb_offset + 3] = 255

    def _render_graphics_mode(self):
        """图形模式渲染"""
        if not self.framebuffer:
            return

        for y in range(min(self.pixel_height, self.fb_height)):
            for x in range(min(self.pixel_width, self.fb_width)):
                color_idx = self.get_pixel(x, y)
                if color_idx < len(self.palette):
                    r, g, b = self.palette[color_idx]
                else:
                    r = g = b = 0
                fb_offset = (y * self.fb_width + x) * 4
                self.framebuffer[fb_offset] = r
                self.framebuffer[fb_offset + 1] = g
                self.framebuffer[fb_offset + 2] = b
                self.framebuffer[fb_offset + 3] = 255

    def update_display(self):
        """更新 pygame 显示窗口"""
        if not self.pygame_available or not self.screen:
            return

        import pygame
        import numpy as np

        self.render_frame()

        if self.framebuffer:
            # 将帧缓冲转为 pygame Surface
            surface = pygame.surfarray.make_surface(
                np.frombuffer(self.framebuffer, dtype=np.uint8)
                .reshape(self.fb_height, self.fb_width, 4)[:, :, :3]
                .transpose(1, 0, 2)
            )
            self.screen.blit(pygame.transform.scale(surface, self.screen.get_size()), (0, 0))
            pygame.display.flip()

            # 处理 pygame 事件
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    self.close()

    def save_screenshot(self, filepath):
        """保存截图为 BMP 文件"""
        self.render_frame()
        if not self.framebuffer:
            return

        # 写简单的 BMP 文件
        width = self.fb_width
        height = self.fb_height
        row_size = (width * 3 + 3) & ~3  # 4 字节对齐
        pixel_data_size = row_size * height
        file_size = 54 + pixel_data_size

        with open(filepath, 'wb') as f:
            # BMP 文件头
            f.write(b'BM')
            f.write(struct.pack('<I', file_size))
            f.write(struct.pack('<HH', 0, 0))
            f.write(struct.pack('<I', 54))
            # DIB 头 (BITMAPINFOHEADER)
            f.write(struct.pack('<I', 40))
            f.write(struct.pack('<i', width))
            f.write(struct.pack('<i', height))
            f.write(struct.pack('<HH', 1, 24))
            f.write(struct.pack('<I', 0))
            f.write(struct.pack('<I', pixel_data_size))
            f.write(struct.pack('<i', 2835))
            f.write(struct.pack('<i', 2835))
            f.write(struct.pack('<I', 0))
            f.write(struct.pack('<I', 0))
            # 像素数据 (BMP 从底部开始)
            for y in range(height - 1, -1, -1):
                row = bytearray()
                for x in range(width):
                    offset = (y * width + x) * 4
                    b = self.framebuffer[offset + 2]
                    g = self.framebuffer[offset + 1]
                    r = self.framebuffer[offset]
                    row.extend([b, g, r])
                # 填充到 4 字节对齐
                while len(row) < row_size:
                    row.append(0)
                f.write(row)

        print(f"[显卡] 截图已保存: {filepath}")

    def get_text_content(self):
        """获取文本模式的屏幕内容 (字符串)"""
        if self.mode != self.MODE_TEXT_80x25:
            return ""

        lines = []
        for row in range(self.text_rows):
            line = ""
            for col in range(self.text_cols):
                offset = (row * self.text_cols + col) * 2
                vga_addr = self.TEXT_MEM_ADDR + offset - 0xA0000
                if 0 <= vga_addr < len(self.memory.vga_memory):
                    char = self.memory.vga_memory[vga_addr]
                    line += chr(char) if 32 <= char < 127 else ' '
                else:
                    line += ' '
            lines.append(line.rstrip())

        return '\n'.join(lines)

    def close(self):
        """关闭显示窗口"""
        if self.pygame_available:
            try:
                import pygame
                pygame.quit()
            except Exception:
                pass
        self.pygame_available = False

    def handle_bios_interrupt(self, ah, al, regs, memory):
        """
        处理 INT 10h (VGA BIOS 中断)

        Args:
            ah: 功能号
            al: 参数
            regs: CPU 寄存器字典
            memory: 内存实例
        """
        if ah == 0x00:
            # 设置显示模式
            self.set_mode(al)
        elif ah == 0x01:
            # 设置光标形状
            pass
        elif ah == 0x02:
            # 设置光标位置
            bh = regs.get('bh', 0)  # 页码
            dh = regs.get('dh', 0)  # 行
            dl = regs.get('dl', 0)  # 列
            self.set_cursor_pos(dl, dh)
        elif ah == 0x03:
            # 获取光标位置
            regs['ch'] = 0x00  # 光标开始行
            regs['cl'] = 0x0F  # 光标结束行
            regs['dh'] = self.cursor_y
            regs['dl'] = self.cursor_x
        elif ah == 0x05:
            # 设置活动显示页
            self.current_page = al
        elif ah == 0x06:
            # 向上滚动窗口
            lines = al if al != 0 else self.text_rows
            self.scroll_up(lines)
        elif ah == 0x07:
            # 向下滚动窗口
            self.scroll_up(al if al != 0 else self.text_rows)
        elif ah == 0x08:
            # 读取光标位置字符和属性
            offset = (self.cursor_y * self.text_cols + self.cursor_x) * 2
            vga_addr = self.TEXT_MEM_ADDR + offset - 0xA0000
            if 0 <= vga_addr < len(self.memory.vga_memory) - 1:
                regs['al'] = self.memory.vga_memory[vga_addr]
                regs['ah'] = self.memory.vga_memory[vga_addr + 1]
            else:
                regs['al'] = 0x20
                regs['ah'] = 0x07
        elif ah == 0x09:
            # 在光标位置写入字符和属性
            char = regs.get('al', 0x20)
            attr = regs.get('bl', 0x07)
            count = regs.get('cx', 1)
            for i in range(count):
                self.write_text(char, attr)
        elif ah == 0x0A:
            # 在光标位置写入字符
            char = regs.get('al', 0x20)
            count = regs.get('cx', 1)
            for i in range(count):
                self.write_text(char)
        elif ah == 0x0E:
            # 电传打字输出 (TTY)
            char = al
            if char == 0x0D:  # CR
                self.cursor_x = 0
            elif char == 0x0A:  # LF
                self.cursor_y += 1
                if self.cursor_y >= self.text_rows:
                    self.scroll_up()
                    self.cursor_y = self.text_rows - 1
            elif char == 0x08:  # BS
                if self.cursor_x > 0:
                    self.cursor_x -= 1
            else:
                self.write_text(char)
        elif ah == 0x0F:
            # 获取当前显示模式
            regs['al'] = self.mode
            regs['ah'] = self.text_cols if self.mode == self.MODE_TEXT_80x25 else 40
            regs['bh'] = self.current_page
        elif ah == 0x10:
            # DAC 调色板操作
            pass
        elif ah == 0x11:
            # 字符发生器
            pass
        elif ah == 0x12:
            # 特殊功能
            pass
        elif ah == 0x13:
            # 写字符串
            pass
        elif ah == 0x1A:
            # 获取/设置显示组合
            regs['al'] = 0x1A  # 功能支持
            regs['bl'] = 0x08  # 当前显示: VGA 文本 80x25
        else:
            pass  # 未实现的 INT 10h 功能
