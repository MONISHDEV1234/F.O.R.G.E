"""
Plot FFT and Hilbert envelope spectra for one real stored window per class
(normal, inner, outer, ball) for bearing 6206 at 400 W load from hust_features.npz.

Uses numpy/scipy in the active environment and /usr/bin/python3 (pycairo) for
PNG rendering without requiring matplotlib.

Run:
    backend/venv/bin/python -m data_tools.plot_spectra
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import numpy as np
from scipy.signal import hilbert

from data_tools.preprocess_hust import ENV_BANDS_HZ, FFT_BANDS_HZ, FS_HZ

ROOT = Path(__file__).resolve().parents[1]
NPZ_PATH = ROOT / "data" / "processed" / "hust_features.npz"
OUT_DIR = ROOT / "docs" / "figures"

# Bearing 6206 geometry (HUST paper, DOI 10.1186/s13104-023-06400-4):
# Nb = 9, d = 9.525 mm, D = 46.0 mm, alpha = 0 deg, nominal f_r = 25.0 Hz (1,500 RPM)
FAULT_FREQS_6206_HZ = {
    "FTF": 9.91,
    "2xFTF": 19.82,
    "BSF": 57.78,
    "2xBSF": 115.56,
    "BPFO": 89.21,
    "2xBPFO": 178.42,
    "BPFI": 135.79,
    "2xBPFI": 271.58,
}

_CAIRO_RENDERER = r"""
import json, math, sys
import cairo

payload = json.loads(sys.stdin.read())
panels = payload["panels"]
bands = payload["bands"]
markers = payload.get("markers", [])
title = payload["title"]
caption = payload["caption"]
x_max = payload["x_max"]
x_label = payload["x_label"]
out_path = payload["out_path"]

W, H = 1400, 1080
LEFT, RIGHT, TOP, BOTTOM = 95, 40, 80, 95
GAP = 36
n_p = len(panels)
panel_h = (H - TOP - BOTTOM - GAP * (n_p - 1)) / n_p
plot_w = W - LEFT - RIGHT

surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, W, H)
ctx = cairo.Context(surf)

# Background
ctx.set_source_rgb(0.06, 0.08, 0.12)
ctx.rectangle(0, 0, W, H)
ctx.fill()

# Title
ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
ctx.set_font_size(20)
ctx.set_source_rgb(0.93, 0.96, 1.0)
ctx.move_to(LEFT, 36)
ctx.show_text(title)

ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
ctx.set_font_size(13)
ctx.set_source_rgb(0.68, 0.76, 0.86)
ctx.move_to(LEFT, 58)
ctx.show_text(caption)

band_colors = [
    (0.16, 0.35, 0.55, 0.22),
    (0.20, 0.48, 0.45, 0.22),
    (0.45, 0.40, 0.18, 0.22),
    (0.48, 0.25, 0.35, 0.22),
    (0.35, 0.22, 0.52, 0.22),
]

