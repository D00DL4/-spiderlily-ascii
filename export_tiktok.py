import os
import subprocess
import sys
import time
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import numpy as np
import pygame

import spider_lily_ascii as s

TT_W, TT_H = 1080, 1920
EXPORT_FPS = 24
OUT_MP4 = Path("unravel_spider_lily_tiktok.mp4")
SCENE_W, SCENE_H = 1080, 608
SCENE_Y = 760


def get_audio_duration(audio_path: Path) -> float:
    out = subprocess.check_output(
        [
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(audio_path),
        ],
        text=True,
    )
    return float(out.strip())


def make_vertical_backdrop(w: int, h: int) -> pygame.Surface:
    """Fundo vertical contínuo (sem costura) casado com a cor exata da cena 16:9."""
    arr = np.zeros((h, w, 3), dtype=np.uint8)
    arr[..., 0] = 3
    arr[..., 1] = 0
    arr[..., 2] = 5
    return pygame.surfarray.make_surface(np.transpose(arr, (1, 0, 2)))


def make_edge_vignette(w: int, h: int) -> pygame.Surface:
    """Máscara de fusão suave no topo/base da cena 16:9 dentro do canvas 9:16."""
    yy = np.linspace(0.0, 1.0, h, dtype=np.float32)
    fade_top = np.clip(yy / 0.10, 0.0, 1.0)
    fade_bot = np.clip((1.0 - yy) / 0.12, 0.0, 1.0)
    alpha = (1.0 - np.minimum(fade_top, fade_bot)) * 255.0
    surf = pygame.Surface((w, h), pygame.SRCALPHA)
    for y in range(h):
        a = int(alpha[y])
        if a > 0:
            pygame.draw.line(surf, (3, 0, 5, a), (0, y), (w - 1, y))
    return surf


