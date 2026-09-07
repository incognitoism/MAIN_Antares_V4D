"""Material property tables for the Vega-4D fast engine (contract section 2).

For every contract material we expose:

* ``density``          [g/cm^3]
* ``X0_gcm2``          radiation length [g/cm^2]
* ``X0_cm``            radiation length [cm] (= X0_gcm2 / density)
* ``Zeff``             effective atomic number (electron-fraction weighted)
* ``dedx_MeV_cm2_g``   mean mass stopping power of a MIP muon [MeV cm^2/g]
* ``dedx_MeV_cm``      linear stopping power [MeV/cm]

Mixtures are combined with Bragg additivity from PDG element values
(PDG "Atomic and Nuclear Properties of Materials", pdg.lbl.gov/AtomicNuclearProperties):

* 1/X0_mix     = sum_i w_i / X0_i          (Y.-S. Tsai radiation lengths)
* dedx_mix     = sum_i w_i * dedx_i        (Bragg additivity of stopping power)
* <Z/A>_mix    = sum_i w_i * (Z/A)_i
* Zeff         = sum_i f_e,i * Z_i  with electron fractions
                 f_e,i = w_i (Z/A)_i / sum_j w_j (Z/A)_j
                 (a common "electron-weighted" Zeff convention; it reproduces the
                 PDG Zeff ~ 11.1 quoted for shielding concrete when applied to the
                 PDG composition, and is the convention used for the shower-yield
                 Z-bias in fastsim.secondaries)

Anchor values (PDG): Fe X0 = 13.84 g/cm^2, O 34.24, H 63.04; water X0 = 36.08;
"shielding concrete" is used as an *effective single component* with the PDG
values X0 = 26.57 g/cm^2, <Z/A> = 0.50274, dE/dx|_min = 1.711 MeV cm^2/g and
Zeff ~ 11.1, so that CONCRETE X0_cm = 26.57/2.30 = 11.55 cm and
STEEL X0_cm = 13.84/7.87 = 1.759 cm match the contract notes (11.55 / 1.757 cm).

MIP mass stopping powers are the PDG muon minimum-ionisation values; they range
~1.45 (Fe) to ~2.0 (water) MeV cm^2/g for the materials here (contract's
"approximately 1.8-2.0" refers to the light materials).

Run ``python -m vega4d.physics.materials`` to print the cross-check table.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

__all__ = [
    "Component",
    "Material",
    "ELEMENTS",
    "MATERIALS",
    "MATERIAL_NAMES",
    "DEFAULT_MATERIAL_IDS",
    "get",
    "property_arrays",
    "format_table",
]


@dataclass(frozen=True)
class Component:
    """A mixture building block: a chemical element or an effective medium.

    ``z_over_a`` is Z/A (mol electrons per gram x A...), ``zeff`` the effective Z
    (for a true element simply Z), ``X0_gcm2`` the radiation length in g/cm^2 and
    ``dedx`` the MIP mass stopping power in MeV cm^2/g.
    """

    name: str
    zeff: float
    z_over_a: float
    X0_gcm2: float
    dedx: float


def _elem(name: str, Z: int, A: float, X0: float, dedx: float) -> Component:
    return Component(name=name, zeff=float(Z), z_over_a=Z / A, X0_gcm2=X0, dedx=dedx)


#: PDG element data: Z, A [g/mol], X0 [g/cm^2] (Tsai), MIP dE/dx [MeV cm^2/g].
ELEMENTS: dict[str, Component] = {
    "H": _elem("H", 1, 1.008, 63.04, 4.103),
    "C": _elem("C", 6, 12.011, 42.70, 1.745),
    "N": _elem("N", 7, 14.007, 37.99, 1.825),
    "O": _elem("O", 8, 15.999, 34.24, 1.801),
    "Na": _elem("Na", 11, 22.990, 27.74, 1.639),
    "Mg": _elem("Mg", 12, 24.305, 25.03, 1.674),
    "Al": _elem("Al", 13, 26.982, 24.01, 1.615),
    "Si": _elem("Si", 14, 28.085, 21.82, 1.664),
    "Ar": _elem("Ar", 18, 39.948, 19.55, 1.508),
    "K": _elem("K", 19, 39.098, 17.32, 1.460),
    "Ca": _elem("Ca", 20, 40.078, 16.14, 1.508),
    "Fe": _elem("Fe", 26, 55.845, 13.84, 1.451),
}

#: PDG "shielding concrete" treated as an effective single component
#: (X0 = 26.57 g/cm^2, <Z/A> = 0.50274, Zeff ~ 11.1, dE/dx|min = 1.711 MeV cm^2/g).
_CONCRETE_EFF = Component(
    name="concrete_eff", zeff=11.1, z_over_a=0.50274, X0_gcm2=26.57, dedx=1.711
)


def _mix(components: dict[Component, float]) -> tuple[float, float, float, float]:
    """Bragg-additivity mixture -> (X0_gcm2, dedx, z_over_a, zeff).

    ``components`` maps Component -> mass fraction (fractions must sum to ~1).
    """
    wsum = sum(components.values())
    if not np.isclose(wsum, 1.0, atol=5e-3):
        raise ValueError(f"mass fractions sum to {wsum}, expected 1")
    inv_x0 = sum(w / c.X0_gcm2 for c, w in components.items())
    dedx = sum(w * c.dedx for c, w in components.items())
    z_over_a = sum(w * c.z_over_a for c, w in components.items())
    zeff = sum(w * c.z_over_a * c.zeff for c, w in components.items()) / z_over_a
    return 1.0 / inv_x0, dedx, z_over_a, zeff


@dataclass(frozen=True)
class Material:
    """Bulk material with derived transport properties."""

    name: str
    density: float  # g/cm^3
    X0_gcm2: float  # g/cm^2
    zeff: float
    z_over_a: float
    dedx_MeV_cm2_g: float  # MIP mass stopping power

    @property
    def X0_cm(self) -> float:
        return self.X0_gcm2 / self.density

    @property
    def Zeff(self) -> float:  # contract spelling
        return self.zeff

    @property
    def dedx_MeV_cm(self) -> float:
        return self.dedx_MeV_cm2_g * self.density


def _material(name: str, density: float, components: dict[Component, float]) -> Material:
    x0, dedx, z_over_a, zeff = _mix(components)
    return Material(
        name=name,
        density=density,
        X0_gcm2=x0,
        zeff=zeff,
        z_over_a=z_over_a,
        dedx_MeV_cm2_g=dedx,
    )


_E = ELEMENTS

# G4_AIR mass fractions (NIST / Geant4).
_AIR = _material(
    "AIR",
    0.001205,
    {_E["C"]: 0.000124, _E["N"]: 0.755267, _E["O"]: 0.231781, _E["Ar"]: 0.012827},
)

# Effective PDG shielding concrete (matches G4_CONCRETE density 2.30 g/cm^3).
_CONCRETE = _material("CONCRETE", 2.30, {_CONCRETE_EFF: 1.0})

# Moisture ingress: 95.8 % concrete + 4.2 % water by mass (contract section 2).
_WATER_COMPONENTS = {_E["H"]: 0.111894, _E["O"]: 0.888106}  # NIST G4_WATER
_WATER = _material("WATER", 1.00, _WATER_COMPONENTS)
_x0w, _dedxw, _zaw, _zeffw = _mix(_WATER_COMPONENTS)
_WATER_EFF = Component("water_eff", _zeffw, _zaw, _x0w, _dedxw)
_CONCRETE_WET = _material(
    "CONCRETE_WET", 2.40, {_CONCRETE_EFF: 0.958, _WATER_EFF: 0.042}
)

# Rebar core: pure iron at steel density (G4_Fe recipe of the contract).
_STEEL = _material("STEEL", 7.87, {_E["Fe"]: 1.0})

# Hydrated ferric oxide Fe2O3.H2O with contract mass fractions.
_RUST = _material(
    "RUST", 3.50, {_E["Fe"]: 0.6285, _E["O"]: 0.3602, _E["H"]: 0.0113}
)

# Honeycombing: 60 % concrete + 40 % air BY VOLUME -> mass fractions.
_m_conc = 0.60 * 2.30
_m_air = 0.40 * 0.001205
_AIR_EFF = Component("air_eff", _AIR.zeff, _AIR.z_over_a, _AIR.X0_gcm2, _AIR.dedx_MeV_cm2_g)
_CONCRETE_HONEY = _material(
    "CONCRETE_HONEY",
    1.38,  # contract density (= 0.6 * 2.30, air mass negligible)
    {_CONCRETE_EFF: _m_conc / (_m_conc + _m_air), _AIR_EFF: _m_air / (_m_conc + _m_air)},
)

#: Contract section 2 materials, in table order.
MATERIALS: dict[str, Material] = {
    m.name: m
    for m in (_AIR, _CONCRETE, _CONCRETE_WET, _STEEL, _RUST, _WATER, _CONCRETE_HONEY)
}

MATERIAL_NAMES: tuple[str, ...] = tuple(MATERIALS)

#: Canonical fallback name->id mapping (contract table order). vega4d.scenes owns
#: the authoritative MATERIAL_IDS; fastsim.transport prefers that one when it is
#: importable and only falls back to this table (see make_material_lookup).
DEFAULT_MATERIAL_IDS: dict[str, int] = {name: i for i, name in enumerate(MATERIAL_NAMES)}


def get(name: str) -> Material:
    """Look up a contract material by name (case-insensitive)."""
    try:
        return MATERIALS[name.upper()]
    except KeyError as exc:
        raise KeyError(
            f"unknown material {name!r}; known: {', '.join(MATERIAL_NAMES)}"
        ) from exc


def property_arrays(order: tuple[str, ...] = MATERIAL_NAMES) -> dict[str, np.ndarray]:
    """Per-material property arrays indexed by material id (given name order).

    Used by the fast engine for vectorised lookups:
    keys ``density``, ``X0_cm``, ``X0_gcm2``, ``zeff``, ``dedx_MeV_cm``,
    ``dedx_MeV_cm2_g``, ``is_air``.
    """
    mats = [get(n) for n in order]
    return {
        "density": np.array([m.density for m in mats]),
        "X0_cm": np.array([m.X0_cm for m in mats]),
        "X0_gcm2": np.array([m.X0_gcm2 for m in mats]),
        "zeff": np.array([m.zeff for m in mats]),
        "dedx_MeV_cm": np.array([m.dedx_MeV_cm for m in mats]),
        "dedx_MeV_cm2_g": np.array([m.dedx_MeV_cm2_g for m in mats]),
        "is_air": np.array([n == "AIR" for n in order], dtype=bool),
    }


def format_table() -> str:
    """Cross-check table (contract notes: CONCRETE X0 ~ 11.55 cm, STEEL 1.757 cm)."""
    lines = [
        f"{'material':<15}{'rho g/cm3':>10}{'X0 g/cm2':>10}{'X0 cm':>12}"
        f"{'Zeff':>7}{'dE/dx MeVcm2/g':>16}{'dE/dx MeV/cm':>14}"
    ]
    for m in MATERIALS.values():
        lines.append(
            f"{m.name:<15}{m.density:>10.6g}{m.X0_gcm2:>10.4g}{m.X0_cm:>12.4g}"
            f"{m.zeff:>7.3g}{m.dedx_MeV_cm2_g:>16.4g}{m.dedx_MeV_cm:>14.4g}"
        )
    return "\n".join(lines)


if __name__ == "__main__":  # pragma: no cover
    print(format_table())