for idx, p in enumerate(panels):
    py = TOP + idx * (panel_h + GAP)
    # Panel box
    ctx.set_source_rgb(0.09, 0.12, 0.18)
    ctx.rectangle(LEFT, py, plot_w, panel_h)
    ctx.fill()

    # Shaded bands
    for b_i, (lo, hi, bname) in enumerate(bands):
        if lo >= x_max:
            continue
        hi_c = min(hi, x_max)
        x0 = LEFT + (lo / x_max) * plot_w
        x1 = LEFT + (hi_c / x_max) * plot_w
        r, g, b, a = band_colors[b_i % len(band_colors)]
        ctx.set_source_rgba(r, g, b, a)
        ctx.rectangle(x0, py, x1 - x0, panel_h)
        ctx.fill()
        if idx == 0 and (x1 - x0) > 55:
            ctx.set_source_rgba(0.82, 0.88, 0.95, 0.85)
            ctx.set_font_size(11)
            ctx.move_to(x0 + 5, py + 15)
            ctx.show_text(bname)

    # Grid lines
    ctx.set_line_width(1.0)
    ctx.set_source_rgba(0.35, 0.42, 0.52, 0.28)
    for t in range(1, 5):
        gx = LEFT + (t / 5.0) * plot_w
        ctx.move_to(gx, py)
        ctx.line_to(gx, py + panel_h)
    ctx.stroke()

    # Fault markers (envelope plot)
    for m_i, m in enumerate(markers):
        mx = LEFT + (m["hz"] / x_max) * plot_w
        if LEFT <= mx <= LEFT + plot_w:
            ctx.set_source_rgba(*m["color"], 0.85)
            ctx.set_dash([5.0, 4.0])
            ctx.set_line_width(1.3)
            ctx.move_to(mx, py)
            ctx.line_to(mx, py + panel_h)
            ctx.stroke()
            ctx.set_dash([])
            if idx == 0:
                ctx.set_font_size(10)
                ctx.move_to(mx + 2, py + 30 + (m_i % 3) * 12)
                ctx.show_text(f"{m['label']} ({m['hz']:.1f})")

    # Spectrum trace
    freqs = p["freqs"]
    mags = p["mags"]
    ymax = max(max(mags), 1e-9) * 1.08
    ctx.set_source_rgb(0.30, 0.82, 0.98)
    ctx.set_line_width(1.4)
    first = True
    for fx, my in zip(freqs, mags):
        if fx > x_max:
            break
        px = LEFT + (fx / x_max) * plot_w
        py_val = py + panel_h - (my / ymax) * (panel_h - 18)
        if first:
            ctx.move_to(px, py_val)
            first = False
        else:
            ctx.line_to(px, py_val)
    ctx.stroke()

    # Border & panel label
    ctx.set_source_rgb(0.30, 0.38, 0.50)
    ctx.set_line_width(1.0)
    ctx.rectangle(LEFT, py, plot_w, panel_h)
    ctx.stroke()

    ctx.set_font_size(13)
    ctx.set_source_rgb(0.95, 0.97, 1.0)
    ctx.move_to(LEFT + 10, py + panel_h - 10)
    ctx.show_text(p["label"])

# X-axis ticks
ctx.set_font_size(12)
ctx.set_source_rgb(0.75, 0.82, 0.90)
for t in range(6):
    val = (t / 5.0) * x_max
    tx = LEFT + (t / 5.0) * plot_w
    ctx.move_to(tx - 15, H - BOTTOM + 22)
    ctx.show_text(f"{val:.0f}")
ctx.move_to(LEFT + plot_w / 2 - 70, H - 22)
ctx.show_text(x_label)

