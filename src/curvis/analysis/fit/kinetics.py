"""Kinetics: one-phase and two-phase exponential association and decay, Michaelis-Menten,
substrate inhibition and the allosteric sigmoidal.

Equations (docs/models.md):

    association:       Y = Y0 + (Plateau - Y0) * (1 - exp(-K * X))
    decay:             Y = Plateau + (Y0 - Plateau) * exp(-K * X)
    Michaelis-Menten:  Y = Vmax * X / (Km + X)

    two phases, with s = FracFast * exp(-KFast * X) + (1 - FracFast) * exp(-KSlow * X):
    association:       Y = Y0 + (Plateau - Y0) * (1 - s)
    decay:             Y = Plateau + (Y0 - Plateau) * s
    inhibition:        Y = Vmax * X / (Km + X * (1 + X / Ki))
    allosteric:        Y = Vmax * X^HillSlope / (Khalf^HillSlope + X^HillSlope)

The two exponentials are the same family of curves, reported with Span = Plateau - Y0
(association) or Y0 - Plateau (decay), and half-time / half-life = ln 2 / K and
tau = 1 / K for K > 0. Two phases are reported with KFast >= KSlow. Every parameter is
unbounded, but a substrate inhibition fit is accepted only with 0 < Ki <= 1000 times the
largest X fitted (an infinite Ki is Michaelis-Menten). Validated against minpack.lm,
stats::nls (``validation/r/scripts/exp_*.R``, ``michaelis_menten.R``, ``two_phase.R``,
``enzyme_kinetics.R``) and the NIST StRD datasets Misra1a, BoxBOD, Misra1d and MGH17.

Automatic initial values: for a fixed K (or Km) the curve is linear in Y0 and Plateau
(or Vmax), so a log-spaced grid of K over the X span (or of Km over the X values) is
searched with the linear parameters solved exactly at each point. The other models do the
same with pairs of their nonlinear parameters.
"""

from __future__ import annotations

import math

import numpy as np
import numpy.typing as npt

from curvis.analysis.fit.engine import FitModel, Ordered, parameter_columns, stack_columns
from curvis.analysis.fit.nonlinear import CurveSpec, Derived, best_linear, finite_levels, ranked

type FloatArray = npt.NDArray[np.float64]

LN2 = math.log(2.0)
KI_LIMIT = 1000.0
"""Ki may be at most this many times the largest X fitted: the inhibition then changes the
velocity by less than 0.1% anywhere in the data."""


class _OnePhase(FitModel):
    """Parameters (Y0, Plateau, K); the Jacobian of both exponential forms."""

    parameters = ("y0", "plateau", "k")
    linear_parameters = ("y0", "plateau")

    def jacobian(self, x: FloatArray, p: FloatArray) -> FloatArray:
        y0, plateau, k = parameter_columns(p)
        with np.errstate(over="ignore", invalid="ignore"):
            e = np.exp(-k * x)
            return stack_columns([e, 1.0 - e, -(y0 - plateau) * x * e])

    def guess(self, x: FloatArray, y: FloatArray) -> FloatArray:
        return self.starts(x, y)[0]

    def starts(self, x: FloatArray, y: FloatArray) -> list[FloatArray]:
        finite = x[np.isfinite(x)]
        x0 = float(np.min(finite)) if len(finite) else 0.0
        width = float(np.ptp(finite)) if len(finite) else 0.0
        fallback = np.array([float(y[0]) if len(y) else 0.0, float(np.mean(y)), 1.0])
        if width <= 0 or len(y) < 2:
            return [fallback]
        rates = np.logspace(-1.5, 2.0, 36) / width
        k = np.concatenate([rates, -rates[:12]])
        with np.errstate(over="ignore", invalid="ignore"):
            e = np.exp(-k[:, None] * (x[None, :] - x0))  # shifted to the first X
            basis = np.stack([np.ones_like(e), e], axis=2)
            coef, rss = best_linear(basis, y)
            plateau = coef[:, 0]
            y0 = plateau + coef[:, 1] * np.exp(k * x0)
        return ranked(np.column_stack([y0, plateau, k]), rss) or [fallback]


class ExpAssociation(_OnePhase):
    name = "One-phase exponential association"

    def f(self, x: FloatArray, p: FloatArray) -> FloatArray:
        y0, plateau, k = parameter_columns(p)
        with np.errstate(over="ignore", invalid="ignore"):
            return np.asarray(y0 + (plateau - y0) * (1.0 - np.exp(-k * x)), dtype=np.float64)


