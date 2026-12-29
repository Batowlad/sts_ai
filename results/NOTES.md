# Research notes

Lab notebook for the paper: what was run, on what, what came out, and how far to trust it.
Add an entry per experiment, and never edit an old result; add a correction under it.

- `per_seed.csv` (next to this file): every game of every run below, one row per game.
- `results/<run>/`: raw data, including every prompt and reply. **Not in git**, so back it up.
- `eval/results.md`: the short table of record. `eval/eval_plan.md`: why the eval is built this way.

## Question

How well does a small LLM play Slay the Spire from a text description of the game, and how much
do SFT and then GRPO improve it? Everything so far is the "before" side: no training yet.

## Setup shared by all runs

| | |
|---|---|
| Game | Slay the Spire, Ironclad, ascension 0, up to the act 3 boss |
| Engine | `sts_lightspeed` (C++ reimplementation, own fork), commit `22aafe9` |
| Seeds | 50 dev seeds, `configs/seeds/dev.txt`. 300 separate test seeds are still unplayed |
| Seed draw | one random sample split in two, all >= 1,000,000 (`eval/seeds.py`) |
| Input | text state plus the list of legal actions, each with a key. The draw pile's order is hidden |
| Output | free-text reasoning, then `{"action": "<key>"}` |
| Memory | none: every decision is a separate prompt, with no earlier turns |
| Invalid answer | a random legal action is played instead, and counted |
| Main metric | floor reached. Win rate is 0 everywhere so far, so it can't tell policies apart |
| Statistics | paired by seed. BCa bootstrap for mean floors, Wilcoxon signed-rank for the difference, Wilson for rates, exact McNemar for wins. All intervals are 95% |
| Hardware | RTX 4060 8 GB, driver 621.47 |

## 2026-12-27: is the eval trustworthy?

| Check | Result |
|---|---|
| A/A: random vs random, other policy seed | +0.14 floors [-0.56, +0.74], p = 0.53 |
| Determinism: random twice, concurrency 8 and 5 | identical, 50 games and 2544 steps |
| Power: always the first legal action vs random | -3.02 floors [-3.80, -2.36], p < 0.001 |
| Spot check: one game replayed in the REPL | matches |

The power check is an easy one: "first legal" nearly always ends the turn without playing a card.

## 2026-12-28: `llm-smoke`, a 5-game pilot

Untrained Qwen2.5-1.5B-Instruct, max_tokens 1024, commit `d7be32d` (plus an uncommitted edit to a
`Dockerfile` comment). Mean floor 9.0 on the first 5 dev seeds. Used only to find problems, and it
led to two changes. **Don't pool it with `llm-dev`.**

- Forced moves (one legal action) no longer go to the model. In the pilot it often tried to play a
  card when `end_turn` was the only option. This can't change a random game: replaying
  `random-dev` with the new code gave the same 2544 moves.
- max_tokens went from 1024 to 512. The longest reply that ended by itself had 457 tokens, and 47
  of 789 hit the limit, typically by repeating the same sentences.

## 2026-12-28: `llm-dev`, the untrained LLM vs random

Qwen2.5-1.5B-Instruct, bfloat16, vLLM 0.30.0, temperature 1.0, top_p 0.2, max_tokens 512, policy
seed 0, system prompt `no_strategy` (sha256 starts `d90375c5f1d7`), commit `5a988af`. About 30
minutes of play for 50 games, 32 at once.

| | `random-dev` | `llm-dev` |
|---|---|---|
| Floor, mean | 4.02 [3.32, 4.78] | 8.60 [7.56, 9.80] |
| Floor, median | 4 | 7 |
| Reached the act 1 boss (floor 16) | 0 of 50 | 8 of 50, 16% [8%, 29%] |
| Beat it | 0 | 0 |
| Wins | 0 [0%, 7.1%] | 0 [0%, 7.1%] |
| Steps per game, mean | 51 | 139 |

**The LLM gets +4.58 floors further [+3.34, +5.94], p < 0.001.** Better on 41 seeds, tied on 5,
worse on 4.

**Where the LLM's games end**

