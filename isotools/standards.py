"""
Registry of certified international Reference Materials (standards) used in IRMS.
Includes IAEA, USGS, NIST, and IUPAC primary/secondary reference materials for N, H, O, and C.
Lab-specific working standards belong in external TOML LabProfile configurations.
"""

import warnings
from typing import Any, Dict, List, Optional

from .models import ReferenceMaterial

# =============================================================================
# 1. NITROGEN STANDARDS (d15n vs. AIR-N2)
#    All u_true values represent strict 1-sigma (k=1) standard uncertainties.
# =============================================================================
USGS32 = ReferenceMaterial(
    name="USGS32",
    d_true=180.0,
    u_true=0.0,  # Exact assigned scale anchor at +180 ‰ per IUPAC/IAEA (inter-lab 1SD = 1.3 ‰)
    aliases=["USGS-32", "KN032"],
    target_column="d15n",
    mass_fraction=13.85,
    category="primary",
    matrix="potassium nitrate",
    scale="AIR-N2",
    citation="Böhlke & Coplen (1995); IAEA-TECDOC-825 / IUPAC",
)

USGS34 = ReferenceMaterial(
    name="USGS34",
    d_true=-1.8,
    u_true=0.1,  # k=1 standard uncertainty (NIST RM 8568 expanded U(k=2) = 0.2 ‰)
    aliases=["USGS-34", "KN034"],
    target_column="d15n",
    mass_fraction=13.85,
    category="secondary",
    matrix="potassium nitrate",
    scale="AIR-N2",
    citation="Böhlke et al. (2003); NIST RM 8568",
)

USGS35 = ReferenceMaterial(
    name="USGS35",
    d_true=2.7,
    u_true=0.1,  # k=1 standard uncertainty (NIST RM 8569 expanded U(k=2) = 0.2 ‰)
    aliases=["USGS-35", "KN035"],
    target_column="d15n",
    mass_fraction=16.47,
    category="secondary",
    matrix="sodium nitrate",
    scale="AIR-N2",
    citation="Böhlke et al. (2003); NIST RM 8569",
)

IAEA_N1 = ReferenceMaterial(
    name="IAEA-N-1",
    d_true=0.4,
    u_true=0.2,
    aliases=["IAEA-N1", "IAEAN1", "N-1"],
    target_column="d15n",
    mass_fraction=21.20,
    category="secondary",
    matrix="ammonium sulfate",
    scale="AIR-N2",
    citation="IAEA-N-1 Reference Sheet; Böhlke & Coplen (1995)",
)

IAEA_N2 = ReferenceMaterial(
    name="IAEA-N-2",
    d_true=20.3,
    u_true=0.2,
    aliases=["IAEA-N2", "IAEAN2", "N-2"],
    target_column="d15n",
    mass_fraction=21.20,
    category="secondary",
    matrix="ammonium sulfate",
    scale="AIR-N2",
    citation="IAEA-N-2 Reference Sheet; Böhlke & Coplen (1995)",
)

IAEA_NO3 = ReferenceMaterial(
    name="IAEA-NO-3",
    d_true=4.7,
    u_true=0.15,  # k=1 standard uncertainty (NIST RM 8549 expanded U(k=2) = 0.3 ‰)
    aliases=["IAEA-NO3", "IAEANO3", "NO-3", "USGS33"],
    target_column="d15n",
    mass_fraction=13.85,
    category="secondary",
    matrix="potassium nitrate",
    scale="AIR-N2",
    citation="IAEA-NO-3 Reference Sheet; NIST RM 8549",
)

IAEA600_N = ReferenceMaterial(
    name="IAEA-600_N",
    d_true=1.0,
    u_true=0.2,
    aliases=["IAEA-600", "IAEA600", "Caffeine IAEA-600"],
    target_column="d15n",
    mass_fraction=28.85,
    category="secondary",
    matrix="caffeine",
    scale="AIR-N2",
    citation="Coplen et al. (2006); IAEA-600 Reference Sheet",
)

USGS40_N = ReferenceMaterial(
    name="USGS40_N",
    d_true=-4.52,
    u_true=0.06,
    aliases=["USGS40", "USGS-40"],
    target_column="d15n",
    mass_fraction=9.52,
    category="secondary",
    matrix="L-glutamic acid",
    scale="AIR-N2",
    citation="Qi et al. (2003); USGS RSIL Certificate",
)

USGS41A_N = ReferenceMaterial(
    name="USGS41a_N",
    d_true=47.55,
    u_true=0.15,
    aliases=["USGS41a", "USGS-41a", "USGS41A", "USGS-41A"],
    target_column="d15n",
    mass_fraction=9.52,
    category="secondary",
    matrix="L-glutamic acid",
    scale="AIR-N2",
    citation="Qi et al. (2016); USGS RSIL Certificate",
)

