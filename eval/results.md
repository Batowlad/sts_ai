# Eval results

Numbers of record. The runs themselves are in `results/<name>/`, which git ignores; each one's
`config.yaml` and `meta.json` say exactly what produced it. Intervals are 95%.

## Baseline of record: 300 test seeds (2026-12-30)

Setup `baseline-v2` (`configs/frozen_v2/`), Qwen2.5-1.5B-Instruct untrained, commit `0abec5f`.
`llm-test-direct-drop-v2` is a control: `direct` with 7.7% of its answers replaced by random moves.

| | `random-test` | `llm-test-v2` (reasoning) | `llm-test-direct-drop-v2` | `llm-test-direct-v2` |
|---|---|---|---|---|
| Floor, mean | 3.58 [3.32, 3.86] | 9.44 [8.99, 9.91] | 10.89 [10.33, 11.46] | **11.58 [11.05, 12.11]** |
| Floor, median | 3 | 8 | 11 | 12 |
| Reached floor 16 | 0 | 45 | 90 | 109 |
| Act 1 clears | 0 [0%, 1.3%] | 3, 1.0% [0.3%, 2.9%] | 17, 5.7% [3.6%, 8.9%] | 14, 4.7% [2.8%, 7.7%] |
| Wins | 0 [0%, 1.3%] | 0 [0%, 1.3%] | 0 [0%, 1.3%] | 0 [0%, 1.3%] |
| Random fallbacks, of choices | 0 | 8.2% (2705 of 32867) | 7.5% (3040 of 40339) | 0.1% (32 of 43823) |

| Planned comparison | Floors | Holm p | Better / tied / worse |
|---|---|---|---|
| 1. reasoning minus random | **+5.86 [+5.33, +6.39]** | < 0.001 | 264 / 13 / 23 |
| 2. `direct` minus reasoning | **+2.14 [+1.55, +2.73]** | < 0.001 | 165 / 62 / 73 |
| 3. drop minus `direct`: cost of the random moves | **-0.69 [-1.15, -0.21]** | < 0.001 | 51 / 145 / 104 |
| 4. drop minus reasoning: gap at a similar fallback rate | **+1.45 [+0.82, +2.11]** | < 0.001 | 139 / 66 / 95 |

**These are the numbers to beat after SFT and GRPO.** v2 differs from v1 only in the prompt text, which no
longer leaks part of the draw order. The leak made no measurable difference to any of the three runs
(at most 0.21 floors, all p > 0.4). Details and caveats: `results/NOTES.md`.

## Superseded: `baseline-v1`, same 300 test seeds (2026-12-29)

Setup `baseline-v1` (`configs/frozen/`), Qwen2.5-1.5B-Instruct untrained, commit `a366e60`.
`llm-test-direct-drop` is a control: `direct` with 7.7% of its answers replaced by random moves.

| | `random-test` | `llm-test` (reasoning) | `llm-test-direct-drop` | `llm-test-direct` |
|---|---|---|---|---|
| Floor, mean | 3.58 [3.32, 3.86] | 9.50 [8.99, 10.03] | 10.67 [10.15, 11.21] | **11.67 [11.13, 12.23]** |
| Floor, median | 3 | 8 | 10 | 12 |
| Reached floor 16 | 0 | 60 | 89 | 107 |
| Act 1 clears | 0 [0%, 1.3%] | 5, 1.7% [0.7%, 3.8%] | 12, 4.0% [2.3%, 6.9%] | 18, 6.0% [3.8%, 9.3%] |
| Wins | 0 [0%, 1.3%] | 0 [0%, 1.3%] | 0 [0%, 1.3%] | 0 [0%, 1.3%] |
| Random fallbacks, of choices | 0 | 7.8% (2615 of 33531) | 7.6% (3029 of 39628) | 0.1% (30 of 45413) |

| Planned comparison | Floors | Holm p | Better / tied / worse |
|---|---|---|---|
| 1. reasoning minus random | **+5.92 [+5.36, +6.50]** | < 0.001 | 258 / 21 / 21 |
| 2. `direct` minus reasoning | **+2.17 [+1.53, +2.83]** | < 0.001 | 169 / 58 / 73 |
| 3. drop minus `direct`: cost of the random moves | **-1.00 [-1.43, -0.56]** | < 0.001 | 46 / 139 / 115 |
| 4. drop minus reasoning: gap at a similar fallback rate | **+1.17 [+0.57, +1.80]** | < 0.001 | 146 / 69 / 85 |

