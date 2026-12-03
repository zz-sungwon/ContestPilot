"""Offline-only fixture selection; live collection never falls back to samples."""
from pathlib import Path


def offline_path(root, site):
    root = Path(root)
    captured = root / 'results' / f'{site}.json'
    return captured if captured.is_file() else root / 'sample_data' / f'{site}.json'