def render_centered_lyrics(
    canvas: pygame.Surface,
    lyrics: s.LyricsRenderer,
    song_t: float,
    cam_zoom: float,
):
    if not lyrics.entries:
        return
    idx = lyrics._find_index(song_t)
    if idx < 0:
        return

    zoom_t = max(0.0, min(1.0, (cam_zoom - 1.0) / 0.44))
    zoom_scale = 1.0 - 0.18 * zoom_t
    zoom_alpha = 1.0 - 0.22 * zoom_t

    is_last = idx == len(lyrics.entries) - 1
    ts_cur, text_cur = lyrics.entries[idx]
    elapsed = max(0.0, song_t - ts_cur)
    next_ts = lyrics.entries[idx + 1][0] if not is_last else ts_cur + 9999.0
    line_dur = max(0.6, next_ts - ts_cur)

    fade_in = min(1.0, elapsed / 0.35)
    fade_out = 1.0 if is_last else (min(1.0, max(0.0, (line_dur - elapsed) / 0.30)) if line_dur > 0.8 else 1.0)
    alpha = int(255 * min(fade_in, fade_out) * zoom_alpha)

    cx = TT_W // 2
    cy = 560
    max_w = 880

    def _blit_centered(surf: pygame.Surface, y: int, a: int, mult: float = 1.0):
        sc = zoom_scale * mult
        if abs(sc - 1.0) > 0.01:
            surf = pygame.transform.smoothscale(
                surf, (max(1, int(surf.get_width() * sc)), max(1, int(surf.get_height() * sc)))
            )
        surf.set_alpha(a)
        canvas.blit(surf, (cx - surf.get_width() // 2, y - surf.get_height() // 2))

    # Linha anterior sutil acima
    if idx > 0 and lyrics.entries[idx - 1][1]:
        prev_surf = lyrics._render_ascii_line(
            "$ " + lyrics.entries[idx - 1][1], lyrics.font_side, lyrics.glyph_font_small,
            (220, 105, 138), None, 2, 2
        )
        _blit_centered(prev_surf, cy - 66, int(alpha * 0.62), mult=1.28)

    # Linha ativa (ASCII art neon, 100% estática, sem blink)
    if text_cur:
        type_dur = min(1.35, max(0.35, line_dur * 0.58)) if not is_last else 1.45
        progress = min(1.0, elapsed / type_dur)
        chars_visible = len(text_cur) if progress >= 1.0 else max(1, min(len(text_cur), int(len(text_cur) * progress) + 1))
        shown_text = text_cur[:chars_visible]
        cursor_char = " █" if progress < 1.0 else ""

        lines = lyrics._wrap(shown_text, lyrics.font_active, max_w // 2)
        if not lines:
            lines = [shown_text]
        step_y = int(46 * zoom_scale)
        start_y = cy - ((len(lines) - 1) * step_y) // 2

        for i_cl, cl in enumerate(lines):
            prefix = "> " if i_cl == 0 else "  "
            line_out = prefix + cl + (cursor_char if i_cl == len(lines) - 1 else "")
            surf = lyrics._render_ascii_line(
                line_out, lyrics.font_active, lyrics.glyph_font_big,
                (255, 234, 242), (255, 34, 96), 2, 3
            )
            _blit_centered(surf, start_y + i_cl * step_y, alpha, mult=1.35)

    # Próxima linha sutil abaixo
    if not is_last and lyrics.entries[idx + 1][1]:
        next_surf = lyrics._render_ascii_line(
            lyrics.entries[idx + 1][1], lyrics.font_side, lyrics.glyph_font_small,
            (195, 165, 210), None, 2, 2
        )
        _blit_centered(next_surf, cy + 72, int(alpha * 0.46), mult=1.22)


def main():
    preview_only = "--preview" in sys.argv
    pygame.init()
    screen_169 = pygame.Surface((s.WIDTH, s.HEIGHT))
    tt_canvas = pygame.Surface((TT_W, TT_H))

    font = pygame.font.SysFont(s.FONT_NAME, s.FONT_SIZE, bold=True)
    spark_font = pygame.font.SysFont(s.FONT_NAME, 9, bold=True)
    cw, ch = font.size("M")
    cols, rows = s.WIDTH // cw, s.HEIGHT // ch
    yy, xx = np.mgrid[0:rows, 0:cols].astype(np.float32)
    grid_x = xx * cw + cw * 0.5
    grid_y = yy * ch + ch * 0.5

    src_rgb, src_luma = s.load_detail_source(s.REF_IMAGE, s.SRC_W, s.SRC_H)
    flower_id_map, radial_map = s.build_flower_bloom_maps(s.SRC_W, s.SRC_H)
    glyph_atlas = s.build_glyph_alpha_atlas(font, s.RAMP, cw, ch)
    backdrop_169 = s.make_ambient_backdrop(s.WIDTH, s.HEIGHT)
    backdrop_tt = make_vertical_backdrop(TT_W, TT_H)
    vignette_169 = make_edge_vignette(SCENE_W, SCENE_H)

    glyph_layer = pygame.Surface((cols * cw, rows * ch))
    spark_layer = pygame.Surface((s.WIDTH, s.HEIGHT))
    tight_size = (max(1, s.WIDTH // 4), max(1, s.HEIGHT // 4))
    wide_size = (max(1, s.WIDTH // 8), max(1, s.HEIGHT // 8))

    state = s.GenerativeState()
    ctrl = s.ControlState()
    ctrl.paused = False
    ctrl.show_hud = False
    lyrics = s.LyricsRenderer(s.LYRICS_PATH)
    emitters = s.extract_flower_emitters(src_luma, s.WIDTH, s.HEIGHT)
    particles = s.ParticleField(s.WIDTH, s.HEIGHT, emitters, state.rng)

    # Título ASCII "アンラベル" no topo do vídeo 9:16
    title_surf = lyrics._render_ascii_line(
        "アンラベル", lyrics.font_active, lyrics.glyph_font_big,
        (255, 224, 236), (255, 30, 92), 2, 3
    )
    title_big = pygame.transform.smoothscale(
        title_surf, (int(title_surf.get_width() * 1.9), int(title_surf.get_height() * 1.9))
    )

    duration = get_audio_duration(s.AUDIO_PATH)
    total_frames = int(duration * EXPORT_FPS)
    dt = 1.0 / EXPORT_FPS

    if preview_only:
        for _ in range(int(10.8 * EXPORT_FPS)):
            sim_dt = dt * ctrl.speed
            state.step(sim_dt, auto_cam=ctrl.auto_cam)
            particles.update(sim_dt, state.wind * ctrl.wind, state.time)
        song_t = 10.8
        rgb, luma = s.compute_generative_grid(state, ctrl, src_rgb, src_luma, flower_id_map, radial_map, cols, rows, cw, ch, grid_x, grid_y)
        bloom_src = s.render_ascii_vectorized(glyph_atlas, rgb, luma, cw, ch, len(s.RAMP), glyph_layer, True, ctrl.bloom)
        particles.draw(spark_layer, spark_font, state.time, density=ctrl.spark_density)
        screen_169.blit(backdrop_169, (0, 0))
        if bloom_src is not None:
            s.apply_neon_bloom(screen_169, bloom_src, tight_size, wide_size, strength=ctrl.bloom)
        screen_169.blit(glyph_layer, (0, 0), special_flags=pygame.BLEND_RGB_ADD)
        screen_169.blit(spark_layer, (0, 0), special_flags=pygame.BLEND_RGB_ADD)

        tt_canvas.blit(backdrop_tt, (0, 0))
        scaled = pygame.transform.smoothscale(screen_169, (SCENE_W, SCENE_H))
        tt_canvas.blit(scaled, (0, SCENE_Y))
        tt_canvas.blit(vignette_169, (0, SCENE_Y))
        tt_canvas.blit(title_big, (TT_W // 2 - title_big.get_width() // 2, 260))
        render_centered_lyrics(tt_canvas, lyrics, song_t, state.cam_zoom)
        out_prev = Path(r"C:/Users/joaor/.gemini/antigravity-cli/brain/d5901f56-d149-4109-ae0f-cca0323f2514/scratch/preview_tiktok.png")
        pygame.image.save(tt_canvas, str(out_prev))
        print("PREVIEW OK:", out_prev)
        return

    cmd = [
        "ffmpeg", "-y",
        "-f", "rawvideo", "-vcodec", "rawvideo",
        "-s", f"{TT_W}x{TT_H}", "-pix_fmt", "rgb24",
        "-r", str(EXPORT_FPS), "-i", "-",
        "-i", str(s.AUDIO_PATH),
        "-c:v", "libx264", "-preset", "fast", "-crf", "20",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k",
        "-movflags", "+faststart",
        "-shortest",
        str(OUT_MP4),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.DEVNULL)
    t_start = time.perf_counter()

    for frame_idx in range(total_frames):
        song_t = frame_idx * dt
        sim_dt = dt * ctrl.speed
        state.step(sim_dt, auto_cam=ctrl.auto_cam)
        particles.update(sim_dt, state.wind * ctrl.wind, state.time)

        rgb, luma = s.compute_generative_grid(state, ctrl, src_rgb, src_luma, flower_id_map, radial_map, cols, rows, cw, ch, grid_x, grid_y)
        bloom_src = s.render_ascii_vectorized(glyph_atlas, rgb, luma, cw, ch, len(s.RAMP), glyph_layer, True, ctrl.bloom)
        particles.draw(spark_layer, spark_font, state.time, density=ctrl.spark_density)

        screen_169.blit(backdrop_169, (0, 0))
        if bloom_src is not None:
            s.apply_neon_bloom(screen_169, bloom_src, tight_size, wide_size, strength=ctrl.bloom)
        screen_169.blit(glyph_layer, (0, 0), special_flags=pygame.BLEND_RGB_ADD)
        screen_169.blit(spark_layer, (0, 0), special_flags=pygame.BLEND_RGB_ADD)

        tt_canvas.blit(backdrop_tt, (0, 0))
        scaled = pygame.transform.smoothscale(screen_169, (SCENE_W, SCENE_H))
        tt_canvas.blit(scaled, (0, SCENE_Y))
        tt_canvas.blit(vignette_169, (0, SCENE_Y))

        # Título sutil no topo com fade-in inicial
        t_alpha = int(min(1.0, song_t / 1.5) * 235)
        title_big.set_alpha(t_alpha)
        tt_canvas.blit(title_big, (TT_W // 2 - title_big.get_width() // 2, 260))
        render_centered_lyrics(tt_canvas, lyrics, song_t, state.cam_zoom)

        proc.stdin.write(pygame.image.tobytes(tt_canvas, "RGB"))

        if frame_idx % 240 == 0 or frame_idx == total_frames - 1:
            elapsed = time.perf_counter() - t_start
            pct = (frame_idx + 1) / total_frames * 100.0
            print(f"[{pct:5.1f}%] frame {frame_idx + 1}/{total_frames} ({elapsed:.1f}s)", flush=True)

    proc.stdin.close()
    proc.wait()
    print(f"EXPORT CONCLUIDO: {OUT_MP4.resolve()} ({OUT_MP4.stat().st_size / (1024*1024):.1f} MB)")


if __name__ == "__main__":
    main()
