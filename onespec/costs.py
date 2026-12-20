"""Aggregate API-equivalent build costs using rates with verified provenance."""

import calendar
import hashlib
import json
import math
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import date
from importlib.resources import files
from pathlib import Path
from urllib.parse import urlparse

from onespec.config import read_config
from onespec.usage import Usage

_FREE_MODELS = {'codex-auto-review': ('https://help.openai.com/en/articles/11369540', '2026-11-20')}


@dataclass(frozen=True)
class PriceOverride:
    input: float
    cached_input: float
    cache_write: float
    output: float
    source: str
    as_of: str
    long_context_threshold: int | None = None
    long_context_multiplier: float | None = None

    def __post_init__(self) -> None:
        if any(type(rate) not in (float, int) or not math.isfinite(rate) or rate < 0
               for rate in (self.input, self.cached_input, self.cache_write, self.output)):
            raise ValueError('price rates must be finite, non-negative numbers')
        if urlparse(self.source).scheme != 'https' or not urlparse(self.source).netloc:
            raise ValueError('price source must be an HTTPS URL')
        date.fromisoformat(str(self.as_of))
        if self.long_context_threshold is not None and (type(self.long_context_threshold) is not int or self.long_context_threshold < 1):
            raise ValueError('long_context_threshold must be a positive token count')
        multiplier = self.long_context_multiplier
        if multiplier is not None and (
            self.long_context_threshold is None
            or type(multiplier) not in (float, int) or not math.isfinite(multiplier) or multiplier <= 0
        ):
            raise ValueError('long_context_multiplier must be positive and requires long_context_threshold')

    def price(self, row: Usage) -> float | None:
        counts = (row.input_tokens, row.cache_read_tokens, row.cache_write_tokens, row.output_tokens)
        if any(count is None for count in counts):
            return None
        input_multiplier = output_multiplier = 1
        if self.long_context_threshold is not None and sum(counts[:3]) > self.long_context_threshold:
            if self.long_context_multiplier is None:
                input_multiplier, output_multiplier = 2, 1.5
            else:
                input_multiplier = output_multiplier = self.long_context_multiplier
        return (sum(count * rate for count, rate in zip(counts[:3], (self.input, self.cached_input, self.cache_write)))
                * input_multiplier + row.output_tokens * self.output * output_multiplier) / 1_000_000


@dataclass
class _ModelCost:
    known: float = 0
    unknown: bool = False
    sources: set[str] = field(default_factory=set)
    references: set[tuple[str, str]] = field(default_factory=set)


def _read_price_table(data: dict, location: str | Path) -> dict[str, PriceOverride]:
    try:
        prices = data.get('prices', {})
        if not isinstance(prices, dict):
            raise ValueError('prices must be a table of model names')
        return {model: PriceOverride(**values) for model, values in prices.items()}
    except (TypeError, ValueError, AttributeError, OverflowError) as error:
        raise ValueError(f'Invalid prices in {location}: {error}') from error


def load_prices(path: Path | None = None) -> dict[str, PriceOverride]:
    location, config = read_config(path)
    resource = files('onespec').joinpath('prices.toml')
    try:
        with resource.open('rb') as source:
            packaged = tomllib.load(source)
    except (OSError, ValueError) as error:
        raise ValueError(f'Cannot read packaged prices {resource}: {error}') from error
    return _read_price_table(packaged, str(resource)) | _read_price_table(config, location)


def unpriced_free_models(unknown: Sequence[str]) -> set[str]:
    """Identify free review helpers recorded as unpriced in legacy frozen reports."""
    return _FREE_MODELS.keys() & unknown


def build_cost(rows: Sequence[Usage], prices: Mapping[str, PriceOverride]) -> dict:
    models: dict[str, _ModelCost] = {}
    for row in rows:
        model = models.setdefault(row.model, _ModelCost())
        if row.model in _FREE_MODELS:
            cost, source = 0.0, 'free'
            model.references.add(_FREE_MODELS[row.model])
        elif row.cost_source == 'reported':
            cost, source = row.cost, 'reported'
        elif row.model in prices:
            override = prices[row.model]
            cost, source = override.price(row), 'override'
            model.references.add((override.source, str(override.as_of)))
        elif row.cost_source == 'estimated':
            # An estimated model without verified official rates retains unknown cost.
            cost, source = None, 'unknown'
        else:
            cost, source = row.cost, row.cost_source
        if cost is None:
            model.unknown = True
            source = 'unknown'
        else:
            model.known += cost
        model.sources.add(source)
    known = math.fsum(model.known for model in models.values())
    unknown = sorted(name for name, value in models.items() if value.unknown)
    return {'usd': None if unknown else known, 'known_usd': known, 'unknown_models': unknown,
            'models': {name: {'usd': None if value.unknown else value.known,
                              'known_usd': value.known, 'sources': sorted(value.sources),
                              'references': [{'source': source, 'as_of': as_of} for source, as_of in sorted(value.references)]}
                       for name, value in sorted(models.items())}}



def costs_by_agent(rows: Sequence[Usage], prices: Mapping[str, PriceOverride]) -> dict[str, dict]:
    by_agent: dict[str, list[Usage]] = {}
    for row in rows:
        by_agent.setdefault(row.agent, []).append(row)
    return {agent: build_cost(by_agent[agent], prices) for agent in sorted(by_agent)}


def prices_digest(prices: Mapping[str, PriceOverride]) -> str:
    table = {model: asdict(price) for model, price in prices.items()}
    for entry in table.values():
        if entry['long_context_multiplier'] is None:
            del entry['long_context_multiplier']
    encoded = json.dumps(table, sort_keys=True, default=str).encode()
    return 'sha256:' + hashlib.sha256(encoded).hexdigest()


def stale_price_notices(prices: Mapping[str, PriceOverride], *, today: date | None = None) -> list[str]:
    """Name rates older than one calendar month, clamped at month end."""
    today = date.today() if today is None else today
    notices = []
    for model, price in sorted(prices.items()):
        recorded = date.fromisoformat(str(price.as_of))
        if recorded >= today:
            continue
        year, month = (recorded.year + 1, 1) if recorded.month == 12 else (recorded.year, recorded.month + 1)
        expires = date(year, month, min(recorded.day, calendar.monthrange(year, month)[1]))
        if expires < today:
            notices.append(f'Stale price: {model}, as_of {price.as_of}, source {price.source}; refresh the verified rates in OneSpec config.')
    return notices
