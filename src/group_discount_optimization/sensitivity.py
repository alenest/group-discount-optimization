"""Эксперименты с поочерёдным изменением параметров задачи.

Серии опытов отвечают на вопрос, как качество жадных алгоритмов зависит от
порога группы, скидки, бонуса и числа выбираемых предметов. В каждой точке
диапазона используется несколько независимых экземпляров, поэтому на графиках
показываются средние значения, а не единичный случай.
"""

from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass
from pathlib import Path
from statistics import mean

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import Patch  # noqa: E402

from .algorithms import (
    solve_exhaustive,
    solve_greedy_group_aware,
    solve_greedy_ratio,
)
from .generator import make_instance
from .instance import Instance

FIELDNAMES = [
    "series",
    "parameter",
    "parameter_value",
    "n",
    "instance",
    "method",
    "utility",
    "weight",
    "capacity",
    "group_count",
    "selected_count",
    "feasible",
    "active_groups",
    "group_counts",
    "elapsed_seconds",
    "evaluated_candidates",
    "optimum_utility",
    "gap_percent",
    "is_optimal",
]


@dataclass(frozen=True, slots=True)
class Scenario:
    """Одна точка серии: значение параметра и правила генерации экземпляров."""

    series: str
    parameter: str
    value: float
    q: int = 10
    thresholds: tuple[int, ...] = (4, 4)
    discount_range: tuple[int, int] = (35, 35)
    bonus_range: tuple[int, int] = (25, 25)


SCENARIOS = [
    *(Scenario("Порог группы", "t", value, thresholds=(value, value)) for value in (3, 4, 5, 6)),
    *(
        Scenario(
            "Скидка на вес",
            "d",
            value,
            discount_range=(value, value),
        )
        for value in (0, 10, 20, 30, 40, 50)
    ),
    *(
        Scenario(
            "Бонус полезности",
            "b",
            value,
            bonus_range=(value, value),
        )
        for value in (0, 10, 20, 30, 40, 50)
    ),
    *(Scenario("Число предметов Q", "Q", value, q=value) for value in (5, 6, 7, 8, 9, 10, 11, 12)),
]

INSTANCES_PER_POINT = 5
N_ITEMS = 18
BASE_SEED = 20_000


def _group_counts(instance: Instance, selected_ids: tuple[int, ...]) -> str:
    selected = set(selected_ids)
    grouped = {item_id for group in instance.groups for item_id in group.item_ids}
    parts = [f"{group.group_id}={sum(item_id in selected for item_id in group.item_ids)}" for group in instance.groups]
    parts.append(f"outside={sum(item_id not in grouped for item_id in selected)}")
    return ";".join(parts)


def _row(
    scenario: Scenario,
    instance: Instance,
    method: str,
    selected_ids: tuple[int, ...],
    utility: float,
    weight: float,
    feasible: bool,
    elapsed_seconds: float,
    evaluated_candidates: int,
    optimum_utility: float | None,
    active_groups: str,
) -> dict[str, object]:
    gap = ""
    is_optimal = ""
    if optimum_utility and feasible:
        gap_value = (optimum_utility - utility) / optimum_utility * 100.0
        gap = f"{gap_value:.6f}"
        is_optimal = str(abs(gap_value) <= 1e-9)
    return {
        "series": scenario.series,
        "parameter": scenario.parameter,
        "parameter_value": f"{scenario.value:g}",
        "n": instance.n,
        "instance": instance.instance_id or "",
        "method": method,
        "utility": f"{utility:.6f}",
        "weight": f"{weight:.6f}",
        "capacity": f"{instance.capacity:.6f}",
        "group_count": instance.group_count,
        "selected_count": len(selected_ids),
        "feasible": str(feasible),
        "active_groups": active_groups,
        "group_counts": _group_counts(instance, selected_ids),
        "elapsed_seconds": f"{elapsed_seconds:.6f}",
        "evaluated_candidates": evaluated_candidates,
        "optimum_utility": "" if optimum_utility is None else f"{optimum_utility:.6f}",
        "gap_percent": gap,
        "is_optimal": is_optimal,
    }


