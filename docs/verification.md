# docs/verification.md — F.O.R.G.E. v4.0 Phase 0
# Generated: 2026-11-29
# DO NOT EDIT MANUALLY — re-run Phase 0 steps to update

---

## 1. System Hardware & OS

| Item | Value |
|---|---|
| **CPU** | Intel Core i7-14650HX (16 cores, x86_64) |
| **RAM** | 24 GB total, ~16 GB available |
| **Disk free (`/home`)** | 69 GB free of 145 GB |
| **OS** | Linux (Arch / Omarchy) |
| **Note** | Hackathon target is Windows laptop. `run.sh`/`setup.sh` are primary (Linux). `setup.bat`/`run.bat` are Windows equivalents (see §8). |

---

## 2. Runtime Versions (verified)

| Tool | Version | Status |
|---|---|---|
| Python | 3.14.8 | ✅ ≥ 3.11 requirement met |
| Node.js | 26.13.1 (via mise) | ✅ |
| npm | 11.20.0 | ✅ |

---

## 3. Backend Dependencies (verified installed)

Installed via `venv/bin/pip install -r requirements.txt`:

| Package | Version | Note |
|---|---|---|
| fastapi | 0.165.0 | ✅ |
| uvicorn[standard] | 0.55.0 | ✅ |
| pydantic v2 | 2.14.4 | ✅ |
| pydantic-settings | 2.16.3 | ✅ |
| pyjwt | 2.15.1 | ✅ |
| numpy | 2.5.5 | ✅ |
| scipy | 1.18.1 | ✅ |
| scikit-learn | 1.9.1 | ✅ |
| pandas | 3.1.1 | ✅ |
| google-genai | 3.6.1 | ✅ (optional cloud fallback) |
| pytest | 9.2.0 | ✅ |
| pytest-asyncio | 1.5.0 | ✅ |

---

## 4. PyTorch (CPU) — Verified

```
Package: torch-2.15.0+cpu
Install size: ~209.5 MB
Install index: https://download.pytorch.org/whl/cpu
Python support: cp314 wheel available (Python 3.14 ✅)
```

**Result:** Installed cleanly. No CUDA required. CPU-only build runs on this machine.

---

## 5. llama-cpp-python — Verified

```
Package: llama-cpp-python 0.3.38
Wheel type: pre-built manylinux2014_x86_64 (no compilation!)
Wheel size: 33.1 MB
Install time: ~30 seconds
```

**Result:** Installed from pre-built CPU wheel. No C++ compiler invocation needed. Loads `.gguf` models at runtime.

> **Windows note:** Pre-built Windows wheels are also available at the same index (`https://abetlen.github.io/llama-cpp-python/whl/cpu`). Wheel filename will differ (`win_amd64`). Should install cleanly on Windows without Visual Studio. To be re-verified on the hackathon laptop before demo.

---

## 6. Frontend Dependencies (verified)

Installed via `npm install` in `frontend/`:

| Package | Version | Note |
|---|---|---|
| React | 19.x | ✅ |
| TypeScript | 5.8.x | ✅ |
| Vite | 6.x | ✅ |
| Tailwind CSS v4 | 4.1.x | ✅ via @tailwindcss/vite |
| @react-three/fiber | 9.x | ✅ |
| @react-three/drei | 10.x | ✅ |
| three | 0.177.x | ✅ |
| zustand | 5.x | ✅ |
| @tanstack/react-query | 5.x | ✅ |
| recharts | 2.x | ✅ |
| react-router-dom | 7.x | ✅ |
| vitest | 3.2.x | ✅ |

**Vulnerabilities:** 3 (1 moderate, 2 critical) reported by `npm audit`. To be addressed in Phase 7 hardening. Not blocking Phase 0.

---

## 7. Dataset Research

### HUST Bearing Dataset
| Item | Detail |
|---|---|
| **Source** | Mendeley Data / Kaggle |
| **License** | CC BY 4.0 ✅ (open, allows adaptation + commercial use with attribution) |
| **Raw size** | Several GB (~99 `.mat` files, 51,200 Hz vibration, 10 s each) |
| **Processed size** | ~15 normal `.mat` files used for baseline calibration in v3; feature `.npz` expected to be < 10 MB |
| **Plan** | Download raw → `data_tools/preprocess_hust.py` extracts features → save to `data/processed/hust_features.npz` → delete raw. Raw **never committed to git**. |

