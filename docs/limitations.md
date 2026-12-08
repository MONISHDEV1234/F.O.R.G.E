# F.O.R.G.E. v4.0 — Known Limitations

1. **Weak outer-race recall under single-load training (`O602`, `O802`, `O800`):**
   Pooled primary recall for `outer` is `80.17%` (`95%` CI: `[61.14%, 97.76%]`), dropping to `60.90%` in Rotation 3 (`train N@04 → val N@00 → test @02`), where `O602.mat` (`1.01%`, `0` episodes) and `O802.mat` (`3.52%`, `0` episodes) are missed. Feature amplitudes in these files are 3–17× above normal; our unverified hypothesis is that axis-aligned `IsolationForest` splits trained on a single loaded file (`N@04`) paired with higher-variance `N@00` validation inflate the calibrated threshold (`0.218`) above their scores.

2. **Operating-condition & load dependence:**
   *Live machines:* machine types with `operating_channels` (e.g. `cnc_mill`: `rpm`, `load_pct`) keep one baseline per learned
   speed/load and report unlearned points as NAMUR C instead of alarming (see README "Speed and load changes"). Faults at an
   unlearned point are not detected until it is learned. *The HUST replay below has no speed/load channel and is not affected by this.*
   Detection is sensitive to which load is used for baseline training. In Rotation 2 (`train N@02 → test @00`), window FAR reaches `18.39%` (`25` false episodes in `50.0 s`). In the single-part replay (`N600 + N602 → N604`), unseen `400 W` load triggered `57/199` NAMUR `M` windows. Training on 2 loads (`00 + 02 → 04`) reduces `04` NAMUR `M` to `1.81%`, but `02 + 04 → 00` still yields `16.18%` `M` and `26.03%` `O/F` FAR.

3. **Cross-bearing transfer limitation (Protocol 2):**
   Training on smaller bearings (`6204 + 6205`), calibrating on `6206`, and testing on larger bearings (`6207 + 6208`) gives `100.00%` recall at `38.27%` window FAR (`23` episodes in `60.0 s`). That `100%` recall at `38%` FAR is **not** evidence of good detection — it shows that thresholds do not transfer across bearing geometries and per-machine baselines are required.

4. **Small held-out normal duration (`150.0 s` total):**
   The pooled primary test set contains `15` normal files (`2,985` windows = `150.0 s`, `50.0 s` per rotation). This is too short to estimate an hourly false-alarm rate (`FA/hr`), so only raw episode counts over exact seconds are reported.

5. **Attribution is not a fault-type classifier:**
   Z-score attribution reports which features deviate most from the healthy baseline. While `inner` (`I604`) and `ball` (`B604`) shift to envelope bands, `outer` (`O604`) and normal `400 W` load (`N604`) both trigger `fft_band_4 (10–25.6 kHz)`. Attribution must not be interpreted as a fault diagnosis.

6. **133-feature rolling pipeline vs 19-feature benchmark:**
   In single-bearing HUST with ~197 training windows per file, the 133-feature rolling pipeline achieves `58.80%` pooled recall at `3.89%` FAR (collapsing to `13.17%` in Rotation 3) vs `93.37%` pooled recall at `7.10%` FAR for the 19-feature model.

7. **Experimental supervised fault-type CNN:** The local raw-data audit found 99 HUST MAT files. Bearings 6205–6208 have all seven classes; bearing 6204 lacks `ball` and `inner_ball` at every load and is excluded from seven-class results. The CNN has no measured performance result yet. Its scripts provide same-bearing cross-load rotations and rotated cross-bearing evaluation, with file-level leakage guards and bootstrap intervals. HUST is one testbench and does not establish generalization to other machines. The optional hint is disabled by default and cannot change detection, risk, or NAMUR.

8. **Experimental explanation LLM:** Provider, validator and fallback code is experimental; the feature is disabled by default. No base model has been selected and no model weights have been downloaded. The synthetic fine-tune data is not operational evidence. No quality or acceptance improvement over the deterministic template has been established.