def run_sensitivity(output_dir: str | Path = "reports/sensitivity") -> Path:
    """Прогнать все серии и сохранить результаты в один CSV."""
    output_path = Path(output_dir)
    output_path.mkdir(parents=True, exist_ok=True)
    rows: list[dict[str, object]] = []

    for scenario_index, scenario in enumerate(SCENARIOS):
        for instance_index in range(1, INSTANCES_PER_POINT + 1):
            seed = BASE_SEED + scenario_index * 100 + instance_index
            instance = make_instance(
                N_ITEMS,
                scenario.q,
                2,
                seed,
                thresholds=list(scenario.thresholds),
                discount_range=scenario.discount_range,
                bonus_range=scenario.bonus_range,
            )
            instance = Instance(
                items=instance.items,
                groups=instance.groups,
                target_item_count=instance.target_item_count,
                capacity=instance.capacity,
                seed=instance.seed,
                instance_id=f"instance_{instance_index:03d}",
            )
            exhaustive = solve_exhaustive(instance)
            optimum = exhaustive.total_utility
            rows.append(
                _row(
                    scenario,
                    instance,
                    exhaustive.method,
                    exhaustive.selected_item_ids,
                    exhaustive.total_utility,
                    exhaustive.total_weight,
                    exhaustive.feasible,
                    exhaustive.elapsed_seconds,
                    exhaustive.evaluated_candidates,
                    optimum,
                    ";".join(str(group_id) for group_id in exhaustive.active_group_ids),
                )
            )
            for solver in (solve_greedy_group_aware, solve_greedy_ratio):
                result = solver(instance)
                rows.append(
                    _row(
                        scenario,
                        instance,
                        result.method,
                        result.selected_item_ids,
                        result.total_utility,
                        result.total_weight,
                        result.feasible,
                        result.elapsed_seconds,
                        result.evaluated_candidates,
                        optimum,
                        ";".join(str(group_id) for group_id in result.active_group_ids),
                    )
                )
        print(f"Готово: {scenario.series} = {scenario.value:g}")

    results_path = output_path / "results.csv"
    with results_path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=FIELDNAMES)
        writer.writeheader()
        writer.writerows(rows)
    _write_summary(rows, output_path / "summary.csv")
    _plot_series(rows, output_path)
    print(f"Результаты: {results_path.resolve()}")
    return results_path


def _write_summary(rows: list[dict[str, object]], path: Path) -> None:
    grouped: dict[tuple[str, str, float], list[dict[str, object]]] = {}
    for row in rows:
        key = (str(row["series"]), str(row["parameter"]), float(row["parameter_value"]))
        grouped.setdefault(key, []).append(row)

    summary: list[dict[str, object]] = []
    for (series, parameter, value), group in sorted(grouped.items()):
        aware = [row for row in group if row["method"] == "greedy_group_aware"]
        ratio = [row for row in group if row["method"] == "greedy_ratio"]
        aware_gaps = [float(row["gap_percent"]) for row in aware if row["gap_percent"] != ""]
        ratio_gaps = [float(row["gap_percent"]) for row in ratio if row["gap_percent"] != ""]
        summary.append(
            {
                "series": series,
                "parameter": parameter,
                "parameter_value": f"{value:g}",
                "instances": len(aware),
                "aware_gap_mean_percent": f"{mean(aware_gaps):.4f}" if aware_gaps else "",
                "aware_gap_max_percent": f"{max(aware_gaps):.4f}" if aware_gaps else "",
                "aware_feasible_share": f"{sum(row['feasible'] == 'True' for row in aware) / len(aware):.4f}",
                "ratio_gap_mean_percent": f"{mean(ratio_gaps):.4f}" if ratio_gaps else "",
                "ratio_gap_max_percent": f"{max(ratio_gaps):.4f}" if ratio_gaps else "",
                "ratio_feasible_share": f"{sum(row['feasible'] == 'True' for row in ratio) / len(ratio):.4f}",
            }
        )

    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(summary[0].keys()))
        writer.writeheader()
        writer.writerows(summary)


