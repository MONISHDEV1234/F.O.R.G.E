"""
ml_engine/dataset_loader.py — HUST Bearing Dataset Loader
Reads raw .mat vibration data, extracts features, and returns X (features) and y (labels).
"""

import os
import glob
import numpy as np
import scipy.io as sio
import logging
from scipy.stats import skew, kurtosis

logger = logging.getLogger("forge.ml.dataset")

DATASET_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "HUST_bearing")

def get_hust_normal_rms_mean(mat_files):
    """Computes a quick, robust mean RMS across normal files to calibrate scaling."""
    normal_files = [f for f in mat_files if os.path.basename(f).lower().startswith('n')]
    if not normal_files:
        return 0.21
    rms_list = []
    for f in normal_files[:2]:
        try:
            mat_data = sio.loadmat(f)
            signal_key = next(key for key in mat_data.keys() if not key.startswith('__'))
            signal = mat_data[signal_key]
            if len(signal.shape) > 1:
                signal = signal[:, 0]
            # Fast RMS on a subset of samples
            rms_list.append(np.sqrt(np.mean(signal[:100000]**2)))
        except Exception:
            pass
    return np.mean(rms_list) if rms_list else 0.21

def extract_features(signal, window_size=5120, profile=None, raw_vib_mean=0.21, t_offset=0.0):
    """
    Extracts time-domain features from a raw vibration signal.
    HUST bearing dataset has a sample rate of 51,200 Hz.
    We'll split the signal into chunks of `window_size` and extract features.
    """
    features = []
    # If signal is 2D, take the first column (assuming single axis vibration)
    if len(signal.shape) > 1:
        signal = signal[:, 0]
        
    num_windows = len(signal) // window_size
    for i in range(num_windows):
        window = signal[i*window_size : (i+1)*window_size]
        
        # Calculate only what is actually used (RMS)
        rms = np.sqrt(np.mean(window**2))
        
        if profile:
            # Time t flows continuously within this block starting at t_offset
            t = t_offset + i * 0.1
            from simulator.physics_math import synthesize_sensor, harmonic_oscillation
            
            # Synthesize RPM, Temperature, and Current using the exact physics core
            rpm_scaled = synthesize_sensor(t, profile, "rpm", phase_offset=0.0)
            temp_scaled = synthesize_sensor(t, profile, "temperature", phase_offset=1.1)
            curr_scaled = synthesize_sensor(t, profile, "current", phase_offset=0.7)
            
            # Combine real HUST vibration dynamics with machine oscillation and simulator noise
            vib_cfg = profile["vibration"]
            vib_base = vib_cfg["baseline"]
            hust_ratio = rms / raw_vib_mean if raw_vib_mean > 0 else 1.0
            
            # Oscillation component around 0
            osc = harmonic_oscillation(t, 0.0, vib_cfg["oscillation_amplitude"], vib_cfg["oscillation_frequency"], phase_offset=2.3)
            # Combine baseline + oscillation + HUST fluctuations + profile noise
            noise = np.random.normal(0, vib_cfg["noise_std"])
            rms_scaled = (vib_base + osc) * hust_ratio + noise
            rms_scaled = np.clip(rms_scaled, vib_cfg["min"], vib_cfg["max"] * 1.5)
        else:
            # Fallback legacy default simulation logic
            rms_scaled = rms
            temp_scaled = 40.0 + rms * 10.0 + np.random.normal(0, 1.0)
            rpm_scaled = 3000.0 + np.random.normal(0, 50.0)
            curr_scaled = 5.0 + rms * 2.0 + np.random.normal(0, 0.5)
        
        features.append([
            rpm_scaled, 
            temp_scaled, 
            rms_scaled, 
            curr_scaled
        ])
        
    return np.array(features)