This prompt leaks part of the draw order, see `results/NOTES.md`. One `direct` game was cut off at 2000 steps and
counts at floor 5. Details and caveats: `results/NOTES.md`.

## Upper reference: the engine's search bot (50 dev seeds, 2026-12-29)

| Run | Simulations | Floor, mean | Act 1 clears | Wins |
|---|---|---|---|---|
| `search-dev-1k` | 1,000 | 25.46 [22.56, 28.68] | 33 | 1 |
| `search-dev` | 50,000 | 33.96 [30.72, 37.18] | 42 | 3 |

**It cheats:** in fights it knows the draw order and all coming random events. Not a fair opponent.

The fair version (`--worlds 10`) only uses what a player can see:

| Run | Simulations per move | Floor, mean | Act 1 clears | Wins |
|---|---|---|---|---|
| `search-dev-fair-1k` | 1,000 | 23.74 [21.36, 26.06] | 32 | 0 |
| `search-dev-fair-10k` | 10,000 | 25.04 [22.44, 28.04] | 30 | 1 |

## Baselines on the dev seeds (50 games each, 2026-12-27)

Ironclad, ascension 0, commit `75466d5`, engine `22aafe9`. No game hung, crashed or was cut off.

| Run | Policy | Floor, mean | Floor, median | Act 1 clears | Wins |
|---|---|---|---|---|---|
| `random-dev` | random, policy seed 0 | 4.02 [3.32, 4.78] | 4 | 0 | 0 |
| `random-dev-seed1` | random, policy seed 1 | 4.16 [3.48, 4.92] | 4 | 0 | 0 |
| `first-legal-dev` | always the first legal key | 1.00 | 1 | 0 | 0 |

**`random-dev` is the random baseline.** 0 of 50 wins means a win rate somewhere below 7.1%.

## First LLM run on the dev seeds (50 games, 2026-12-28)

`llm-dev`: Qwen2.5-1.5B-Instruct, untrained, `no_strategy` prompt, temperature 1.0, top_p 0.2,
max_tokens 512, commit `5a988af`, vLLM 0.30.0. All games finished, in about half an hour of play.

| | `random-dev` | `llm-dev` |
|---|---|---|
| Floor, mean | 4.02 [3.32, 4.78] | 8.60 [7.56, 9.80] |
| Floor, median | 4 | 7 |
| Reached floor 16 (act 1 boss) | 0 | 8 |
| Act 1 clears, wins | 0, 0 | 0, 0 |

**The LLM beats random: +4.58 floors [+3.34, +5.94], p < 0.001.** It got further on 41 of 50
seeds, tied on 5 and did worse on 4.

22% of its steps were forced moves. Of the 5415 real choices, 7.7% had no usable answer and
became random moves: 273 were cut off at max_tokens, 137 named an illegal key (47 of them
`play_card:STRIKE_RED` without a target) and 9 had no JSON.

This is a dev number for choosing prompts, not the baseline of record. That one is played once,
on the test seeds, after the setup is frozen.

## Is the harness trustworthy?

| Check | Result |
|---|---|
| A/A: random vs random, other policy seed | no difference: +0.14 floors [-0.56, +0.74], p = 0.53 |
| Determinism: same run twice, concurrency 8 and 5 | identical, all 50 games and 2544 steps |
| Power: random vs always the first legal key | clear difference: -3.02 floors [-3.80, -2.36], p < 0.001 |
| Spot check: seed 446544517 typed into the REPL | matches the record: loss on floor 11 with 0 HP |

The first legal key in a fight is `end_turn` (unless a potion can be discarded), so that policy
practically never plays a card. It is a very easy difference to detect. For subtler ones: judging
by the A/A interval, 50 seeds reliably show a difference of about 1 floor, and 300 seeds about
0.4. Policies that play less alike than two random ones will need more.

To reproduce:

```bash
python -m eval.evaluate --name random-dev
python -m eval.evaluate --name random-dev-seed1 --policy-seed 1
python -m eval.evaluate --name first-legal-dev --policy first_legal
python -m eval.compare results/random-dev results/random-dev-seed1
python -m eval.compare results/random-dev results/first-legal-dev
```