USGS61_N = ReferenceMaterial(
    name="USGS61_N",
    d_true=-2.87,
    u_true=0.04,
    aliases=["USGS61", "USGS-61"],
    target_column="d15n",
    mass_fraction=28.85,
    category="secondary",
    matrix="caffeine",
    scale="AIR-N2",
    citation="Schimmelmann et al. (2016); USGS RSIL Certificate",
)

USGS62_N = ReferenceMaterial(
    name="USGS62_N",
    d_true=20.17,
    u_true=0.06,
    aliases=["USGS62", "USGS-62"],
    target_column="d15n",
    mass_fraction=28.85,
    category="secondary",
    matrix="caffeine",
    scale="AIR-N2",
    citation="Schimmelmann et al. (2016); USGS RSIL Certificate",
)

USGS63_N = ReferenceMaterial(
    name="USGS63_N",
    d_true=37.83,
    u_true=0.06,
    aliases=["USGS63", "USGS-63"],
    target_column="d15n",
    mass_fraction=28.85,
    category="secondary",
    matrix="caffeine",
    scale="AIR-N2",
    citation="Schimmelmann et al. (2016); USGS RSIL Certificate",
)

USGS64_N = ReferenceMaterial(
    name="USGS64_N",
    d_true=1.76,
    u_true=0.06,
    aliases=["USGS64", "USGS-64"],
    target_column="d15n",
    mass_fraction=18.66,
    category="secondary",
    matrix="glycine",
    scale="AIR-N2",
    citation="Schimmelmann et al. (2016); USGS RSIL Certificate",
)

USGS65_N = ReferenceMaterial(
    name="USGS65_N",
    d_true=20.68,
    u_true=0.06,
    aliases=["USGS65", "USGS-65"],
    target_column="d15n",
    mass_fraction=18.66,
    category="secondary",
    matrix="glycine",
    scale="AIR-N2",
    citation="Schimmelmann et al. (2016); USGS RSIL Certificate",
)

USGS66_N = ReferenceMaterial(
    name="USGS66_N",
    d_true=40.83,
    u_true=0.06,
    aliases=["USGS66", "USGS-66"],
    target_column="d15n",
    mass_fraction=18.66,
    category="secondary",
    matrix="glycine",
    scale="AIR-N2",
    citation="Schimmelmann et al. (2016); USGS RSIL Certificate",
)

# =============================================================================
# 2. WATER STANDARDS - HYDROGEN (d2h vs. VSMOW-SLAP)
# =============================================================================
VSMOW_H = ReferenceMaterial(
    name="VSMOW_H",
    d_true=0.0,
    u_true=0.0,  # Primary VSMOW-SLAP scale-defining standard (exact by definition)
    aliases=["VSMOW"],
    target_column="d2h",
    category="primary",
    matrix="water",
    scale="VSMOW-SLAP",
    citation="IAEA / IUPAC VSMOW-SLAP Scale Definition (Coplen, 1994)",
)

SLAP_H = ReferenceMaterial(
    name="SLAP_H",
    d_true=-428.0,
    u_true=0.0,  # Primary VSMOW-SLAP scale-defining standard (exact by definition)
    aliases=["SLAP"],
    target_column="d2h",
    category="primary",
    matrix="water",
    scale="VSMOW-SLAP",
    citation="IAEA / IUPAC VSMOW-SLAP Scale Definition (Coplen, 1994)",
)

VSMOW2_H = ReferenceMaterial(
    name="VSMOW2_H",
    d_true=0.0,
    u_true=0.3,
    aliases=["VSMOW2", "VSMOW-2"],
    target_column="d2h",
    category="secondary",
    matrix="water",
    scale="VSMOW-SLAP",
    citation="IAEA VSMOW2 Reference Sheet (2009)",
)

SLAP2_H = ReferenceMaterial(
    name="SLAP2_H",
    d_true=-427.5,
    u_true=0.3,
    aliases=["SLAP2", "SLAP-2"],
    target_column="d2h",
    category="secondary",
    matrix="water",
    scale="VSMOW-SLAP",
    citation="IAEA SLAP2 Reference Sheet (2009)",
)

GISP_H = ReferenceMaterial(
    name="GISP_H",
    d_true=-189.5,
    u_true=1.2,
    aliases=["GISP"],
    target_column="d2h",
    category="secondary",
    matrix="water",
    scale="VSMOW-SLAP",
    citation="IAEA GISP Reference Sheet",
)

