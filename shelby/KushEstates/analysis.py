"""Deal analysis: ARV, repairs, MAO, seller ceiling, flags and stress test.

Pure computation. Every figure the agent narrates comes from here, never from
the model, and `render` shows each one with its inputs.

Plan decision: at least 3 comps are required. The Handbook's examples use
three, so fewer is treated as an error rather than a weak estimate.
"""

from dataclasses import dataclass, field
from typing import Literal

from shelby.KushEstates.models import Numbers
from shelby.KushEstates.settings import EstatesSettings

MIN_COMPS = 3


class AnalysisError(ValueError):
    """The numbers are not enough to analyze the deal."""


@dataclass(frozen=True)
class Analysis:
    arv_comps_avg: float
    arv_ppsf: float
    arv: float
    arv_method: Literal["comps", "ppsf"]
    repairs_base: float
    repairs_total: float
    rate: float
    mao: float
    max_seller_price: float
    buyer_profit: float | None
    buyer_profit_stressed: float | None
    fee: float | None
    flags: list[str] = field(default_factory=list)
    inputs: dict = field(default_factory=dict)


def _m(x: float) -> str:
    return f"{x:,.0f}"


def analyze(numbers: Numbers, settings: EstatesSettings) -> Analysis:
    comps = numbers.comps
    if len(comps) < MIN_COMPS:
        raise AnalysisError(f"Need at least {MIN_COMPS} comps to estimate ARV; got {len(comps)}")
    sqft = numbers.subject_sqft
    if sqft is None or sqft <= 0:
        raise AnalysisError("Subject sqft is missing or not positive; it is needed for the $/sqft ARV")

    avg_price = sum(c.sold_price for c in comps) / len(comps)
    avg_ppsf = sum(c.sold_price / c.sqft for c in comps) / len(comps)
    arv_ppsf = avg_ppsf * sqft
    if arv_ppsf < avg_price:
        arv, method = arv_ppsf, "ppsf"
    else:
        arv, method = avg_price, "comps"

    if numbers.repairs is not None:
        repairs_base = numbers.repairs
        repairs_source = "given"
    elif numbers.repair_level is not None:
        low, high = settings.repair_ranges[numbers.repair_level]
        repairs_base = (low + high) / 2 * sqft
        repairs_source = f"{numbers.repair_level} midpoint ${(low + high) / 2:,.1f}/sqft x {_m(sqft)} sqft"
    else:
        raise AnalysisError("Need repairs or a repair level to analyze the deal")
    repairs_total = repairs_base * (1 + settings.repair_buffer)

    rate = settings.rental_rate if numbers.buyer_type == "rental" else settings.flip_rate
    mao = rate * arv - repairs_total

    fee = numbers.assignment_fee if numbers.assignment_fee is not None else settings.default_assignment_fee
    flags: list[str] = []
    if fee is None:
        max_seller = mao
        flags.append("No assignment fee set; the seller ceiling equals MAO")
    else:
        max_seller = mao - fee

    if numbers.asking_price is not None and numbers.asking_price > max_seller:
        flags.append(
            f"Asking price ${_m(numbers.asking_price)} is ${_m(numbers.asking_price - max_seller)} "
            f"above the seller ceiling ${_m(max_seller)}"
        )

    profit = stressed = None
    if numbers.buyer_price is not None:
        profit = arv - numbers.buyer_price - repairs_total
        stressed = profit - settings.stress_pct * arv
        if numbers.buyer_price > mao:
            flags.append(f"Buyer price ${_m(numbers.buyer_price)} is ${_m(numbers.buyer_price - mao)} above MAO")

    inputs = {
        "comps": [(c.address, c.sold_price, c.sqft) for c in comps],
        "subject_sqft": sqft,
        "avg_ppsf": avg_ppsf,
        "repairs_source": repairs_source,
        "repair_buffer": settings.repair_buffer,
        "stress_pct": settings.stress_pct,
        "buyer_type": numbers.buyer_type,
        "asking_price": numbers.asking_price,
        "buyer_price": numbers.buyer_price,
    }
    return Analysis(
        arv_comps_avg=avg_price,
        arv_ppsf=arv_ppsf,
        arv=arv,
        arv_method=method,
        repairs_base=repairs_base,
        repairs_total=repairs_total,
        rate=rate,
        mao=mao,
        max_seller_price=max_seller,
        buyer_profit=profit,
        buyer_profit_stressed=stressed,
        fee=fee,
        flags=flags,
        inputs=inputs,
    )


def render(a: Analysis) -> str:
    i = a.inputs
    rows = [
        ("Comps average", f"${_m(a.arv_comps_avg)}", f"{len(i['comps'])} comps"),
        ("$/sqft ARV", f"${_m(a.arv_ppsf)}", f"avg ${i['avg_ppsf']:,.2f}/sqft x {_m(i['subject_sqft'])} sqft"),
        ("ARV", f"${_m(a.arv)}", f"lower of the two; method: {a.arv_method}"),
        ("Repairs (base)", f"${_m(a.repairs_base)}", i["repairs_source"]),
        ("Repairs (total)", f"${_m(a.repairs_total)}", f"base x (1 + {i['repair_buffer']:.0%} buffer)"),
        ("MAO", f"${_m(a.mao)}", f"{a.rate:.0%} x ARV ${_m(a.arv)} - repairs ${_m(a.repairs_total)} ({i['buyer_type']})"),
        ("Assignment fee", "none" if a.fee is None else f"${_m(a.fee)}", "numbers, else settings default"),
        ("Max seller price", f"${_m(a.max_seller_price)}", f"MAO ${_m(a.mao)} - fee"),
    ]
    if a.buyer_profit is not None:
        rows.append(("Buyer profit", f"${_m(a.buyer_profit)}",
                     f"ARV - buyer price ${_m(i['buyer_price'])} - repairs ${_m(a.repairs_total)}"))
        rows.append(("Stressed profit", f"${_m(a.buyer_profit_stressed)}", f"profit - {i['stress_pct']:.0%} of ARV"))
    lines = ["| Figure | Value | Inputs |", "|---|---|---|"]
    lines += [f"| {n} | {v} | {d} |" for n, v, d in rows]
    if a.flags:
        lines += ["", "Flags:"] + [f"- {f}" for f in a.flags]
    return "\n".join(lines)
