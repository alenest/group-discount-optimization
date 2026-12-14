"""Проверка жадных алгоритмов на размерах, недоступных полному перебору.

Полный перебор при Q=10 практически останавливается уже на n=30, поэтому
вопрос о применимости метода на больших n решается отдельно: те же правила
генерации, но без эталона оптимальности. Сравниваются время работы,
допустимость и полезность найденных наборов.
"""

from __future__ import annotations

import argparse
import csv
from pathlib import Path
from statistics import mean

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from .algorithms import (
    solve_greedy_group_aware,
    solve_greedy_no_groups,
    solve_greedy_ratio,
)
from .generator import make_instance
from .instance import Instance

FIELDNAMES = [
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

DEFAULT_SIZES = (150, 300, 500, 1000, 2000)
INSTANCES_PER_SIZE = 3
BASE_SEED = 30_000


def _group_counts(instance: Instance, selected_ids: tuple[int, ...]) -> str:
    selected = set(selected_ids)
    grouped = {item_id for group in instance.groups for item_id in group.item_ids}
    parts = [f"{group.group_id}={sum(item_id in selected for item_id in group.item_ids)}" for group in instance.groups]
    parts.append(f"outside={sum(item_id not in grouped for item_id in selected)}")
    return ";".join(parts)


def _row(instance: Instance, method: str, selected_ids, utility, weight, feasible, elapsed, evaluated, active) -> dict[str, object]:
    return {
        "n": instance.n,
        "instance": instance.instance_id or "",
        "method": method,
        "utility": f"{utility:.6f}",
        "weight": f"{weight:.6f}",
        "capacity": f"{instance.capacity:.6f}",
        "group_count": instance.group_count,
        "selected_count": len(selected_ids),
        "feasible": str(feasible),
        "active_groups": active,
        "group_counts": _group_counts(instance, selected_ids),
        "elapsed_seconds": f"{elapsed:.6f}",
        "evaluated_candidates": evaluated,
        "optimum_utility": "",
        "gap_percent": "",
        "is_optimal": "",
    }


def run_scalability(
    output_dir: str | Path = "reports/scalability",
    sizes: tuple[int, ...] = DEFAULT_SIZES,
    instances_per_size: int = INSTANCES_PER_SIZE,
) -> Path:
    output_path = Path(output_dir)
    output_path.mkdir(parents=True, exist_ok=True)
    rows: list[dict[str, object]] = []

    for size_index, n in enumerate(sizes):
        for instance_index in range(1, instances_per_size + 1):
            seed = BASE_SEED + size_index * 100 + instance_index
            instance = make_instance(n, 10, 2, seed)
            instance = Instance(
                items=instance.items,
                groups=instance.groups,
                target_item_count=instance.target_item_count,
                capacity=instance.capacity,
                seed=instance.seed,
                instance_id=f"instance_{instance_index:03d}",
            )
            for solver in (solve_greedy_group_aware, solve_greedy_ratio, solve_greedy_no_groups):
                result = solver(instance)
                rows.append(
                    _row(
                        instance,
                        result.method,
                        result.selected_item_ids,
                        result.total_utility,
                        result.total_weight,
                        result.feasible,
                        result.elapsed_seconds,
                        result.evaluated_candidates,
                        ";".join(str(group_id) for group_id in getattr(result, "active_group_ids", ())),
                    )
                )
            print(f"Готово: n={n}, экземпляр {instance_index}")

    results_path = output_path / "results.csv"
    with results_path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=FIELDNAMES)
        writer.writeheader()
        writer.writerows(rows)
    _write_summary(rows, output_path / "summary.csv")
    _plot(rows, output_path)
    print(f"Результаты: {results_path.resolve()}")
    return results_path