| Killed in | Games |
|---|---|
| Elite fights | 27, 54% [40%, 67%]: Lagavulin 12, Gremlin Nob 10, Sentries 5 |
| Normal fights | 14 |
| Act 1 boss | 8: The Guardian 4, Hexaghost 2, Slime Boss 2 |
| An event | 1 |

Counted from the enemies in each game's last prompt. 26 of the 27 elite deaths are on floors 6 to 8.

**Answer quality.** Of 6938 steps, 1523 (22%) were forced. Of the 5415 real choices, 419 (7.7%)
gave no usable action: 273 were cut off at max_tokens, 137 named an illegal key (47 of them
`play_card:STRIKE_RED` without a target) and 9 had no JSON. Replies that ended by themselves had a
median of 97 tokens, 95% were under about 205 and the longest had 499. Average prompt: 1690 tokens.

**How it plays.** It often misreads the state. In 1052 of its battle moves no enemy was attacking,
and in 250 of those it played Defend with a Strike available; its reasoning treats intents like
`CULTIST_INCANTATION` as damage. 41 of the 47 Strikes without a target had only one possible target.

## 2026-12-29: prompt variants, screened offline

Not game results. 400 decisions saved from `llm-dev` were replayed through each prompt with the
same sampling settings: 280 random ones, plus 120 where no enemy attacks and both Strike and Defend
are playable. The states come from games played with `no_strategy`. One sample per decision.

| Prompt | Sha256 | Unusable, of 280 | cut off / illegal / no JSON | Tokens per reply | Defend, of 120 |
|---|---|---|---|---|---|
| `no_strategy` | `d90375c5f1d7` | 31 | 22 / 9 / 0 | 143 | 54 |
| `strategy` | `b69a6188d57a` | 23 | 12 / 11 / 0 | 126 | 56 |
| `no_strategy_v2` | `e237424c6344` | 22 | 12 / 10 / 0 | 99 | 46 |
| `direct` (no reasoning) | `841776244f51` | 0 | 0 / 0 / 0 | 13 | 51 |

- **Without reasoning, every reply was usable.** That says nothing yet about how well it plays.
- `no_strategy_v2` asks for at most three sentences and spells out the target rule. Fewer replies
  were cut off; illegal keys didn't improve.
- **Tried and dropped:** a rule in v2 saying that block is usually wasted when no enemy attacks.
  Defend stayed at 57 of 120 and ending the turn rose from 1 to 8. (17 of 280 unusable.)
- **Tried, not adopted:** writing "not attacking this turn" in the state instead of "intent: X".
  Defend went from 46 to 35 of 120 with `no_strategy_v2`, but from 51 to 59 with `direct`. It would
  change the state text, so every arm would have to be replayed.

## 2026-12-29: prompt comparison on the dev seeds

Same model, seeds and sampling as `llm-dev`; only the system prompt differs (for `direct`, also the
last line of the user message, which no longer asks for reasoning). 50 games each, all finished.
`llm-dev-strategy` ran on commit `bc8f4da`, `llm-dev-direct` on `970babc` (that only adds the search
bot script).

| | `llm-dev` (no_strategy) | `llm-dev-strategy` | `llm-dev-direct` |
|---|---|---|---|
| Floor, mean | 8.60 [7.56, 9.80] | 8.74 [7.64, 9.92] | 12.30 [10.70, 13.94] |
| Floor, median | 7 | 7 | 13 |
| Difference from `llm-dev` | | +0.14 [-1.32, +1.56], p = 0.84 | **+3.70 [+1.92, +5.52], p < 0.001** |
| Better / tied / worse than `llm-dev` | | 17 / 13 / 20 | 30 / 11 / 9 |
| Reached floor 16 | 8 | 7 | 19 |
| Act 1 clears | 0 | 0 | 8, 16% [8%, 29%], p = 0.008 |
| Wins | 0 | 0 | 0 |
| Unusable answers, of choices | 7.7% | 9.1% | 0.1% (7 of 8138) |
| Tokens per reply | 131 | 130 | 13 |
| Died to an act 1 elite | 27 | 18 | 17 |
| Play time | 29 min | 32 min | 8 min |

- **Before training, answering directly beats reasoning first.** Part of the gap may be format:
  the reasoning runs lose 8-9% of their choices to random moves and `direct` almost none. How much
  is not separated yet.
