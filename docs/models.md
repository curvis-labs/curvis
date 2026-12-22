# Curve-fit models

The exact equation of every nonlinear model Curvis fits, the names and meanings of
its parameters, the form in which they are reported, and the values derived from
them. The R scripts that produce the validation fixtures (`validation/r/scripts/`)
fit the same equations with `minpack.lm::nlsLM`.

## Common definitions

These apply to every model below (and to the 4PL and 3PL,
`validation/r/scripts/dose_response.R`).

- **Points.** Every replicate value is its own point, paired with the X of its row. A
  point with a missing X or Y is left out, and so is a point outside the X range (given
  in the units of the X column).
- **Log X.** The dose-response models are written on X′ = log10(concentration). When
  *X values are log10(concentration)* is ticked, X′ = X. Otherwise X = 0 is allowed
  (X′ = −∞; the curve takes its limit there) and a negative concentration is left out.
  EC50 = 10^LogEC50.
- **Fit.** Unweighted least squares (Levenberg-Marquardt). Every parameter is
  unbounded unless the user fixes it. A bounded parameter (user-defined fits, S of the 5PL)
  that ends on its bound makes the fit ambiguous. It is on its bound when moving it there
  changes the curve by less than 1e-9 of the size of Y (root sums of squares), so a Kd of
  1.5e-10 M is not on a bound of 0.
- **Standard errors.** Asymptotic: SE = sqrt(diag(s² (JᵀJ)⁻¹)), with J the Jacobian of
  the model in the free parameters at the best fit, s² = RSS / df and
  df = n − number of free parameters.
- **Confidence intervals** (95%). A parameter: estimate ± t(0.975, df) · SE.
  A value that is a linear combination cᵀp of the parameters: SE = sqrt(cᵀ V c), with
  V = s² (JᵀJ)⁻¹, and the same ± t · SE. A value that is a monotone function of one
  parameter (EC50 = 10^LogEC50, half-life = ln 2 / K): the same function of the
  parameter's CI limits, sorted.
  These are the symmetric intervals. Profile-likelihood intervals are described below.
- **Goodness of fit.** R² = 1 − RSS / TSS, not defined (shown as empty) when every Y value
  is the same; Sy.x = sqrt(RSS / df).
- **Confidence band.** Fitted value ± t(0.975, df) · sqrt(g V gᵀ), with g the gradient of
  the model in the free parameters at that X (the delta method).
- **No fit.** There are fewer points than free parameters; the fit does not converge;
  or it converges where the data do not determine the parameters: every Y value is the
  same (with more than one free parameter), a parameter has no effect on the curve (its
  column of J is 0, or so small that changing the parameter by max(|value|, 1) moves
  the curve by less than 1e-12 times the RMS of Y, as for the LogEC50 of a phase whose
  span is ~1e-16), JᵀJ is numerically singular (reciprocal condition number of the
  column-scaled JᵀJ below 1e-12), or two parameters are correlated with |r| > 0.9999.
  Such a fit reports no parameters. (The R scripts reach the same verdicts on every
  fixture: they have the same rule for equal Y values, and on data without a minimum
  `nlsLM` does not converge or JᵀJ is singular.)
- **Automatic initial values.** Every model is linear in some of its parameters once
  the others are fixed. Curvis searches a grid of the nonlinear ones (K or Km on a log
  grid; Center × SD; pairs of LogEC50s at nine quantiles of X, slopes 1), solves the
  linear ones exactly at each grid point, and starts from the best; if that fit is not
  OK, it tries the next best, up to five starts.
- **df = 0** (as many points as free parameters): the curve goes through every point;
  the parameters are reported, but there is no SE, CI, Sy.x or band.

## Profile-likelihood intervals

The symmetric interval assumes that the curve is close to linear in the parameter within the
interval. For a parameter that the data determine poorly it is not: the interval is then too
narrow on one side, and can include values that mean nothing (a Kd below 0). The profile
interval does not assume this.

W(v) is the lowest RSS that is left when one parameter is held at v and the other free ones
are fitted again. The 95% interval holds the values v around the estimate with

    (W(v) − RSS) / (RSS / df) ≤ t(0.975, df)²

that is, the values that the extra-sum-of-squares F test does not reject at P < 0.05. Each
limit is the first crossing met going outward from the estimate. For a straight line and
other curves that are linear in their parameters this is the symmetric interval exactly.

- **Weighting.** RSS and W are weighted, with the weights of the best fit. **Shared
  parameters**: all series are fitted again together; df is that of the joint fit.