USGS45_H = ReferenceMaterial(
    name="USGS45_H",
    d_true=-10.3,
    u_true=0.2,  # k=1 standard uncertainty (USGS RSIL expanded U(k=2) = 0.4 ‰)
    aliases=["USGS45", "USGS-45"],
    target_column="d2h",
    category="secondary",
    matrix="water",
    scale="VSMOW-SLAP",
    citation="USGS RSIL Report of Investigation (USGS45)",
)

USGS46_H = ReferenceMaterial(
    name="USGS46_H",
    d_true=-235.8,
    u_true=0.35,  # k=1 standard uncertainty (USGS RSIL expanded U(k=2) = 0.7 ‰)
    aliases=["USGS46", "USGS-46"],
    target_column="d2h",
    category="secondary",
    matrix="water",
    scale="VSMOW-SLAP",
    citation="USGS RSIL Report of Investigation (USGS46)",
)

USGS47_H = ReferenceMaterial(
    name="USGS47_H",
    d_true=-150.2,
    u_true=0.25,  # k=1 standard uncertainty (USGS RSIL expanded U(k=2) = 0.5 ‰)
    aliases=["USGS47", "USGS-47"],
    target_column="d2h",
    category="secondary",
    matrix="water",
    scale="VSMOW-SLAP",
    citation="USGS RSIL Report of Investigation (USGS47)",
)

USGS48_H = ReferenceMaterial(
    name="USGS48_H",
    d_true=-2.0,
    u_true=0.2,  # k=1 standard uncertainty (USGS RSIL expanded U(k=2) = 0.4 ‰)
    aliases=["USGS48", "USGS-48"],
    target_column="d2h",
    category="secondary",
    matrix="water",
    scale="VSMOW-SLAP",
    citation="USGS RSIL Report of Investigation (USGS48)",
)

# =============================================================================
# 3. WATER STANDARDS - OXYGEN (d18o vs. VSMOW-SLAP)
# =============================================================================
VSMOW_O = ReferenceMaterial(
    name="VSMOW_O",
    d_true=0.0,
    u_true=0.0,  # Primary VSMOW-SLAP scale-defining standard (exact by definition)
    aliases=["VSMOW"],
    target_column="d18o",
    category="primary",
    matrix="water",
    scale="VSMOW-SLAP",
    citation="IAEA / IUPAC VSMOW-SLAP Scale Definition (Coplen, 1994)",
)

SLAP_O = ReferenceMaterial(
    name="SLAP_O",
    d_true=-55.5,
    u_true=0.0,  # Primary VSMOW-SLAP scale-defining standard (exact by definition)
    aliases=["SLAP"],
    target_column="d18o",
    category="primary",
    matrix="water",
    scale="VSMOW-SLAP",
    citation="IAEA / IUPAC VSMOW-SLAP Scale Definition (Coplen, 1994)",
)

VSMOW2_O = ReferenceMaterial(
    name="VSMOW2_O",
    d_true=0.0,
    u_true=0.02,
    aliases=["VSMOW2", "VSMOW-2"],
    target_column="d18o",
    category="secondary",
    matrix="water",
    scale="VSMOW-SLAP",
    citation="IAEA VSMOW2 Reference Sheet (2009)",
)

SLAP2_O = ReferenceMaterial(
    name="SLAP2_O",
    d_true=-55.5,
    u_true=0.02,
    aliases=["SLAP2", "SLAP-2"],
    target_column="d18o",
    category="secondary",
    matrix="water",
    scale="VSMOW-SLAP",
    citation="IAEA SLAP2 Reference Sheet (2009)",
)

GISP_O = ReferenceMaterial(
    name="GISP_O",
    d_true=-24.76,
    u_true=0.09,
    aliases=["GISP"],
    target_column="d18o",
    category="secondary",
    matrix="water",
    scale="VSMOW-SLAP",
    citation="IAEA GISP Reference Sheet",
)

USGS45_O = ReferenceMaterial(
    name="USGS45_O",
    d_true=-2.238,
    u_true=0.0055,  # k=1 standard uncertainty (USGS RSIL expanded U(k=2) = 0.011 ‰)
    aliases=["USGS45", "USGS-45"],
    target_column="d18o",
    category="secondary",
    matrix="water",
    scale="VSMOW-SLAP",
    citation="USGS RSIL Report of Investigation (USGS45)",
)

USGS46_O = ReferenceMaterial(
    name="USGS46_O",
    d_true=-29.80,
    u_true=0.015,  # k=1 standard uncertainty (USGS RSIL expanded U(k=2) = 0.03 ‰)
    aliases=["USGS46", "USGS-46"],
    target_column="d18o",
    category="secondary",
    matrix="water",
    scale="VSMOW-SLAP",
    citation="USGS RSIL Report of Investigation (USGS46)",
)