- **Written strategy tips made no measurable difference.** With 50 seeds, an effect of about 1.5
  floors either way can't be ruled out. The advice on elites wasn't visibly followed: with another
  kind of room on offer it still chose the elite 13 of 25 times (`llm-dev`: 14 of 25).
- Playing Defend with no attack coming is not fixed by dropping the reasoning: 352 of 865 such
  moves in `direct`, 250 of 572 in `llm-dev`.
- 24 of the unusable `strategy` answers are the literal placeholder `<key>`.

### Same comparison, `llm-dev-v2` (prompt `no_strategy_v2`, commit `07d18ec`)

Mean floor 7.96 [6.92, 9.06], median 7. Against `llm-dev`: -0.64 [-2.08, +0.78], p = 0.35; better /
tied / worse 17 / 8 / 25. Reached floor 16 in 4 games, no act 1 clears, 27 minutes of play.
**No measurable effect.** Unusable answers stayed at 7.5% (228 cut off, 122 illegal of 4729 choices),
although the offline screen had suggested fewer: a screen on saved states doesn't predict games well.

`direct` also beats v2: +4.34 [+2.74, +5.82], p < 0.001. So `direct` beat the reasoning prompt it was
derived from and its shorter version, and neither tips nor shorter reasoning helped. Three variants
were tried against `llm-dev` in games; the `direct` result holds after correcting for that.

**Correction, same day:** "answering directly beats reasoning first" holds for the scores, but the
control below shows that most of the lead is the cost of unusable answers, not better play.

## 2026-12-29: control, `direct` with random moves (`llm-dev-direct-drop`)

**Written before the run.**

**Observation.** `direct` loses almost none of its choices to random fallback moves: 7 of 8138
(0.1%), against 419 of 5415 (7.7%) for `llm-dev`. So the +3.70 floors mixes two things: how good
the chosen moves are, and how often a random move replaces them.

**Design.** `direct` with 7.7% of its answers thrown away at random (`policy.drop_rate`). The usual
fallback then plays a random legal move. Everything else is as in `llm-dev-direct`. At that run's
length of about 163 choices per game, this is about 12 random moves per game.

**What each outcome would mean**

- Floor stays near 12: random moves cost little, so reasoning first leads to worse moves.
- Floor falls to about 8.6: the unusable answers are enough to explain the gap.
- In between: both contribute. `direct` minus this run is the cost of the random moves; this run
  minus `llm-dev` is the gap that remains at an equal fallback rate.

**Prediction:** in between, a loss of 1 to 2 floors. A guess, not derived from data. With 50 seeds
an effect of that size may not reach significance.

**Known mismatch.** The drops are uniform; the real failures aren't quite. In `llm-dev` battles fail
at 7.7%, but map choices at 15.5% (25 of 161), and a failure is more likely right after another
(12.8%). Real failures may also fall on harder decisions, which this can't imitate.

**Result** (commit `6226b8e`, 50 games, all finished, 6 minutes of play)

| | `llm-dev` | `llm-dev-direct-drop` | `llm-dev-direct` |
|---|---|---|---|
| Floor, mean | 8.60 [7.56, 9.80] | 9.82 [8.64, 11.04] | 12.30 [10.70, 13.94] |
| Floor, median | 7 | 8 | 13 |
| Random fallbacks, of choices | 7.7% (419 of 5415) | 7.5% (488 of 6513) | 0.1% (7 of 8138) |
| Reached floor 16 | 8 | 12 | 19 |
| Act 1 clears | 0 | 1 | 8 |
| Died to an act 1 elite | 27 | 24 | 17 |

| Difference | Floors | Better / tied / worse |
|---|---|---|
| Cost of the random moves: drop minus `direct` | **-2.48 [-3.64, -1.58], p < 0.001** | 4 / 19 / 27 |
| Gap left at an equal fallback rate: drop minus `llm-dev` | +1.22 [-0.28, +2.68], p = 0.11 | 20 / 17 / 13 |

- **Replacing 7.5% of the answers with random moves costs `direct` about 2.5 floors** and 7 of its 8
  act 1 clears (p = 0.016). That is about two thirds of its lead over `llm-dev` (2.48 of 3.70).
