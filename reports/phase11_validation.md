# FORGE ML Extras — Phase 11: Evidence-Based Detection Validation Report

**Date:** 2026-12-02  
**Project Directory:** `/home/dark/Documents/FORGE/forge-ml-extras`  
**Verdict:** `CONDITIONAL PASS` (Existing production scoring retained per safety rules)

---

## 1. Decision & Rationale

Per Phase 8 and Phase 11 safety constraints, **no production threshold, IsolationForest, EMA, or NAMUR logic was modified**. Offline ablations in Phases 8–9 demonstrated that pooling continuous RPM/load sweeps into a single IsolationForest destroys healthy calibration (`100%` `M+` FPR), while discrete regime banks fail to eliminate `*_roc` ramp false positives (`96.7%–98.4%`) without risking fault suppression. Retaining the machine-specific `PartIsolationForest` + `EMA_ALPHA=0.25` + NAMUR `35/55/80` pipeline preserves raw anomaly scores, EMA/NAMUR visibility, and `97.07%–98.05%` fault TPR across operating points.

---

## 2. Revalidation Results (`5` Seeds: `42, 0, 1, 7, 99`, Phase 10 Reproducible Generator)

### 2.1 Healthy Scenarios (`M+` and `O+` False Positive Rates)

| Scenario | `M+` FPR Mean (Std) | `O+` FPR Mean | Mean EMA |
|---|---:|---:|---:|
| `nominal_3200_0.40` | `3.64%` (`6.20%`) | `0.00%` | `20.67` |
| `low_rpm_1200_0.40` | `0.45%` (`0.91%`) | `0.00%` | `18.93` |
| `high_load_3200_0.85` | `3.41%` (`5.75%`) | `0.00%` | `19.95` |
| `gradual_load_shift` | `78.86%` (`1.16%`) | `76.59%` | `77.03` |
| `rpm_ramp` | `80.91%` (`0.45%`) | `77.95%` | `67.96` |

![Healthy FPR Revalidation](phase11_figures/healthy_fpr_revalidation.svg)

### 2.2 All `7` Fault Types Across Multi-Operating-Point Matrix

| Fault Type | `3200 / 0.40` `M+` (`O+`) | `1200 / 0.25` `M+` (`O+`) | `3200 / 0.85` `M+` (`O+`) | `M+` Latency (pkts) | Recovery `<M` (pkts) |
|---|---:|---:|---:|---:|---:|
| `inner_race` | `97.56%` (`95.12%`) | `97.56%` (`95.12%`) | `97.56%` (`95.12%`) | `1.0` | `53.8–54.0` |
| `outer_race` | `97.56%` (`95.12%`) | `97.56%` (`95.12%`) | `97.56%` (`95.12%`) | `1.0` | `53.8–54.0` |
| `ball_defect` | `97.56%` (`95.12%`) | `97.56%` (`95.12%`) | `97.56%` (`95.12%`) | `1.0` | `53.8–54.0` |
| `shaft_imbalance` | `97.56%` (`92.68%`) | `97.07%` (`91.22%`) | `97.56%` (`92.20%`) | `1.0–1.2` | `53.4–53.8` |
| `misalignment` | `97.56%` (`92.20%`) | `97.56%` (`91.71%`) | `97.56%` (`92.20%`) | `1.0` | `53.8–54.0` |
| `mechanical_looseness` | `97.56%` (`93.66%`) | `97.56%` (`93.17%`) | `97.56%` (`92.68%`) | `1.0` | `53.8–54.0` |
| `transient_shock` | `98.05%` (`95.12%`) | `97.56%` (`95.12%`) | `97.56%` (`95.12%`) | `0.8–1.0` | `53.8–54.0` |

![Fault TPR Multi-Op](phase11_figures/fault_tpr_multi_op.svg)

---

## 3. Artifacts

- [phase11_design.md](file:///home/dark/Documents/FORGE/forge-ml-extras/reports/phase11_design.md)
- [phase11_validation.md](file:///home/dark/Documents/FORGE/forge-ml-extras/reports/phase11_validation.md)
- [phase11_validation.json](file:///home/dark/Documents/FORGE/forge-ml-extras/reports/phase11_validation.json)
- [healthy_fpr_revalidation.svg](file:///home/dark/Documents/FORGE/forge-ml-extras/reports/phase11_figures/healthy_fpr_revalidation.svg)
- [fault_tpr_multi_op.svg](file:///home/dark/Documents/FORGE/forge-ml-extras/reports/phase11_figures/fault_tpr_multi_op.svg)