USGS47_O = ReferenceMaterial(
    name="USGS47_O",
    d_true=-19.80,
    u_true=0.01,  # k=1 standard uncertainty (USGS RSIL expanded U(k=2) = 0.02 ‰)
    aliases=["USGS47", "USGS-47"],
    target_column="d18o",
    category="secondary",
    matrix="water",
    scale="VSMOW-SLAP",
    citation="USGS RSIL Report of Investigation (USGS47)",
)

USGS48_O = ReferenceMaterial(
    name="USGS48_O",
    d_true=-2.224,
    u_true=0.006,  # k=1 standard uncertainty (USGS RSIL expanded U(k=2) = 0.012 ‰)
    aliases=["USGS48", "USGS-48"],
    target_column="d18o",
    category="secondary",
    matrix="water",
    scale="VSMOW-SLAP",
    citation="USGS RSIL Report of Investigation (USGS48)",
)

# Carbonate 18O standards on the VPDB scale
NBS19_O = ReferenceMaterial(
    name="NBS19_O",
    d_true=-2.20,
    u_true=0.0,  # Exact VPDB scale-defining primary anchor by definition
    aliases=["NBS19", "NBS-19", "NIST8544", "TS-limestone"],
    target_column="d18o",
    category="primary",
    matrix="calcium carbonate",
    scale="VPDB",
    citation="Coplen (1994); IUPAC VPDB Scale Definition",
)

IAEA603_O = ReferenceMaterial(
    name="IAEA-603_O",
    d_true=-2.37,
    u_true=0.04,
    aliases=["IAEA-603", "IAEA603", "Calcite IAEA-603"],
    target_column="d18o",
    category="secondary",
    matrix="calcite",
    scale="VPDB",
    citation="Assonov et al. (2020); IAEA-603 Reference Sheet",
)

NBS18_O = ReferenceMaterial(
    name="NBS18_O",
    d_true=-23.2,
    u_true=0.1,
    aliases=["NBS18", "NBS-18", "NIST8543", "Carbonatite"],
    target_column="d18o",
    category="secondary",
    matrix="carbonatite",
    scale="VPDB",
    citation="Coplen et al. (2006); NIST RM 8543",
)

# =============================================================================
# 4. CARBON STANDARDS (d13c vs. VPDB)
# =============================================================================
NIST8541 = ReferenceMaterial(
    name="NIST8541",
    d_true=-16.05,
    u_true=0.04,
    aliases=["NIST-8541", "8541", "USGS24", "USGS-24", "Graphite"],
    target_column="d13c",
    mass_fraction=100.0,
    category="secondary",
    matrix="graphite",
    scale="VPDB",
    citation="Coplen et al. (2006); NIST RM 8541 / USGS24",
)

# Note: NIST COA certifies total carbon mass_fraction (17.68 ± 0.19 %wt);
# d_true = -25.60 ± 0.20 ‰ is an uncertified consensus/laboratory value.
SRM1649A = ReferenceMaterial(
    name="1649a",
    d_true=-25.60,
    u_true=0.20,
    aliases=["NIST1649a", "NIST-1649a", "SRM 1649a", "SRM-1649a", "1649A", "Urban Dust"],
    target_column="d13c",
    mass_fraction=17.68,
    u_mass_fraction=0.095,  # k=1 standard uncertainty (NIST SRM 1649a COA expanded U(k=2) = 0.19 %wt)
    category="secondary",
    matrix="urban dust",
    scale="VPDB",
    citation="NIST SRM 1649a COA (%C); consensus d13C value",
)
# Alias for backward compatibility
SRM1649a = SRM1649A  # pylint: disable=invalid-name

NBS19_C = ReferenceMaterial(
    name="NBS19",
    d_true=1.95,
    u_true=0.0,  # Exact VPDB scale-defining primary standard by definition
    aliases=["NBS-19", "NIST8544", "TS-limestone"],
    target_column="d13c",
    mass_fraction=12.00,
    category="primary",
    matrix="calcium carbonate",
    scale="VPDB",
    citation="Coplen (1994); IUPAC VPDB Scale Definition",
)

NBS18_C = ReferenceMaterial(
    name="NBS18",
    d_true=-5.014,
    u_true=0.035,
    aliases=["NBS-18", "NIST8543", "Carbonatite"],
    target_column="d13c",
    mass_fraction=12.00,
    category="secondary",
    matrix="carbonatite",
    scale="VPDB",
    citation="Coplen et al. (2006); NIST RM 8543",
)