def _series_points(rows: list[dict[str, object]]) -> dict[str, list[dict[str, float]]]:
    series: dict[str, dict[float, dict[str, list[float]]]] = {}
    for row in rows:
        name = str(row["series"])
        value = float(row["parameter_value"])
        method = str(row["method"])
        if method not in ("greedy_group_aware", "greedy_ratio"):
            continue
        point = series.setdefault(name, {}).setdefault(value, {})
        point.setdefault(method, {"gap": [], "feasible": [], "utility": []})
        point[method]["feasible"].append(1.0 if row["feasible"] == "True" else 0.0)
        point[method]["utility"].append(float(row["utility"]))
        if row["gap_percent"] != "":
            point[method]["gap"].append(float(row["gap_percent"]))

    result: dict[str, list[dict[str, float]]] = {}
    for name, points in series.items():
        ordered: list[dict[str, float]] = []
        for value in sorted(points):
            item: dict[str, float] = {"value": value}
            for method in ("greedy_group_aware", "greedy_ratio"):
                data = points[value].get(method)
                if not data:
                    continue
                item[f"{method}_gap"] = mean(data["gap"]) if data["gap"] else 0.0
                item[f"{method}_gap_min"] = min(data["gap"]) if data["gap"] else 0.0
                item[f"{method}_gap_max"] = max(data["gap"]) if data["gap"] else 0.0
                item[f"{method}_gap_count"] = float(len(data["gap"]))
                item[f"{method}_feasible"] = mean(data["feasible"]) * 100.0
                item[f"{method}_utility"] = mean(data["utility"])
            ordered.append(item)
        result[name] = ordered
    return result


def _plot_series(rows: list[dict[str, object]], output_dir: Path) -> None:
    names = {
        "Порог группы": ("sensitivity_threshold.png", "Порог группы t"),
        "Скидка на вес": ("sensitivity_discount.png", "Скидка на вес d, %"),
        "Бонус полезности": ("sensitivity_bonus.png", "Бонус к полезности b, %"),
        "Число предметов Q": ("sensitivity_q.png", "Число выбираемых предметов Q"),
    }
    colors = {"greedy_group_aware": "#c55a11", "greedy_ratio": "#548235"}
    labels = {
        "greedy_group_aware": "Жадный с учётом групп",
        "greedy_ratio": "Жадный по отношению u/w",
    }
    for name, points in _series_points(rows).items():
        filename, xlabel = names[name]
        x = [point["value"] for point in points]
        fig, (left, right) = plt.subplots(1, 2, figsize=(10, 4.4))
        for method in ("greedy_group_aware", "greedy_ratio"):
            left.fill_between(
                x,
                [point[f"{method}_gap_min"] for point in points],
                [point[f"{method}_gap_max"] for point in points],
                color=colors[method],
                alpha=0.12,
                linewidth=0,
            )
        for method in ("greedy_group_aware", "greedy_ratio"):
            left.plot(
                x,
                [point[f"{method}_gap"] for point in points],
                marker="s" if method == "greedy_group_aware" else "^",
                linewidth=2,
                color=colors[method],
                label=labels[method],
            )
            right.plot(
                x,
                [point[f"{method}_feasible"] for point in points],
                marker="s" if method == "greedy_group_aware" else "^",
                linewidth=2,
                color=colors[method],
                label=labels[method],
            )
        if name == "Порог группы":
            value, max_gap = max(
                ((point["value"], point["greedy_group_aware_gap_max"]) for point in points),
                key=lambda entry: entry[1],
            )
            left.annotate(
                f"макс. {max_gap:.2f} %".replace(".", ","),
                xy=(value, max_gap),
                xytext=(12, -4),
                textcoords="offset points",
                ha="left",
                va="center",
                fontsize=9,
                color=colors["greedy_group_aware"],
            )
        top = max(
            max(point[f"{method}_gap_max"] for point in points)
            for method in ("greedy_group_aware", "greedy_ratio")
        )
        left.set_ylim(0, top * 1.18 if top > 0 else 1)
        left.set_title("Среднее отклонение (области — min–max)")
        left.set_xlabel(xlabel)
        left.set_ylabel("Среднее отклонение, %")
        left.grid(True, alpha=0.3)
        handles, legend_labels = left.get_legend_handles_labels()
        handles.append(Patch(facecolor="#777777", edgecolor="none", alpha=0.25, label="Диапазон min–max"))
        left.legend(handles=handles)
        right.set_title("Доля допустимых решений")
        right.set_xlabel(xlabel)
        right.set_ylabel("Допустимые решения, %")
        right.set_ylim(-5, 105)
        right.grid(True, alpha=0.3)
        right.legend()
        fig.tight_layout()
        fig.savefig(output_dir / filename, dpi=160)
        plt.close(fig)


def main() -> None:
    parser = argparse.ArgumentParser(description="Эксперименты с параметрами задачи.")
    parser.add_argument("--output", default="reports/sensitivity", help="Каталог для результатов.")
    args = parser.parse_args()
    run_sensitivity(args.output)


if __name__ == "__main__":
    main()
