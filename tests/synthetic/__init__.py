"""
Physics-based forward CF-IRMS synthetic sequence simulator and ground-truth scenarios.
"""

from .scenarios import (
    build_dual_water_scenario,
    build_homogeneity_and_pt_scenario,
    build_indirect_blank_york_scenario,
    build_longitudinal_qc_campaign,
    build_solid_ea_cn_scenario,
    build_sulfur_workflow_scenario,
)
from .simulator import (
    AnomalySpec,
    BlankDistortion,
    DriftDistortion,
    InjectionSpec,
    LinearityDistortion,
    MemoryDistortion,
    ScaleDistortion,
    SimulatedSequence,
    SyntheticRunSpec,
    simulate_sequence,
)

__all__ = [
    "AnomalySpec",
    "BlankDistortion",
    "DriftDistortion",
    "InjectionSpec",
    "LinearityDistortion",
    "MemoryDistortion",
    "ScaleDistortion",
    "SimulatedSequence",
    "SyntheticRunSpec",
    "simulate_sequence",
    "build_dual_water_scenario",
    "build_homogeneity_and_pt_scenario",
    "build_indirect_blank_york_scenario",
    "build_longitudinal_qc_campaign",
    "build_solid_ea_cn_scenario",
    "build_sulfur_workflow_scenario",
]