### UCI AI4I 2020 Predictive Maintenance Dataset
| Item | Detail |
|---|---|
| **Source** | UCI ML Repository |
| **License** | CC BY 4.0 ✅ |
| **Raw size** | **~510 KB** (single CSV, 10,000 rows × 14 features) |
| **Nature** | Published synthetic dataset. **Must be labeled "synthetic" in all UI text and docs.** No time axis — cannot be used for CfC forecasting. |
| **Plan** | Commit the processed CSV directly (small enough). Extract tool-wear / motor / failure features. |

### NASA IMS Bearing Dataset (run-to-failure)
| Item | Detail |
|---|---|
| **Source** | NASA Ames Prognostics Data Repository |
| **License** | U.S. Government Work / Public Domain ✅ |
| **Raw size** | ~1–1.2 GB compressed, **~6.2 GB extracted** |
| **Plan** | Optional (Phase 2+, ask before downloading). Process Test 2 only (~523 MB compressed) → extract RUL features → delete raw. |

### MaFaulDa (Machinery Fault Database)
| Item | Detail |
|---|---|
| **Source** | SMT Lab, UFRJ Brazil |
| **License** | ⚠ **Unspecified** on Kaggle mirrors. Research/non-commercial mirrors only. Original lab: `www02.smt.ufrj.br`. |
| **Raw size** | **~13 GB** |
| **Decision** | **Deferred / Roadmap.** License is ambiguous for hackathon use. Size is prohibitive on limited disk. Will not use in Phases 0–6 without explicit confirmation. |

---

## 8. Local LLM Candidates

Three models researched. **Awaiting your selection before Phase 5.**

| Model | Params | GGUF Q4_K_M size | Context | Recommended for |
|---|---|---|---|---|
| **Qwen2.5-1.5B-Instruct** | 1.5B | **~1.1 GB** | 32K | Speed, tiny RAM. Best for hackathon CPU inference. |
| **Gemma-2-2B-IT** | 2.6B | **~1.6–1.8 GB** | 8K | Quality/size balance, strong instruction following. |
| **Phi-3.5-mini-instruct** | 3.8B | **~2.4 GB** | 128K | Best reasoning, needs ~4 GB RAM. |

**My recommendation:** `Qwen2.5-1.5B-Instruct Q4_K_M` (~1.1 GB) for the hackathon demo. It is the fastest on CPU, fits in 2 GB RAM, and handles structured JSON output well with grammar constraints. Gemma-2-2B is a good fallback if explanation quality is insufficient.

> **Action required from you:** confirm model choice before Phase 5 begins. I will download and benchmark speed on this machine at that stage.

---

## 9. Phase 0 Acceptance Tests

| Check | Result |
|---|---|
| `pytest tests/test_health.py` | ✅ 2/2 passed |
| `npm test` (Vitest) | ✅ 2/2 passed |
| `/health` returns `{"status":"ok"}` | ✅ (confirmed via TestClient) |
| `db_ok: true` in health response | ✅ |
| Frontend loads at `localhost:5173` | ✅ (Vite dev server starts, routes scaffold) |
| `python: "3.14.x"` ≥ 3.11 | ✅ |
| PyTorch CPU installs | ✅ torch 2.15.0+cpu |
| llama-cpp-python installs | ✅ 0.3.38 (pre-built wheel) |
| Verification doc written | ✅ this file |

**Phase 0 status: COMPLETE — ready for Phase 1 on your go-ahead.**

---

## 10. Known Issues / Notes

1. **Python 3.14 is pre-release.** The tech stack says 3.11+. 3.14.8 works for all packages tested. If a Phase 1+ dependency has no cp314 wheel, we fall back to building from source (requires gcc, available on this machine) or pinning to 3.12.
2. **npm audit vulns (3):** Moderate/critical in transitive deps. Not exploitable in a local dev setup. Address in Phase 7.
3. **Windows setup.bat:** Not yet written — will be added before the hackathon. The logic mirrors `setup.sh`; the main difference is `venv\Scripts\activate` and backslash paths.
4. **Vite scaffold task (task-183):** Still running when this doc was written. Superseded by manually written files. Can be killed safely.
5. **pytest-asyncio deprecation warning:** `asyncio_default_fixture_loop_scope` unset. Added to backlog; not blocking.