IAEA603_C = ReferenceMaterial(
    name="IAEA-603",
    d_true=2.46,
    u_true=0.01,
    aliases=["IAEA603", "Calcite IAEA-603"],
    target_column="d13c",
    mass_fraction=12.00,
    category="secondary",
    matrix="calcite",
    scale="VPDB",
    citation="Assonov et al. (2020); IAEA-603 Reference Sheet",
)

IAEA600_C = ReferenceMaterial(
    name="IAEA-600_C",
    d_true=-27.771,
    u_true=0.043,
    aliases=["IAEA-600", "IAEA600", "Caffeine IAEA-600"],
    target_column="d13c",
    mass_fraction=49.48,
    category="secondary",
    matrix="caffeine",
    scale="VPDB",
    citation="Coplen et al. (2006); IAEA-600 Reference Sheet",
)

IAEA_CH6 = ReferenceMaterial(
    name="IAEA-CH-6",
    d_true=-10.449,
    u_true=0.033,
    aliases=["IAEA-CH6", "IAEACH6", "CH-6", "Sucrose", "NIST8542"],
    target_column="d13c",
    mass_fraction=42.10,
    category="secondary",
    matrix="sucrose",
    scale="VPDB",
    citation="Coplen et al. (2006); IAEA-CH-6 / NIST RM 8542",
)

USGS40_C = ReferenceMaterial(
    name="USGS40_C",
    d_true=-26.39,
    u_true=0.04,
    aliases=["USGS40", "USGS-40"],
    target_column="d13c",
    mass_fraction=40.82,
    category="secondary",
    matrix="L-glutamic acid",
    scale="VPDB",
    citation="Qi et al. (2003); USGS RSIL Certificate",
)

USGS41A_C = ReferenceMaterial(
    name="USGS41a_C",
    d_true=36.55,
    u_true=0.08,
    aliases=["USGS41a", "USGS-41a", "USGS41A", "USGS-41A"],
    target_column="d13c",
    mass_fraction=40.82,
    category="secondary",
    matrix="L-glutamic acid",
    scale="VPDB",
    citation="Qi et al. (2016); USGS RSIL Certificate",
)

USGS61_C = ReferenceMaterial(
    name="USGS61_C",
    d_true=-35.05,
    u_true=0.04,
    aliases=["USGS61", "USGS-61"],
    target_column="d13c",
    mass_fraction=49.48,
    category="secondary",
    matrix="caffeine",
    scale="VPDB",
    citation="Schimmelmann et al. (2016); USGS RSIL Certificate",
)

USGS62_C = ReferenceMaterial(
    name="USGS62_C",
    d_true=-14.79,
    u_true=0.04,
    aliases=["USGS62", "USGS-62"],
    target_column="d13c",
    mass_fraction=49.48,
    category="secondary",
    matrix="caffeine",
    scale="VPDB",
    citation="Schimmelmann et al. (2016); USGS RSIL Certificate",
)

USGS63_C = ReferenceMaterial(
    name="USGS63_C",
    d_true=-1.17,
    u_true=0.04,
    aliases=["USGS63", "USGS-63"],
    target_column="d13c",
    mass_fraction=49.48,
    category="secondary",
    matrix="caffeine",
    scale="VPDB",
    citation="Schimmelmann et al. (2016); USGS RSIL Certificate",
)

USGS64_C = ReferenceMaterial(
    name="USGS64_C",
    d_true=-40.81,
    u_true=0.04,
    aliases=["USGS64", "USGS-64"],
    target_column="d13c",
    mass_fraction=32.00,
    category="secondary",
    matrix="glycine",
    scale="VPDB",
    citation="Schimmelmann et al. (2016); USGS RSIL Certificate",
)

USGS65_C = ReferenceMaterial(
    name="USGS65_C",
    d_true=-20.29,
    u_true=0.04,
    aliases=["USGS65", "USGS-65"],
    target_column="d13c",
    mass_fraction=32.00,
    category="secondary",
    matrix="glycine",
    scale="VPDB",
    citation="Schimmelmann et al. (2016); USGS RSIL Certificate",
)

USGS66_C = ReferenceMaterial(
    name="USGS66_C",
    d_true=-0.67,
    u_true=0.04,
    aliases=["USGS66", "USGS-66"],
    target_column="d13c",
    mass_fraction=32.00,
    category="secondary",
    matrix="glycine",
    scale="VPDB",
    citation="Schimmelmann et al. (2016); USGS RSIL Certificate",
)

# Note: IAEA-601 is certified for d18O; d13C = -28.81 ± 0.04 ‰ is an IAEA information value.
IAEA601_C = ReferenceMaterial(
    name="IAEA-601_C",
    d_true=-28.81,
    u_true=0.04,
    aliases=["IAEA-601", "IAEA601"],
    target_column="d13c",
    mass_fraction=68.85,
    category="secondary",
    matrix="benzoic acid",
    scale="VPDB",
    citation="IAEA-601 Reference Sheet (information value for d13C)",
)

