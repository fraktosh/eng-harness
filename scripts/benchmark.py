#!/usr/bin/env python3
"""Measure token use on benchmarks/queries.yaml.

Default: system-prompt tokens, routed vs. loading everything. Needs no API key.
--live N: also send the first N queries to the configured provider, with and without the
harness, and compare real usage. This spends money: 2N requests, disk cache off.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from statistics import mean

import yaml

from eng_harness.adapters import LLMRequest, create_adapter
from eng_harness.config import load_config
from eng_harness.core.compiler import DIRECTIVE, compress
from eng_harness.engine import Engine
from eng_harness.registry import Domain, Registry

REPO = Path(__file__).resolve().parents[1]


def everything(domain: Domain) -> str:
    skills = domain.manifest.skills
    schemas = [s.output_schema for s in skills if s.output_schema]
    parts = [domain.primitives(), *(domain.skill(s.name) for s in skills)]
    parts += [domain.schema(name) for name in dict.fromkeys(schemas)]
    return "\n\n".join(compress(p) for p in parts)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", type=int, default=0, metavar="N")
    live: int = parser.parse_args().live

    queries = yaml.safe_load((REPO / "benchmarks/queries.yaml").read_text(encoding="utf-8"))
    registry = Registry([REPO / "domains"])
    config = load_config()
    config.cache.enabled = False
    engine = Engine(config, registry)
    count = engine.counter.count

    all_domains = count("\n\n".join([DIRECTIVE, *(everything(d) for d in registry)]))
    routed = [engine.compile(q["prompt"])[0].tokens for q in queries]
    whole = [
        count("\n\n".join([DIRECTIVE, *(everything(registry.get(d)) for d in q["domains"])]))
        for q in queries
    ]
    print(f"queries: {len(queries)} | tokenizer exact: {engine.counter.exact}")
    print("| System prompt | Mean tokens | Routed saves |\n|---|---|---|")
    print(f"| All domains loaded | {all_domains} | {1 - mean(routed) / all_domains:.0%} |")
    print(
        f"| Whole matching domain(s) | {mean(whole):.0f} | {1 - mean(routed) / mean(whole):.0%} |"
    )
    print(f"| Routed | {mean(routed):.0f} ({min(routed)}-{max(routed)}) | |")

    if live:
        settings = config.provider_config(config.provider)
        adapter = create_adapter(config.provider, settings)
        limit = settings.max_output_tokens or config.max_output_tokens
        print(
            "\n| Query | Plain in | Plain out | Harness in | Harness out |\n|---|---|---|---|---|"
        )
        for query in queries[:live]:
            prompt = query["prompt"]
            plain = adapter.complete(
                LLMRequest("You are a helpful engineering assistant.", prompt, limit, config.effort)
            ).usage
            ours = engine.run(prompt).usage
            print(f"| {prompt} | {plain.input} | {plain.output} | {ours.input} | {ours.output} |")


if __name__ == "__main__":
    main()
