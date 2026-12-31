import math
import re
import subprocess
import time
from pathlib import Path
import numpy as np
from PIL import Image, ImageEnhance, ImageFilter
import pygame

# --- Parâmetros expostos no topo ---
REF_IMAGE = "image_76f7be.png"
AUDIO_PATH = Path(r"D:\Trabalhos\TK from 凛として時雨 『unravel』 Music VideoFull Size.mp3")
LYRICS_PATH = Path("unravel.lrc")
OUT_FRAMES_DIR = Path("frames_out")
CAPTURES_DIR = Path("captures")
OUT_MP4 = Path("spider_lily_ascii.mp4")

WIDTH, HEIGHT = 960, 540        # 16:9 compacto para monitor de computador
FONT_NAME = "Consolas"          # célula 3x4 ultra-densa
FONT_SIZE = 4                   # 320x135 = 43.200 células (6,4x mais detalhe!)
FPS = 30
EXPORT_DURATION_S = 10.0
EXPORT_MP4 = False

# Escala ASCII fina com mais níveis para micro-curvas nas flores pequenas
RAMP = " .'`:-~=+*xX#%@"
COLOR_STEPS = 10

# Resolução interna 1:1 com a janela antes do warp bilinear
SRC_W, SRC_H = 960, 540
HERO_SHIFT_X = 0.0              # posição original das flores

# Animação de bloom em phase steps para cada flor em ritmo independente
BLOOM_PHASE_STEPS = 5           # quantidade de degraus (steps) no desabrochar
FLOWER_CENTERS = [              # (cx_norm, cy_norm, raio_norm) das 7 flores
    (0.06, 0.72, 0.14),         # extrema esquerda
    (0.22, 0.79, 0.12),         # esquerda média
    (0.37, 0.77, 0.11),         # centro-esquerda
    (0.46, 0.91, 0.09),         # pequena centro-base
    (0.58, 0.85, 0.11),         # centro-direita base
    (0.81, 0.73, 0.18),         # direita média
    (0.66, 0.45, 0.25),         # flor principal superior direita
]

# Vento generativo (Ornstein-Uhlenbeck + turbulência não-periódica)
BASE_WIND = 2.4
MAX_GUST = 7.2
TURBULENCE_STRENGTH = 2.8
BONE_LAG = 0.022
ZOOM_BASE = 1.00
ZOOM_DRIFT = 0.015

# Partículas ambientais (faíscas suaves + poeira luminosa)
SPARK_COUNT = 90
MOTE_COUNT = 55

# Neon seletivo (brilho intenso SEM borrar o formato das pétalas)
NEON_RED_BOOST = 1.58
NEON_CORE_HOT = 0.36
BLOOM_THRESHOLD = 0.30
BLOOM_TIGHT_STRENGTH = 0.66
BLOOM_WIDE_STRENGTH = 0.42

BG_COLOR = (3, 0, 5)


# Paletas de cor selecionáveis ao vivo (tecla C ou botão no painel)
PALETTES = [
    ("Neon Original", np.array([1.00, 1.00, 1.00], dtype=np.float32), False),
    ("Cyber Rosa",    np.array([1.05, 0.42, 0.92], dtype=np.float32), False),
    ("Carmesim Puro", np.array([1.15, 0.25, 0.30], dtype=np.float32), False),
    ("Ciano Gelo",    np.array([0.28, 0.95, 1.15], dtype=np.float32), True),
    ("Roxo Synth",    np.array([0.82, 0.35, 1.25], dtype=np.float32), True),
]


def parse_lrc(path: Path) -> list[tuple[float, str]]:
    """Lê arquivo .lrc padrão ([mm:ss.xx] texto) em lista ordenada de (segundos, linha)."""
    if not path.exists():
        return []
    pattern = re.compile(r"\[(\d+):(\d+(?:[.,]\d+)?)\]")
    entries: list[tuple[float, str]] = []
    text = path.read_text(encoding="utf-8", errors="replace")
    for raw_line in text.splitlines():
        matches = list(pattern.finditer(raw_line))
        if not matches:
            continue
        lyric = raw_line[matches[-1].end():].strip()
        for m in matches:
            mins = int(m.group(1))
            secs = float(m.group(2).replace(",", "."))
            entries.append((mins * 60.0 + secs, lyric))
    entries.sort(key=lambda item: item[0])
    return entries


class MusicSync:
    """Reproduz o MP3 de fundo e mantém o tempo sincronizado com pausa/reinício."""

    def __init__(self, audio_path: Path):
        self.audio_path = audio_path
        self.available = False
        self.started = False
        self.muted = False
        self.volume = 0.72
        try:
            if audio_path.exists():
                if not pygame.mixer.get_init():
                    pygame.mixer.init()
                pygame.mixer.music.load(str(audio_path))
                pygame.mixer.music.set_volume(self.volume)
                self.available = True
        except Exception as exc:
            print(f"[AUDIO] Não foi possível carregar o MP3: {exc}")

    def sync_pause(self, paused: bool):
        if not self.available:
            return
        if paused:
            if self.started:
                pygame.mixer.music.pause()
        else:
            if not self.started:
                pygame.mixer.music.play()
                self.started = True
            else:
                pygame.mixer.music.unpause()

    def restart(self, paused: bool):
        if not self.available:
            return
        pygame.mixer.music.stop()
        self.started = False
        if not paused:
            pygame.mixer.music.play()
            self.started = True

    def toggle_mute(self) -> bool:
        self.muted = not self.muted
        if self.available:
            pygame.mixer.music.set_volume(0.0 if self.muted else self.volume)
        return self.muted

    def get_time(self, fallback: float) -> float:
        if self.available and self.started:
            pos_ms = pygame.mixer.music.get_pos()
            if pos_ms >= 0:
                return pos_ms / 1000.0
        return fallback