def _write_summary(rows: list[dict[str, object]], path: Path) -> None:
    grouped: dict[tuple[int, str], list[dict[str, object]]] = {}
    for row in rows:
        grouped.setdefault((int(row["n"]), str(row["method"])), []).append(row)

    summary: list[dict[str, object]] = []
    for n in sorted({int(row["n"]) for row in rows}):
        item: dict[str, object] = {"n": n}
        for method in ("greedy_group_aware", "greedy_ratio", "greedy_no_groups"):
            group = grouped.get((n, method), [])
            if not group:
                continue
            item[f"{method}_time_mean_sec"] = f"{mean(float(row['elapsed_seconds']) for row in group):.6f}"
            item[f"{method}_time_max_sec"] = f"{max(float(row['elapsed_seconds']) for row in group):.6f}"
            item[f"{method}_utility_mean"] = f"{mean(float(row['utility']) for row in group):.4f}"
            item[f"{method}_feasible_share"] = f"{sum(row['feasible'] == 'True' for row in group) / len(group):.4f}"
        summary.append(item)

    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(summary[0].keys()))
        writer.writeheader()
        writer.writerows(summary)


def _points(rows: list[dict[str, object]], method: str, key: str) -> tuple[list[int], list[float]]:
    grouped: dict[int, list[float]] = {}
    for row in rows:
        if row["method"] != method:
            continue
        if key == "feasible":
            value = 100.0 if row["feasible"] == "True" else 0.0
        else:
            value = float(row[key])
        grouped.setdefault(int(row["n"]), []).append(value)
    x = sorted(grouped)
    return x, [mean(grouped[n]) for n in x]


def _plot(rows: list[dict[str, object]], output_dir: Path) -> None:
    styles = {
        "greedy_group_aware": ("Жадный с учётом групп", "#c55a11", "s"),
        "greedy_ratio": ("Жадный по отношению u/w", "#548235", "^"),
        "greedy_no_groups": ("Жадный без групп", "#7f7f7f", "x"),
    }
    fig, ax = plt.subplots(figsize=(8.5, 4.8))
    for method, (label, color, marker) in styles.items():
        x, y = _points(rows, method, "elapsed_seconds")
        ax.plot(x, y, marker=marker, linewidth=2, color=color, label=label)
    ax.set_xscale("log")
    ax.set_yscale("log")
    ax.set_title("Время работы жадных методов (среднее по трём экземплярам)")
    ax.set_xlabel("Число предметов n (логарифмическая шкала)")
    ax.set_ylabel("Время, секунды (логарифмическая шкала)")
    ax.grid(True, which="both", alpha=0.3)
    ax.legend()
    fig.tight_layout()
    fig.savefig(output_dir / "scalability_time.png", dpi=160)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(8.5, 4.8))
    for method, (label, color, marker) in styles.items():
        x, y = _points(rows, method, "utility")
        ax.plot(x, y, marker=marker, linewidth=2, color=color, label=label)
    ax.set_xscale("log")
    ax.set_xlabel("Число предметов n")
    ax.set_ylabel("Полезность набора")
    ax.grid(True, alpha=0.3)
    ax.legend()
    fig.tight_layout()
    fig.savefig(output_dir / "scalability_utility.png", dpi=160)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(8.5, 4.0))
    for method, (label, color, marker) in styles.items():
        x, y = _points(rows, method, "feasible")
        ax.plot(x, y, marker=marker, linewidth=2, color=color, label=label)
    ax.set_xscale("log")
    ax.set_xlabel("Число предметов n")
    ax.set_ylabel("Допустимые решения, %")
    ax.set_ylim(-5, 105)
    ax.grid(True, alpha=0.3)
    ax.legend()
    fig.tight_layout()
    fig.savefig(output_dir / "scalability_feasibility.png", dpi=160)
    plt.close(fig)


def main() -> None:
    parser = argparse.ArgumentParser(description="Жадные алгоритмы на больших n.")
    parser.add_argument("--output", default="reports/scalability", help="Каталог для результатов.")
    parser.add_argument("--sizes", nargs="+", type=int, default=list(DEFAULT_SIZES))
    parser.add_argument("--instances-per-size", type=int, default=INSTANCES_PER_SIZE)
    args = parser.parse_args()
    run_scalability(args.output, tuple(args.sizes), args.instances_per_size)


if __name__ == "__main__":
    main()