surf.write_to_png(out_path)
print("Saved", out_path)
"""


def _render_cairo(payload: dict) -> None:
    proc = subprocess.run(
        ["/usr/bin/python3", "-c", _CAIRO_RENDERER],
        input=json.dumps(payload),
        text=True,
        capture_output=True,
        check=True,
    )
    print(proc.stdout.strip())


def main() -> None:
    if not NPZ_PATH.exists():
        raise FileNotFoundError(f"Missing {NPZ_PATH}")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    d = np.load(str(NPZ_PATH), allow_pickle=True)
    wf_files = list(d["waveform_files"])
    wfs = d["sample_waveforms"]
    win_idxs = d["sample_window_indices"]

    targets = [
        ("N604.mat", "normal"),
        ("I604.mat", "inner"),
        ("O604.mat", "outer"),
        ("B604.mat", "ball"),
    ]
    slot = 1  # second stored excerpt per file (window 66 for N/I/O, 40 for B604)

    fft_panels = []
    env_panels = []
    desc_parts = []

    for fname, cls_name in targets:
        f_i = wf_files.index(fname)
        seg = wfs[f_i, slot].astype(np.float64)
        w_idx = int(win_idxs[f_i, slot])
        n = len(seg)
        freqs = np.fft.rfftfreq(n, d=1.0 / FS_HZ)

        fft_mag = np.abs(np.fft.rfft(seg)) / n
        env = np.abs(hilbert(seg))
        env_ac = env - np.mean(env)
        env_mag = np.abs(np.fft.rfft(env_ac)) / n

        # Downsample FFT plot to max-per-bin stride=4 for crisp rendering across 0..25.6 kHz
        stride = 4
        f_ds = freqs[: len(freqs) // stride * stride].reshape(-1, stride).mean(axis=1)
        m_ds = fft_mag[: len(fft_mag) // stride * stride].reshape(-1, stride).max(axis=1)
        fft_panels.append({
            "label": f"{cls_name} — {fname} (window #{w_idx})",
            "freqs": f_ds.tolist(),
            "mags": m_ds.tolist(),
        })

        mask_env = freqs <= 1000.0
        env_panels.append({
            "label": f"{cls_name} — {fname} (window #{w_idx})",
            "freqs": freqs[mask_env].tolist(),
            "mags": env_mag[mask_env].tolist(),
        })
        desc_parts.append(f"{fname}[w#{w_idx}]")

    caption = (
        "Single 5,120-sample (0.100 s) window per recording at 51,200 Hz (NOT averaged): "
        + ", ".join(desc_parts)
    )

    _render_cairo({
        "title": "HUST Bearing 6206 @ 400 W — Single-Window FFT Magnitude Spectra (0–25,600 Hz)",
        "caption": caption,
        "panels": fft_panels,
        "bands": [(lo, hi, f"fft_band_{i} ({int(lo)}-{int(hi)} Hz)") for i, (lo, hi) in enumerate(FFT_BANDS_HZ)],
        "markers": [],
        "x_max": 25_600.0,
        "x_label": "Frequency (Hz) — Nyquist = 25,600 Hz (df = 10.0 Hz)",
        "out_path": str(OUT_DIR / "hust_6206_400W_fft_spectra.png"),
    })

    markers = [
        {"label": "FTF", "hz": FAULT_FREQS_6206_HZ["FTF"], "color": (0.65, 0.75, 0.85)},
        {"label": "2xFTF", "hz": FAULT_FREQS_6206_HZ["2xFTF"], "color": (0.65, 0.75, 0.85)},
        {"label": "BSF", "hz": FAULT_FREQS_6206_HZ["BSF"], "color": (0.98, 0.75, 0.25)},
        {"label": "2xBSF", "hz": FAULT_FREQS_6206_HZ["2xBSF"], "color": (0.98, 0.75, 0.25)},
        {"label": "BPFO", "hz": FAULT_FREQS_6206_HZ["BPFO"], "color": (0.98, 0.40, 0.40)},
        {"label": "2xBPFO", "hz": FAULT_FREQS_6206_HZ["2xBPFO"], "color": (0.98, 0.40, 0.40)},
        {"label": "BPFI", "hz": FAULT_FREQS_6206_HZ["BPFI"], "color": (0.45, 0.95, 0.55)},
        {"label": "2xBPFI", "hz": FAULT_FREQS_6206_HZ["2xBPFI"], "color": (0.45, 0.95, 0.55)},
    ]
    _render_cairo({
        "title": "HUST Bearing 6206 @ 400 W — Single-Window Hilbert Envelope Spectra (0–1,000 Hz)",
        "caption": caption,
        "panels": env_panels,
        "bands": [(lo, hi, f"env_band_{i} ({int(lo)}-{int(hi)} Hz)") for i, (lo, hi) in enumerate(ENV_BANDS_HZ) if lo < 1000],
        "markers": markers,
        "x_max": 1_000.0,
        "x_label": "Envelope Frequency (Hz) — nominal f_r = 25.0 Hz (1,500 RPM)",
        "out_path": str(OUT_DIR / "hust_6206_400W_envelope_spectra.png"),
    })


if __name__ == "__main__":
    main()