class ExpDecay(_OnePhase):
    name = "One-phase exponential decay"

    def f(self, x: FloatArray, p: FloatArray) -> FloatArray:
        y0, plateau, k = parameter_columns(p)
        with np.errstate(over="ignore", invalid="ignore"):
            return np.asarray(plateau + (y0 - plateau) * np.exp(-k * x), dtype=np.float64)


class MichaelisMenten(FitModel):
    name = "Michaelis-Menten"
    parameters: tuple[str, ...] = ("vmax", "km")
    keeps_sign: tuple[str, ...] = ("km",)
    linear_parameters: tuple[str, ...] = ("vmax",)

    def f(self, x: FloatArray, p: FloatArray) -> FloatArray:
        vmax, km = parameter_columns(p)
        with np.errstate(divide="ignore", invalid="ignore"):
            return np.asarray(vmax * x / (km + x), dtype=np.float64)

    def jacobian(self, x: FloatArray, p: FloatArray) -> FloatArray:
        vmax, km = parameter_columns(p)
        with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
            d = km + x
            return stack_columns([x / d, -vmax * x / d**2])

    def guess(self, x: FloatArray, y: FloatArray) -> FloatArray:
        return self.starts(x, y)[0]

    def starts(self, x: FloatArray, y: FloatArray) -> list[FloatArray]:
        top = float(np.max(np.abs(x))) if len(x) else 0.0
        fallback = np.array([float(np.max(y)) if len(y) else 1.0, top / 2 or 1.0])
        if top <= 0 or not math.isfinite(top):
            return [fallback]
        km = np.logspace(math.log10(top) - 4, math.log10(top) + 2, 49)
        with np.errstate(divide="ignore", invalid="ignore"):
            h = x[None, :] / (km[:, None] + x[None, :])
        coef, rss = best_linear(h[:, :, None], y)
        return ranked(np.column_stack([coef[:, 0], km]), rss) or [fallback]


class _TwoPhase(FitModel):
    """Parameters (Y0, Plateau, FracFast, KFast, KSlow); association and decay are one
    family of curves, so they share everything but the wording."""

    parameters = ("y0", "plateau", "frac_fast", "k_fast", "k_slow")
    keeps_sign = ("k_fast", "k_slow")
    linear_parameters = ("y0", "plateau")
    ordered = (Ordered("k_slow", "k_fast", ("frac_fast", "k_fast", "k_slow")),)

    def f(self, x: FloatArray, p: FloatArray) -> FloatArray:
        y0, plateau, fr, k1, k2 = parameter_columns(p)
        with np.errstate(over="ignore", invalid="ignore"):
            s = fr * np.exp(-k1 * x) + (1.0 - fr) * np.exp(-k2 * x)
            return np.asarray(plateau + (y0 - plateau) * s, dtype=np.float64)

    def jacobian(self, x: FloatArray, p: FloatArray) -> FloatArray:
        y0, plateau, fr, k1, k2 = parameter_columns(p)
        with np.errstate(over="ignore", invalid="ignore"):
            e1, e2 = np.exp(-k1 * x), np.exp(-k2 * x)
            s = fr * e1 + (1.0 - fr) * e2
            d = y0 - plateau
            return stack_columns(
                [s, 1.0 - s, d * (e1 - e2), -d * fr * x * e1, -d * (1.0 - fr) * x * e2]
            )

    def guess(self, x: FloatArray, y: FloatArray) -> FloatArray:
        return self.starts(x, y)[0]

    def starts(self, x: FloatArray, y: FloatArray) -> list[FloatArray]:
        levels = finite_levels(x)
        if len(levels) < 2:
            return [np.array([1.0, 0.0, 0.5, 1.0, 0.1])]
        x0, width = float(levels[0]), float(levels[-1] - levels[0])
        rates = np.logspace(-0.7, 2.3, 16) / width
        j, i = np.triu_indices(len(rates), k=1)  # i: the faster of the two
        with np.errstate(all="ignore"):
            e = np.exp(-rates[:, None] * (x[None, :] - x0))  # shifted to the first X
            coef, rss = best_linear(np.stack([np.ones_like(e[i]), e[i], e[j]], axis=2), y)
            fast = coef[:, 1] * np.exp(rates[i] * x0)
            slow = coef[:, 2] * np.exp(rates[j] * x0)
            span = fast + slow
            frac = np.where(span != 0, fast / span, 0.5)
        found = np.column_stack([coef[:, 0] + span, coef[:, 0], frac, rates[i], rates[j]])
        fallback = np.array([float(y[0]), float(y[-1]), 0.5, 10 / width, 1 / width])
        return ranked(found, rss) or [fallback]

    def canonical(self, p: FloatArray, free: tuple[bool, ...]) -> FloatArray:
        if free[2] and free[3] and free[4] and p[3] < p[4]:
            return np.array([p[0], p[1], 1.0 - p[2], p[4], p[3]])
        return p


