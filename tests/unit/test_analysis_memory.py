"""Intervals used again after an edit (curvis.analysis.memory): the results are those of a
run without memory, and only what changed is computed."""

import dataclasses
from typing import Any

import numpy as np
import pytest

from curvis.analysis import base
from curvis.analysis.base import AnalysisInputs, SeriesData
from curvis.analysis.fit import profile
from curvis.analysis.fit.kinetics import EXP_DECAY
from curvis.analysis.fit.user import UserEquation, equation_to_text
from curvis.analysis.fit.user_analysis import UserFitParams
from curvis.analysis.memory import ROUNDS, Memory, key_of, run_with_memory
from curvis.analysis.result import Result
from curvis.compute.jobs import CancelFlag, Cancelled, set_current_flag

X = np.repeat([0.0, 1, 2, 4, 7, 11], 2)


@pytest.fixture
def computed(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """The number of fits profiled in each call."""
    calls: list[int] = []
    original = profile._computed

    def counted(*args: Any) -> Any:
        calls.append(len(args[-1]))
        return original(*args)

    monkeypatch.setattr(profile, "_computed", counted)
    return calls


def decay(count: int = 3) -> AnalysisInputs:
    rng = np.random.default_rng(4)
    series = []
    for i in range(count):
        y = EXP_DECAY.model.f(X, np.array([100, 10, 0.2 + 0.1 * i])) + rng.normal(0, 4, len(X))
        series.append(SeriesData(f"s{i}", f"S{i}", (y,)))
    return AnalysisInputs("T", len(X), tuple(series), X, "X")


def edited(data: AnalysisInputs, at: int, by: float = 3.0) -> AnalysisInputs:
    y = data.series[at].columns[0].copy()
    y[2] += by
    series = list(data.series)
    series[at] = dataclasses.replace(series[at], columns=(y,))
    return dataclasses.replace(data, series=tuple(series))


def run(memory: Memory, data: AnalysisInputs, type_id: str = "exp_decay", params: Any = None,
        **options: Any) -> tuple[Result, Memory]:  # fmt: skip
    kind = base.get(type_id)
    if params is None:
        params = dataclasses.replace(kind.default_params(), **options)
    done = run_with_memory(kind.run, (data, params), memory)
    return done.result, memory.followed_by(done.used)


def cells(result: Result) -> list[Any]:
    return [row for t in result.tables for row in t.rows]


def same(a: Result, b: Result) -> None:
    for left, right in zip(cells(a), cells(b), strict=True):
        assert left == pytest.approx(right, rel=1e-6, nan_ok=True)
    assert a.warnings == b.warnings and a.notes == b.notes


@pytest.mark.parametrize("weighting", ["none", "1/y2"])
def test_only_the_edited_series_is_computed_again(computed: list[int], weighting: str) -> None:
    data = decay()
    _, memory = run(Memory(), data, weighting=weighting)
    changed = edited(data, 1)
    result, memory = run(memory, changed, weighting=weighting)
    assert computed == [3, 1]
    same(result, run(Memory(), changed, weighting=weighting)[0])
    computed.clear()
    result, _ = run(memory, data, weighting=weighting)  # the edit undone
    assert computed == []
    same(result, run(Memory(), data, weighting=weighting)[0])


def test_options_that_do_not_change_the_fit_compute_no_interval(computed: list[int]) -> None:
    _, memory = run(Memory(), decay())
    run(memory, decay(), runs_test=True)
    assert computed == [3]


@pytest.mark.parametrize(
    "options", [{"weighting": "1/y2"}, {"fixed": "plateau=5"}, {"x_range": "0 to 7"}]
)
def test_options_that_change_the_fit_compute_every_interval(
    computed: list[int], options: dict[str, Any]
) -> None:
    _, memory = run(Memory(), decay())
    run(memory, decay(), **options)
    assert computed == [3, 3]


def test_a_shared_parameter_is_computed_again_with_every_series(computed: list[int]) -> None:
    data = decay()
    _, memory = run(Memory(), data, shared="plateau")
    _, memory = run(memory, data, shared="plateau")
    assert computed == [1]  # one fit of all series
    result, _ = run(memory, edited(data, 0), shared="plateau")
    assert computed == [1, 1]
    same(result, run(Memory(), edited(data, 0), shared="plateau")[0])


def test_a_constant_of_an_equation_is_part_of_the_key(computed: list[int]) -> None:
    text = equation_to_text(UserEquation("E", "Y = A*exp(-K*X) + Floor", ()))
    params = UserFitParams(equation=text)
    data = dataclasses.replace(decay(), constants={"Floor": 10.0})
    _, memory = run(Memory(), data, "user_fit", params)
    run(memory, data, "user_fit", params)
    assert len(computed) == 1
    run(memory, dataclasses.replace(data, constants={"Floor": 0.0}), "user_fit", params)
    assert len(computed) == 2


def test_every_model_has_its_own_identity() -> None:
    from curvis.analysis.fit.analyses import NonlinearCurve

    kinds = [k for k in base.types() if isinstance(k, NonlinearCurve)]
    models = {type(k.spec().model) for k in kinds}
    assert len({k.spec().model.identity() for k in kinds}) == len(models) > 10


def test_the_memory_keeps_a_few_rounds() -> None:
    memory = Memory()
    for i in range(10):
        memory = memory.followed_by({bytes([i]): i, bytes([100 + i]): i})
    assert len(memory.known) == 2 * ROUNDS
    assert set(memory.known.values()) == {9, 8, 7}


def test_keys_depend_on_values_not_on_objects() -> None:
    a = np.array([1.0, 2.0, 3.0, 4.0])
    assert key_of("x", (1, None), a) == key_of(
        "x", [1, None], np.array([1.0, 9, 2, 9, 3, 9, 4])[::2]
    )
    keys = [("ab", "c"), ("a", "bc"), (1,), (1.0,), (True,), (a,), (a.reshape(2, 2),), ((1,), 2),
            (1, (2,))]  # fmt: skip
    assert len({key_of(*k) for k in keys}) == len(keys)
    with pytest.raises(TypeError):
        key_of(object())


def test_a_superseded_job_stops() -> None:
    flag = CancelFlag()
    flag.set()
    set_current_flag(flag)
    try:
        with pytest.raises(Cancelled):
            run(Memory(), decay())
    finally:
        set_current_flag(None)
