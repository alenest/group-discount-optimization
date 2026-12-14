"""Формулы отчёта в формате OMML.

Модуль собирает математические выражения как XML Office Math, чтобы в DOCX
и PDF они выглядели как обычные формулы редактора, а не как строка с
подчёркиваниями. Каждая формула вызывается по имени из content.py.
"""

from __future__ import annotations

M_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"


def _r(text: str, upright: bool = False) -> str:
    """Математический прогон; upright — обычный текст для слов и индексов."""
    props = "<m:rPr><m:nor/></m:rPr>" if upright else ""
    return f'<m:r>{props}<m:t xml:space="preserve">{text}</m:t></m:r>'


def _sub(base: str, sub: str) -> str:
    return f"<m:sSub><m:e>{base}</m:e><m:sub>{sub}</m:sub></m:sSub>"


def _sup(base: str, sup: str) -> str:
    return f"<m:sSup><m:e>{base}</m:e><m:sup>{sup}</m:sup></m:sSup>"


def _frac(num: str, den: str) -> str:
    return f"<m:f><m:num>{num}</m:num><m:den>{den}</m:den></m:f>"


def _nary(chr_: str, lo: str, hi: str, body: str) -> str:
    """Сумма с нижним и, если задан, верхним пределом."""
    props = f'<m:chr m:val="{chr_}"/><m:limLoc m:val="undOvr"/>'
    if not hi:
        props += '<m:supHide m:val="1"/>'
    return (
        f"<m:nary><m:naryPr>{props}</m:naryPr>"
        f"<m:sub>{lo}</m:sub><m:sup>{hi}</m:sup><m:e>{body}</m:e></m:nary>"
    )


def _delim(inner: str, begin: str = "(", end: str = ")") -> str:
    return (
        f'<m:d><m:dPr><m:begChr m:val="{begin}"/><m:endChr m:val="{end}"/></m:dPr>'
        f"<m:e>{inner}</m:e></m:d>"
    )


def _eqarr(rows: list[str]) -> str:
    """Несколько строк формулы, выровненных по левому краю."""
    body = "".join(f"<m:e>{row}</m:e>" for row in rows)
    return f"<m:eqArr>{body}</m:eqArr>"


def _x(letter: str, index: str = "i") -> str:
    return _sub(_r(letter), _r(index))


def _sum_items(letter: str) -> str:
    """Сумма произведений вида w_i x_i по группе G_k."""
    return _nary(
        "∑",
        _r("i∈") + _sub(_r("G"), _r("k")),
        "",
        _sub(_r(letter), _r("i")) + _x("x"),
    )


def _outside_sum(letter: str) -> str:
    return _nary("∑", _r("i∉G"), "", _sub(_r(letter), _r("i")) + _x("x"))


def _group_weight() -> str:
    factor = _delim(
        _r("1 − ")
        + _frac(_sub(_r("d"), _r("k")) + _sub(_r("y"), _r("k")), _r("100"))
    )
    return _nary("∑", _r("k"), "", factor + _sum_items("w")) + _r(" + ") + _outside_sum("w")


def _group_utility() -> str:
    factor = _delim(
        _r("1 + ")
        + _frac(_sub(_r("b"), _r("k")) + _sub(_r("y"), _r("k")), _r("100"))
    )
    return _nary("∑", _r("k"), "", factor + _sum_items("u")) + _r(" + ") + _outside_sum("u")


_EQUATIONS = {
    "sum": lambda: _nary("∑", _r("i=1"), _r("n"), _x("x")) + _r(" = Q"),
    "activation": lambda: (
        _sub(_r("y"), _r("k"))
        + _r(" = 1")
        + _r(" ⇔ ")
        + _nary("∑", _r("i∈") + _sub(_r("G"), _r("k")), "", _x("x"))
        + _r(" ≥ ")
        + _sub(_r("t"), _r("k"))
    ),
    "activation_linear": lambda: (
        _sub(_r("t"), _r("k"))
        + _sub(_r("y"), _r("k"))
        + _r(" ≤ ")
        + _nary("∑", _r("i∈") + _sub(_r("G"), _r("k")), "", _x("x"))
        + _r(" ≤ ")
        + _sub(_r("t"), _r("k"))
        + _r(" − 1 + ")
        + _delim(
            _sub(_r("m"), _r("k"))
            + _r(" − ")
            + _sub(_r("t"), _r("k"))
            + _r(" + 1")
        )
        + _sub(_r("y"), _r("k"))
    ),
    "product": lambda: _eqarr(
        [
            _sub(_r("z"), _r("ik")) + _r(" = ") + _sub(_r("x"), _r("i")) + _sub(_r("y"), _r("k"))
            + _r(",  i∈") + _sub(_r("G"), _r("k")),
            _sub(_r("z"), _r("ik")) + _r(" ≤ ") + _sub(_r("x"), _r("i"))
            + _r(",   ") + _sub(_r("z"), _r("ik")) + _r(" ≤ ") + _sub(_r("y"), _r("k"))
            + _r(",   ") + _sub(_r("z"), _r("ik"))
            + _r(" ≥ ") + _sub(_r("x"), _r("i")) + _r(" + ")
            + _sub(_r("y"), _r("k")) + _r(" − 1"),
        ]
    ),
    "weight": lambda: _r("W(x,y) = ") + _group_weight(),
    "utility": lambda: _r("U(x,y) = ") + _group_utility(),
    "gap": lambda: (
        _r("δ = ")
        + _frac(
            _sup(_r("F"), _r("*")) + _r(" − F"),
            _sup(_r("F"), _r("*")),
        )
        + _r(" · 100 %")
    ),
    "capacity": lambda: (
        _r("C = ")
        + _sub(_r("W"), _r("light", True))
        + _r(" + 0,25")
        + _delim(
            _sub(_r("W"), _r("heavy", True))
            + _r(" − ")
            + _sub(_r("W"), _r("light", True))
        )
    ),
}


def build(name: str) -> str:
    body = _EQUATIONS[name]()
    return f'<m:oMath xmlns:m="{M_NS}">{body}</m:oMath>'