- **Whether reasoning also leads to worse moves is open.** The remaining +1.22 points that way but
  isn't significant, and the interval allows anything from no gap to about 2.7 floors. That is not
  evidence of no difference.
- The prediction (a loss of 1 to 2 floors) had the right direction but was too small.
- Safe claim: untrained, the answer-only prompt scores higher, largely because its answers are
  nearly always usable. Not safe: "reasoning makes the model play worse".
- This suggests that fixing the format alone, for example with SFT, could be worth a few floors to
  the reasoning prompt. Untested: its real failures may cost more or less than uniform drops.
- One drop pattern (policy seed 0) was tried.

## Frozen setup `baseline-v1` and the plan for the 300 test seeds

**Written before any test seed was played.** Git tag `baseline-v1`, configs in `configs/frozen/`.

| Run | Config | What |
|---|---|---|
| `random-test` | `random.yaml` | random legal moves |
| `llm-test-direct` | `direct.yaml` | answer only |
| `llm-test-direct-drop` | `direct_drop.yaml` | answer only, 7.7% of the answers replaced by random moves |
| `llm-test` | `no_strategy.yaml` | reasoning first |

- Model: Qwen/Qwen2.5-1.5B-Instruct, revision `989aa7980e4cf806f80c7fef2b1adb7bc71aa306`. The dev runs didn't pin
  it, but this is the only version in the model cache.
- Docker image: `sha256:2359ac51bb30331e84b660a19b7824f3c947929f7118279aad82b22441996d7d`, kept
  locally as `sts-agent:baseline-v1`.
- Everything else equals the dev runs. Every run is reported, whatever comes out.

**Comparisons, all on floor reached, paired by seed**

1. `llm-test` vs `random-test`: does the untrained model beat random?
2. `llm-test-direct` vs `llm-test`: is answering directly better?
3. `llm-test-direct-drop` vs `llm-test-direct`: what do the random moves cost?
4. `llm-test-direct-drop` vs `llm-test`: is a gap left at a similar fallback rate? This is the
   question the dev seeds left open (+1.22 [-0.28, +2.68]).

The four p-values get a Holm correction. Act 1 clears, wins and causes of death are secondary.
The drop rate stays 7.7%, even if `llm-test` turns out to have a slightly different fallback rate.

## Limits to state in the paper

- **The score includes random moves.** 7.7% of the LLM's choices were random fallbacks.
- **One model, one prompt, one sampling seed.** The intervals cover luck between seeds, not
  between repeated runs of the LLM.
- **Dev seeds.** Prompts will be chosen on these, which biases later dev numbers upwards. The
  headline numbers must come from the 300 test seeds, played once after the setup is frozen.
- **The simulator isn't the real game.** Known differences are marked `[engine: ...]` in prompts.
- **Not exactly repeatable.** vLLM's results shift slightly with batching, so a rerun of the LLM
  should match statistically, not move for move. The random runs do repeat exactly.
- **The model may know the game** from its training data. That hasn't been measured.
- **Sampling is close to greedy** at top_p 0.2, which may contribute to the repetition. Untested.
- **Small effects are invisible.** Judging by the A/A test, 50 seeds show differences of about 1
  floor and 300 seeds about 0.4.

## Provenance quirks

- `llm-dev` is marked `git_dirty`. The only difference was Windows line endings in four JSON files
  under `game_data/`; the content matched the commit. Fixed in `583d5f2`.
- `random-dev` is stamped `5cc6161`. The git history was rewritten later, and the same code is now
  commit `75466d5` (identical tree `30d3e16`).

## Reproduce

```bash
python -m eval.evaluate --name random-dev
python -m eval.evaluate --name llm-dev --policy llm      # in Docker, needs the GPU
python -m eval.compare results/random-dev results/llm-dev
```

Check out the commit named in the entry first: the defaults in `configs/default.yaml` will change.

## Still to run

- Prompt comparisons on the dev seeds. Log every variant tried, including the ones that fail.
- The frozen setup on the 300 test seeds, for random and the untrained LLM.
- The same after SFT and after GRPO.