# Legacy two-point VPDB-LSVEC scale anchor (discontinued for d13C by IUPAC/IAEA in 2017)
LSVEC_C = ReferenceMaterial(
    name="LSVEC",
    d_true=-46.6,
    u_true=0.0,  # Exact defined value on the legacy VPDB-LSVEC scale
    aliases=["L-SVEC", "NIST8545", "IAEA-LSVEC"],
    target_column="d13c",
    category="primary",
    matrix="lithium carbonate",
    scale="VPDB-LSVEC",
    citation="Coplen et al. (2006); legacy VPDB-LSVEC scale (discontinued for d13C by IUPAC/IAEA in 2017 due to CO2 drift)",
)

# =============================================================================
# 5. SULFUR STANDARDS (d34s vs. VCDT)
# =============================================================================
IAEA_S1 = ReferenceMaterial(
    name="IAEA-S-1",
    d_true=-0.30,
    u_true=0.0,  # Exact VCDT scale-defining anchor by IUPAC/IAEA definition
    aliases=["IAEA-S1", "IAEAS1", "S-1", "NIST8554"],
    target_column="d34s",
    mass_fraction=12.94,
    category="primary",
    matrix="silver sulfide",
    scale="VCDT",
    citation="Coplen & Krouse (1998); Brand et al. (2014), Pure Appl. Chem. 86(3):425-467",
)

IAEA_S2 = ReferenceMaterial(
    name="IAEA-S-2",
    d_true=22.62,
    u_true=0.08,
    aliases=["IAEA-S2", "IAEAS2", "S-2", "NIST8555"],
    target_column="d34s",
    mass_fraction=12.94,
    category="secondary",
    matrix="silver sulfide",
    scale="VCDT",
    citation="Brand et al. (2014), Pure Appl. Chem. 86(3):425-467; IAEA-S-2 Reference Sheet",
)

IAEA_S3 = ReferenceMaterial(
    name="IAEA-S-3",
    d_true=-32.49,
    u_true=0.08,
    aliases=["IAEA-S3", "IAEAS3", "S-3"],
    target_column="d34s",
    mass_fraction=12.94,
    category="secondary",
    matrix="silver sulfide",
    scale="VCDT",
    citation="Brand et al. (2014), Pure Appl. Chem. 86(3):425-467; IAEA-S-3 Reference Sheet",
)

IAEA_SO5 = ReferenceMaterial(
    name="IAEA-SO-5",
    d_true=0.49,
    u_true=0.11,
    aliases=["IAEA-SO5", "IAEASO5", "SO-5"],
    target_column="d34s",
    mass_fraction=13.74,
    category="secondary",
    matrix="barium sulfate",
    scale="VCDT",
    citation="Brand et al. (2014), Pure Appl. Chem. 86(3):425-467; IAEA-SO-5 Reference Sheet",
)

IAEA_SO6 = ReferenceMaterial(
    name="IAEA-SO-6",
    d_true=-34.05,
    u_true=0.08,
    aliases=["IAEA-SO6", "IAEASO6", "SO-6"],
    target_column="d34s",
    mass_fraction=13.74,
    category="secondary",
    matrix="barium sulfate",
    scale="VCDT",
    citation="Brand et al. (2014), Pure Appl. Chem. 86(3):425-467; IAEA-SO-6 Reference Sheet",
)

NBS127_S = ReferenceMaterial(
    name="NBS-127",
    d_true=21.12,
    u_true=0.22,
    aliases=["NBS127", "NIST8557", "NIST-8557"],
    target_column="d34s",
    mass_fraction=13.74,
    category="secondary",
    matrix="barium sulfate",
    scale="VCDT",
    citation="Brand et al. (2014), Pure Appl. Chem. 86(3):425-467; NIST RM 8557",
)

USGS42_S = ReferenceMaterial(
    name="USGS42_S",
    d_true=7.84,
    u_true=0.25,
    aliases=["USGS42", "USGS-42"],
    target_column="d34s",
    category="secondary",
    matrix="human hair keratin",
    scale="VCDT",
    citation="Coplen & Qi (2012); Brand et al. (2014), Pure Appl. Chem. 86(3):425-467",
)

USGS43_S = ReferenceMaterial(
    name="USGS43_S",
    d_true=10.46,
    u_true=0.22,
    aliases=["USGS43", "USGS-43"],
    target_column="d34s",
    category="secondary",
    matrix="human hair keratin",
    scale="VCDT",
    citation="Coplen & Qi (2012); Brand et al. (2014), Pure Appl. Chem. 86(3):425-467",
)