- **Sign.** Kd, Km, Khalf, Ki, SD, the Boltzmann Slope, Gompertz's Y0 and the KFast and KSlow of
  two phases keep the sign of their estimate, also while another parameter is profiled. When
  there is no crossing on the way to 0, the limit is 0. (With two phases, a rate of the other
  sign lets the slow phase bend towards a single point at the end of the data. The K of one
  phase may cross 0.)
- **Order.** Some curves can be written in two ways, with the two phases or sites the other way
  round. The refits stay in the form that is reported: KFast ≥ KSlow, Kd 1 ≤ Kd 2,
  LogEC50 1 ≤ LogEC50 2 and, for the 4PL, 5PL and biphasic model, Top ≥ Bottom (when the
  parameters involved are all fitted). The two may be equal in a refit.
- **Lowest RSS.** A refit can have several minima; W(v) is the lowest. So the refits start from
  several places: the last solution, the best fit, and the best fit with each other parameter
  moved up and down in turn. When one of them finds a lower RSS at or just beyond a crossing,
  the search goes on.
- **No limit.** When W stays below the threshold as far as a factor 1e6 from the estimate
  (parameters that keep their sign, and log10 of a concentration) or 100 SE (all others), the
  data do not bound the parameter on that side: the limit is ∞ or −∞.
- **Bounds.** A bounded parameter (S of the 5PL, user-defined fits) stays within its bounds;
  without a crossing the limit is the bound.