def load_hust_data(is_anomaly_detection=True, profile=None, limit_files=15):
    """
    Loads the HUST bearing dataset as a list of feature blocks.
    For Anomaly Detection (Isolation Forest), we only need the Normal bearing data for training.
    """
    if not os.path.exists(DATASET_DIR) or not os.listdir(DATASET_DIR):
        logger.warning(f"HUST Bearing dataset not found at {DATASET_DIR}.")
        logger.warning("Using fallback simulated normal data for training...")
        return _generate_fallback_data(profile)

    # Read all .mat files in the directory
    mat_files = glob.glob(os.path.join(DATASET_DIR, "*.mat"))
    if not mat_files:
        logger.warning("No .mat files found in the dataset directory. Using fallback data...")
        return _generate_fallback_data(profile)
        
    # Filter normal files
    normal_files = []
    for file_path in mat_files:
        filename = os.path.basename(file_path).lower()
        if is_anomaly_detection and not (filename.startswith('n') or 'normal' in filename or 'baseline' in filename):
            continue
        normal_files.append(file_path)
        
    if not normal_files:
        logger.warning("No normal files found in the dataset. Using fallback...")
        return _generate_fallback_data(profile)
        
    # Sort files to ensure deterministic ordering
    normal_files.sort()
    
    # Apply limit
    if limit_files and len(normal_files) > limit_files:
        normal_files = normal_files[:limit_files]
        
    num_blocks = len(normal_files)
    logger.info(f"Found {num_blocks} normal .mat files. Calibrating vibration baseline...")
    raw_vib_mean = get_hust_normal_rms_mean(normal_files)
    logger.info(f"Calibrated HUST normal vibration RMS mean: {raw_vib_mean:.4f}")
    
    # Calculate max drift time to span the entire temperature drift envelope
    max_drift_time = 0.0
    if profile and "temperature" in profile:
        temp_cfg = profile["temperature"]
        max_temp = temp_cfg.get("max", 95.0)
        base_temp = temp_cfg.get("baseline", 65.0)
        drift_rate = temp_cfg.get("drift_rate", 0.0)
        if drift_rate > 0.0:
            max_drift_time = (max_temp - base_temp) / drift_rate

    all_features = []
    processed_count = 0
    for file_path in normal_files:
        filename = os.path.basename(file_path).lower()
        try:
            # Map this file's index to a time offset to cover the drift range
            if num_blocks > 1:
                t_offset = (processed_count / (num_blocks - 1)) * max_drift_time
            else:
                t_offset = 0.0
                
            mat_data = sio.loadmat(file_path)
            signal_key = next(key for key in mat_data.keys() if not key.startswith('__'))
            signal = mat_data[signal_key]
            
            file_features = extract_features(signal, profile=profile, raw_vib_mean=raw_vib_mean, t_offset=t_offset)
            all_features.append(file_features)
            processed_count += 1
        except Exception as e:
            logger.error(f"Error processing {filename}: {e}")
            
    if not all_features:
        logger.warning("Could not extract any normal data from the dataset. Using fallback...")
        return _generate_fallback_data(profile)
        
    logger.info(f"Dataset loaded successfully. Extracted {len(all_features)} blocks scaled to profile.")
    return all_features

def _generate_fallback_data(profile=None):
    """Generates synthetic normal telemetry if the real dataset is missing, scaled to profile."""
    if not profile:
        # Default minimal profile fallback
        profile = {
            "rpm": {"baseline": 3000, "min": 2000, "max": 4000, "noise_std": 10.0, "oscillation_amplitude": 50, "oscillation_frequency": 0.08},
            "temperature": {"baseline": 60.0, "min": 40.0, "max": 90.0, "noise_std": 0.3, "oscillation_amplitude": 1.5, "oscillation_frequency": 0.01, "drift_rate": 0.0004},
            "vibration": {"baseline": 0.75, "min": 0.1, "max": 4.0, "noise_std": 0.04, "oscillation_amplitude": 0.1, "oscillation_frequency": 0.15},
            "current": {"baseline": 11.0, "min": 8.0, "max": 18.0, "noise_std": 0.12, "oscillation_amplitude": 0.5, "oscillation_frequency": 0.05}
        }
    
    # Calculate max drift time
    max_drift_time = 0.0
    if "temperature" in profile:
        temp_cfg = profile["temperature"]
        max_temp = temp_cfg.get("max", 95.0)
        base_temp = temp_cfg.get("baseline", 65.0)
        drift_rate = temp_cfg.get("drift_rate", 0.0)
        if drift_rate > 0.0:
            max_drift_time = (max_temp - base_temp) / drift_rate

    from simulator.physics_math import generate_normal_reading
    blocks = []
    num_blocks = 15
    # Generate 15 blocks of 100 samples (1500 total) at different time offsets to cover drift
    for b in range(num_blocks):
        block_features = []
        if num_blocks > 1:
            t_offset = (b / (num_blocks - 1)) * max_drift_time
        else:
            t_offset = 0.0
            
        for step in range(100):
            t = t_offset + step * 0.1
            reading = generate_normal_reading(t, profile)
            block_features.append([
                reading["rpm"],
                reading["temperature"],
                reading["vibration"],
                reading["current"]
            ])
        blocks.append(np.array(block_features))
    return blocks
