"""The curve-fit analyses added in step 9.6: Boltzmann, binding (one-site, two-site and
competitive), two-phase exponential association and decay, substrate inhibition,
allosteric sigmoidal and Gompertz growth (docs/models.md).

They run and lay out their results as the other nonlinear curves of
:mod:`curvis.analysis.fit.analyses` do.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

import numpy as np

from curvis.analysis.base import About, AnalysisError, AnalysisInputs, Params, param, register
from curvis.analysis.fit.analyses import (
    LOG_X_NOTE,
    CurveParams,
    NonlinearCurve,
    _ci,
    _outside,
    _param_ci,
    _SeriesFit,
    parse_number,
    run_curve,
)
from curvis.analysis.fit.sketch import Marker, Sketch
from curvis.analysis.result import Result
from curvis.data import Table

if TYPE_CHECKING:
    from curvis.analysis.fit.engine import NonlinearFit
    from curvis.analysis.fit.nonlinear import CurveSpec

BOLTZMANN_METHOD = "Boltzmann sigmoid fit (least squares)"
ONE_SITE_METHOD = "One-site specific binding fit (saturation, least squares)"
TWO_SITE_METHOD = "Two-site specific binding fit (saturation, least squares)"
COMPETITIVE_METHOD = "One-site competitive binding fit (least squares)"
TWO_PHASE_ASSOCIATION_METHOD = "Two-phase exponential association fit (least squares)"
TWO_PHASE_DECAY_METHOD = "Two-phase exponential decay fit (least squares)"
SUBSTRATE_INHIBITION_METHOD = "Substrate inhibition fit (least squares)"
ALLOSTERIC_METHOD = "Allosteric sigmoidal fit (least squares)"
GOMPERTZ_METHOD = "Gompertz growth fit (least squares)"

BINDING = "Binding"
KINETICS = "Kinetics"

SPECIFIC_BINDING = (
    "Y is specific binding: subtract the nonspecific binding first. X is the concentration of "
    "free ligand."
)
KI_MISSING = (
    "To get Ki, fill in the radioligand concentration and the radioligand Kd in the options of "
    "this analysis."
)


@dataclass(frozen=True)
class ModelParams(CurveParams):
    fixed: str = param("", "&Fix parameters", editor="fixed")


@dataclass(frozen=True)
class CompetitiveParams(CurveParams):
    x_is_log: bool = param(False, "X values are lo&g10(concentration)")
    radioligand: str = param("", "Radioligand &concentration", editor="number")
    """The concentration of the radioligand and its Kd, in one unit; both are needed for Ki."""
    radioligand_kd: str = param("", "Radioligand &Kd", editor="number")
    fixed: str = param("", "&Fix parameters", editor="fixed")


def _highest_x(sf: _SeriesFit) -> float:
    finite = sf.points.x[np.isfinite(sf.points.x)]
    return float(finite.max()) if len(finite) else math.nan


def _r2(f: NonlinearFit) -> str:
    from curvis.analysis.compare.common import number

    return f"R² = {number(f.r_squared)}."


def _with_ci(f: NonlinearFit, name: str) -> str:
    from curvis.analysis.compare.common import number

    return f"{number(f.value(name))}{_param_ci(f, name)}"


class Boltzmann(NonlinearCurve):
    id = "boltzmann"
    label = "Bolt&zmann sigmoid"
    method = BOLTZMANN_METHOD
    params_type = ModelParams
    what = "a Boltzmann sigmoid"
    reports = "bottom, top, V50 and slope"
    example = "bottom = 0"
    section = "Dose-response"
    about = About(
        "V50, slope, top, bottom",
        "Use when Y changes from one plateau to another along a linear X axis, such as the "
        "activation or inactivation of an ion channel with voltage. For doses, use Hill 4PL.",
    )
    equation = "Y = Bottom + (Top - Bottom) / (1 + e^((V50 - X) / Slope))"
    sketch = Sketch(
        {"bottom": 0.0, "top": 1.0, "v50": -20.0, "slope": 8.0},
        (-80.0, 40.0),
        (Marker("h", "Top", "top"), Marker("h", "Bottom", "bottom"), Marker("v", "V50", "v50")),
    )

    @staticmethod
    def spec() -> CurveSpec:
        from curvis.analysis.fit.sigmoid import BOLTZMANN

        return BOLTZMANN

    @staticmethod
    def run(inputs: AnalysisInputs, params: ModelParams) -> Result:
        return run_curve(inputs, params, BOLTZMANN_TYPE)

    def reading(self, sf: _SeriesFit) -> str:
        f = sf.fit
        direction = "rises" if f.value("slope") > 0 else "falls"
        return (
            f"The curve of {sf.name} {direction} with V50 = {_with_ci(f, 'v50')} and "
            f"slope = {_with_ci(f, 'slope')}; {_r2(f)}"
        )

    def warnings(self, sf: _SeriesFit, x_is_log: bool) -> list[str]:
        if sf.fit.free[sf.fit.names.index("v50")] and _outside(sf.fit.value("v50"), sf.points):
            return [
                "V50 is outside the range of the X values, so it is an extrapolation. "
                "Measure on both sides of it."
            ]
        return []

    def notes(self, x_is_log: bool) -> list[str]:
        return ["Slope is in X units: a smaller slope is a steeper curve, and it is negative "
                "for a curve that falls."]  # fmt: skip


class OneSiteBinding(NonlinearCurve):
    id = "one_site_binding"
    label = "One-site bindin&g (saturation)"
    method = ONE_SITE_METHOD
    params_type = ModelParams
    what = "a one-site binding curve"
    reports = "Bmax and Kd"
    example = "Bmax = 100"
    section = BINDING
    about = About(
        "Bmax, Kd",
        "Use when specific binding (Y) levels off as the ligand concentration (X) increases. "
        "Subtract nonspecific binding first: the model has no term for it.",
    )
    equation = "Y = Bmax*X / (Kd + X)"
    sketch = Sketch(
        {"bmax": 100.0, "kd": 2.0},
        (0.0, 20.0),
        (Marker("h", "Bmax", "bmax"), Marker("v", "Kd", "kd")),
    )

    @staticmethod
    def spec() -> CurveSpec:
        from curvis.analysis.fit.binding import ONE_SITE_BINDING

        return ONE_SITE_BINDING

    @staticmethod
    def run(inputs: AnalysisInputs, params: ModelParams) -> Result:
        return run_curve(inputs, params, ONE_SITE_TYPE)

    def reading(self, sf: _SeriesFit) -> str:
        f = sf.fit
        return f"{sf.name} has Bmax = {_with_ci(f, 'bmax')} and Kd = {_with_ci(f, 'kd')}; {_r2(f)}"

    def warnings(self, sf: _SeriesFit, x_is_log: bool) -> list[str]:
        kd = sf.fit.value("kd")
        if kd < 0:
            return ["Kd is negative, which has no meaning for binding. Check the data."]
        if kd > _highest_x(sf):
            return [
                "Kd is above the highest concentration, so Bmax and Kd are extrapolations. "
                "Measure at higher concentrations."
            ]
        return []

    def notes(self, x_is_log: bool) -> list[str]:
        return [SPECIFIC_BINDING]


class TwoSiteBinding(NonlinearCurve):
    id = "two_site_binding"
    label = "&Two-site binding (saturation)"
    method = TWO_SITE_METHOD
    params_type = ModelParams
    weight = "heavy"  # its profile-likelihood intervals can take seconds per series
    what = "a two-site binding curve"
    reports = "Bmax and Kd of each site"
    example = "Kd 1 = 0.5"
    section = BINDING
    about = About(
        "Bmax, Kd per site",
        "Use when a ligand binds two kinds of sites with different affinities. Subtract "
        "nonspecific binding first: the model has no term for it. It needs many "
        "concentrations around both Kds; data of one site give no fit.",
    )
    equation = "Y = Bmax_1*X / (Kd_1 + X) + Bmax_2*X / (Kd_2 + X)"
    sketch = Sketch(
        {"bmax_1": 40.0, "kd_1": 0.5, "bmax_2": 60.0, "kd_2": 20.0},
        (0.0, 60.0),
        (Marker("v", "Kd 1", "kd_1"), Marker("v", "Kd 2", "kd_2")),
    )

    @staticmethod
    def spec() -> CurveSpec:
        from curvis.analysis.fit.binding import TWO_SITE_BINDING

        return TWO_SITE_BINDING

    @staticmethod
    def run(inputs: AnalysisInputs, params: ModelParams) -> Result:
        return run_curve(inputs, params, TWO_SITE_TYPE)

    def reading(self, sf: _SeriesFit) -> str:
        f = sf.fit
        return (
            f"{sf.name} binds at two sites, with Kd = {_with_ci(f, 'kd_1')} and "
            f"{_with_ci(f, 'kd_2')}; {_r2(f)}"
        )

    def warnings(self, sf: _SeriesFit, x_is_log: bool) -> list[str]:
        f = sf.fit
        if min(f.value(n) for n in ("kd_1", "kd_2", "bmax_1", "bmax_2")) < 0:
            return [
                "A Bmax or Kd is negative, which has no meaning for binding. One-site binding "
                "may describe the data better."
            ]
        if f.value("kd_2") > _highest_x(sf):
            return [
                "Kd 2 is above the highest concentration, so Bmax 2 and Kd 2 are "
                "extrapolations. Measure at higher concentrations."
            ]
        return []

    def notes(self, x_is_log: bool) -> list[str]:
        return [SPECIFIC_BINDING, "Site 1 is the one with the higher affinity (the lower Kd)."]


class CompetitiveBinding(NonlinearCurve):
    id = "competitive_binding"
    label = "Competiti&ve binding"
    method = COMPETITIVE_METHOD
    params_type = CompetitiveParams
    what = "a competitive binding curve"
    reports = "bottom, top, IC50 and Ki"
    example = "bottom = 0"
    section = BINDING
    about = About(
        "IC50, Ki",
        "Use when an unlabelled competitor displaces a radioligand from one site. For Ki, "
        "fill in the radioligand's concentration and its Kd, both in the same unit.",
    )
    equation = "Y = Bottom + (Top - Bottom) / (1 + 10^(X - LogIC50))"
    equation_note = LOG_X_NOTE
    sketch = Sketch(
        {"bottom": 10.0, "top": 100.0, "log_ic50": -7.0},
        (-10.0, -4.0),
        (
            Marker("h", "Top", "top"),
            Marker("h", "Bottom", "bottom"),
            Marker("v", "IC50", "log_ic50"),
        ),
        follow=("log_ic50",),
    )

    @staticmethod
    def spec() -> CurveSpec:
        from curvis.analysis.fit.binding import COMPETITIVE_BINDING

        return COMPETITIVE_BINDING

    def spec_for(self, params: Params) -> CurveSpec:
        from curvis.analysis.fit.binding import competitive_binding

        radioligand, kd = radioligand_values(params)
        if radioligand is None or kd is None:
            return self.spec()
        return competitive_binding(radioligand, kd)

    def check(self, table: Table, inputs: Sequence[str], params: Params) -> str | None:
        problem = super().check(table, inputs, params)
        if problem is None:
            try:
                radioligand_values(params)
            except AnalysisError as exc:
                return str(exc)
        return problem

    @staticmethod
    def run(inputs: AnalysisInputs, params: CompetitiveParams) -> Result:
        return run_curve(inputs, params, COMPETITIVE_TYPE)

    def reading(self, sf: _SeriesFit) -> str:
        from curvis.analysis.compare.common import number

        f = sf.fit
        ic50, ki = sf.derived.get("ic50"), sf.derived.get("ki")
        if ic50 is None:
            return super().reading(sf)
        text = f"The IC50 of {sf.name} is {number(ic50.value)}{_ci(ic50, f.df)}"
        if ki is not None:
            text += f" and its Ki is {number(ki.value)}{_ci(ki, f.df)}"
        return f"{text}; {_r2(f)}"

    def warnings(self, sf: _SeriesFit, x_is_log: bool) -> list[str]:
        f = sf.fit
        if f.free[f.names.index("log_ic50")] and _outside(f.value("log_ic50"), sf.points):
            return [
                "the IC50 is outside the range of the X values, so it is an extrapolation. "
                "Measure concentrations on both sides of it."
            ]
        return []

    def notes(self, x_is_log: bool) -> list[str]:
        if x_is_log:
            return ["X values are log10(concentration); IC50 = 10^LogIC50."]
        return [
            "X values are concentrations; the fit uses log10 of them (LogIC50 = log10 IC50), "
            "and the CI of the IC50 is 10^(CI of LogIC50)."
        ]

    def option_notes(self, params: Params) -> list[str]:
        from curvis.analysis.compare.common import number

        radioligand, kd = radioligand_values(params)
        if radioligand is None or kd is None:
            return [KI_MISSING]
        return [
            f"Ki = IC50 / (1 + radioligand / Kd), with radioligand = {number(radioligand)} and "
            f"Kd = {number(kd)}. The two count as known exactly, so the CI of Ki leaves out "
            "their uncertainty."
        ]


def radioligand_values(params: Params) -> tuple[float | None, float | None]:
    """The radioligand's concentration and its Kd (None: left empty); raises
    :class:`AnalysisError` for a value that cannot be one."""
    found = parse_number(str(getattr(params, "radioligand", "")), "The radioligand concentration")
    kd = parse_number(str(getattr(params, "radioligand_kd", "")), "The radioligand Kd")
    if found is not None and found < 0:
        raise AnalysisError("The radioligand concentration must be 0 or more.")
    if kd is not None and kd <= 0:
        raise AnalysisError("The radioligand Kd must be above 0.")
    return found, kd


class _TwoPhase(NonlinearCurve):
    weight = "heavy"  # its profile-likelihood intervals can take seconds per series
    half: ClassVar[str] = "half_life"
    half_label: ClassVar[str] = "half-life"
    moves: ClassVar[str] = "decays"
    one_phase: ClassVar[str] = "exponential decay"

    def reading(self, sf: _SeriesFit) -> str:
        from curvis.analysis.compare.common import number

        f = sf.fit
        fast, slow = sf.derived.get(f"{self.half}_fast"), sf.derived.get(f"{self.half}_slow")
        share = number(100 * f.value("frac_fast"))
        if fast is None or slow is None or math.isnan(fast.value) or math.isnan(slow.value):
            return f"Fitted {self.what} to {sf.name}; {_r2(f)}"
        plural = "half-lives" if self.half == "half_life" else "half-times"
        return (
            f"{sf.name} {self.moves} in two phases, with {plural} of "
            f"{number(fast.value)}{_ci(fast, f.df)} and {number(slow.value)}{_ci(slow, f.df)}; "
            f"{share}% of the span is in the fast phase; {_r2(f)}"
        )

    def warnings(self, sf: _SeriesFit, x_is_log: bool) -> list[str]:
        f = sf.fit
        finite = sf.points.x[np.isfinite(sf.points.x)]
        out = []
        if min(f.value("k_fast"), f.value("k_slow")) < 0:
            out.append(
                "A rate constant is negative, so the curve grows away from the plateau instead "
                f"of approaching it, and the {self.half_label} of that phase is not defined. "
                f"Check the data, or try one-phase {self.one_phase}."
            )
        elif len(finite) and math.log(2) > f.value("k_slow") * float(np.ptp(finite)):
            out.append(
                f"The {self.half_label} of the slow phase is longer than the X range of the "
                "data, so the plateau is an extrapolation. Measure for longer."
            )
        if not 0 <= f.value("frac_fast") <= 1:
            out.append(
                "FracFast is outside 0 to 1, so the two phases go in opposite directions. "
                "Check that this makes sense for the data."
            )
        return out

    def notes(self, x_is_log: bool) -> list[str]:
        return [
            "FracFast is the fraction of the span in the fast phase.",
            f"The {self.half_label} of a phase is ln 2 / K and its tau is 1 / K (X units); "
            "their CIs come from the CI of that K.",
        ]


class TwoPhaseAssociation(_TwoPhase):
    id = "two_phase_association"
    label = "Two-p&hase association"
    method = TWO_PHASE_ASSOCIATION_METHOD
    params_type = ModelParams
    what = "a two-phase exponential association"
    reports = "Y0, plateau, the fraction in the fast phase and both rate constants"
    example = "Y0 = 0"
    section = KINETICS
    about = About(
        "two rates, fraction",
        "Use when Y rises towards a plateau first fast and then slowly, as two processes at "
        "different rates. Data of one phase give no fit: use exponential association.",
    )
    equation = (
        "Y = Y0 + (Plateau - Y0)*(FracFast*(1 - e^(-KFast*X)) + (1 - FracFast)*(1 - e^(-KSlow*X)))"
    )
    sketch = Sketch(
        {"y0": 0.0, "plateau": 100.0, "frac_fast": 0.5, "k_fast": 1.0, "k_slow": 0.1},
        (0.0, 30.0),
        (Marker("h", "Plateau", "plateau"),),
    )
    half = "half_time"
    half_label = "half-time"
    moves = "rises"
    one_phase = "exponential association"

    @staticmethod
    def spec() -> CurveSpec:
        from curvis.analysis.fit.kinetics import TWO_PHASE_ASSOCIATION

        return TWO_PHASE_ASSOCIATION

    @staticmethod
    def run(inputs: AnalysisInputs, params: ModelParams) -> Result:
        return run_curve(inputs, params, TWO_PHASE_ASSOCIATION_TYPE)


class TwoPhaseDecay(_TwoPhase):
    id = "two_phase_decay"
    label = "Two-ph&ase decay"
    method = TWO_PHASE_DECAY_METHOD
    params_type = ModelParams
    what = "a two-phase exponential decay"
    reports = "Y0, plateau, the fraction in the fast phase and both rate constants"
    example = "plateau = 0"
    section = KINETICS
    about = About(
        "two rates, fraction",
        "Use when Y falls towards a plateau first fast and then slowly, such as a drug that "
        "is distributed and then eliminated. Data of one phase give no fit: use exponential "
        "decay.",
    )
    equation = "Y = Plateau + (Y0 - Plateau)*(FracFast*e^(-KFast*X) + (1 - FracFast)*e^(-KSlow*X))"
    sketch = Sketch(
        {"y0": 100.0, "plateau": 10.0, "frac_fast": 0.5, "k_fast": 1.0, "k_slow": 0.1},
        (0.0, 30.0),
        (Marker("h", "Plateau", "plateau"),),
    )

    @staticmethod
    def spec() -> CurveSpec:
        from curvis.analysis.fit.kinetics import TWO_PHASE_DECAY

        return TWO_PHASE_DECAY

    @staticmethod
    def run(inputs: AnalysisInputs, params: ModelParams) -> Result:
        return run_curve(inputs, params, TWO_PHASE_DECAY_TYPE)


class SubstrateInhibition(NonlinearCurve):
    id = "substrate_inhibition"
    label = "Su&bstrate inhibition"
    method = SUBSTRATE_INHIBITION_METHOD
    params_type = ModelParams
    what = "a substrate inhibition curve"
    reports = "Vmax, Km and Ki"
    example = "Vmax = 100"
    section = KINETICS
    about = About(
        "Vmax, Km, Ki",
        "Use when enzyme velocity (Y) rises with substrate concentration (X) and falls again "
        "at high concentrations. When it only levels off, use Michaelis-Menten.",
    )
    equation = "Y = Vmax*X / (Km + X*(1 + X / Ki))"
    sketch = Sketch(
        {"vmax": 100.0, "km": 2.0, "ki": 20.0},
        (0.0, 40.0),
        (Marker("h", "Vmax", "vmax"),),
    )

    @staticmethod
    def spec() -> CurveSpec:
        from curvis.analysis.fit.kinetics import SUBSTRATE_INHIBITION

        return SUBSTRATE_INHIBITION

    @staticmethod
    def run(inputs: AnalysisInputs, params: ModelParams) -> Result:
        return run_curve(inputs, params, SUBSTRATE_INHIBITION_TYPE)

    def reading(self, sf: _SeriesFit) -> str:
        f = sf.fit
        return (
            f"{sf.name} has Vmax = {_with_ci(f, 'vmax')}, Km = {_with_ci(f, 'km')} and "
            f"Ki = {_with_ci(f, 'ki')}; {_r2(f)}"
        )

    def warnings(self, sf: _SeriesFit, x_is_log: bool) -> list[str]:
        from curvis.analysis.fit.engine import Interval

        f = sf.fit
        out = []
        if f.value("km") < 0:
            out.append("Km is negative, which has no meaning for an enzyme. Check the data.")
        i = f.names.index("ki")
        if f.free[i] and f.df > 0:
            open_side = (
                math.isinf(f.ci_upper[i])
                if f.interval is Interval.PROFILE
                else float(f.ci_lower[i]) <= 0
            )
            if open_side:
                out.append(
                    "the data do not show inhibition: the 95% CI of Ki does not rule out that "
                    "there is none. Try Michaelis-Menten."
                )
        return out

    def notes(self, x_is_log: bool) -> list[str]:
        return ["Vmax is the velocity that would be reached without inhibition."]


class AllostericSigmoidal(NonlinearCurve):
    id = "allosteric_sigmoidal"
    label = "Allosteri&c sigmoidal"
    method = ALLOSTERIC_METHOD
    params_type = ModelParams
    what = "an allosteric sigmoidal curve"
    reports = "Vmax, Khalf and the Hill slope"
    example = "Vmax = 100"
    section = KINETICS
    about = About(
        "Vmax, Khalf, Hill slope",
        "Use when enzyme velocity (Y) follows an S-shaped curve of substrate concentration "
        "(X), as with cooperative subunits. A Hill slope of 1 gives Michaelis-Menten.",
    )
    equation = "Y = Vmax*X^HillSlope / (Khalf^HillSlope + X^HillSlope)"
    sketch = Sketch(
        {"vmax": 100.0, "k_half": 5.0, "hill_slope": 3.0},
        (0.0, 20.0),
        (Marker("h", "Vmax", "vmax"), Marker("v", "Khalf", "k_half")),
    )

    @staticmethod
    def spec() -> CurveSpec:
        from curvis.analysis.fit.kinetics import ALLOSTERIC_SIGMOIDAL

        return ALLOSTERIC_SIGMOIDAL

    @staticmethod
    def run(inputs: AnalysisInputs, params: ModelParams) -> Result:
        return run_curve(inputs, params, ALLOSTERIC_TYPE)

    def reading(self, sf: _SeriesFit) -> str:
        f = sf.fit
        return (
            f"{sf.name} has Vmax = {_with_ci(f, 'vmax')}, Khalf = {_with_ci(f, 'k_half')} and "
            f"a Hill slope of {_with_ci(f, 'hill_slope')}; {_r2(f)}"
        )

    def warnings(self, sf: _SeriesFit, x_is_log: bool) -> list[str]:
        if sf.fit.value("k_half") > _highest_x(sf):
            return [
                "Khalf is above the highest substrate concentration, so Vmax and Khalf are "
                "extrapolations. Measure at higher concentrations."
            ]
        return []

    def notes(self, x_is_log: bool) -> list[str]:
        return ["Khalf is the substrate concentration at half of Vmax."]


class GompertzGrowth(NonlinearCurve):
    id = "gompertz_growth"
    label = "Gompe&rtz growth"
    method = GOMPERTZ_METHOD
    params_type = ModelParams
    what = "a Gompertz growth curve"
    reports = "Y0, YM and the rate constant K"
    example = "Y0 = 1"
    section = KINETICS
    about = About(
        "Y0, YM, K",
        "Use when growth slows down as a size or count nears its maximum, such as a tumour "
        "or a culture. Y is the size or count itself, not its logarithm.",
    )
    equation = "Y = YM*(Y0 / YM)^(e^(-K*X))"
    sketch = Sketch({"y0": 2.0, "ym": 100.0, "k": 0.3}, (0.0, 20.0), (Marker("h", "YM", "ym"),))

    @staticmethod
    def spec() -> CurveSpec:
        from curvis.analysis.fit.growth import GOMPERTZ_GROWTH

        return GOMPERTZ_GROWTH

    @staticmethod
    def run(inputs: AnalysisInputs, params: ModelParams) -> Result:
        return run_curve(inputs, params, GOMPERTZ_TYPE)

    def reading(self, sf: _SeriesFit) -> str:
        f = sf.fit
        return (
            f"{sf.name} grows from {_with_ci(f, 'y0')} towards {_with_ci(f, 'ym')} with "
            f"K = {_with_ci(f, 'k')}; {_r2(f)}"
        )

    def warnings(self, sf: _SeriesFit, x_is_log: bool) -> list[str]:
        f = sf.fit
        if f.value("k") < 0:
            return [
                "K is negative, so the growth speeds up instead of slowing down and YM is not "
                "a maximum. Check the data, or choose another model."
            ]
        if len(sf.points.y) and abs(f.value("ym")) > 2 * float(np.max(np.abs(sf.points.y))):
            return [
                "YM is more than twice the largest Y value, so it is an extrapolation. Measure "
                "for longer."
            ]
        return []

    def notes(self, x_is_log: bool) -> list[str]:
        return ["Y0 is the size at X = 0 and YM the largest size."]


BOLTZMANN_TYPE = Boltzmann()
ONE_SITE_TYPE = OneSiteBinding()
TWO_SITE_TYPE = TwoSiteBinding()
COMPETITIVE_TYPE = CompetitiveBinding()
TWO_PHASE_ASSOCIATION_TYPE = TwoPhaseAssociation()
TWO_PHASE_DECAY_TYPE = TwoPhaseDecay()
SUBSTRATE_INHIBITION_TYPE = SubstrateInhibition()
ALLOSTERIC_TYPE = AllostericSigmoidal()
GOMPERTZ_TYPE = GompertzGrowth()

for _kind in (
    BOLTZMANN_TYPE,
    ONE_SITE_TYPE,
    TWO_SITE_TYPE,
    COMPETITIVE_TYPE,
    TWO_PHASE_ASSOCIATION_TYPE,
    TWO_PHASE_DECAY_TYPE,
    SUBSTRATE_INHIBITION_TYPE,
    ALLOSTERIC_TYPE,
    GOMPERTZ_TYPE,
):
    register(_kind)