# =============================================================================
# 5. DEPRECATED LEGACY LAB WORKING STANDARDS (removed in v1.0)
#    External labs should define working standards in a TOML LabProfile or
#    via Batch(..., custom_standards=...) / register_standard().
# =============================================================================
_DEPRECATED_STANDARDS: Dict[str, ReferenceMaterial] = {
    "ACETANILIDE_N": ReferenceMaterial(
        name="Acetanilide_N",
        d_true=1.18,
        u_true=0.10,
        aliases=["Acetanilide", "Acetanilida"],
        target_column="d15n",
        mass_fraction=10.36,
        category="working",
        matrix="acetanilide",
        scale="AIR-N2",
    ),
    "MAR_H": ReferenceMaterial(
        name="Mar_H",
        d_true=-0.49,
        u_true=1.34,
        aliases=["Mar", "MAR"],
        target_column="d2h",
        category="working",
        matrix="water",
        scale="VSMOW-SLAP",
    ),
    "BUENOS_AIRES_H": ReferenceMaterial(
        name="Buenos Aires_H",
        d_true=-36.92,
        u_true=1.34,
        aliases=["BSAS", "Buenos Aires"],
        target_column="d2h",
        category="working",
        matrix="water",
        scale="VSMOW-SLAP",
    ),
    "MENDOZA_H": ReferenceMaterial(
        name="Mendoza_H",
        d_true=-72.07,
        u_true=1.34,
        aliases=["MDZA", "Mendoza"],
        target_column="d2h",
        category="working",
        matrix="water",
        scale="VSMOW-SLAP",
    ),
    "ANTARTIDA_H": ReferenceMaterial(
        name="Antartida_H",
        d_true=-94.89,
        u_true=1.34,
        aliases=["ANTARTIDA", "Antartida"],
        target_column="d2h",
        category="working",
        matrix="water",
        scale="VSMOW-SLAP",
    ),
    "MAR_O": ReferenceMaterial(
        name="Mar_O",
        d_true=-0.027,
        u_true=0.22,
        aliases=["Mar", "MAR"],
        target_column="d18o",
        category="working",
        matrix="water",
        scale="VSMOW-SLAP",
    ),
    "BUENOS_AIRES_O": ReferenceMaterial(
        name="Buenos Aires_O",
        d_true=-5.442,
        u_true=0.22,
        aliases=["BSAS", "Buenos Aires"],
        target_column="d18o",
        category="working",
        matrix="water",
        scale="VSMOW-SLAP",
    ),
    "MENDOZA_O": ReferenceMaterial(
        name="Mendoza_O",
        d_true=-11.362,
        u_true=0.22,
        aliases=["MDZA", "Mendoza"],
        target_column="d18o",
        category="working",
        matrix="water",
        scale="VSMOW-SLAP",
    ),
    "ANTARTIDA_O": ReferenceMaterial(
        name="Antartida_O",
        d_true=-12.78,
        u_true=0.22,
        aliases=["ANTARTIDA", "Antartida"],
        target_column="d18o",
        category="working",
        matrix="water",
        scale="VSMOW-SLAP",
    ),
    "BENZOIC_ACID_C": ReferenceMaterial(
        name="Benzoic Acid",
        d_true=-28.80,
        u_true=0.10,
        aliases=["ac benzoico", "Acido Benzoico", "Benzoic"],
        target_column="d13c",
        mass_fraction=68.85,
        category="working",
        matrix="benzoic acid",
        scale="VPDB",
    ),
    "ACETANILIDE_C": ReferenceMaterial(
        name="Acetanilide_C",
        d_true=-29.53,
        u_true=0.10,
        aliases=["Acetanilide", "Acetanilida"],
        target_column="d13c",
        mass_fraction=71.09,
        category="working",
        matrix="acetanilide",
        scale="VPDB",
    ),
}
_DEPRECATED_STANDARDS_LIST: List[ReferenceMaterial] = list(_DEPRECATED_STANDARDS.values())

