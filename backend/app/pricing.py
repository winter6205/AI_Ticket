"""Version-controlled model pricing table and USD cost estimator."""

from dataclasses import dataclass


@dataclass(frozen=True)
class ModelPrice:
    """Attributable per-1M-token pricing in USD for one model identifier."""

    input_per_1m: float
    output_per_1m: float
    currency: str = "USD"
    unit: str = "per_1m_tokens"


MODEL_PRICES: dict[str, ModelPrice] = {
    "deepseek-flash": ModelPrice(input_per_1m=0.14, output_per_1m=0.28),
    "deepseek-chat": ModelPrice(input_per_1m=0.27, output_per_1m=1.10),
    "deepseek-reasoner": ModelPrice(input_per_1m=0.55, output_per_1m=2.19),
}


def estimate_cost_usd(
    model_name: str,
    prompt_tokens: int | None,
    completion_tokens: int | None,
) -> float | None:
    """Return estimated USD cost, or None when pricing or usage is unavailable."""
    price = MODEL_PRICES.get(model_name)
    if price is None or prompt_tokens is None or completion_tokens is None:
        return None
    if prompt_tokens < 0 or completion_tokens < 0:
        return None
    cost = (
        prompt_tokens * price.input_per_1m + completion_tokens * price.output_per_1m
    ) / 1_000_000.0
    return round(cost, 8)
