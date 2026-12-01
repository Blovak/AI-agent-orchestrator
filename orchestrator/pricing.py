"""Versioned list-price estimates, never presented as an invoice.

Only direct provider endpoints are covered. Persist estimates when the call
finishes so later model/provider switches cannot reprice an old answer.
"""
import re

CHECKED = "2026-11-14"
OPENAI_SOURCE = "https://developers.openai.com/api/docs/pricing"
DEEPSEEK_SOURCE = "https://api-docs.deepseek.com/quick_start/pricing"
# USD / million: input, output, cached input; standard, short context.
OPENAI = {
    "gpt-6-luna": (0.10, 0.50, 0.01),
    "gpt-6-sol": (2.00, 10.00, 0.20),
    "gpt-6.1-sol": (2.00, 10.00, 0.10),
    "gpt-6.1-terra": (1.00, 5.00, 0.05),
    "gpt-6-astra": (10.00, 50.00, 1.00),
}
# Off-peak; peak is twice this price. Range avoids guessing holidays/billing time.
DEEPSEEK = {
    "deepseek-flash": (0.15, 0.60, 0.003),
    "deepseek-v4-flash": (0.15, 0.60, 0.003),
    "deepseek-v4-flash-vision-exp": (0.15, 0.60, 0.003),
    "deepseek-v4-pro": (0.66, 1.98, 0.022),
}


def unavailable(reason):
    return {"min_usd": None, "max_usd": None, "note": reason}


def estimate(settings, usage, data):
    if settings.provider == "ollama":
        return {"min_usd": 0, "max_usd": 0, "note": "Lokální Ollama: bez poplatku API; nezahrnuje elektřinu a hardware."}
    base = settings.external_base_url.rstrip("/")
    model = re.sub(r"-\d{4}-\d{2}-\d{2}$", "", settings.model)
    deepseek = settings.provider == "deepseek" and base in ("https://api.deepseek.com", "https://api.deepseek.com/v1")
    direct_openai = settings.provider == "openai_compatible" and base == "https://api.openai.com/v1"
    rates = (DEEPSEEK if deepseek else OPENAI if direct_openai else {}).get(model)
    if rates is None:
        return unavailable("Pro tento model nebo adresu API není ověřený ceník.")
    incoming, outgoing = usage["input_tokens"], usage["output_tokens"]
    if incoming is None or outgoing is None:
        return unavailable("Poskytovatel nevrátil úplnou spotřebu tokenů.")
    if direct_openai and incoming > 272000:
        return unavailable("Sazba pro dlouhý kontext není v lokálním ceníku zahrnuta.")
    if data.get("service_tier") not in (None, "default", "standard"):
        return unavailable("Pro tuto úroveň zpracování není ověřená sazba.")
    raw = data.get("usage")
    raw = raw if isinstance(raw, dict) else {}
    details = raw.get("prompt_tokens_details")
    details = details if isinstance(details, dict) else {}
    cached = raw.get("prompt_cache_hit_tokens") if deepseek else details.get("cached_tokens")
    cache_known = type(cached) is int and 0 <= cached <= incoming
    # Without cache counts use a range, not a fabricated precise charge.
    low_cached, high_cached = (cached, cached) if cache_known else (incoming, 0)
    def price(cache):
        return ((incoming - cache) * rates[0] + cache * rates[2] + outgoing * rates[1]) / 1_000_000
    note = "Odhad dle ceníku, bez daní a individuálních slev."
    if deepseek:
        note += " Rozpětí mimo špičku–špička."
    if not cache_known:
        note += " Cache nebyla vykázána; rozpětí zahrnuje možnou slevu."
    return {"min_usd": price(low_cached), "max_usd": price(high_cached) * (2 if deepseek else 1),
            "rates_usd_per_million": dict(zip(("input", "output", "cached_input"), rates)),
            "checked": CHECKED, "source": DEEPSEEK_SOURCE if deepseek else OPENAI_SOURCE, "note": note}


def total_cost(costs, requests):
    if len(costs) != requests or any(c.get("min_usd") is None for c in costs):
        return unavailable("Cena celého dotazu není dostupná: některé volání nemá ověřenou cenu nebo spotřebu.")
    return {"min_usd": sum(c["min_usd"] for c in costs), "max_usd": sum(c["max_usd"] for c in costs),
            "note": "Součet odhadů všech volání modelu v tomto dotazu; bez daní, individuálních slev a poplatků MCP služeb."}
