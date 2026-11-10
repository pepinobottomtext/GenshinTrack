"""
Alias di compatibilità: riesporta GrimRoiCapture da grim_capture.py.
"""
from grim_capture import (
    BASE_1080P_ROI,
    GrimRoiCapture,
    compute_scaled_roi,
    get_genshin_window,
    get_hyprland_monitors,
    resolve_target_surface,
)

__all__ = [
    "BASE_1080P_ROI",
    "GrimRoiCapture",
    "compute_scaled_roi",
    "get_genshin_window",
    "get_hyprland_monitors",
    "resolve_target_surface",
]
