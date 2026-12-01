"""Inventory HUST raw MAT files without modifying them."""
from __future__ import annotations
import argparse, collections, json
from pathlib import Path
from data_tools.cnn_data import LABELS, identify_file, load_mat_windows

def main():
    p = argparse.ArgumentParser(); p.add_argument('--raw-dir', type=Path, default=Path('data/raw/hust')); a = p.parse_args()
    paths = sorted(a.raw_dir.glob('*.mat'))
    counts = collections.Counter(); classes = collections.defaultdict(set); windows = {}
    for path in paths:
        label, bearing, load = identify_file(path); counts[label] += 1; classes[(bearing, load)].add(label)
        _, idx = load_mat_windows(path); windows[path.name] = len(idx)
    missing = {f'620{b}-{load}': sorted(set(LABELS)-classes[(b, load)]) for b in '45678' for load in ('00','02','04') if set(LABELS)-classes[(b, load)]}
    print(json.dumps({'raw_dir': str(a.raw_dir), 'mat_count': len(paths), 'filenames': [x.name for x in paths],
                      'prefix_label_counts': dict(sorted(counts.items())), 'files_by_complete_windows': dict(collections.Counter(windows.values())),
                      'missing_classes_by_bearing_load': missing}, indent=2))
    if len(paths) != 99: raise SystemExit(f'Expected 99 .mat files, found {len(paths)}')
if __name__ == '__main__': main()