class TwoPhaseAssociation(_TwoPhase):
    name = "Two-phase exponential association"


class TwoPhaseDecay(_TwoPhase):
    name = "Two-phase exponential decay"


class SubstrateInhibition(FitModel):
    name = "Substrate inhibition"
    parameters = ("vmax", "km", "ki")
    keeps_sign = ("km", "ki")
    linear_parameters = ("vmax",)

    def f(self, x: FloatArray, p: FloatArray) -> FloatArray:
        vmax, km, ki = parameter_columns(p)
        with np.errstate(all="ignore"):
            return np.asarray(vmax * x / (km + x * (1.0 + x / ki)), dtype=np.float64)

    def jacobian(self, x: FloatArray, p: FloatArray) -> FloatArray:
        vmax, km, ki = parameter_columns(p)
        with np.errstate(all="ignore"):
            d = km + x * (1.0 + x / ki)
            return stack_columns([x / d, -vmax * x / d**2, vmax * x * (x / (d * ki)) ** 2])

    def guess(self, x: FloatArray, y: FloatArray) -> FloatArray:
        return self.starts(x, y)[0]

    def starts(self, x: FloatArray, y: FloatArray) -> list[FloatArray]:
        top = float(np.max(np.abs(x))) if len(x) else 0.0
        fallback = np.array([float(np.max(y)) if len(y) else 1.0, top / 4 or 1.0, top or 1.0])
        if top <= 0 or not math.isfinite(top):
            return [fallback]
        km, ki = (
            a.ravel()
            for a in np.meshgrid(
                top * np.logspace(-4, 1, 21), top * np.logspace(-3, 2, 21), indexing="ij"
            )
        )
        with np.errstate(all="ignore"):
            h = x[None, :] / (km[:, None] + x[None, :] * (1.0 + x[None, :] / ki[:, None]))
        coef, rss = best_linear(h[:, :, None], y)
        return ranked(np.column_stack([coef[:, 0], km, ki]), rss) or [fallback]

    def rejected(self, p: FloatArray, free: tuple[bool, ...], x: FloatArray) -> str:
        if free[2] and not 0 < p[2] <= KI_LIMIT * float(np.max(x)):
            return NO_INHIBITION
        return ""


NO_INHIBITION = "the data show no substrate inhibition (try Michaelis-Menten)"


class AllostericSigmoidal(FitModel):
    """|Khalf| is used, which gives the same curve, and Khalf is reported positive."""

    name = "Allosteric sigmoidal"
    parameters = ("vmax", "k_half", "hill_slope")
    keeps_sign = ("k_half",)
    linear_parameters = ("vmax",)

    def f(self, x: FloatArray, p: FloatArray) -> FloatArray:
        vmax, k, h = parameter_columns(p)
        with np.errstate(all="ignore"):
            return np.asarray(vmax / (1.0 + np.power(np.abs(k) / x, h)), dtype=np.float64)

    def jacobian(self, x: FloatArray, p: FloatArray) -> FloatArray:
        vmax, k, h = parameter_columns(p)
        with np.errstate(all="ignore"):
            log_ratio = np.log(np.abs(k) / x)
            g = 1.0 / (1.0 + np.exp(h * log_ratio))
            w = vmax * g * (1.0 - g)
            out = stack_columns([g, -w * h / k, -w * log_ratio])
        out[~np.isfinite(out)] = 0.0  # at X = 0: the limit is 0
        return out

    def guess(self, x: FloatArray, y: FloatArray) -> FloatArray:
        return self.starts(x, y)[0]

    def starts(self, x: FloatArray, y: FloatArray) -> list[FloatArray]:
        levels = finite_levels(x)
        levels = levels[levels > 0]
        if len(levels) == 0:
            return [np.array([float(np.max(y)) if len(y) else 1.0, 1.0, 1.0])]
        low, high = math.log10(levels[0]), math.log10(levels[-1])
        k, h = (
            a.ravel()
            for a in np.meshgrid(
                np.logspace(low, high + 0.5, 15), [0.4, 0.7, 1.0, 1.6, 2.5, 4.0, 7.0]
            )
        )
        with np.errstate(all="ignore"):
            g = 1.0 / (1.0 + np.power(k[:, None] / x[None, :], h[:, None]))
        coef, rss = best_linear(g[:, :, None], y)
        fallback = np.array([float(np.max(y)), float(np.median(levels)), 1.0])
        return ranked(np.column_stack([coef[:, 0], k, h]), rss) or [fallback]

    def canonical(self, p: FloatArray, free: tuple[bool, ...]) -> FloatArray:
        if free[1] and p[1] < 0:
            return np.array([p[0], -p[1], p[2]])
        return p


