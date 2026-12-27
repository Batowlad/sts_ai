# Eval results

Numbers of record. The runs themselves are in `results/<name>/`, which git ignores; each one's
`config.yaml` and `meta.json` say exactly what produced it. Intervals are 95%.

## Baselines on the dev seeds (50 games each, 2026-12-27)

Ironclad, ascension 0, commit `75466d5`, engine `22aafe9`. No game hung, crashed or was cut off.

| Run | Policy | Floor, mean | Floor, median | Act 1 clears | Wins |
|---|---|---|---|---|---|
| `random-dev` | random, policy seed 0 | 4.02 [3.32, 4.78] | 4 | 0 | 0 |
| `random-dev-seed1` | random, policy seed 1 | 4.16 [3.48, 4.92] | 4 | 0 | 0 |
| `first-legal-dev` | always the first legal key | 1.00 | 1 | 0 | 0 |

**`random-dev` is the random baseline.** 0 of 50 wins means a win rate somewhere below 7.1%.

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
