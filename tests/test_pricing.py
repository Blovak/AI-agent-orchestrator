import pytest

from orchestrator.config import Settings
from orchestrator.models import wire_messages
from orchestrator.pricing import estimate, total_cost


def usage(incoming=1000, outgoing=200):
    return {"input_tokens":incoming, "output_tokens":outgoing, "total_tokens":None}


def test_cached_tokens_discount_and_reasoning_not_added_twice():
    settings = Settings(provider="openai_compatible", model="gpt-6-luna")
    cost = estimate(settings, usage(), {"usage":{"prompt_tokens_details":{"cached_tokens":600},
                                                    "completion_tokens_details":{"reasoning_tokens":100}}})
    assert cost["min_usd"] == pytest.approx(0.000146)
    assert cost["max_usd"] == cost["min_usd"]
    assert cost["checked"] == "2026-11-14"


def test_missing_cache_and_deepseek_peak_are_ranges():
    settings = Settings(provider="deepseek", model="deepseek-flash")
    cost = estimate(settings, usage(), {"usage":{"prompt_cache_hit_tokens":600}})
    assert cost["min_usd"] == pytest.approx(0.0001818)
    assert cost["max_usd"] == pytest.approx(2 * 0.0001818)
    unknown_cache = estimate(settings, usage(), {})
    assert unknown_cache["min_usd"] < cost["min_usd"]
    assert unknown_cache["max_usd"] > cost["max_usd"]


@pytest.mark.parametrize("settings,counts,data", [
    (Settings(provider="openai_compatible",model="unknown"), usage(), {}),
    (Settings(provider="openai_compatible",model="gpt-6-luna",external_base_url="https://gateway.example/v1"), usage(), {}),
    (Settings(provider="openai_compatible",model="gpt-6-luna"), usage(None), {}),
    (Settings(provider="openai_compatible",model="gpt-6-luna"), usage(300000), {}),
    (Settings(provider="openai_compatible",model="gpt-6-luna"), usage(), {"service_tier":"priority"}),
])
def test_no_fabricated_price(settings, counts, data):
    assert estimate(settings, counts, data)["min_usd"] is None


def test_total_cost_requires_every_call_and_local_api_is_free():
    cost = estimate(Settings(), usage(), {})
    assert cost["min_usd"] == cost["max_usd"] == 0
    assert total_cost([cost], 2)["min_usd"] is None
    assert total_cost([cost, {}], 2)["min_usd"] is None
    assert total_cost([{"min_usd":.01,"max_usd":.02}]*2, 2)["max_usd"] == .04


def test_metrics_are_not_sent_back_to_model():
    messages = [{"role":"assistant","content":"OK","metrics":{"cost":{"min_usd":.01}}}]
    for external in [True,False]:
        assert wire_messages(messages, external) == [{"role":"assistant","content":"OK"}]