def _ln2_over(k: float) -> float:
    return LN2 / k


def _one_over(k: float) -> float:
    return 1.0 / k


EXP_LABELS = {"y0": "Y0", "plateau": "Plateau", "k": "K"}

EXP_ASSOCIATION = CurveSpec(
    key="exp_association",
    model=ExpAssociation(),
    labels=EXP_LABELS,
    derived=(
        Derived("span", "Span", linear={"y0": -1.0, "plateau": 1.0}),
        Derived("half_time", "Half-time", of="k", transform=_ln2_over, reciprocal=True),
        Derived("tau", "Tau", of="k", transform=_one_over, reciprocal=True),
    ),
    aliases={"rateconstant": "k"},
)

EXP_DECAY = CurveSpec(
    key="exp_decay",
    model=ExpDecay(),
    labels=EXP_LABELS,
    derived=(
        Derived("span", "Span", linear={"y0": 1.0, "plateau": -1.0}),
        Derived("half_life", "Half-life", of="k", transform=_ln2_over, reciprocal=True),
        Derived("tau", "Tau", of="k", transform=_one_over, reciprocal=True),
    ),
    aliases={"rateconstant": "k"},
)

MICHAELIS_MENTEN = CurveSpec(
    key="michaelis_menten",
    model=MichaelisMenten(),
    labels={"vmax": "Vmax", "km": "Km"},
)

TWO_PHASE_LABELS = {
    "y0": "Y0",
    "plateau": "Plateau",
    "frac_fast": "FracFast",
    "k_fast": "KFast",
    "k_slow": "KSlow",
}


def _phase_times(key: str, label: str) -> tuple[Derived, ...]:
    """The half-time (or half-life) and tau of each phase."""
    out = []
    for phase in ("fast", "slow"):
        k = f"k_{phase}"
        out.append(
            Derived(f"{key}_{phase}", f"{label} ({phase})", of=k, transform=_ln2_over,
                    reciprocal=True)
        )  # fmt: skip
        out.append(Derived(f"tau_{phase}", f"Tau ({phase})", of=k, transform=_one_over,
                           reciprocal=True))  # fmt: skip
    return tuple(out)


TWO_PHASE_ASSOCIATION = CurveSpec(
    key="two_phase_association",
    model=TwoPhaseAssociation(),
    labels=TWO_PHASE_LABELS,
    derived=(
        Derived("span", "Span", linear={"y0": -1.0, "plateau": 1.0}),
        *_phase_times("half_time", "Half-time"),
    ),
)

TWO_PHASE_DECAY = CurveSpec(
    key="two_phase_decay",
    model=TwoPhaseDecay(),
    labels=TWO_PHASE_LABELS,
    derived=(
        Derived("span", "Span", linear={"y0": 1.0, "plateau": -1.0}),
        *_phase_times("half_life", "Half-life"),
    ),
)

SUBSTRATE_INHIBITION = CurveSpec(
    key="substrate_inhibition",
    model=SubstrateInhibition(),
    labels={"vmax": "Vmax", "km": "Km", "ki": "Ki"},
)

ALLOSTERIC_SIGMOIDAL = CurveSpec(
    key="allosteric_sigmoidal",
    model=AllostericSigmoidal(),
    labels={"vmax": "Vmax", "k_half": "Khalf", "hill_slope": "Hill slope"},
    aliases={"slope": "hill_slope"},
    no_negative_x=True,
)
