# eng-harness

An LLM-agnostic command-line harness for engineering research. It reads your question, loads only
the domain rules and skill that question needs, and tells the model to answer tersely. It works with
Anthropic, OpenAI, Gemini, and local OpenAI-compatible servers.

| Domain | Covers | Skills |
|---|---|---|
| `eecs` | circuits, control, signals, embedded, robotics, algorithms | `derivation_check` `paper_to_code` `experiment_design` |
| `che` | thermodynamics, kinetics, transport, process modeling | `literature_synthesis` `derivation_check` `process_model` |
| `mech` | statics, dynamics, FEA, fluids, tolerancing | `derivation_check` `fea_verification` `experiment_design` |
| `tex` | LaTeX papers, equations, TikZ/PGFPlots, BibTeX, IEEE/ACM/Nature | `paper_structure` `equation_format` `figure_tikz` `bib_cleanup` |

## Install

Requires Python 3.10+.

```bash
git clone https://github.com/koustav286/eng-harness && cd eng-harness
pip install -e .
export ANTHROPIC_API_KEY=...   # or OPENAI_API_KEY, GEMINI_API_KEY; local servers need none
```

In PowerShell, use `$env:ANTHROPIC_API_KEY = "..."`.

## Use

```bash
# Infer domain and skill from the question
eng-harness run --auto "Compare heat exchanger fouling models for crude preheat trains"

# Choose them yourself
eng-harness run --domain eecs --skill derivation_check "Verify stability of ..."

# See the exact system prompt without calling a model
eng-harness run --dry-run "Is my finite element mesh converged at the fillet?"

# Switch provider or model
eng-harness run --provider local --model qwen3 "..."

# Add literature (UTF-8 text). --digest condenses each chunk once, then reuses it from cache
eng-harness run --context paper1.txt --context paper2.txt --digest "Compare the two rate laws"

eng-harness list               # domains, skills, token footprints
eng-harness add-domain aero    # scaffold ./domains/aero
```

The answer goes to stdout. The routing decision and the provider's token counts go to stderr, so
`eng-harness run ... > answer.md` saves only the answer. The exit code is non-zero if the answer was
cut off or refused.

Settings live in [`config.yaml`](config.yaml): provider, models, output limit, effort, budgets, cache.
Provider features that the harness does not model can go in `extra_body` and `extra_headers`.
Provider terms vary by model; for example, the default `claude-opus-5-6` requires 30-day data retention.

## How it works

1. **Route.** The prompt is matched against trigger keywords in each `manifest.yaml`, with simple
   stemming. At most two domains and two skills are chosen. If nothing matches, nothing is loaded.
2. **Compile.** Comments and spare whitespace are removed. A module over its limit fails the run (or
   warns, with `on_exceed: warn`). If the whole prompt is over `max_system_tokens`, the weakest skill
   is dropped and reported.
3. **Cache.** Finished answers and digests are stored on disk, keyed by a hash of the full request.
   Repeating a run costs nothing; use `--no-cache` for a fresh answer. Entries are plaintext in
   `.eng-harness/cache`, so treat that folder as confidential if your prompts are.
4. **Call.** One adapter per provider, over plain HTTP.

## Token savings

System-prompt tokens over the 12 queries in `benchmarks/queries.yaml`, counted with `o200k_base`:

| System prompt | Mean tokens | Routed saves |
|---|---|---|
| All domains loaded | 3985 | 84% |
| Whole matching domain(s) | 1136 | 45% |
| **Routed** | **625** (550-836) | |

Reproduce with `python scripts/benchmark.py`. What these numbers do and do not show:

- They compare against loading more of this same library. Against a bare question with no system
  prompt, the harness **adds** about 600 input tokens and must earn them back with shorter output.
- Output savings have not been measured yet. `python scripts/benchmark.py --live 5` measures them on
  your provider (10 paid requests).
- Other providers tokenize differently, so budgets are a yardstick. The usage line after each run is
  the provider's own count.

## How to contribute a new field

No Python changes are needed.

1. **Scaffold:** `eng-harness add-domain aero`
2. **Fill in** `domains/aero/`:
   - `manifest.yaml`: trigger keywords, token budget, dependencies, skills
   - `primitives.md`: conventions and pitfalls a model gets wrong, under 300 tokens
   - `skills/<name>.md`: one workflow per file, up to 350 tokens
   - `schemas/`: optional output templates, up to 150 tokens
3. **Check and open a pull request:** `python scripts/validate_domains.py`. It verifies the schema,
   duplicate triggers, unlisted files, and every token cap. CI runs the same script.

Set `cross_cutting: true` for a domain such as `tex` that should accompany a subject, not compete
with it. To keep private domains elsewhere, list their parent folder under `domain_dirs`.

## Development

```bash
pip install -e ".[dev]"
pytest && ruff check . && ruff format --check . && mypy
```

Token counting downloads the `tiktoken` encoding on first use. Offline, counts are estimates and
`eng-harness list` says so.

## License

[MIT](LICENSE)
