import os
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import numpy as np
import pygame
from PIL import Image

import spider_lily_ascii as s

OUT_GIF = Path("preview.gif")
GIF_W, GIF_H = 640, 360
GIF_FPS = 12
TOTAL_S = 6.0


def main():
    pygame.init()
    screen = pygame.Surface((s.WIDTH, s.HEIGHT))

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
    backdrop = s.make_ambient_backdrop(s.WIDTH, s.HEIGHT)

    glyph_layer = pygame.Surface((cols * cw, rows * ch))
    spark_layer = pygame.Surface((s.WIDTH, s.HEIGHT))
    tight_size = (max(1, s.WIDTH // 4), max(1, s.HEIGHT // 4))
    wide_size = (max(1, s.WIDTH // 8), max(1, s.HEIGHT // 8))

    state = s.GenerativeState(seed=7)
    ctrl = s.ControlState()
    ctrl.paused = False
    ctrl.show_hud = False
    ctrl.auto_cam = False
    ctrl.speed = 0.85
    emitters = s.extract_flower_emitters(src_luma, s.WIDTH, s.HEIGHT)
    particles = s.ParticleField(s.WIDTH, s.HEIGHT, emitters, state.rng)

    frames = []
    n_frames = int(TOTAL_S * GIF_FPS)
    dt = 1.0 / GIF_FPS

    for _ in range(n_frames):
        sim_dt = dt * ctrl.speed
        state.step(sim_dt, auto_cam=False)
        particles.update(sim_dt, state.wind * ctrl.wind, state.time)

        rgb, luma = s.compute_generative_grid(
            state, ctrl, src_rgb, src_luma, flower_id_map, radial_map, cols, rows, cw, ch, grid_x, grid_y
        )
        bloom_src = s.render_ascii_vectorized(
            glyph_atlas, rgb, luma, cw, ch, len(s.RAMP), glyph_layer, True, ctrl.bloom
        )
        particles.draw(spark_layer, spark_font, state.time, density=ctrl.spark_density)

        screen.blit(backdrop, (0, 0))
        if bloom_src is not None:
            s.apply_neon_bloom(screen, bloom_src, tight_size, wide_size, strength=ctrl.bloom)
        screen.blit(glyph_layer, (0, 0), special_flags=pygame.BLEND_RGB_ADD)
        screen.blit(spark_layer, (0, 0), special_flags=pygame.BLEND_RGB_ADD)

        scaled = pygame.transform.smoothscale(screen, (GIF_W, GIF_H))
        raw = pygame.image.tobytes(scaled, "RGB")
        img = Image.frombytes("RGB", (GIF_W, GIF_H), raw).convert("P", palette=Image.Palette.ADAPTIVE, colors=96)
        frames.append(img)

    frames[0].save(
        OUT_GIF,
        save_all=True,
        append_images=frames[1:],
        duration=int(1000 / GIF_FPS),
        loop=0,
        optimize=True,
    )
    print(f"Saved {OUT_GIF} ({OUT_GIF.stat().st_size / (1024 * 1024):.2f} MB)")


if __name__ == "__main__":
    main()