# =============================================================================
# REGISTRY & LOOKUP
# =============================================================================
INTERNATIONAL_STANDARDS: List[ReferenceMaterial] = [
    # Nitrogen
    USGS32,
    USGS34,
    USGS35,
    IAEA_N1,
    IAEA_N2,
    IAEA_NO3,
    IAEA600_N,
    USGS40_N,
    USGS41A_N,
    USGS61_N,
    USGS62_N,
    USGS63_N,
    USGS64_N,
    USGS65_N,
    USGS66_N,
    # Water 2H
    VSMOW_H,
    SLAP_H,
    VSMOW2_H,
    SLAP2_H,
    GISP_H,
    USGS45_H,
    USGS46_H,
    USGS47_H,
    USGS48_H,
    # Water 18O
    VSMOW_O,
    SLAP_O,
    VSMOW2_O,
    SLAP2_O,
    GISP_O,
    USGS45_O,
    USGS46_O,
    USGS47_O,
    USGS48_O,
    # Carbonate 18O (VPDB)
    NBS19_O,
    IAEA603_O,
    NBS18_O,
    # Carbon 13C
    NIST8541,
    SRM1649A,
    NBS19_C,
    NBS18_C,
    IAEA603_C,
    IAEA600_C,
    IAEA_CH6,
    USGS40_C,
    USGS41A_C,
    USGS61_C,
    USGS62_C,
    USGS63_C,
    USGS64_C,
    USGS65_C,
    USGS66_C,
    IAEA601_C,
    LSVEC_C,
    # Sulfur 34S
    IAEA_S1,
    IAEA_S2,
    IAEA_S3,
    IAEA_SO5,
    IAEA_SO6,
    NBS127_S,
    USGS42_S,
    USGS43_S,
]

DEFAULT_STANDARDS: List[ReferenceMaterial] = list(INTERNATIONAL_STANDARDS)


def __getattr__(name: str) -> Any:
    """Provides v0.x deprecated access to legacy lab-specific working standards."""
    if name in _DEPRECATED_STANDARDS:
        warnings.warn(
            f"Importing lab-specific standard '{name}' from isotools.standards is deprecated and "
            "will be removed in v1.0. Define working standards in a TOML LabProfile or pass "
            "custom_standards to Batch.",
            DeprecationWarning,
            stacklevel=2,
        )
        return _DEPRECATED_STANDARDS[name]
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def register_standard(standard: ReferenceMaterial) -> None:
    """
    Registers a custom ReferenceMaterial in the default standards registry.
    If a standard with the same canonical name and target_column already exists,
    it is replaced; otherwise it is prepended so custom standards take priority.
    """
    if not isinstance(standard, ReferenceMaterial):
        raise TypeError("Expected a ReferenceMaterial instance.")

    for i, existing in enumerate(DEFAULT_STANDARDS):
        if existing.name.lower() == standard.name.lower() and existing.target_column == standard.target_column:
            DEFAULT_STANDARDS[i] = standard
            return

    DEFAULT_STANDARDS.insert(0, standard)


def scales_compatible(std_scale: Optional[str], requested_scale: Optional[str]) -> bool:
    """
    Returns True if a reference material's scale is compatible with the requested measurement scale.
    """
    if not std_scale or not requested_scale:
        return True
    s_std = std_scale.strip().upper()
    s_req = requested_scale.strip().upper()
    if not s_std or not s_req:
        return True
    if s_std == s_req:
        return True
    # VPDB-certified materials (NBS19, USGS40, etc.) remain valid anchors on legacy VPDB-LSVEC.
    if s_req == "VPDB-LSVEC" and s_std == "VPDB":
        return True
    return False


def _match_in_registry(
    name: str,
    registry: List[ReferenceMaterial],
    target_column: Optional[str],
    scale: Optional[str] = None,
) -> Optional[ReferenceMaterial]:
    for std in registry:
        if std.matches(name):
            if (
                target_column is None or not std.target_column or std.target_column == target_column
            ) and scales_compatible(std.scale, scale):
                return std
    return None


def get_standard(
    name: str,
    target_column: Optional[str] = None,
    custom_standards: Optional[list] = None,
    include_deprecated: bool = True,
    scale: Optional[str] = None,
) -> Optional[ReferenceMaterial]:
    """
    Attempts to find a ReferenceMaterial object matching the given name.
    Checks custom_standards first (if provided), then DEFAULT_STANDARDS (international RMs),
    and finally deprecated legacy lab working standards when include_deprecated=True.
    When `scale` is provided, only standards with a compatible reference scale match.
    Returns None if no match is found.
    """
    registry = list(custom_standards or []) + DEFAULT_STANDARDS
    match = _match_in_registry(name, registry, target_column, scale=scale)
    if match is not None:
        return match

    if include_deprecated:
        legacy_match = _match_in_registry(name, _DEPRECATED_STANDARDS_LIST, target_column, scale=scale)
        if legacy_match is not None:
            warnings.warn(
                f"Resolving lab working standard '{name}' ({legacy_match.name}) from built-in "
                "deprecated defaults is deprecated and will be removed in v1.0. Load a TOML "
                "LabProfile (e.g. examples/profiles/lih_profile.toml) or pass custom_standards.",
                DeprecationWarning,
                stacklevel=2,
            )
            return legacy_match

    return None