- **Derived values.** A monotone function of one parameter takes the function of its limits
  (for ln 2 / K and 1 / K the upper limit is ∞ when K's lower limit is 0 or below). A linear
  combination (span, width, center, amplitude) is profiled itself.
- **df = 0**: no interval.
- **Exact data.** When the RSS is at most (1e-8)² of the sum of the squares of Y, rounding
  matters in W. The interval is then estimate ± t · SE, which is where the profile interval
  tends to as the scatter goes to 0. For RSS = 0 both limits are the estimate.
- **Close calls.** Every fit gets a result. What counts is whether W is below the threshold
  where the search ends: if it is, there is no limit, also when it is only just below. Where W
  passes the threshold in a jump, the limit is the place of the jump. The R script stops in
  both situations (the first within 2% of t), so that no fixture depends on them.
- **Ki of substrate inhibition.** An infinite upper limit means that the F test against
  Michaelis-Menten does not reject it: this is when Curvis warns with profile intervals.
- SEs and the confidence band are not affected.

Simulated coverage of the 95% intervals (2000 data sets each, noise 5%, triplicates; two-site
binding with Kd 0.5 and 50, one-site binding, substrate inhibition with Ki 60):

| Interval | Kd 1 (two-site) | Kd 2 (two-site) | Kd (one-site; noise 10%) | Km | Ki |
| --- | --- | --- | --- | --- | --- |
| Symmetric | 92.0% | 94.9% | 94.2% | 94.3% | 94.5% |
| Profile likelihood | 95.0% | 94.2% | 94.8% | 94.5% | 94.5% |

The symmetric interval of Kd 1 reached 0 or below in 25% of the data sets.

| Fixtures | R script | Checks |
| --- | --- | --- |
| `profile_likelihood/` | `profile_likelihood.R` | Every limit solves the equations that define it again by Newton steps (Venzon and Moolgavkar), and agrees with `stats::profile()` to 0.1%, where these apply (the script asserts how many do); straight lines and parabolas give the symmetric interval |

## Dose-response

### Five-parameter logistic (5PL)

```
Y = Bottom + (Top − Bottom) / (1 + 10^((LogXb − X′) · HillSlope))^S
LogXb = LogEC50 + log10(2^(1/S) − 1) / HillSlope
```

| Parameter | Meaning |
| --- | --- |
| Bottom, Top | The plateaus (Y units) |
| LogEC50 | log10 of the concentration at which Y is halfway between Bottom and Top, for every S |
| HillSlope | Steepness; positive rises, negative falls |
| S | Asymmetry; 1 gives the 4PL. Kept within 0.01 to 100; a fit that ends on a limit does not determine S and is ambiguous |

This is `drc::LL.5` with b = −HillSlope, c = Bottom, d = Top, e = 10^LogXb and f = S, and
GraphPad Prism's asymmetrical sigmoidal equation.

**Form.** Top ≥ Bottom when both are free. Swapping Top and Bottom and negating the slope
is not the same curve when S ≠ 1 (the asymmetry moves to the other plateau), so a fit is
never rewritten. A start that ends with Top < Bottom is passed over; when every start does,
the fit is ambiguous. Data made with the swapped form are still fitted closely (another S).

**Derived.** EC50 = 10^LogEC50 with CI 10^(CI of LogEC50).

### Biphasic dose-response

```
Y = Bottom + (Top − Bottom) · [      Frac  / (1 + 10^((LogEC50_1 − X′) · nH1))
                               + (1 − Frac) / (1 + 10^((LogEC50_2 − X′) · nH2)) ]
```

| Parameter | Meaning |
| --- | --- |
| Bottom, Top | The plateaus at the two ends of the curve (Y units) |
| Frac | The fraction of the span (Top − Bottom) in the first phase |
| LogEC50_1, LogEC50_2 | log10 of the concentrations at the middle of each phase |
| nH1, nH2 | Hill slopes of the two phases; positive rises, negative falls |

**Reported form.** The same curve can be written in other ways; Curvis reports one, and
only changes parameters that are free:

1. Top ≥ Bottom. If Top < Bottom, Top and Bottom are swapped and both Hill slopes
   negated (needs Bottom, Top and both slopes free).
2. LogEC50_1 ≤ LogEC50_2. Otherwise the two phases (LogEC50 and Hill slope) are swapped
   and Frac becomes 1 − Frac (needs Frac and both LogEC50s free, and the two slopes
   either both free or both fixed to the same value).

**Derived.** EC50_1 = 10^LogEC50_1 and EC50_2 = 10^LogEC50_2, each with CI 10^(CI of the
LogEC50).

### Bell-shaped dose-response

```
Y = Dip + (Plateau1 − Dip) / (1 + 10^((X′ − LogEC50_1) · nH1))
        + (Plateau2 − Dip) / (1 + 10^((LogEC50_2 − X′) · nH2))
```

| Parameter | Meaning |
| --- | --- |
| Plateau1 | Y at low concentrations |
| Dip | Y between the two transitions: the top of the bell, or the bottom of a U |
| Plateau2 | Y at high concentrations |
| LogEC50_1, LogEC50_2 | log10 of the concentrations at the middle of the first and second transitions |
| nH1, nH2 | Hill slopes of the two transitions |

With positive slopes and LogEC50_1 < LogEC50_2, Y goes from Plateau1 to Dip and then to
Plateau2. There is no second way of writing the same curve, so the parameters are
reported as fitted.

**Derived** (each linear in the parameters, so its SE is exact under the asymptotic
covariance: SE = sqrt(cᵀ V c)):

| Value | Definition | Units |
| --- | --- | --- |
| Peak center | (LogEC50_1 + LogEC50_2) / 2 | log10 concentration |
| Peak width | LogEC50_2 − LogEC50_1 | log10 units |
| Peak amplitude | Dip − (Plateau1 + Plateau2) / 2 | Y units; negative for a U |
| EC50_1, EC50_2 | 10^LogEC50_1, 10^LogEC50_2, CI 10^(CI of the LogEC50) | concentration |

A derived value is reported only when every parameter it uses is free.

### Boltzmann sigmoid

```
Y = Bottom + (Top − Bottom) / (1 + exp((V50 − X) / Slope))
```

| Parameter | Meaning |
| --- | --- |
| Bottom, Top | The plateaus (Y units) |
| V50 | The X halfway between Bottom and Top (X units) |
| Slope | X units; the larger, the shallower. Positive rises, negative falls. The curve's slope at V50 is (Top − Bottom) / (4 · Slope) |

For the voltage dependence of ion channels, and other sigmoids on a linear axis: X is used
as it is, and may be negative or 0.

**Reported form.** Top ≥ Bottom: otherwise Top and Bottom are swapped and Slope is negated,
the same curve (needs all three free).

## Binding

### One-site binding (saturation)

```
Y = Bmax · X / (Kd + X)
```

| Parameter | Meaning |
| --- | --- |
| Bmax | The most that can bind (Y units) |
| Kd | Dissociation constant: the ligand concentration at half of Bmax (X units) |

X is the concentration of free ligand and Y the specific binding: total binding minus
nonspecific binding, subtracted before the fit. The curve is Michaelis-Menten's with the
names of a binding experiment. Both parameters are unbounded.

### Two-site binding (saturation)

```
Y = Bmax_1 · X / (Kd_1 + X) + Bmax_2 · X / (Kd_2 + X)
```

| Parameter | Meaning |
| --- | --- |
| Bmax_1, Kd_1 | Capacity and dissociation constant of the high-affinity site |
| Bmax_2, Kd_2 | Capacity and dissociation constant of the low-affinity site |

**Reported form.** Kd_1 ≤ Kd_2: otherwise the two sites are swapped (needs all four
parameters free). The parameters are unbounded. Data of one site do not determine the
second: no fit.

### Competitive binding (one site)

```
Y = Bottom + (Top − Bottom) / (1 + 10^(X′ − LogIC50))
```

| Parameter | Meaning |
| --- | --- |
| Top | Binding without competitor (Y units) |
| Bottom | Binding that no amount of competitor displaces (nonspecific) |
| LogIC50 | log10 of the competitor concentration that displaces half of Top − Bottom |

X is the concentration of the unlabelled competitor (see *Log X*); 0 gives Top. This is the
4PL with HillSlope = −1. The slope is fixed, so Top and Bottom keep their meaning and are
reported as fitted, also when Top is below Bottom.

**Derived.**

| Value | Definition | Units |
| --- | --- | --- |
| IC50 | 10^LogIC50, CI 10^(CI of LogIC50) | of X |
| Ki | IC50 / (1 + L / Kd) (Cheng-Prusoff), CI the same function of the CI of the IC50 | of X |

L is the concentration of the radioligand and Kd its dissociation constant, both typed in
the fit's options in one unit of their own. They count as known exactly, so the CI of Ki
leaves out the uncertainty of Kd. Ki is reported only with both given, L ≥ 0 and Kd > 0.

## Kinetics

### One-phase exponential association

```
Y = Y0 + (Plateau − Y0) · (1 − exp(−K · X))
```

### One-phase exponential decay

```
Y = Plateau + (Y0 − Plateau) · exp(−K · X)
```

The two equations describe the same family of curves (multiply out the first); they
differ in the data they are meant for, the sign of the span and the wording of the
results.

| Parameter | Meaning |
| --- | --- |
| Y0 | Y at X = 0 |
| Plateau | Y as X → ∞ (for K > 0) |
| K | Rate constant, in 1 / (X units). Unbounded: K < 0 is a curve that grows away from the plateau, and Curvis warns about it |

**Derived.**

| Value | Association | Decay | CI |
| --- | --- | --- | --- |
| Span | Plateau − Y0 | Y0 − Plateau | ± t · SE, SE = sqrt(V_Y0 + V_Plateau − 2 V_Y0,Plateau) |
| Half-time (association) / half-life (decay) | ln 2 / K | ln 2 / K | ln 2 / (CI of K) |
| Tau (time constant) | 1 / K | 1 / K | 1 / (CI of K) |

Half-time, half-life and tau are reported only for K > 0. When the lower CI limit of K
is ≤ 0, the upper limit of their CI is ∞.

### Two-phase exponential association

```
Y = Y0 + (Plateau − Y0) · (      FracFast  · (1 − exp(−KFast · X))
                            + (1 − FracFast) · (1 − exp(−KSlow · X)) )
```

### Two-phase exponential decay

```
Y = Plateau + (Y0 − Plateau) · (      FracFast  · exp(−KFast · X)
                                 + (1 − FracFast) · exp(−KSlow · X) )
```

One family of curves again, as for one phase.

| Parameter | Meaning |
| --- | --- |
| Y0, Plateau | As for one phase |
| FracFast | The fraction of the span in the fast phase (GraphPad Prism's PercentFast is 100 times it) |
| KFast, KSlow | Rate constants of the two phases, in 1 / (X units) |

**Reported form.** KFast ≥ KSlow: otherwise the phases are swapped and FracFast becomes
1 − FracFast (needs FracFast, KFast and KSlow free). The parameters are unbounded; a
FracFast below 0 or above 1 is a curve whose phases go in opposite directions, and Curvis
warns about it. Data of one phase do not determine the second: no fit.

**Derived.** The span as for one phase; the half-time (association) or half-life (decay)
and tau of each phase from its K, as for one phase.

### Michaelis-Menten

```
Y = Vmax · X / (Km + X)
```

| Parameter | Meaning |
| --- | --- |
| Vmax | Maximum velocity (Y units) |
| Km | Michaelis constant: the substrate concentration at half of Vmax (X units) |

X is the substrate concentration and Y the initial velocity. Both parameters are
unbounded.

### Substrate inhibition

```
Y = Vmax · X / (Km + X · (1 + X / Ki))
```

| Parameter | Meaning |
| --- | --- |
| Vmax | The velocity the enzyme would reach without the inhibition (Y units); the curve stays below it |
| Km | Michaelis constant (X units) |
| Ki | Dissociation constant of the second, inhibiting substrate molecule (X units); the smaller, the stronger the inhibition |

**Limit.** When Ki is free, a fit is accepted only with 0 < Ki ≤ 1000 times the largest X
fitted (after the X range and missing values). An infinite Ki is Michaelis-Menten, and past
it Ki is negative; at the limit the inhibition changes the velocity by less than 0.1%
anywhere in the data. A start that ends outside is passed over; when every start does, there
is no fit and Curvis says that the data show no substrate inhibition.

**Warning** (symmetric intervals; for profile intervals see above). About half of all data without inhibition still get a fit, with a large Ki.
When the lower limit of Ki's CI is 0 or below, Curvis warns that the data do not show
substrate inhibition and suggests Michaelis-Menten. This is a test of 1 / Ki = 0: by the
delta method Ki − t · SE(Ki) ≤ 0 exactly when 1 / Ki is within t · SE(1 / Ki) of 0. In
simulated Michaelis-Menten data (11 concentrations in duplicate, noise 5%) 48% got a fit,
and 96% of those were warned about. The extra-sum-of-squares F test against
Michaelis-Menten gave the same verdict on 98% of them, and warned about 94%. With
Ki = 1000, three times the highest concentration, 0.7% of fits were warned about.

### Allosteric sigmoidal

```
Y = Vmax · X^HillSlope / (Khalf^HillSlope + X^HillSlope)
```

| Parameter | Meaning |
| --- | --- |
| Vmax | Maximum velocity (Y units) |
| Khalf | Substrate concentration at half of Vmax (X units); positive |
| HillSlope | 1 is Michaelis-Menten; above 1 positive cooperativity (a sigmoidal curve), below 1 negative |

The parameter is called HillSlope and not h, because h is a constant (Planck's) in Curvis
formulas. A point with X < 0 is left out, since a power of a negative number has no value; at
X = 0 the curve is 0 (HillSlope > 0). The fit uses |Khalf|, which is the same curve, and
reports it positive, as for the Gaussian's SD. This is the 4PL on log10(X) with Bottom = 0
and Khalf = EC50.

### Gompertz growth

```
Y = YM · (Y0 / YM)^exp(−K · X)
```

| Parameter | Meaning |
| --- | --- |
| Y0 | Size at X = 0 |
| YM | The largest size: Y as X → ∞ (for K > 0) |
| K | How fast growth slows down, in 1 / (X units). Unbounded; Curvis warns about K < 0 |

GraphPad Prism's *Gompertz growth*. Growth is fastest where Y = YM / e. Y0 and YM have the
same sign (sizes are positive): the fit uses |Y0 / YM| and reports Y0 with the sign of YM.
The equation is for sizes or counts, not for their logarithms: ln(N / N0) starts at 0, which
this curve cannot. `stats::SSgompertz` is the same curve, with Asym = YM,
b2 = −ln(Y0 / YM) and b3 = exp(−K).

## Shape-based

### Gaussian

```
Y = Baseline + Amplitude · exp(−½ · ((X − Center) / SD)²)
```

| Parameter | Meaning |
| --- | --- |
| Baseline | Y far from the peak |
| Amplitude | Height of the peak above the baseline; negative for a dip |
| Center | X of the peak |
| SD | Width of the peak (X units); reported as a positive number, since SD and −SD give the same curve |

**Derived.** FWHM (full width at half maximum) = 2 · sqrt(2 ln 2) · SD ≈ 2.3548 · SD,
with SE = 2 · sqrt(2 ln 2) · SE(SD) and CI ± t · SE.

Fixing Baseline at 0 gives the plain Gaussian, Y = Amplitude · exp(−½ ((X − Center) / SD)²).

## Equations and sketches

*About this analysis* in the Analyze dialog shows each model's equation and a sketch of
its curve (step 3.8).

- **Equations** are stored on the analysis type in the formula language
  (`CurveFit.equation`, e.g. `Y = Top / (1 + 10^((LogEC50 - X)*HillSlope))`) and rendered
  from the parsed formula (`curvis.formula.display`): − for minus, · for times, powers as
  superscripts, `_1` as a subscript. `tests/unit/test_analysis_about.py` compiles every
  equation with the formula compiler and checks that it equals the model's own function
  at perturbed example values, so the equation shown is the one that is fitted. The
  dose-response models add "where X is log10(concentration)".
- **Sketches** are computed, never drawn by hand: the model's own function at the
  example values below, at 100 points over the X range below (well under 5 ms). A fixed
  parameter's value replaces its example value, and its marker is drawn in the accent
  colour with its value ("Top = 100 (fixed)"). For the dose-response models the X range
  runs from 3 below the lowest LogEC50 to 3 above the highest, so a fixed LogEC50 stays
  in view. A marker whose position is not defined (the half-life for K ≤ 0) is left out.
  A model without markers gets the plain curve.

| Model | Example values | X range | Markers |
| --- | --- | --- | --- |
| Linear regression | Slope 1, Intercept 1 | 0 to 10 | dot at X = 0 ("Intercept") |
| Polynomial regression | degree 2: B0 1, B1 −1, B2 0.2; degree 3–6: roots evenly spaced over 1 to 9, scaled so that the largest \|Y\| on 0 to 10 is 10 | 0 to 10 | none |
| Hill 4PL | Bottom 0, Top 100, LogEC50 −7, Hill slope 1 | −10 to −4 | lines at Top and Bottom; line at EC50; "Hill slope: steepness at EC50" beside the curve at EC50 |
| 3PL | Top 100, LogEC50 −7, Hill slope 1 | −10 to −4 | line at Top; line at EC50; Hill slope label |
| Biphasic | Bottom 0, Top 100, Frac 0.4, LogEC50 −8 and −5, Hill slopes 1 | −11 to −2 | lines at Top and Bottom; lines at EC50 1 and EC50 2 |
| Bell-shaped | Plateau 1 0, Dip 100, Plateau 2 10, LogEC50 −8 and −5, Hill slopes 1.5 | −11 to −2 | line at Dip; lines at EC50 1 and EC50 2 |
| Exponential association | Y0 0, Plateau 100, K 0.3 | 0 to 20 | line at Plateau; line at the half-time (ln 2 / K) |
| Exponential decay | Y0 100, Plateau 10, K 0.3 | 0 to 20 | line at Plateau; line at the half-life (ln 2 / K) |
| Michaelis-Menten | Vmax 100, Km 2 | 0 to 20 | line at Vmax; line at Km (up to the curve, at Vmax / 2) |
| Gaussian | Baseline 5, Amplitude 100, Center 0, SD 1 | −4 to 4 | line at Baseline; line at Center; "Amplitude" beside the peak |
| Boltzmann sigmoid | Bottom 0, Top 1, V50 −20, Slope 8 | −80 to 40 | lines at Top and Bottom; line at V50 |
| One-site binding | Bmax 100, Kd 2 | 0 to 20 | line at Bmax; line at Kd (up to the curve, at Bmax / 2) |
| Two-site binding | Bmax 1 40, Kd 1 0.5, Bmax 2 60, Kd 2 20 | 0 to 60 | lines at Kd 1 and Kd 2 |
| Competitive binding | Bottom 10, Top 100, LogIC50 −7 | −10 to −4 | lines at Top and Bottom; line at IC50 |
| Two-phase association | Y0 0, Plateau 100, FracFast 0.5, KFast 1, KSlow 0.1 | 0 to 30 | line at Plateau |
| Two-phase decay | Y0 100, Plateau 10, FracFast 0.5, KFast 1, KSlow 0.1 | 0 to 30 | line at Plateau |
| Substrate inhibition | Vmax 100, Km 2, Ki 20 | 0 to 40 | line at Vmax |
| Allosteric sigmoidal | Vmax 100, Khalf 5, Hill slope 3 | 0 to 20 | line at Vmax; line at Khalf (up to the curve, at Vmax / 2) |
| Gompertz growth | Y0 2, YM 100, K 0.3 | 0 to 20 | line at YM |

The example values are also what the Fix table fills in when *Fix* is ticked.

## Validation

| Model | Fixtures | R script | Other checks |
| --- | --- | --- | --- |
| Biphasic | `tests/validation/fixtures/biphasic/` | `biphasic.R` | — |
| Bell-shaped | `bell_shaped/` | `bell_shaped.R` | — |
| Exponential association | `exp_association/` | `exp_association.R` | `stats::nls` with `SSasymp`; NIST Misra1a, BoxBOD (Y0 fixed at 0: b1 = Plateau, b2 = K) |
| Exponential decay | `exp_decay/` | `exp_decay.R` | `stats::nls` with `SSasymp` |
| Michaelis-Menten | `michaelis_menten/` | `michaelis_menten.R` | `stats::nls` with `SSmicmen`; NIST Misra1d (Vmax = b1, Km = 1 / b2) |
| Gaussian | `gaussian/` | `gaussian.R` | — |
| One-site binding | `one_site_binding/` | `binding.R` | `stats::nls` with `SSmicmen` |
| Two-site binding | `two_site_binding/` | `binding.R` | `stats::nls(algorithm = "plinear")` |
| Competitive binding | `competitive_binding/` | `binding.R` | `plinear`, and the 4PL with its slope fixed at −1 |
| Two-phase association, decay | `two_phase_association/`, `two_phase_decay/` | `two_phase.R` | `plinear`; NIST MGH17 (y = b1 + b2·exp(−b4·x) + b3·exp(−b5·x)) |
| Boltzmann | `boltzmann/` | `boltzmann.R` | `stats::nls` with `SSfpl`; NIST Rat42 (Bottom fixed at 0: Top = b1, V50 = b2 / b3, Slope = 1 / b3) |
| Substrate inhibition | `substrate_inhibition/` | `enzyme_kinetics.R` | `plinear` |
| Allosteric sigmoidal | `allosteric_sigmoidal/` | `enzyme_kinetics.R` | `plinear`, and the 4PL on log10(X) with Bottom fixed at 0 |
| Gompertz growth | `gompertz_growth/` | `gompertz_growth.R` | `stats::nls` with `SSgompertz` |

`plinear` is the Golub-Pereyra algorithm, which searches only the parameters that enter
nonlinearly. For the models of step 9.6 (`validation/r/R/model_cases.R`) the scripts also
check each equation as written here, typed in the formula language, and its derivatives
against the function that is fitted.

The scripts share `validation/r/R/nonlinear.R`. Each fit is started from the true
parameters and from 24 random perturbations of them, so the reference does not depend
on Curvis' automatic initial values; the lowest RSS wins, Gauss-Newton steps finish
it, and the script checks that it is a minimum (the residuals are orthogonal to every
column of J, cosine < 1e-7) and that its SEs equal `nlsLM`'s to 1e-3. Every model has
a low-noise case, ten cases with realistic noise, a case without a minimum (its
parameters run off to infinity, or are not determined), and cases with two points,
ties, missing values with unbalanced replicates, constant data, an X range and, where
it applies, fixed parameters, log10 X and a 0 control.

## Shared parameters and comparing fits

A global fit (`curvis.analysis.fit.global_fit`) stacks every point of every series into
one least-squares problem. The fitted values are each shared parameter once and each
other free parameter once per series; the Jacobian is the model's own, placed in the
columns of each series' values. There is one residual variance, s² = RSS/df with df = all
points − all fitted values, and the covariance s²(JᵀJ)⁻¹ gives every SE and CI. Each
series' results are read from the joint fit: its values, the covariance block of the
values it uses (for its bands and derived values such as the EC50), and its own R² (its
residuals about its own mean). Each start is the fit of every series on its own and the
fit of all points pooled; for a user-defined equation, the initial-value rules of a
shared parameter use all points together. Each start may use 1000 model evaluations.

Comparing fits takes two nested models: the null (the parameter compared shared, or
every free parameter shared for "one curve") and the alternative (the fit as set). Each
is also started from the other's solution, so the alternative is never worse than the
null because of a start.

- F test: F = ((RSS₀ − RSS₁)/(df₀ − df₁)) / (RSS₁/df₁) with its upper-tail P value; F = 0
  and P = 1 when the two RSS agree to 1e-12 (relative). No test when either fit is not
  OK, when df₁ = 0 or when RSS₁ = 0.
- AICc = n·ln(RSS/n) + 2K + 2K(K + 1)/(n − K − 1) with K = fitted values + 1; none when
  n − K − 1 ≤ 0. The probability that the alternative is right is
  1/(1 + exp(−Δ/2)), Δ = AICc₀ − AICc₁.

| Fixtures | R script | Checks |
| --- | --- | --- |
| `tests/validation/fixtures/global_fit/` | `global_fit.R` | 32 cases with `minpack.lm::nlsLM` on the stacked model (4PL, exponential decay, linear, quadratic and user-defined equations; shared parameters, both questions, both methods; a 0 control, identical series, constant data, n = k, a fit that cannot converge). The F test is checked against `stats::anova`, AICc's AIC part against `stats::AIC`, linear fits against `lm`, 4PL fits against `drc::drm` and `drc::compParm` |

## Weighting and fit diagnostics

Weights enter the engine as an unweighted problem in √w·Y and √w·f, so wSS = Σw(Y − f)²,
the covariance is s²(JᵀWJ)⁻¹ with s² = wSS/df, and R² = 1 − wSS/Σw(Y − ȳ_w)²
(`curvis.analysis.fit.weighting`, `curvis.analysis.fit.options`). Fixed weights (1/X,
1/X², 1/SD²) are one fit. 1/Y and 1/Y² come from the fitted curve: an unweighted fit,
then refits with the last curve's weights until no free parameter moves by more than
1e-10·max(|value|, SE), at most 100 rounds; the result is a fixed point of that
iteration (not the minimum of Σ((Y − f)/f)², and not a likelihood fit such as
`nlme::gnls`).

- Runs test: one value per distinct X (the weighted mean residual there); a value whose
  |m|·√w̄ is at most 1e-9 of the RMS weighted residual is on the curve and left out; the
  exact Wald-Wolfowitz distribution gives P(R ≤ observed).
- Replicates test: groups by series and X; SS_rep = Σw(Y − weighted group mean)²,
  df_rep = n − groups; SS_lof = wSS − SS_rep, df_lof = groups − fitted values; F and its
  upper-tail P.
- Normality: the four tests of *Normality tests* on the weighted residuals.

| Fixtures | R script | Checks |
| --- | --- | --- |
| `tests/validation/fixtures/weighted_fit/` | `weighted_fit.R` | 40 cases: every weighting on 4PL, exponential decay, lines, quadratics and a user-defined Hill equation; row means; 1/SD² from replicates and from an Error column; shared parameters with the F test and AICc; points that cannot be weighted, n = 2, constant data and a fit that cannot converge. Fixed weights are checked against `nlsLM(weights = )` and `lm(weights = )`, 1/Y and 1/Y² against repeated `nlsLM(weights = )` fits. Each point's fitted value is checked at the parameter tolerance |
| `tests/validation/fixtures/fit_diagnostics/` | `weighted_fit.R` | One per case, from R's points, weights and fitted values: residuals, weighted residuals, the runs test (checked by enumerating every order), the replicates test (pure error checked with `lm` on the X groups) and the normality tests, all at 1e-8 |

## Interpolating unknowns

With the fit's covariance V, residual variance s² = (w)SS / df and g the gradient of the
curve in the free parameters, an unknown with mean Y of m readings has

- X: the solution of f(X) = Y between the lowest and the highest standard (on X′ for the
  4PL, 3PL, 5PL, biphasic and bell-shaped curves; a 0 control does not extend the range);
- 95% CI: the X around it with |f(X) − Y| ≤ t(0.975, ν) · sqrt(a + g V gᵀ),
  a = s² · n / (m · w(X)).

n = 1 when replicates are fitted. With row means s² is the variance of a mean of n readings,
n the harmonic mean of the readings per fitted row. ν is the df of the fit, except for 1/SD²
with the SD of the unknown's own replicates: ν = (a + c)² / (a² / (m − 1) + c² / df),
c = g V gᵀ (Welch-Satterthwaite).

Simulated coverage of the 95% CI, 4PL with ten standards in triplicate:

| Readings of the unknown | 1 | 2 | 3 | 4 |
| --- | --- | --- | --- | --- |
| Row means | 95% | 94% | 95% | 94% |
| 1/SD², own SD | no interval | 88% | 91% | 92% |

The search window is the range and one width of it on each side. The solutions are the sign
changes of f(X) − Y on a grid of the window, refined, and the grid points where it is
exactly 0, each counted once; cells where f has no value are passed over. SPEC.md has the
rules for values outside the range, several solutions, negative X and missing limits.

| Fixtures | R script | Checks |
| --- | --- | --- |
| `tests/validation/fixtures/five_pl/` | `five_pl.R` | 25 cases with `minpack.lm::nlsLM`, among them S running to its upper limit and data with Top below Bottom; all 20 fits found again by `drc::drm` with `LL.5` and refined in drc's own parameters; S fixed at 1 gives the 4PL |
| `tests/validation/fixtures/interpolation/` | `interpolation.R` | 47 cases with `stats::uniroot`: linear, quadratic, cubic, 4PL, 5PL, exponential decay, Gaussian and a user-defined curve; checked against the inverted equation, `polyroot`, Fieller's quadratic and `drc::ED(type = "absolute")` |

## User-defined equations

A user-defined fit (`curvis.analysis.fit.user`) fits an equation typed in the formula
language. The equation is parsed (`curvis.formula.equation`), never run as Python; X is
read as a column and the parameters as constants of the compiled formula. The Jacobian is
the equation's own derivative, built from the parsed formula (`derivative`), with
`d|u| = sign(u)·du` and `d IF(c, a, b) = IF(c, da, db)`. The fit starts once, from the
initial values, with the same engine as the built-in fits (Levenberg-Marquardt, then
Gauss-Newton steps, bounds, fixed parameters, SEs, CIs and the fit status).

| Fixtures | R script | Checks |
| --- | --- | --- |
| `tests/validation/fixtures/user_fit/` | `user_defined_fit.R` | 20 equations with `minpack.lm::nlsLM` (functions, IF, constants, limits, fixed parameters, every initial-value rule, n = 2, ties, missing values, constant data, a fit that cannot converge, a limit reached); all 26 NIST StRD nonlinear datasets typed as equations, from both certified starts |

The R script reads the equation as it is typed in Curvis, translates it to R, and checks
that a fit from the user's initial values alone reaches the best minimum found from many
starts, so a fixture shows what one correct fit gives. `tests/validation/
test_user_fit_builtin.py` types every built-in model as an equation and fits each
built-in fixture with it: the results equal the built-in ones, the fits with a 0 control
included. Inside an equation a value may be infinite on the way to Y and takes its limit
(LOG10(0) = −∞, 10^∞ = ∞, a number over ∞ is 0; forms without one limit, such as
∞ − ∞, 0 · ∞ and division by 0, are empty), so X′ = −∞, or `LOG10(X)` at a 0 control
typed in the equation, gives the curve's plateau as in the built-in models.