class LyricsRenderer:
    """Renderiza as lyrics sincronizadas como ASCII art neon com digitação de terminal."""

    ASCII_RAMP = " .:-=+*#%@"

    def __init__(self, lrc_path: Path):
        self.lrc_path = lrc_path
        self.entries: list[tuple[float, str]] = []
        jp_font_name = None
        for candidate in ("Yu Gothic", "Meiryo", "MS Gothic", "Consolas"):
            if pygame.font.match_font(candidate):
                jp_font_name = candidate
                break
        self.font_active = pygame.font.SysFont(jp_font_name or "Consolas", 26, bold=True)
        self.font_side = pygame.font.SysFont(jp_font_name or "Consolas", 18, bold=True)
        self.glyph_font_big = pygame.font.SysFont("Consolas", 4, bold=True)
        self.glyph_font_small = pygame.font.SysFont("Consolas", 3, bold=True)
        self._ascii_cache: dict[tuple, pygame.Surface] = {}
        self.area_x = 34
        self.area_w = 365
        self.center_y = 148
        self.reload()

    def reload(self) -> int:
        self.entries = parse_lrc(self.lrc_path)
        self._ascii_cache.clear()
        return len(self.entries)

    def _render_ascii_line(
        self,
        text: str,
        src_font: pygame.font.Font,
        glyph_font: pygame.font.Font,
        color: tuple[int, int, int],
        glow_color: tuple[int, int, int] | None,
        cell_w: int,
        cell_h: int,
    ) -> pygame.Surface:
        """Converte qualquer texto (JP/Romaji/PT-BR) em uma superfície de ASCII art luminoso."""
        key = (text, cell_w, cell_h, color, glow_color)
        cached = self._ascii_cache.get(key)
        if cached is not None:
            return cached

        raw = src_font.render(text, True, (255, 255, 255))
        rw, rh = raw.get_size()
        if rw == 0 or rh == 0:
            surf = pygame.Surface((1, 1), pygame.SRCALPHA)
            self._ascii_cache[key] = surf
            return surf

        alpha_arr = pygame.surfarray.array_alpha(raw).T.astype(np.float32) / 255.0  # (h, w)
        # Reamostra a cada (cell_w x cell_h) para manter os kanji/kana legíveis em ASCII puro
        cols = max(1, rw // max(1, cell_w))
        rows = max(1, rh // max(1, cell_h))
        cropped = alpha_arr[: rows * cell_h, : cols * cell_w]
        grid = cropped.reshape(rows, cell_h, cols, cell_w).mean(axis=(1, 3))

        out = pygame.Surface((cols * cell_w + 4, rows * cell_h + 4), pygame.SRCALPHA)
        ramp = self.ASCII_RAMP
        rlen = len(ramp)

        # Cache local de glifos coloridos
        g_main = [glyph_font.render(ch, True, color) for ch in ramp]
        g_glow = [glyph_font.render(ch, True, glow_color) for ch in ramp] if glow_color else None

        active_r, active_c = np.nonzero(grid > 0.14)
        for r, c in zip(active_r.tolist(), active_c.tolist()):
            val = float(grid[r, c])
            ri = min(rlen - 1, max(1, int(val * (rlen - 1))))
            px = c * cell_w + 2
            py = r * cell_h + 2
            if g_glow is not None:
                out.blit(g_glow[ri], (px - 1, py))
                out.blit(g_glow[ri], (px + 1, py))
            out.blit(g_main[ri], (px, py))

        # Limita tamanho do cache para não crescer indefinidamente
        if len(self._ascii_cache) > 220:
            self._ascii_cache.clear()
        self._ascii_cache[key] = out
        return out

    def _wrap(self, text: str, font: pygame.font.Font, max_w: int) -> list[str]:
        if not text:
            return []
        words = text.split(" ")
        lines: list[str] = []
        cur = ""
        for w in words:
            test = f"{cur} {w}".strip()
            if font.size(test)[0] <= max_w:
                cur = test
            else:
                if cur:
                    lines.append(cur)
                    cur = ""
                if font.size(w)[0] > max_w:
                    chunk = ""
                    for ch in w:
                        if font.size(chunk + ch)[0] <= max_w or not chunk:
                            chunk += ch
                        else:
                            lines.append(chunk)
                            chunk = ch
                    cur = chunk
                else:
                    cur = w
        if cur:
            lines.append(cur)
        return lines[:3]

    def _find_index(self, t: float) -> int:
        if not self.entries:
            return -1
        idx = -1
        for i, (ts, _) in enumerate(self.entries):
            if ts <= t:
                idx = i
            else:
                break
        return idx

    def draw(self, screen: pygame.Surface, song_t: float, show_hud: bool, cam_zoom: float = 1.0):
        if not self.entries:
            return
        idx = self._find_index(song_t)
        if idx < 0:
            return

        # Quando a câmera dá zoom para focar detalhes da flor, as lyrics diminuem suavemente
        zoom_t = max(0.0, min(1.0, (cam_zoom - 1.0) / 0.44))
        zoom_scale = 1.0 - 0.38 * zoom_t
        zoom_alpha = 1.0 - 0.38 * zoom_t

        is_last = idx == len(self.entries) - 1
        ts_cur, text_cur = self.entries[idx]
        elapsed = max(0.0, song_t - ts_cur)
        next_ts = self.entries[idx + 1][0] if not is_last else ts_cur + 9999.0
        line_dur = max(0.6, next_ts - ts_cur)
        x0 = self.area_x if not show_hud else 282
        max_w = self.area_w if not show_hud else 290
        cy = self.center_y if not show_hud else 108

        # Fade-in suave no início; última linha permanece PARADA (fade_out = 1.0)
        fade_in = min(1.0, elapsed / 0.35)
        fade_out = 1.0 if is_last else (min(1.0, max(0.0, (line_dur - elapsed) / 0.30)) if line_dur > 0.8 else 1.0)
        alpha = int(255 * min(fade_in, fade_out) * zoom_alpha)

        def _blit_scaled(surf: pygame.Surface, px: int, py: int, a: int):
            if zoom_scale < 0.99:
                nw = max(1, int(surf.get_width() * zoom_scale))
                nh = max(1, int(surf.get_height() * zoom_scale))
                surf = pygame.transform.smoothscale(surf, (nw, nh))
            surf.set_alpha(a)
            screen.blit(surf, (px, py))

        # Linha anterior (histórico ASCII sutil acima)
        step_side = max(12, int(20 * zoom_scale))
        step_main = max(18, int(30 * zoom_scale))
        if idx > 0 and self.entries[idx - 1][1]:
            prev_lines = self._wrap(self.entries[idx - 1][1], self.font_side, max_w)
            py = cy - int(42 * zoom_scale) - (len(prev_lines) - 1) * step_side
            for i_pl, pl in enumerate(prev_lines):
                prefix = "  " if i_pl > 0 else "$ "
                ps = self._render_ascii_line(
                    prefix + pl, self.font_side, self.glyph_font_small,
                    (220, 105, 138), None, 2, 2
                )
                _blit_scaled(ps, x0, py, int(alpha * 0.48))
                py += step_side

        # Linha ativa em ASCII art luminoso estilo terminal (100% estático, zero blink!)
        if text_cur:
            type_dur = min(1.35, max(0.35, line_dur * 0.58)) if not is_last else 1.45
            progress = min(1.0, elapsed / type_dur)
            # Avanço puramente monotônico (nunca oscila/pisca o último caractere!)
            chars_visible = len(text_cur) if progress >= 1.0 else max(1, min(len(text_cur), int(len(text_cur) * progress) + 1))
            shown_text = text_cur[:chars_visible]
            # Cursor sólido apenas enquanto digita; depois que termina fica 100% estático sem blink
            cursor_char = " █" if progress < 1.0 else ""

            cur_lines = self._wrap(shown_text, self.font_active, max_w)
            ly = cy - (len(cur_lines) - 1) * (step_main // 2)

            bar_h = max(16, int(max(24, len(cur_lines) * 30) * zoom_scale))
            bar = pygame.Surface((max(2, int(3 * zoom_scale)), bar_h), pygame.SRCALPHA)
            bar.fill((255, 42, 108, int(alpha * 0.90)))
            screen.blit(bar, (x0 - max(7, int(11 * zoom_scale)), ly + 2))

            for i_cl, cl in enumerate(cur_lines):
                prefix = "> " if i_cl == 0 else "  "
                line_out = prefix + cl + (cursor_char if i_cl == len(cur_lines) - 1 else "")
                surf = self._render_ascii_line(
                    line_out, self.font_active, self.glyph_font_big,
                    (255, 232, 240), (255, 34, 96), 2, 3
                )
                _blit_scaled(surf, x0, ly, alpha)
                ly += step_main

        # Próxima linha (prévia ASCII suave abaixo)
        if not is_last and self.entries[idx + 1][1]:
            next_lines = self._wrap(self.entries[idx + 1][1], self.font_side, max_w)
            ny = cy + int(44 * zoom_scale)
            for nl in next_lines[:2]:
                ns = self._render_ascii_line(
                    nl, self.font_side, self.glyph_font_small,
                    (195, 165, 210), None, 2, 2
                )
                _blit_scaled(ns, x0, ny, int(alpha * 0.34))
                ny += step_side


class ControlState:
    """Parâmetros ajustáveis em tempo real pelo painel HUD ou teclado."""

    def __init__(self):
        self.show_hud = True
        self.paused = True
        self.bloom_on = True
        self.sparks_on = True
        self.auto_cam = True
        self.palette_idx = 0
        self.speed = 0.35
        self.wind = 1.75
        self.turbulence = 1.70
        self.zoom = ZOOM_BASE
        self.bloom = 1.00
        self.spark_density = 1.00
        self.contrast = 1.00
        self.toast_text = ""
        self.toast_timer = 0.0

    def reset(self):
        self.paused = False
        self.bloom_on = True
        self.sparks_on = True
        self.auto_cam = True
        self.palette_idx = 0
        self.speed = 0.35
        self.wind = 1.75
        self.turbulence = 1.70
        self.zoom = ZOOM_BASE
        self.bloom = 1.00
        self.spark_density = 1.00
        self.contrast = 1.00
        self.notify("Controles resetados [0]")

    def cycle_palette(self):
        self.palette_idx = (self.palette_idx + 1) % len(PALETTES)
        self.notify(f"Paleta: {PALETTES[self.palette_idx][0]}")

    def notify(self, msg: str, duration: float = 1.8):
        self.toast_text = msg
        self.toast_timer = duration

    def tick_toast(self, dt: float):
        if self.toast_timer > 0.0:
            self.toast_timer = max(0.0, self.toast_timer - dt)


class ControlPanel:
    """Painel HUD translúcido estilo Synthwave com sliders arrastáveis e botões rápidos."""

    BG = (18, 11, 36, 205)
    BORDER = (185, 103, 255, 175)
    TRACK = (45, 34, 72, 230)
    ACCENT = (255, 42, 133)
    CYAN = (45, 226, 230)
    GREEN = (5, 255, 161)
    TEXT = (238, 232, 250)
    MUTED = (165, 152, 195)

    def __init__(self, ctrl: ControlState, on_gust, on_save, on_restart):
        self.ctrl = ctrl
        self.on_gust = on_gust
        self.on_save = on_save
        self.on_restart = on_restart
        self.font_title = pygame.font.SysFont("Consolas", 12, bold=True)
        self.font_lbl = pygame.font.SysFont("Consolas", 11)
        self.panel_rect = pygame.Rect(14, 14, 248, 336)
        self.toggle_rect = pygame.Rect(14, 14, 92, 24)
        self.dragging_key: str | None = None

        self.sliders = [
            ("speed",         "Velocidade",   0.0, 3.0,  "{:.2f}x"),
            ("wind",          "Vento",        0.0, 3.0,  "{:.2f}x"),
            ("turbulence",    "Turbulencia",  0.0, 3.0,  "{:.2f}x"),
            ("zoom",          "Zoom",         1.00, 1.60, "{:.2f}x"),
            ("bloom",         "Brilho Neon",  0.0, 2.0,  "{:.2f}x"),
            ("spark_density", "Faiscas",      0.0, 1.0,  "{:.0%}"),
            ("contrast",      "Contraste",    0.6, 1.8,  "{:.2f}x"),
        ]
        self.slider_rects: dict[str, pygame.Rect] = {}
        self.button_rects: list[tuple[str, pygame.Rect]] = []
        self._layout()

    def _layout(self):
        x = self.panel_rect.x + 12
        w = self.panel_rect.width - 24
        y = self.panel_rect.y + 34
        for key, *_ in self.sliders:
            self.slider_rects[key] = pygame.Rect(x, y + 14, w, 10)
            y += 28

        bw = (w - 8) // 3
        hw = (w - 4) // 2
        bh = 21
        by = y + 6
        self.button_rects = [
            ("gust",    pygame.Rect(x, by, bw, bh)),
            ("palette", pygame.Rect(x + bw + 4, by, bw, bh)),
            ("reset",   pygame.Rect(x + (bw + 4) * 2, by, bw, bh)),
            ("bloom",   pygame.Rect(x, by + bh + 5, bw, bh)),
            ("sparks",  pygame.Rect(x + bw + 4, by + bh + 5, bw, bh)),
            ("save",    pygame.Rect(x + (bw + 4) * 2, by + bh + 5, bw, bh)),
            ("restart", pygame.Rect(x, by + (bh + 5) * 2, hw, 23)),
            ("cam",     pygame.Rect(x + hw + 4, by + (bh + 5) * 2, hw, 23)),
        ]

    def _set_slider_from_x(self, key: str, mx: int):
        rect = self.slider_rects[key]
        t = max(0.0, min(1.0, (mx - rect.x) / max(1, rect.width)))
        for sk, _, vmin, vmax, _ in self.sliders:
            if sk == key:
                setattr(self.ctrl, sk, vmin + t * (vmax - vmin))
                break

    def handle_event(self, event: pygame.event.Event) -> bool:
        if not self.ctrl.show_hud:
            return False

        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            pos = event.pos

            if pygame.Rect(self.panel_rect.right - 34, self.panel_rect.y + 6, 26, 18).collidepoint(pos):
                self.ctrl.show_hud = False
                return True

            for key, rect in self.slider_rects.items():
                hit = rect.inflate(8, 12)
                if hit.collidepoint(pos):
                    self.dragging_key = key
                    self._set_slider_from_x(key, pos[0])
                    return True

            for bkey, rect in self.button_rects:
                if rect.collidepoint(pos):
                    if bkey == "gust":
                        self.on_gust()
                    elif bkey == "palette":
                        self.ctrl.cycle_palette()
                    elif bkey == "reset":
                        self.ctrl.reset()
                    elif bkey == "bloom":
                        self.ctrl.bloom_on = not self.ctrl.bloom_on
                        self.ctrl.notify(f"Bloom: {'ON' if self.ctrl.bloom_on else 'OFF'}")
                    elif bkey == "sparks":
                        self.ctrl.sparks_on = not self.ctrl.sparks_on
                        self.ctrl.notify(f"Faiscas: {'ON' if self.ctrl.sparks_on else 'OFF'}")
                    elif bkey == "save":
                        self.on_save()
                    elif bkey == "restart":
                        self.on_restart()
                    elif bkey == "cam":
                        self.ctrl.auto_cam = not self.ctrl.auto_cam
                        self.ctrl.notify(f"Camera: {'ON' if self.ctrl.auto_cam else 'OFF'}")
                    return True
            return self.panel_rect.collidepoint(pos)

        elif event.type == pygame.MOUSEMOTION and self.dragging_key is not None:
            self._set_slider_from_x(self.dragging_key, event.pos[0])
            return True

        elif event.type == pygame.MOUSEBUTTONUP and event.button == 1:
            self.dragging_key = None

        return False

    def draw(self, screen: pygame.Surface):
        if not self.ctrl.show_hud:
            return

        surf = pygame.Surface(self.panel_rect.size, pygame.SRCALPHA)
        pr = surf.get_rect()
        pygame.draw.rect(surf, self.BG, pr, border_radius=8)
        pygame.draw.rect(surf, self.BORDER, pr, width=1, border_radius=8)

        # Cabeçalho
        title = self.font_title.render("CTRL // SPIDER LILY", True, self.CYAN)
        surf.blit(title, (12, 9))
        hide_btn = pygame.Rect(pr.right - 34, 6, 24, 18)
        pygame.draw.rect(surf, (40, 28, 66, 220), hide_btn, border_radius=4)
        ht = self.font_lbl.render("H", True, self.TEXT)
        surf.blit(ht, (hide_btn.centerx - ht.get_width() // 2, hide_btn.y + 2))
        pygame.draw.line(surf, (185, 103, 255, 90), (10, 28), (pr.width - 10, 28), 1)

        # Sliders
        ox, oy = self.panel_rect.topleft
        for key, label, vmin, vmax, fmt in self.sliders:
            val = getattr(self.ctrl, key)
            t = max(0.0, min(1.0, (val - vmin) / max(1e-6, vmax - vmin)))
            r = self.slider_rects[key].move(-ox, -oy)

            lt = self.font_lbl.render(label, True, self.MUTED)
            vt = self.font_lbl.render(fmt.format(val), True, self.TEXT)
            surf.blit(lt, (r.x, r.y - 14))
            surf.blit(vt, (r.right - vt.get_width(), r.y - 14))

            pygame.draw.rect(surf, self.TRACK, r, border_radius=4)
            fill_w = max(2, int(r.width * t))
            pygame.draw.rect(surf, self.ACCENT, pygame.Rect(r.x, r.y, fill_w, r.height), border_radius=4)
            knob_x = r.x + int(r.width * t)
            pygame.draw.circle(surf, self.CYAN, (knob_x, r.centery), 5)

        # Botões
        pal_short = PALETTES[self.ctrl.palette_idx][0].split()[0][:5]
        labels = {
            "gust":    ("Rajada[R]", self.ACCENT),
            "palette": (f"{pal_short}[C]", self.CYAN),
            "reset":   ("Reset[0]", self.MUTED),
            "bloom":   ("Neon:ON" if self.ctrl.bloom_on else "Neon:OFF", self.GREEN if self.ctrl.bloom_on else self.MUTED),
            "sparks":  ("Fais:ON" if self.ctrl.sparks_on else "Fais:OFF", self.GREEN if self.ctrl.sparks_on else self.MUTED),
            "save":    ("Foto[S]", self.CYAN),
            "restart": ("Reiniciar[T]", self.CYAN),
            "cam":     ("Cam:ON[V]" if self.ctrl.auto_cam else "Cam:OFF[V]", self.GREEN if self.ctrl.auto_cam else self.MUTED),
        }
        for bkey, rect in self.button_rects:
            br = rect.move(-ox, -oy)
            btxt, col = labels[bkey]
            pygame.draw.rect(surf, (36, 24, 58, 235), br, border_radius=4)
            pygame.draw.rect(surf, (*col[:3], 170), br, width=1, border_radius=4)
            ts = self.font_lbl.render(btxt, True, col)
            surf.blit(ts, (br.centerx - ts.get_width() // 2, br.centery - ts.get_height() // 2))

        # Dica curta no rodapé
        hint = self.font_lbl.render("SPACE pausa | ESC/Q sair", True, (130, 118, 160))
        surf.blit(hint, (pr.width // 2 - hint.get_width() // 2, pr.bottom - 16))

        screen.blit(surf, self.panel_rect.topleft)

        # Toast temporário no canto superior direito
        if self.ctrl.toast_timer > 0.0 and self.ctrl.toast_text:
            alpha = int(min(1.0, self.ctrl.toast_timer / 0.5) * 235)
            ts = self.font_title.render(self.ctrl.toast_text, True, self.GREEN)
            box = pygame.Surface((ts.get_width() + 18, 26), pygame.SRCALPHA)
            pygame.draw.rect(box, (18, 11, 36, min(210, alpha)), box.get_rect(), border_radius=5)
            pygame.draw.rect(box, (5, 255, 161, alpha), box.get_rect(), width=1, border_radius=5)
            ts.set_alpha(alpha)
            box.blit(ts, (9, 6))
            screen.blit(box, (screen.get_width() - box.get_width() - 14, 14))


def recompose_flower_field(arr: np.ndarray, shift_x_frac: float) -> np.ndarray:
    """Desloca suavemente o buquê principal para a direita para dar respiro às demais flores."""
    h, w, _ = arr.shape
    shift_px = int(w * shift_x_frac)
    if shift_px <= 0:
        return arr

    # Separa camada esquerda/base das flores menores e camada direita/superior da flor principal
    yy = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None]
    xx = np.linspace(0.0, 1.0, w, dtype=np.float32)[None, :]

    # Máscara suave: pega a flor grande da direita (x > 0.42) e sua região superior/estames
    right_mask = np.clip((xx - 0.37) / 0.11, 0.0, 1.0)
    upper_bias = np.clip((0.78 - yy) / 0.38, 0.0, 1.0)
    # Na base direita também desloca junto para manter os caules ligados à flor
    stem_mask = np.clip((xx - 0.57) / 0.10, 0.0, 1.0)
    hero_mask = np.maximum(right_mask * upper_bias, stem_mask)[..., None]

    # Fundo/flores menores (lado esquerdo e centro inferior) ganham um leve recuo para a esquerda
    left_layer = arr * (1.0 - hero_mask)
    hero_layer = arr * hero_mask

    out = np.zeros_like(arr)
    # Leve deslocamento das flores menores para a esquerda para abrir mais respiro
    left_shift = max(1, int(w * 0.015))
    out[:, : w - left_shift] = left_layer[:, left_shift:]

    # Desloca a flor principal para a direita usando composição aditiva/max sem apagar pétalas
    hero_shifted = np.zeros_like(arr)
    hero_shifted[:, shift_px:] = hero_layer[:, : w - shift_px]
    return np.maximum(out, hero_shifted)


def load_detail_source(path: str, src_w: int, src_h: int):
    """Carrega a referência em ultra nitidez com realce local (flores de trás bem aparentes)."""
    img = Image.open(path).convert("RGB")
    # Realce em duas escalas: micro-detalhes (estames finos) + contorno de pétalas pequenas
    img = img.filter(ImageFilter.UnsharpMask(radius=1.0, percent=145, threshold=1))
    img = img.filter(ImageFilter.UnsharpMask(radius=2.6, percent=95, threshold=3))
    img = ImageEnhance.Contrast(img).enhance(1.14)
    img = ImageEnhance.Color(img).enhance(1.24)

    base = np.asarray(img, dtype=np.float32)
    base = recompose_flower_field(base, HERO_SHIFT_X)
    img = Image.fromarray(np.clip(base, 0, 255).astype(np.uint8))

    canvas = Image.new("RGB", (src_w, src_h), (0, 0, 0))
    scale = min(src_w / img.width, src_h / img.height)
    new_w = max(1, int(img.width * scale))
    new_h = max(1, int(img.height * scale))
    resized = img.resize((new_w, new_h), Image.Resampling.LANCZOS)
    ox = (src_w - new_w) // 2
    oy = src_h - new_h
    canvas.paste(resized, (ox, oy))

    rgb = np.asarray(canvas, dtype=np.float32)

    # Normalização de contraste local (estilo CLAHE leve):
    # levanta flores escuras/menores ao fundo SEM estourar a flor principal
    blurred_img = canvas.filter(ImageFilter.GaussianBlur(radius=14))
    blurred = np.asarray(blurred_img, dtype=np.float32)
    local_val = np.max(blurred, axis=2) / 255.0
    # Só reforça onde já existe flor (evita subir ruído no céu preto)
    flower_region = np.clip((local_val - 0.04) / 0.14, 0.0, 1.0)
    # Flores menores/mais escuras ganham ganho extra até ~1.45x
    shadow_lift = 1.0 + flower_region * np.clip((0.52 - local_val) * 1.15, 0.0, 0.48)
    rgb = np.clip(rgb * shadow_lift[..., None], 0, 255)

    luma_p = (0.2126 * rgb[..., 0] + 0.7152 * rgb[..., 1] + 0.0722 * rgb[..., 2]) / 255.0
    # Usa brilho máximo RGB (HSV Value) para que o vermelho puro tenha peso real de neon
    luma_v = np.max(rgb, axis=2) / 255.0
    luma = 0.68 * luma_v + 0.32 * luma_p

    # Curva de contraste para manter fendas escuras nítidas entre cada pétala pequena
    luma_c = np.clip((luma ** 1.12) * 1.10, 0.0, 1.0)

    # Mapa de bordas (gradiente) para destacar micro-contornos e estames das flores de trás
    gx = np.abs(np.diff(luma, axis=1, prepend=luma[:, :1]))
    gy = np.abs(np.diff(luma, axis=0, prepend=luma[:1, :]))
    edges = np.clip((gx + gy) * 4.8, 0.0, 1.0)

    luma_detail = np.clip(luma_c + edges * 0.30, 0.0, 1.0)
    # Limiar baixo para preservar todos os estames finos das flores de trás
    bg_mask = np.clip((luma_detail - 0.09) / 0.11, 0.0, 1.0)
    rgb = rgb * bg_mask[..., None]
    luma_detail = luma_detail * bg_mask
    return rgb, luma_detail


def build_glyph_alpha_atlas(font: pygame.font.Font, ramp: str, cell_w: int, cell_h: int) -> np.ndarray:
    """Pré-renderiza os glifos ASCII como máscaras uint16 (N, cell_h, cell_w) para blit vetorizado rápido."""
    atlas = np.zeros((len(ramp), cell_h, cell_w), dtype=np.uint16)
    for i, ch in enumerate(ramp):
        if ch == " ":
            continue
        surf = font.render(ch, True, (255, 255, 255))
        arr = pygame.surfarray.array_alpha(surf)  # (w, h) canal alpha real do glifo!
        w = min(cell_w, arr.shape[0])
        h = min(cell_h, arr.shape[1])
        atlas[i, :h, :w] = arr[:w, :h].T.astype(np.uint16)
    return atlas


def make_ambient_backdrop(width: int, height: int) -> pygame.Surface:
    yy = np.linspace(0.0, 1.0, height, dtype=np.float32)[:, None]
    xx = np.linspace(-1.0, 1.0, width, dtype=np.float32)[None, :]

    horizon = np.clip((yy - 0.42) / 0.58, 0.0, 1.0) ** 2.2
    vignette = np.clip(1.0 - 0.42 * (xx ** 2), 0.2, 1.0)
    glow = horizon * vignette

    arr = np.zeros((height, width, 3), dtype=np.uint8)
    arr[..., 0] = np.clip(BG_COLOR[0] + glow * 26.0, 0, 255).astype(np.uint8)
    arr[..., 1] = np.clip(BG_COLOR[1] + glow * 2.0, 0, 255).astype(np.uint8)
    arr[..., 2] = np.clip(BG_COLOR[2] + glow * 11.0, 0, 255).astype(np.uint8)

    return pygame.surfarray.make_surface(np.transpose(arr, (1, 0, 2)))


def make_soft_dot(radius: int, color: tuple[int, int, int]) -> pygame.Surface:
    size = radius * 2 + 1
    surf = pygame.Surface((size, size), pygame.SRCALPHA)
    center = radius
    for y in range(size):
        for x in range(size):
            d = math.hypot(x - center, y - center) / max(1.0, radius)
            if d < 1.0:
                a = int((1.0 - d) ** 2.4 * 255)
                surf.set_at((x, y), (color[0], color[1], color[2], a))
    return surf


def sample_bilinear(img: np.ndarray, sx: np.ndarray, sy: np.ndarray) -> np.ndarray:
    """Amostragem bilinear vetorizada com borda transparente/preta (sem esticar pixels)."""
    h, w = img.shape[:2]
    in_bounds = (sx >= 0.0) & (sx <= w - 1.0) & (sy >= 0.0) & (sy <= h - 1.0)

    sx_c = np.clip(sx, 0.0, w - 1.001)
    sy_c = np.clip(sy, 0.0, h - 1.001)
    x0 = sx_c.astype(np.int32)
    y0 = sy_c.astype(np.int32)
    x1 = x0 + 1
    y1 = y0 + 1
    fx = (sx_c - x0).astype(np.float32)
    fy = (sy_c - y0).astype(np.float32)

    if img.ndim == 3:
        fx = fx[..., None]
        fy = fy[..., None]
        mask = in_bounds[..., None]
    else:
        mask = in_bounds

    top = img[y0, x0] * (1.0 - fx) + img[y0, x1] * fx
    bot = img[y1, x0] * (1.0 - fx) + img[y1, x1] * fx
    out = top * (1.0 - fy) + bot * fy
    return np.where(mask, out, 0.0).astype(np.float32)


def build_flower_bloom_maps(src_w: int, src_h: int):
    """Atribui cada pixel à flor mais próxima e mede a distância radial (centro -> pontas)."""
    yy, xx = np.mgrid[0:src_h, 0:src_w].astype(np.float32)
    xn = xx / max(1.0, src_w - 1.0)
    yn = yy / max(1.0, src_h - 1.0)
    aspect = src_w / max(1.0, src_h)

    n = len(FLOWER_CENTERS)
    dists = np.empty((n, src_h, src_w), dtype=np.float32)
    rad_norms = np.empty((n, src_h, src_w), dtype=np.float32)
    for i, (cx, cy, rad) in enumerate(FLOWER_CENTERS):
        dx = (xn - cx) * aspect
        dy = (yn - cy)
        d = np.hypot(dx, dy)
        ang = np.arctan2(dy, dx)
        # Ondulação orgânica radial para que o bloom pareça pétalas se abrindo (sem círculo duro)
        wobble = 0.09 * np.sin(ang * 7.0 + i * 1.9) + 0.05 * np.cos(ang * 11.0 - i * 1.3)
        dists[i] = d / max(0.01, rad)
        rad_norms[i] = np.clip((d / max(0.01, rad * 1.18)) + wobble, 0.0, 1.0)

    flower_id = np.argmin(dists, axis=0).astype(np.int32)
    radial = np.take_along_axis(rad_norms, flower_id[None, ...], axis=0)[0]
    return flower_id, radial


def cubic_bezier_1d(u: float, p1x: float, p1y: float, p2x: float, p2y: float) -> float:
    """Curva Cubic Bézier (estilo CSS cubic-bezier) resolvida via Newton-Raphson."""
    u = max(0.0, min(1.0, u))
    if u == 0.0 or u == 1.0:
        return u
    t = u
    for _ in range(6):
        inv = 1.0 - t
        bx = 3.0 * inv * inv * t * p1x + 3.0 * inv * t * t * p2x + t * t * t
        dx = 3.0 * inv * inv * p1x + 6.0 * inv * t * (p2x - p1x) + 3.0 * t * t * (1.0 - p2x)
        if abs(dx) < 1e-5:
            break
        t = max(0.0, min(1.0, t - (bx - u) / dx))
    inv = 1.0 - t
    return 3.0 * inv * inv * t * p1y + 3.0 * inv * t * t * p2y + t * t * t


class GenerativeState:
    """Estado estocástico contínuo: evolui organicamente sem loop fixo."""

    def __init__(self, seed: int | None = None):
        self.rng = np.random.default_rng(seed)
        self.time = 0.0
        self.bloom_time = 0.0
        self.wind = BASE_WIND
        self.wind_vel = 0.0
        self.wind_target = BASE_WIND
        self.wind_timer = 0.0
        self.phases = self.rng.uniform(0, 100.0, size=6).astype(np.float32)
        self.freqs = np.array([0.39, 0.71, 1.13, 1.79, 0.27, 0.51], dtype=np.float32)
        self.neon_energy = 1.0
        self.neon_target = 1.0
        self.neon_timer = 0.0
        # Roteiro cinematográfico de câmera: (cx, cy, zoom, transicao_s, pausa_s)
        self.cam_shots = [
            (0.50, 0.50, 1.00, 6.0, 2.8),   # plano geral (todas as flores)
            (0.66, 0.45, 1.44, 6.8, 2.6),   # close na flor principal
            (0.50, 0.50, 1.00, 6.2, 2.0),   # recua suave
            (0.22, 0.78, 1.38, 6.6, 2.4),   # close nas flores da esquerda
            (0.81, 0.72, 1.40, 6.4, 2.4),   # close na flor direita baixa
            (0.47, 0.85, 1.34, 6.2, 2.2),   # detalhes do centro-base
        ]
        self.cam_shot_idx = 0
        self.cam_from = (0.50, 0.50, 1.00)
        self.cam_to = self.cam_shots[0][:3]
        self.cam_phase = "hold"         # "move" (Cubic Bézier) ou "hold" (micro-deriva suave)
        self.cam_elapsed = 0.0
        self.cam_dur = 3.2
        self.cam_tx = 0.50
        self.cam_ty = 0.50
        self.cam_tz = ZOOM_BASE
        self.cam_x = 0.50
        self.cam_y = 0.50
        self.cam_zoom = ZOOM_BASE
        self.cam_vx = 0.0
        self.cam_vy = 0.0
        self.cam_vz = 0.0
        self.last_auto_cam = True
        self.flower_delays = np.zeros(len(FLOWER_CENTERS), dtype=np.float32)
        self.flower_durs = np.ones(len(FLOWER_CENTERS), dtype=np.float32)
        # Drivers independentes por flor (movimento + fade-in/pulso orgânico)
        self.drv_sway_freq = np.ones(len(FLOWER_CENTERS), dtype=np.float32)
        self.drv_sway_phase = np.zeros(len(FLOWER_CENTERS), dtype=np.float32)
        self.drv_sway_amp = np.ones(len(FLOWER_CENTERS), dtype=np.float32)
        self.drv_fade_freq = np.ones(len(FLOWER_CENTERS), dtype=np.float32)
        self.drv_fade_phase = np.zeros(len(FLOWER_CENTERS), dtype=np.float32)
        self.drv_mode = np.zeros(len(FLOWER_CENTERS), dtype=np.int32)
        self.restart_bloom()

    def on_auto_cam_changed(self, enabled: bool):
        """Inicia transição Cubic Bézier ultra-suave ao ligar ou desligar a câmera (zero snap)."""
        if enabled == self.last_auto_cam:
            return
        self.last_auto_cam = enabled
        self.cam_from = (self.cam_tx, self.cam_ty, self.cam_tz)
        self.cam_elapsed = 0.0
        self.cam_phase = "move"
        if enabled:
            self.cam_shot_idx = (self.cam_shot_idx + 1) % len(self.cam_shots)
            tx, ty, tz, move_s, _ = self.cam_shots[self.cam_shot_idx]
            self.cam_to = (tx, ty, tz)
            self.cam_dur = max(4.8, move_s * 0.85)
        else:
            self.cam_to = (0.50, 1.00, ZOOM_BASE)
            self.cam_dur = 4.6

    def restart_bloom(self):
        """Todas começam juntas com diferenças sutis de tempo (sem cortes entre flores vizinhas)."""
        self.bloom_time = 0.0
        n = len(FLOWER_CENTERS)
        self.flower_delays = self.rng.uniform(0.0, 0.14, size=n).astype(np.float32)
        self.flower_durs = self.rng.uniform(1.65, 2.25, size=n).astype(np.float32)

        # Cada flor mantém seu driver orgânico independente de movimento e respiração
        self.drv_sway_freq = self.rng.uniform(0.55, 1.40, size=n).astype(np.float32)
        self.drv_sway_phase = self.rng.uniform(0.0, math.tau, size=n).astype(np.float32)
        self.drv_sway_amp = self.rng.uniform(0.70, 1.50, size=n).astype(np.float32)
        self.drv_fade_freq = self.rng.uniform(0.32, 0.82, size=n).astype(np.float32)
        self.drv_fade_phase = self.rng.uniform(0.0, math.tau, size=n).astype(np.float32)
        # Todas usam fade-in contínuo suave (zero skip!)
        self.drv_mode = np.zeros(n, dtype=np.int32)

        self.neon_target = 1.24
        self.neon_timer = 1.5

    def trigger_gust(self):
        self.wind_target = float(self.rng.uniform(MAX_GUST * 0.65, MAX_GUST))
        self.wind_timer = float(self.rng.uniform(1.4, 2.8))
        self.neon_target = float(self.rng.uniform(1.16, 1.38))
        self.neon_timer = float(self.rng.uniform(1.0, 2.0))

    def step(self, dt: float, auto_cam: bool = True):
        self.time += dt
        self.bloom_time += dt
        self.phases += dt * self.freqs

        self.wind_timer -= dt
        if self.wind_timer <= 0.0:
            if self.rng.random() < 0.30:
                self.wind_target = float(self.rng.uniform(2.8, MAX_GUST))
            else:
                self.wind_target = float(self.rng.uniform(-1.4, BASE_WIND + 1.4))
            self.wind_timer = float(self.rng.uniform(2.0, 5.2))

        stiffness = 1.85
        damping = 2.65
        accel = (self.wind_target - self.wind) * stiffness - self.wind_vel * damping
        accel += float(self.rng.normal(0.0, 0.55))
        self.wind_vel += accel * dt
        self.wind += self.wind_vel * dt

        self.neon_timer -= dt
        if self.neon_timer <= 0.0:
            self.neon_target = float(self.rng.uniform(0.92, 1.26))
            self.neon_timer = float(self.rng.uniform(1.6, 4.2))
        self.neon_energy += (self.neon_target - self.neon_energy) * min(1.0, dt * 1.4)

        self.on_auto_cam_changed(auto_cam)
        if auto_cam:
            self.cam_elapsed += dt
            if self.cam_phase == "hold":
                # Micro-deriva orgânica enquanto observa a flor em foco
                bx, by, bz = self.cam_to
                self.cam_tx = bx + 0.008 * math.sin(self.time * 0.38)
                self.cam_ty = by + 0.006 * math.cos(self.time * 0.31)
                self.cam_tz = bz + 0.012 * math.sin(self.time * 0.42)
                if self.cam_elapsed >= self.cam_dur:
                    self.cam_from = (self.cam_tx, self.cam_ty, self.cam_tz)
                    self.cam_shot_idx = (self.cam_shot_idx + 1) % len(self.cam_shots)
                    tx, ty, tz, move_s, _ = self.cam_shots[self.cam_shot_idx]
                    self.cam_to = (tx, ty, tz)
                    self.cam_dur = move_s
                    self.cam_elapsed = 0.0
                    self.cam_phase = "move"
            else:
                u = min(1.0, self.cam_elapsed / max(0.1, self.cam_dur))
                # Cubic Bézier simétrico ultra-suave (ease-in-out profundo)
                e = cubic_bezier_1d(u, 0.65, 0.0, 0.35, 1.0)
                fx, fy, fz = self.cam_from
                tx, ty, tz = self.cam_to
                self.cam_tx = fx + (tx - fx) * e
                self.cam_ty = fy + (ty - fy) * e
                self.cam_tz = fz + (tz - fz) * e
                if u >= 1.0:
                    _, _, _, _, hold_s = self.cam_shots[self.cam_shot_idx]
                    self.cam_dur = hold_s + float(self.rng.uniform(0.3, 1.0))
                    self.cam_elapsed = 0.0
                    self.cam_phase = "hold"
        else:
            if self.cam_phase == "move":
                self.cam_elapsed += dt
                u = min(1.0, self.cam_elapsed / max(0.1, self.cam_dur))
                e = cubic_bezier_1d(u, 0.65, 0.0, 0.35, 1.0)
                fx, fy, fz = self.cam_from
                tx, ty, tz = self.cam_to
                self.cam_tx = fx + (tx - fx) * e
                self.cam_ty = fy + (ty - fy) * e
                self.cam_tz = fz + (tz - fz) * e
                if u >= 1.0:
                    self.cam_phase = "idle"

        # Filtro amortecido de 2ª ordem (C² contínuo): elimina QUALQUER tranco/snap na câmera!
        k, d = 6.2, 5.0
        self.cam_vx += ((self.cam_tx - self.cam_x) * k - self.cam_vx * d) * dt
        self.cam_vy += ((self.cam_ty - self.cam_y) * k - self.cam_vy * d) * dt
        self.cam_vz += ((self.cam_tz - self.cam_zoom) * k - self.cam_vz * d) * dt
        self.cam_x += self.cam_vx * dt
        self.cam_y += self.cam_vy * dt
        self.cam_zoom += self.cam_vz * dt


class ParticleField:
    """Faíscas/brasas suaves e poeira luminosa flutuando no ambiente."""

    def __init__(self, width: int, height: int, emitter_points: np.ndarray, rng: np.random.Generator):
        self.w = width
        self.h = height
        self.emitters = emitter_points
        self.rng = rng
        self.glyph_pool = [".", "+", "*", "·"]

        self.dot_sprites = {
            "ember_s": make_soft_dot(3, (255, 75, 95)),
            "ember_m": make_soft_dot(6, (255, 45, 78)),
            "gold_s": make_soft_dot(3, (255, 210, 110)),
            "gold_m": make_soft_dot(5, (255, 170, 70)),
            "white_s": make_soft_dot(3, (255, 235, 242)),
            "mote": make_soft_dot(3, (255, 95, 135)),
        }

        self.sparks = [self._spawn_spark(random_age=True) for _ in range(SPARK_COUNT)]
        self.motes = [self._spawn_mote(random_age=True) for _ in range(MOTE_COUNT)]

    def _spawn_spark(self, random_age: bool = False) -> dict:
        if len(self.emitters) > 0 and self.rng.random() < 0.80:
            idx = int(self.rng.integers(0, len(self.emitters)))
            x = float(self.emitters[idx, 0]) + float(self.rng.normal(0, 12))
            y = float(self.emitters[idx, 1]) + float(self.rng.normal(0, 9))
        else:
            x = float(self.rng.uniform(0, self.w))
            y = float(self.rng.uniform(self.h * 0.45, self.h * 1.02))

        max_life = float(self.rng.uniform(2.6, 6.5))
        age = float(self.rng.uniform(0.0, max_life)) if random_age else 0.0
        kind_roll = self.rng.random()
        if kind_roll < 0.48:
            sprite_key = "ember_s" if self.rng.random() < 0.70 else "ember_m"
            char_color = (255, 95, 115)
        elif kind_roll < 0.86:
            sprite_key = "gold_s" if self.rng.random() < 0.72 else "gold_m"
            char_color = (255, 215, 125)
        else:
            sprite_key = "white_s"
            char_color = (255, 235, 240)

        return {
            "x": x,
            "y": y,
            "vx": float(self.rng.uniform(-10.0, 10.0)),
            "vy": float(self.rng.uniform(-32.0, -9.0)),
            "age": age,
            "max_life": max_life,
            "seed": float(self.rng.uniform(0, 100.0)),
            "freq": float(self.rng.uniform(1.4, 3.6)),
            "sprite": sprite_key,
            "char": self.glyph_pool[int(self.rng.integers(0, len(self.glyph_pool)))],
            "color": char_color,
            "is_ascii": bool(self.rng.random() < 0.25),
        }

    def _spawn_mote(self, random_age: bool = False) -> dict:
        max_life = float(self.rng.uniform(6.0, 14.0))
        return {
            "x": float(self.rng.uniform(0, self.w)),
            "y": float(self.rng.uniform(0, self.h)),
            "vx": float(self.rng.uniform(-4.5, 4.5)),
            "vy": float(self.rng.uniform(-5.5, 3.5)),
            "age": float(self.rng.uniform(0, max_life)) if random_age else 0.0,
            "max_life": max_life,
            "seed": float(self.rng.uniform(0, 100.0)),
            "alpha": float(self.rng.uniform(0.20, 0.50)),
        }

    def update(self, dt: float, wind: float, t: float):
        for i, p in enumerate(self.sparks):
            p["age"] += dt
            if p["age"] >= p["max_life"] or p["y"] < -20 or p["x"] < -30 or p["x"] > self.w + 30:
                self.sparks[i] = self._spawn_spark(random_age=False)
                continue

            swirl_x = math.sin(t * p["freq"] + p["seed"] + p["y"] * 0.022) * 16.0
            swirl_y = math.cos(t * 0.9 + p["seed"] + p["x"] * 0.016) * 5.0
            p["vx"] += (wind * 5.0 + swirl_x - p["vx"] * 0.9) * dt
            p["vy"] += (swirl_y - 3.8 - p["vy"] * 0.22) * dt
            p["x"] += p["vx"] * dt
            p["y"] += p["vy"] * dt

        for i, m in enumerate(self.motes):
            m["age"] += dt
            if m["age"] >= m["max_life"]:
                self.motes[i] = self._spawn_mote(random_age=False)
                continue
            m["x"] = (m["x"] + (m["vx"] + wind * 1.2 + math.sin(t * 0.6 + m["seed"]) * 4.5) * dt) % self.w
            m["y"] = (m["y"] + (m["vy"] + math.cos(t * 0.5 + m["seed"]) * 2.8) * dt) % self.h

    def draw(self, spark_layer: pygame.Surface, font: pygame.font.Font, t: float, density: float = 1.0):
        spark_layer.fill((0, 0, 0))
        if density <= 0.01:
            return

        mote_limit = int(len(self.motes) * density)
        spark_limit = int(len(self.sparks) * density)

        mote_sprite = self.dot_sprites["mote"]
        mw, mh = mote_sprite.get_size()
        for m in self.motes[:mote_limit]:
            life_r = m["age"] / m["max_life"]
            fade = math.sin(life_r * math.pi)
            twinkle = 0.65 + 0.35 * math.sin(t * 2.2 + m["seed"])
            a = max(0, min(255, int(255 * m["alpha"] * fade * twinkle)))
            if a > 8:
                mote_sprite.set_alpha(a)
                spark_layer.blit(mote_sprite, (int(m["x"]) - mw // 2, int(m["y"]) - mh // 2))

        for p in self.sparks[:spark_limit]:
            life_r = p["age"] / p["max_life"]
            fade = math.sin(life_r * math.pi) ** 0.75
            flicker = 0.55 + 0.45 * math.sin(t * p["freq"] * 2.7 + p["seed"])
            intensity = max(0.0, min(1.0, fade * flicker))
            if intensity < 0.06:
                continue

            spr = self.dot_sprites[p["sprite"]]
            sw, sh = spr.get_size()
            spr.set_alpha(int(intensity * 255))
            spark_layer.blit(spr, (int(p["x"]) - sw // 2, int(p["y"]) - sh // 2))

            if p["is_ascii"] and intensity > 0.38:
                c = p["color"]
                glyph_col = (int(c[0] * intensity), int(c[1] * intensity), int(c[2] * intensity))
                g = font.render(p["char"], True, glyph_col)
                spark_layer.blit(g, (int(p["x"]) - g.get_width() // 2, int(p["y"]) - g.get_height() // 2))


def extract_flower_emitters(src_luma: np.ndarray, out_w: int, out_h: int) -> np.ndarray:
    sh, sw = src_luma.shape
    ys, xs = np.nonzero(src_luma > 0.32)
    if len(xs) == 0:
        return np.empty((0, 2), dtype=np.float32)
    pts = np.stack([xs * (out_w / sw), ys * (out_h / sh)], axis=1).astype(np.float32)
    return pts


def compute_generative_grid(
    state: GenerativeState,
    ctrl: ControlState,
    src_rgb: np.ndarray,
    src_luma: np.ndarray,
    flower_id_map: np.ndarray,
    radial_map: np.ndarray,
    cols: int,
    rows: int,
    cell_w: int,
    cell_h: int,
    grid_x: np.ndarray,
    grid_y: np.ndarray,
):
    sh, sw = src_luma.shape
    sx_scale = sw / float(WIDTH)
    sy_scale = sh / float(HEIGHT)

    p = state.phases
    # Peso maior no topo (flores/estames) e âncora firme na base (caules)
    height_w = np.clip(1.0 - (grid_y / float(HEIGHT)), 0.0, 1.0) ** 1.25

    # Driver de movimento independente por célula (cada flor balança em seu próprio ritmo!)
    gx_src = np.clip((grid_x * sx_scale).astype(np.int32), 0, sw - 1)
    gy_src = np.clip((grid_y * sy_scale).astype(np.int32), 0, sh - 1)
    fid_grid = flower_id_map[gy_src, gx_src]
    local_freq = state.drv_sway_freq[fid_grid]
    local_phase = state.drv_sway_phase[fid_grid]
    local_amp = state.drv_sway_amp[fid_grid]

    cascade = (HEIGHT - grid_y) * (BONE_LAG * 0.25)
    sway_macro = state.wind * ctrl.wind * 5.0 * np.sin(p[0] - cascade + grid_x * 0.0028)
    # Movimento individual por flor + leve tremor delicado nos estames (altura alta)
    sway_local = local_amp * 4.5 * np.sin(state.time * local_freq + local_phase - cascade * 1.4)
    stamen_flutter = (height_w ** 1.8) * 3.2 * np.sin(state.time * 2.9 + grid_x * 0.045 + local_phase)
    sway_micro = TURBULENCE_STRENGTH * ctrl.turbulence * 2.8 * (
        0.55 * np.sin(p[1] * 1.4 - cascade * 1.6 + grid_x * 0.011)
        + 0.45 * np.cos(p[2] * 1.1 + grid_y * 0.013 - grid_x * 0.008)
    )
    dx = height_w * (sway_macro + sway_local + sway_micro) + stamen_flutter * max(0.2, ctrl.turbulence)
    dy = height_w * 0.36 * (
        state.wind * ctrl.wind * 2.5 * np.cos(p[0] * 0.9 - cascade * 1.2)
        + local_amp * 2.8 * np.cos(state.time * local_freq * 0.85 + local_phase)
        + TURBULENCE_STRENGTH * ctrl.turbulence * 2.2 * np.sin(p[3] * 1.2 + grid_x * 0.008)
    )

    # Câmera cinematográfica com travamento de bordas (zero cortes/faixas pretas)
    zoom = max(1.0, state.cam_zoom + (ctrl.zoom - ZOOM_BASE))
    half_view_w = (WIDTH * 0.5) / zoom
    half_view_h = (HEIGHT * 0.5) / zoom
    cx_clamped = max(half_view_w, min(max(half_view_w, WIDTH - half_view_w), WIDTH * state.cam_x))
    cy_clamped = max(half_view_h, min(max(half_view_h, HEIGHT - half_view_h), HEIGHT * state.cam_y))

    src_x = ((grid_x - WIDTH * 0.5) / zoom + cx_clamped - dx) * sx_scale
    src_y = ((grid_y - HEIGHT * 0.5) / zoom + cy_clamped - dy) * sy_scale

    # Amostragem bilinear da textura de alta nitidez: mantém cada estame contínuo!
    rgb = sample_bilinear(src_rgb, src_x, src_y)
    luma = sample_bilinear(src_luma, src_x, src_y)

    # Bloom sequencial contínuo (ordem aleatória), zero skip!
    sx_i = np.clip(np.rint(src_x).astype(np.int32), 0, sw - 1)
    sy_i = np.clip(np.rint(src_y).astype(np.int32), 0, sh - 1)
    fid = flower_id_map[sy_i, sx_i]
    rad = radial_map[sy_i, sx_i]

    raw_p = np.clip((state.bloom_time - state.flower_delays) / state.flower_durs, 0.0, 1.0)
    if np.any(raw_p < 1.0):
        # Curva smoothstep contínua do miolo até as pontas douradas
        ease_p = raw_p * raw_p * (3.0 - 2.0 * raw_p)
        # Pulso neon suave na borda que está desabrochando
        edge_flash = np.sin(raw_p * math.pi) * 0.34

        fp = ease_p[fid]
        fflash = edge_flash[fid]
        # Feather bem amplo (0.50) + leve fade global (global_fade) evita bordas cortadas entre flores
        global_fade = float(np.clip(state.bloom_time / 0.85, 0.0, 1.0))
        global_fade = global_fade * global_fade * (3.0 - 2.0 * global_fade)
        reveal = np.clip((fp * 1.42 - rad) / 0.50, 0.0, 1.0)
        reveal = reveal * reveal * (3.0 - 2.0 * reveal)
        # Mistura suave com progresso global para não criar recortes secos nas divisas entre vizinhas
        min_p = float(np.min(ease_p))
        reveal = np.maximum(reveal, min_p * 0.88) * global_fade
        bloom_glow = 1.0 + fflash * np.clip(1.0 - np.abs(rad - fp * 0.94) * 2.4, 0.0, 1.0)

        rgb = np.clip(rgb * reveal[..., None] * bloom_glow[..., None], 0, 255)
        luma = np.clip(luma * reveal * (1.0 + fflash * 0.34), 0.0, 1.0)

    # Fade vivo contínuo em partes específicas (cada flor respira/desvanece em sua própria fase!)
    fade_wave = 0.5 + 0.5 * np.sin(state.time * state.drv_fade_freq[fid] + state.drv_fade_phase[fid] - rad * 1.6)
    # Mantém a flor sempre legível (0.64 -> 1.12), criando um efeito hipnótico de fade-in/out
    living_fade = 0.64 + 0.48 * (fade_wave ** 1.25)
    # Shimmer diagonal sutil nos estames mais altos
    stamen_shimmer = 0.88 + 0.24 * np.sin(state.time * 2.1 + grid_x * 0.025 - grid_y * 0.032) * height_w
    rgb = np.clip(rgb * (living_fade * stamen_shimmer)[..., None], 0, 255)
    luma = np.clip(luma * living_fade * stamen_shimmer, 0.0, 1.0)

    # Onda generativa de brilho neon percorrendo as flores
    wave = (
        0.5
        + 0.28 * np.sin(p[2] * 1.3 + grid_x * 0.011 - grid_y * 0.009)
        + 0.22 * np.cos(p[4] * 1.8 - grid_x * 0.008 + grid_y * 0.013)
    )
    energy = state.neon_energy * (0.90 + 0.30 * wave) * max(0.25, 0.55 + 0.45 * ctrl.bloom)

    # Graduação neon preservando o contraste entre pétalas e fundo
    red_dom = np.clip((rgb[..., 0] - rgb[..., 1] * 0.72) / 170.0, 0.0, 1.0)
    rgb[..., 0] = np.clip(rgb[..., 0] * NEON_RED_BOOST * energy, 0, 255)
    rgb[..., 1] = np.clip(rgb[..., 1] * (0.92 + 0.32 * energy) + (luma ** 2.6) * red_dom * 68.0 * NEON_CORE_HOT, 0, 255)
    rgb[..., 2] = np.clip(rgb[..., 2] * 1.12 + (luma ** 2.2) * red_dom * 115.0 * NEON_CORE_HOT, 0, 255)

    # Aplica paleta selecionada no painel HUD
    _, tint, swap_rg = PALETTES[ctrl.palette_idx]
    if swap_rg:
        rgb = rgb[..., [2, 1, 0]]
    rgb = np.clip(rgb * tint[None, None, :], 0, 255)

    # Controle de contraste ao vivo
    luma = np.clip(((luma ** (0.90 / max(0.4, ctrl.contrast))) * (1.02 + 0.22 * (energy - 0.9))), 0.0, 1.0)
    return rgb, luma


def render_ascii_vectorized(
    atlas: np.ndarray,
    rgb: np.ndarray,
    luma: np.ndarray,
    cell_w: int,
    cell_h: int,
    ramp_len: int,
    out_surf: pygame.Surface,
    bloom_enabled: bool,
    bloom_strength: float,
):
    """Renderiza TODAS as 43.200 células em inteiro uint16 vetorizado (ultra rápido!)."""
    rows, cols = luma.shape
    r_idx = np.clip((luma * (ramp_len - 1)).astype(np.int32), 0, ramp_len - 1)

    masks = atlas[r_idx]  # (rows, cols, cell_h, cell_w) uint16
    rgb_u16 = rgb.astype(np.uint16)
    img = (masks[..., None] * rgb_u16[:, :, None, None, :]) >> 8
    buf = img.astype(np.uint8).transpose(1, 3, 0, 2, 4).reshape(cols * cell_w, rows * cell_h, 3)
    pygame.surfarray.blit_array(out_surf, buf)

    if bloom_enabled and bloom_strength > 0.01:
        mask_b = (luma >= max(0.36, BLOOM_THRESHOLD))[..., None]
        weight_b = (luma[..., None] ** 1.35) * 0.58
        b_arr = np.where(mask_b, rgb * weight_b, 0.0).astype(np.uint8).transpose(1, 0, 2)
        return pygame.surfarray.make_surface(b_arr)
    return None


def apply_neon_bloom(target: pygame.Surface, bloom_src: pygame.Surface, tight_size, wide_size, strength: float = 1.0):
    """Bloom aditivo seletivo ultra-rápido a partir da grade compacta."""
    if bloom_src is None or strength <= 0.01:
        return
    tight = pygame.transform.smoothscale(bloom_src, tight_size)
    wide = pygame.transform.smoothscale(tight, wide_size)

    t_val = max(0, min(255, int(BLOOM_TIGHT_STRENGTH * strength * 255)))
    tight.fill((t_val, t_val, t_val), special_flags=pygame.BLEND_RGB_MULT)
    tight_up = pygame.transform.smoothscale(tight, target.get_size())
    target.blit(tight_up, (0, 0), special_flags=pygame.BLEND_RGB_ADD)

    w_val = max(0, min(255, int(BLOOM_WIDE_STRENGTH * strength * 255)))
    wide.fill((w_val, w_val, w_val), special_flags=pygame.BLEND_RGB_MULT)
    wide_up = pygame.transform.smoothscale(wide, target.get_size())
    target.blit(wide_up, (0, 0), special_flags=pygame.BLEND_RGB_ADD)


def main():
    pygame.init()
    screen = pygame.display.set_mode((WIDTH, HEIGHT))
    pygame.display.set_caption("Spider Lily // High-Detail Neon ASCII Generativo")
    clock = pygame.time.Clock()

    font = pygame.font.SysFont(FONT_NAME, FONT_SIZE, bold=True)
    spark_font = pygame.font.SysFont(FONT_NAME, 9, bold=True)
    cell_w, cell_h = font.size("M")
    cols = max(1, WIDTH // cell_w)
    rows = max(1, HEIGHT // cell_h)

    # Coordenadas em pixels de cada célula pré-calculadas (mais rápido)
    yy, xx = np.mgrid[0:rows, 0:cols].astype(np.float32)
    grid_x = xx * cell_w + cell_w * 0.5
    grid_y = yy * cell_h + cell_h * 0.5

    src_rgb, src_luma = load_detail_source(REF_IMAGE, SRC_W, SRC_H)
    flower_id_map, radial_map = build_flower_bloom_maps(SRC_W, SRC_H)
    glyph_atlas = build_glyph_alpha_atlas(font, RAMP, cell_w, cell_h)
    backdrop = make_ambient_backdrop(WIDTH, HEIGHT)

    glyph_layer = pygame.Surface((cols * cell_w, rows * cell_h))
    spark_layer = pygame.Surface((WIDTH, HEIGHT))
    tight_size = (max(1, WIDTH // 4), max(1, HEIGHT // 4))
    wide_size = (max(1, WIDTH // 8), max(1, HEIGHT // 8))

    state = GenerativeState()
    ctrl = ControlState()
    music = MusicSync(AUDIO_PATH)
    lyrics = LyricsRenderer(LYRICS_PATH)
    emitters = extract_flower_emitters(src_luma, WIDTH, HEIGHT)
    particles = ParticleField(WIDTH, HEIGHT, emitters, state.rng)

    def save_screenshot():
        CAPTURES_DIR.mkdir(parents=True, exist_ok=True)
        out = CAPTURES_DIR / f"spider_lily_{time.strftime('%Y%m%d_%H%M%S')}.png"
        pygame.image.save(screen, str(out))
        ctrl.notify(f"Salvo: {out.name}")

    def trigger_gust_action():
        state.trigger_gust()
        ctrl.notify("Rajada + pulso neon!")

    def restart_animation():
        state.restart_bloom()
        music.restart(ctrl.paused)
        ctrl.notify("Bloom + audio reiniciados [T]")

    panel = ControlPanel(ctrl, on_gust=trigger_gust_action, on_save=save_screenshot, on_restart=restart_animation)

    if EXPORT_MP4:
        OUT_FRAMES_DIR.mkdir(parents=True, exist_ok=True)

    total_export_frames = int(FPS * EXPORT_DURATION_S)
    frame_idx = 0
    running = True

    while running:
        dt = clock.tick(FPS) / 1000.0
        dt = min(dt, 0.05)
        ctrl.tick_toast(dt)

        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                running = False
                continue
            if panel.handle_event(event):
                continue
            if event.type == pygame.KEYDOWN:
                if event.key in (pygame.K_ESCAPE, pygame.K_q):
                    running = False
                elif event.key == pygame.K_SPACE:
                    ctrl.paused = not ctrl.paused
                    music.sync_pause(ctrl.paused)
                    ctrl.notify("Pausado" if ctrl.paused else "Retomado")
                elif event.key == pygame.K_m:
                    muted = music.toggle_mute()
                    ctrl.notify("Audio: MUTADO [M]" if muted else "Audio: ON [M]")
                elif event.key == pygame.K_l:
                    count = lyrics.reload()
                    ctrl.notify(f"Lyrics recarregadas ({count} linhas)")
                elif event.key == pygame.K_r:
                    trigger_gust_action()
                elif event.key == pygame.K_h:
                    ctrl.show_hud = not ctrl.show_hud
                elif event.key == pygame.K_c:
                    ctrl.cycle_palette()
                elif event.key == pygame.K_b:
                    ctrl.bloom_on = not ctrl.bloom_on
                    ctrl.notify(f"Bloom: {'ON' if ctrl.bloom_on else 'OFF'}")
                elif event.key == pygame.K_e:
                    ctrl.sparks_on = not ctrl.sparks_on
                    ctrl.notify(f"Faiscas: {'ON' if ctrl.sparks_on else 'OFF'}")
                elif event.key == pygame.K_s:
                    save_screenshot()
                elif event.key == pygame.K_0:
                    ctrl.reset()
                elif event.key == pygame.K_t:
                    restart_animation()
                elif event.key == pygame.K_v:
                    ctrl.auto_cam = not ctrl.auto_cam
                    ctrl.notify(f"Camera: {'ON' if ctrl.auto_cam else 'OFF'}")

        if not ctrl.paused:
            sim_dt = dt * ctrl.speed
            state.step(sim_dt, auto_cam=ctrl.auto_cam)
            particles.update(sim_dt, state.wind * ctrl.wind, state.time)

        rgb, luma = compute_generative_grid(state, ctrl, src_rgb, src_luma, flower_id_map, radial_map, cols, rows, cell_w, cell_h, grid_x, grid_y)
        bloom_src = render_ascii_vectorized(
            glyph_atlas, rgb, luma, cell_w, cell_h, len(RAMP), glyph_layer, ctrl.bloom_on, ctrl.bloom
        )
        density = ctrl.spark_density if ctrl.sparks_on else 0.0
        particles.draw(spark_layer, spark_font, state.time, density=density)

        screen.blit(backdrop, (0, 0))
        if ctrl.bloom_on and bloom_src is not None:
            apply_neon_bloom(screen, bloom_src, tight_size, wide_size, strength=ctrl.bloom)
        screen.blit(glyph_layer, (0, 0), special_flags=pygame.BLEND_RGB_ADD)
        screen.blit(spark_layer, (0, 0), special_flags=pygame.BLEND_RGB_ADD)
        lyrics.draw(screen, music.get_time(state.time), show_hud=ctrl.show_hud, cam_zoom=state.cam_zoom)
        panel.draw(screen)

        pygame.display.flip()

        if EXPORT_MP4 and frame_idx < total_export_frames:
            pygame.image.save(screen, str(OUT_FRAMES_DIR / f"frame_{frame_idx:04d}.png"))
            frame_idx += 1
            if frame_idx == total_export_frames:
                subprocess.run(
                    [
                        "ffmpeg", "-y", "-framerate", str(FPS),
                        "-i", str(OUT_FRAMES_DIR / "frame_%04d.png"),
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", str(OUT_MP4),
                    ],
                    check=False,
                )
                running = False

    pygame.quit()


if __name__ == "__main__":
    main()
