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
| Seeds | 50 dev seeds, `configs/seeds/dev.txt`. 300 separate test seeds, played on 2026-12-29 with `baseline-v1` and again on 2026-12-30 with `baseline-v2` |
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

## 2026-12-29: baseline of record, 300 test seeds

Setup `baseline-v1`, commit `a366e60`, clean checkout, one session per run, no resumes. Wall time
with model loading: 46 minutes for `direct`, 39 for the control, 174 for reasoning.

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

Largest of the four p-values, after correction: 0.00025.

- **The untrained model clearly beats random play**, with either prompt.
- **Answer only beats reasoning first by 2.17 floors.** The dev estimate was 3.70; `direct` had been
  picked on those seeds, which is why the headline number comes from here.
- **The lead has two parts of about the same size.** Random moves cost `direct` 1.00 floors, and
  1.17 are left at a similar fallback rate. This corrects the dev control, which put two thirds on
  the random moves (2.48 of 3.70) and couldn't tell the rest from zero. Its interval for the cost,
  [1.58, 3.64], doesn't contain 1.00. Trust the 300 seeds, and don't pool the two.
- **So there is now evidence that the reasoning itself leads to worse moves**, not only to unusable
  answers. The control is imperfect: it drops answers evenly, while the reasoning run fails on 14.9%
  of map choices (166 of 1113) and 7.5% of battle choices. The control lost 7.2% of map choices. Real
  failures may also fall on harder decisions. This holds for this model, prompt and sampling only.
- Act 1 clears (secondary, uncorrected): `direct` 18 vs reasoning 5, p = 0.011. Drop vs reasoning,
  p = 0.14, and drop vs `direct`, p = 0.29, are not significant.

**Where the games end**

| | random | reasoning | drop | `direct` |
|---|---|---|---|---|
| Act 1 elite | 25 | 120 | 118 | 112 |
| Other act 1 battle | 274 | 117 | 90 | 76 |
| Act 1 boss | 0 | 55 | 77 | 89 |
| Act 1 event | 1 | 3 | 3 | 5 |
| Act 2 | 0 | 5 | 12 | 18 |

- Elites end 37 to 40% of all LLM games whatever the prompt. `direct` mostly loses fewer normal
  fights and so meets the boss more often; it wins 18 of its 107 boss fights.
- Unusable reasoning answers: 1582 were cut off at max_tokens, 1033 ended by themselves.
- **One game was cut off at 2000 steps** (`direct`, seed 335975619, counted at floor 5). The model
  had exhausted all its attacks and blocked a 6 HP Blue Slaver for 491 turns. A real stalemate, not
  an engine fault, so it stays in.

## 2026-12-29: the engine's search bot on the dev seeds, an upper reference

`sts.Agent` through `eval/search_agent.py`, commit `a210e36`, engine `22aafe9`, boss multiplier 3.
All 50 games finished in both runs. No LLM involved, CPU only, 6 games at once.

| | `llm-dev-direct` | `search-dev-1k` | `search-dev` |
|---|---|---|---|
| Simulations per search | | 1,000 | 50,000 (engine default) |
| Floor, mean | 12.30 [10.70, 13.94] | 25.46 [22.56, 28.68] | 33.96 [30.72, 37.18] |
| Floor, median | 13 | 24 | 33 |
| Difference from `direct` | | +13.16 [+10.10, +16.34] | +21.66 [+18.04, +25.16] |
| Reached floor 16 | 19 | 44 | 50 |
| Act 1 clears | 8, 16% | 33, 66% [52%, 78%] | 42, 84% [71%, 92%] |
| Wins | 0 | 1, 2% [0.4%, 10.5%] | 3, 6% [2.1%, 16.2%] |
| Time per game, median | | 1 s | 35 s |

Both differences p < 0.001. More search helps: +8.50 floors [+5.44, +11.78], p < 0.001.

- **Not a fair opponent.** It searches exact copies of the fight, random number generators included,
  so it knows the draw order and every coming shuffle, enemy move and random effect
  (`BattleScumSearcher2.cpp`). Never quote its score without saying this.
- **It is only strong in fights.** Outside them it uses fixed rules, and it picks its path on the map
  at random (`stepOutOfCombatPolicy`), often shop and rest site actions too. So the gap to the LLM
  comes from fighting, in spite of random paths.
- **There is a lot of room above the LLM** in the same game and on the same seeds.
- How much of its strength comes from the hidden information is unknown.

**For SFT:** the bot's fights could teach the LLM, but its map choices shouldn't. Its moves may
depend on information the LLM never sees. It also doesn't report its moves to Python yet.

## 2026-12-29: a fair search bot, a candidate teacher for SFT

**Why.** The engine's bot picks moves using information the LLM never gets. Examples from it would
teach moves that make no sense given the prompt.

**Method** (determinization, also called perfect information Monte Carlo; find the literature to
cite). For every move, `FairSearch.cpp`:

1. copies the fight 10 times and draws the hidden part of each copy again: the draw pile's order and
   the seeds of all six random number generators;
2. runs the engine's own tree search on each copy with a tenth of the simulations;
3. scores each move by the best result found after it, averaged over the copies, and plays the top
   one. Then it starts over: no plan is carried to the next move.

The best result is used, not the average one, because the engine's search explores very widely (its
constant is 3 * sqrt(2) on values scaled to about 0..1). Its averages would mostly reflect random
play. That is an argument from the code; the alternative was not tested.

Outside fights it plays exactly like the engine's bot: fixed rules, and random paths on the map.
Bosses get 3 times the simulations.

**Checks**

| Check | Result |
|---|---|
| Fairness: same visible fight, other draw order and luck | exactly the same answer in every test fight; the cheating search does notice |
| Game rules unchanged: 300 `random-test` games replayed on the new engine | all 14,842 prompts and results identical (recorded on Linux, replayed on Windows) |
| The original bot unchanged: `search-dev-1k` replayed | all 50 games identical |

**Results**, 50 dev seeds, all finished, commit `ce58714`, engine `312dbe4`

| | `search-dev-fair-1k` | `search-dev-fair-10k` |
|---|---|---|
| Simulations per move, 10 versions together | 1,000 | 10,000 |
| Floor, mean | 23.74 [21.36, 26.06] | 25.04 [22.44, 28.04] |
| Floor, median | 23 | 23 |
| Reached floor 16 | 47 | 49 |
| Act 1 clears | 32, 64% [50%, 76%] | 30, 60% [46%, 72%] |
| Wins | 0 | 1 |
| Time per game, median, 6 at once | 4 s | 41 s |
| Minus `llm-dev-direct` | **+11.44 [+8.76, +13.80], p < 0.001** | **+12.74 [+9.86, +15.91], p < 0.001** |

| Other comparisons | Floors |
|---|---|
| fair 10k minus fair 1k | +1.30 [-1.16, +4.72], p = 0.57 |
| fair 1k minus cheating 1k | -1.72 [-5.06, +0.44], p = 0.31 |
| fair 10k minus cheating 50k | **-8.92 [-12.10, -6.34], p < 0.001** |

- **Fighting well without hidden information is enough to get about twice as far as the untrained
  LLM.** So the bot is a usable teacher for fights.
- **Ten times the simulations made no measurable difference** (effects of about 3 floors can't be
  ruled out). The cheap setting is enough to start with, at about 4 seconds per game.
- **The full-strength cheating bot is clearly better.** Knowing the future probably explains much of
  that, but the two also differ in simulations and in planning up to 15 moves ahead, so this is not
  a clean measurement of what hidden information is worth.
- p-values in this entry are not corrected for the number of comparisons.

**Side notes**

- Known weakness of the method: each copy is searched as if its future were known, so the bot
  overrates moves that only pay off if you know what comes, and never plays to gain information.
- Nothing is remembered: a card put on top of the draw pile (Headbutt, Warcry) is shuffled in again.
  That matches the LLM, which has no memory either. With Frozen Eye a player could see the order;
  neither the bot nor the prompt uses that.
- For Gambling Chip and "exhaust any number" choices the engine only offers "choose none".
- The bot values an unused potion as 4 HP at the end of a won fight. That preference would be
  passed on to the LLM.
- The search counts equal cards next to each other in hand as one move. The prompt's keys do too.
- Only the engine fork changed. The Docker image still contains the engine from `22aafe9`; that is
  fine for LLM runs, since the rules are the same. But `meta.json` reads the engine version from the
  checkout, so future Docker runs will say `312dbe4` until the image is rebuilt.

## 2026-12-29: the prompt leaks part of the draw order

Found while testing the fair bot. **This affects every LLM run so far, `baseline-v1` included.**

The prompt is meant to hide the draw pile's order. But the line "Draw pile contents: 2x Strike, 1x
Bash, ..." lists the card types in the order they first appear in the pile, from the bottom up
(`_counted` in `env/render.py`). The type listed last is therefore often the next card.

Measured on 120 random games, 4,416 fight states with at least two card types left:

| The next card is | Actual | If the order said nothing |
|---|---|---|
| the type listed last | 60.8% | 28.6% |
| the type listed first | 21.0% | 38.1% |

- **Effect on the results: unknown.** The untrained model isn't told about the pattern, so it seems
  unlikely to use it, but that wasn't tested. The random and search runs don't read the prompt.
- **After training it matters more:** GRPO in particular could learn to exploit it.
- Not fixed when this was written; see `baseline-v2` below.
- The discard pile has the same ordering, but its order is visible to a player anyway.

## Frozen setup `baseline-v2` and its plan

**Written before any v2 run on the test seeds.** Git tag `baseline-v2`, configs in
`configs/frozen_v2/`. Replaces `baseline-v1` as the setup to compare trained models with. The v1
results stay on record.

**What changed: only the text the model reads.** All settings equal v1 (tested).

- The draw pile's contents are listed alphabetically.
- A second, rare leak of the same kind: Secret Weapon and Secret Technique listed the cards to pick
  from in pile order. Now alphabetical too. It came up in 1 decision of the 900 v1 LLM games.
- Tests: redrawing everything hidden leaves the whole prompt, options included, unchanged. And the
  state text of 10 random games is now pinned by hash, which the v1 freeze lacked.
- Replaying the 300 `random-test` games gave the same games, and prompts that differ only in the
  order within that one line. So `random-test` doesn't need a new run.
- Same model revision and Docker image as v1 (its engine is `22aafe9`; `meta.json` will say
  `312dbe4`, which it reads from the checkout). The rules are identical.

**Runs on the 300 test seeds:** `llm-test-direct-v2`, `llm-test-direct-drop-v2`, `llm-test-v2`.

**Comparisons:** the same four as for v1, again with a Holm correction, using `random-test`. These
are the new numbers of record, whatever comes out.

**Secondary:** each run against its v1 version, to see whether the leak mattered. Expected: no
measurable difference, because the untrained model isn't told about the pattern.

**To disclose:** the test seeds are played a second time. The change fixes an error and was not
chosen by its score: no LLM game had been played with the new text when this was written.

## 2026-12-30: baseline of record with the leak fixed, 300 test seeds

Setup `baseline-v2`, commit `0abec5f`, clean checkout, one session per run, no resumes, all games
finished. Wall time with model loading: 45 minutes for `direct`, 42 for the control, 174 for
reasoning. `random-test` is the v1 run (see the plan above for why that is valid).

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

Largest of the four p-values, after correction: 0.00062.

**Did the leak matter?** (secondary, uncorrected)

| v2 minus v1 | Floors | p | Better / tied / worse |
|---|---|---|---|
| `direct` | -0.09 [-0.44, +0.23] | 0.79 | 52 / 201 / 47 |
| drop | +0.21 [-0.20, +0.65] | 0.42 | 76 / 153 / 71 |
| reasoning | -0.06 [-0.63, +0.51] | 0.92 | 121 / 71 / 108 |

- **No measurable effect of the leak on the untrained model's floor, as predicted.** The intervals
  rule out a change of more than about 0.4 to 0.65 floors, not a smaller one.
- **All four v1 conclusions hold**, with the same signs and all p < 0.001.
- **How the lead of `direct` splits is less certain than v1 suggested.** Random moves explain 0.69 of
  2.14 floors here (about a third), 1.00 of 2.17 in v1 (about half). The intervals overlap. Say
  "a third to a half" in the paper, with v2 as the number of record. The control also dropped slightly
  fewer answers than reasoning lost this time (7.5% vs 8.2%), so it slightly understates that part.
- v1 against v2 is close to a repeat of the LLM runs, which we didn't have before. Means moved by at
  most 0.21 floors, although 99 to 229 of the 300 seeds ended on another floor. So single seeds are
  noisy, the means are stable. It is not a pure repeat, since the text changed.
- Act 1 clears (secondary, uncorrected): reasoning clears fewer than `direct`, p = 0.013, and than
  drop, p = 0.003. Drop vs `direct`, 17 vs 14, p = 0.68: no difference.

**Where the games end**

| | random | reasoning | drop | `direct` |
|---|---|---|---|---|
| Act 1 elite | 25 | 149 | 120 | 115 |
| Other act 1 battle | 274 | 105 | 88 | 71 |
| Act 1 boss | 0 | 42 | 73 | 95 |
| Act 1 event | 1 | 1 | 2 | 5 |
| Act 2 | 0 | 3 | 17 | 14 |

- Elites are still the largest single cause of death: 38 to 50% of LLM games.
- **Unexplained: reasoning died to elites 149 times, 120 in v1** (exact McNemar p = 0.018). `direct`
  and drop barely moved (115 vs 112, 120 vs 118). Noticed after the fact, among several things looked
  at, and not significant after correcting for these three alone. Probably chance; don't build on it.
- Reasoning fails most on rest sites (53 of 317, 16.7%) and maps (149 of 1113, 13.4%), against 8.1%
  in battles, as in v1. 1580 unusable answers were cut off at max_tokens, 1125 ended by themselves.
- No game was cut off at 2000 steps. The longest had 644.

**Data fix:** `last_enemies` in `per_seed.csv` listed every enemy twice in all earlier rows, because the
export script matched the name in both the enemy list and the status section. Corrected in all 2,482
affected rows; no other column changed. No reported number used the doubled names.

## 2026-12-30: recording SFT examples, a 20-game pilot

`training/record_sft.py`, commit `f8cc24d`, engine `83edd52` (adds `Agent.step` and `Agent.seed`; 8 of 8
replayed `search-dev-fair-1k` games were identical). The fair bot (1,000 simulations per move, 3,000 for
bosses, 10 worlds) plays, and each fight decision is saved as the `baseline-v2` `direct` prompt plus the
bot's move. Training seeds only (below 1,000,000): the pilot is 100000 to 100019, in `data/sft/pilot`,
not in git. `git_dirty` is true only because of a comment in the Dockerfile.

| Pilot | |
|---|---|
| Examples | 3,640 from 20 games, no two prompts the same, mean floor 20.9 |
| Act 1 / act 2 | 66% / 34% |
| Normal / elite / boss / event fights | 67% / 16% / 16% / 0.5% |
| Moves | 89% play a card (Strike 26%, Defend 17%, Bash 6%), 5.7% end turn, 3% potion |
| Tokens, prompt and answer together | median 1,528, 95% under 1,771, max 2,043. The answer is 14 (max 19) |

**How clear the bot's choices are.** 100 points are 1 HP left at the end of a won fight.

| Best move compared with the second best | Share |
|---|---|
| Less than 0.25 HP better | 20% |
| 0.25 to 1 HP | 21% |
| 1 to 3 HP | 23% |
| 3 HP or more | 20% |
| Best score below 1,000: the bot wins in few or none of the worlds | 15% |

- **At least 41% of the labels are near-ties,** where the bot's pick is partly search noise. One example
  ends the turn with 1 energy and three Strikes in hand, for 0.4 HP. The scores are saved, so this can be
  filtered later without recording again. Keeping only 1 HP or more leaves 1,583 examples (43%).
- In hopeless fights the scores are on another scale (damage dealt, not HP), so they need their own rule.

**A limit of the action keys:** Strike and Strike+ in one hand share the key `play_card:STRIKE_RED->0`,
which plays whichever comes first. Every LLM run has this limit. The recorder scores what a key really
plays; the bot's top move had no key of its own in 0.8% of decisions (28 of 3,640).

**Does the recorder play as well as the engine's own loop?** A first check on the 50 dev seeds gave 20.50
against 23.74 (-3.24 [-6.18, -0.32], p = 0.03). So both were played on 100 training seeds, 600000 to
600099, with and without a per-game seed for the bot's random choices outside fights:

| Mean floor | Engine | Recorder | Difference |
|---|---|---|---|
| Path not seeded | 22.22 | 21.75 | -0.47 +- 1.31, p = 0.54 |
| Path seeded (used for recording) | 23.81 | 22.64 | -1.17 +- 1.38, p = 0.09 |

- **No sign of a serious fault.** The dev gap was probably mostly chance. A small loss of up to about
  2.5 floors can't be ruled out; the shared keys would be one reason for it.
- Without `Agent.seed`, every game used the same random numbers outside fights. That also applies to
  the search runs on the dev seeds above.
- The dev games were only used for this check. None are saved as examples.

## 2026-12-30: the full SFT recording, 1,000 games

`python -m training.record_sft --name full --games 1000 --first-seed 200000 --jobs 5`, commit `fe17f7d`,
engine `83edd52`, same settings as the pilot. Seeds 200000 to 200999, one session, all games finished.
358 MB in `data/sft/full`, not in git. `git_dirty` again only because of the Dockerfile comment.

| | |
|---|---|
| Examples | 193,373 (30 to 846 per game) |
| Bot's floor, mean and median | 22.22 and 22; 539 act 1 clears, 4 wins |
| Act 1 / 2 / 3 | 64.7% / 32.6% / 2.7% |
| Normal / boss / elite / event fights | 67.0% / 17.6% / 14.8% / 0.5% |
| Moves | Strike 23.7%, Defend 15.8%, Bash 6.3%, other cards 41.5%, end turn 6.2%, potions 3.0% |
| Best move without its own key | 0.8% |
| Tokens, prompt and answer | median about 1,560, max 2,576 (all long prompts, a sample of the rest) |

| Best move compared with the second best | Examples | Share |
|---|---|---|
| Less than 0.25 HP better | 38,334 | 19.8% |
| 0.25 to 1 HP | 42,155 | 21.8% |
| 1 to 3 HP | 44,945 | 23.2% |
| 3 HP or more | 38,415 | 19.9% |
| Best score below 1,000 (mostly losing) | 29,524 | 15.3% |

- Checked for every example: the answer is the top-scored key and is offered in its own prompt. No seed
  is a dev or test seed. 26 prompts are repeats, 6 of them with a different answer.
- Keeping gaps of 1 HP or more leaves 83,360 examples with almost the same mix of moves and acts, but
  fewer boss examples (11.0% instead of 17.6%), because many of those are in the losing group.
- Games that go further give more examples, so good runs count for more than bad ones.

## 2027-01-01: overfit test and adapter loading, before the first real SFT run

Two checks of the training pipeline, not results about the game.

- **Overfit test.** `training/sft.py` at `68ab26d` with 50 training examples, 20 epochs and no
  validation; everything else as committed (LoRA r 16, learning rate 1e-4, 8 examples per update, 140
  updates). The loss fell from 0.116 to 0.00005, with every answer token right from epoch 10. 19 minutes.
- **Loading it in the eval.** `policy.adapter` / `--adapter`, commit `fbffd48`. How often the greedy
  answer is exactly the recorded one:

| | the 50 training examples | 200 validation examples |
|---|---|---|
| untrained | 16 (32%) | 71 (35.5%) |
| overfit adapter | 50 (100%) | 94 (47%) |

- So the adapter vLLM plays is the one that was trained. The validation column is a side result: one
  tiny run, and agreeing with the bot is not the same as playing better.
- Four games with the overfit adapter on training seeds 600000-600003 ran through the normal eval.
  Too few to say anything about strength.
- **A difference from the baseline setup:** with an adapter vLLM gets 80% of the GPU memory instead of
  70%. At 70% it once had too little left to start. This affects batching and speed, not the settings
  the model plays with; without an adapter nothing changed.

## 2027-01-01: `sft-v1`, the first real SFT run (5,000 examples)

`python -m training.sft` at commit `fbffd48`, run from a clean copy of it. 5,000 training examples, 1 epoch, 625 updates of
8, 200 validation examples; LoRA r 16, alpha 32, dropout 0.05, learning rate 1e-4. 1 h 40 min on the RTX
4060. Adapter in `data/sft/output/sft-v1`, not in git. No games played with it yet.

| update | 100 | 200 | 300 | 400 | 500 | 600 | 625 |
|---|---|---|---|---|---|---|---|
| validation loss | 0.0827 | 0.0806 | 0.0809 | 0.0830 | 0.0820 | 0.0798 | 0.0798 |

Greedy answer exactly the bot's move, on 1,000 validation examples (the 200 above are among them):
untrained 398 (39.8%), `sft-v1` 495 (49.5%).

- **It learned something, but less than hoped.** Agreement rose by 9.7 points. The validation loss was
  almost flat after update 100. It includes the fixed JSON in every answer, so it understates changes.
- **More data may not be what it needs.** The overfit adapter, trained on only 50 examples, already agreed
  on 94 of 200 (47%, against 35.5% untrained on the same 200). Not directly comparable with the 49.5%, which
  is on a larger set, but it suggests that most of the gain comes very early.
- **Limits of the number.** The 1,000 examples come from 50 games, so they are not independent and no
  interval is given. They are only the clear-cut fights (the training filter). A different move
  isn't always a bad one, and agreement is not playing strength: only games can show that.

### Plan for `sft-v1` on the 50 dev seeds (written before any game)

Two runs with `configs/frozen_v2/direct.yaml` on `configs/seeds/dev.txt`: `dev-direct-v2` (untrained) and
`dev-sft-v1` (`--adapter data/sft/output/sft-v1`). The untrained one is new because the earlier dev run used the
v1 state text. Main comparison: mean floor, paired by seed, `sft-v1` minus untrained. 50 seeds only show
differences of about 1 floor, so no clear difference does not mean no effect.

## 2027-01-01: `sft-v1` on the 50 dev seeds

`dev-direct-v2` and `dev-sft-v1`, as planned above, commit `0cfe90d`. 25 minutes for both. All games finished.

| | untrained `direct` | `sft-v1` |
|---|---|---|
| mean floor | 11.66 [10.26, 13.08] | 13.82 [12.38, 15.20] |
| act 1 cleared | 3 of 50 | 11 of 50 |
| wins | 0 | 0 |
| dead by floor 8 | 20 | 12 |
| invalid answers | 0.1% | 0.0% |

**Main comparison: +2.16 floors [+0.36, +3.98], p = 0.030.** Further on 26 seeds, the same on 12, less far
on 12. Act 1 clears alone: p = 0.057. The interval is wide: the real gain could be small. One training run,
one sampling seed.

What changed in its play (looked at after the result, so descriptive only):

- **It hoards potions.** It used 29 in 50 games, the untrained model 157. It died holding 2.16 potions on
  average; the untrained model always died with 0. All 1,244 turns it chose to end had a potion as the
  only other thing to do besides ending the turn (or discarding a potion).
- **The bot is not like that.** It took a potion action in 1,482 of the 10,200 recorded decisions where one
  was legal (15%; every fourth example checked). A likely cause, untested: potions are the less common answer
  each time, and sampling close to greedy (top_p 0.2) turns "sometimes" into "almost never".
- **It blocks less.** With an enemy attacking and Defend playable, it played Defend 16% of the time. Untrained
  40%, the bot 30%. So it went past the bot, maybe for the same reason.
- **Forced moves fell from 24.5% to 11.0% of steps** because of the potions: with one left, ending the turn is
  no longer the only legal move.

### Plan: `sft-v1` with top_p 1.0 (written before any game)

`dev-sft-v1-top-p1`: same adapter, seeds and settings as `dev-sft-v1`, only `top_p` 1.0 instead of 0.2
(temperature stays 1.0). Tests the guess that near-greedy sampling causes the potion hoarding and the low
blocking. Main comparison: mean floor, paired by seed, against `dev-sft-v1`. Also: potions used (29 before),
potions held at death (2.16), Defend when attacked (16%). If it helps, the untrained model gets the same
setting before the two are compared again.

## 2027-01-01: `sft-v1` with top_p 1.0, clearly worse

`dev-sft-v1-top-p1`, as planned above, commit `735714d`. All 50 games finished.

| | `sft-v1`, top_p 0.2 | `sft-v1`, top_p 1.0 |
|---|---|---|
| mean floor | 13.82 [12.38, 15.20] | 9.30 [8.24, 10.44] |
| act 1 cleared | 11 of 50 | 0 of 50 |
| dead by floor 8 | 12 | 27 |
| invalid answers | 0.0% | 1.0% |
| potions used | 29 | 62 |
| potions held at death | 2.16 | 0.06 |
| Defend when attacked and playable | 16% | 25% |

**Main comparison: -4.52 floors [-6.12, -2.92], p < 0.001.** Less far on 39 seeds, further on 8.

- **The guess about the habits holds up, the fix doesn't.** With top_p 1.0 potions get used and Defend moves
  towards the bot's 30%. But sampling every unlikely move also brings in many bad ones: it
  ended 42 turns by choice with a targeted card still playable (0 before).
- **top_p stays at 0.2.** It also lost to untrained `direct` at top_p 0.2 (-2.36, p = 0.018), but that compares two
  changes at once. The untrained model was not run at 1.0, so this says nothing about training.
- Values in between were not tried. Picking the best of several on the same 50 seeds would bias the result.

### Plan: `sft-v2`, more potion moves in the training data (written before training)

`python -m training.sft --name sft-v2 --potion-share 0.1`: 5,000 examples as for `sft-v1`, but 500 of them use a
potion instead of 145 (2.9%). 4,645 examples are the same in both; validation set and settings are identical.
Aim: make the potion the most likely answer where the bot uses it, so that it gets played at top_p 0.2.

Then `dev-sft-v2`: the 50 dev seeds, settings as `dev-sft-v1`. Main comparison: mean floor, paired by seed, `sft-v2`
minus `sft-v1`. Also: potions used (29 before) and held at death (2.16), Defend when attacked (16%). Known
risk: 10% is more than the bot's own rate, so it may waste potions. These seeds have now been used for several
choices, so a gain here needs the test seeds to confirm it.

## 2027-01-01: `sft-v2`, trained on more potion moves

Trained and played as planned above, commit `5b39bef`. Training 1 h 40 min, validation loss 0.0809 at the end (`sft-v1`:
0.0798). `dev-sft-v2`: all 50 games finished.

| | untrained `direct` | `sft-v1` | `sft-v2` |
|---|---|---|---|
| mean floor | 11.66 [10.26, 13.08] | 13.82 [12.38, 15.20] | 14.96 [13.30, 16.58] |
| act 1 cleared | 3 of 50 | 11 of 50 | 14 of 50 |
| dead by floor 8 | 20 | 12 | 11 |
| potions used | 157 | 29 | 185 |
| potions held at death | 0 | 2.16 | 0.38 |
| Defend when attacked and playable | 40% | 16% | 17% |

**Main comparison, `sft-v2` minus `sft-v1`: +1.14 floors [-0.06, +2.46], p = 0.118.** Further on 20 seeds, the same on
19, less far on 11. Not a clear difference. Against untrained `direct`: +3.30 [+1.44, +5.16], p = 0.002;
act 1 clears p = 0.007.

- **The hoarding is mostly gone**, which was the aim. 185 potions used, and never more than 1 left at death.
- **Whether that makes it play better is open.** The direction is right, but 50 seeds can't settle a gain of
  this size, and these seeds have been used for several choices.
- **It still blocks less than the bot** (17% against 30%). The potion change was not meant to fix that.
- **No sign of saving potions for hard fights was checked.** It may be using them too early.

### Plan: `sft-v3`, four times the data (written before training)

`python -m training.sft --name sft-v3 --potion-share 0.1 --n-train 20000`: the 5,000 examples of `sft-v2` plus 15,000 more,
still 10% potion moves. One epoch, so 2,500 updates instead of 625, with the learning rate falling to 0 over
the whole run. Validation set and all other settings are the same.

Then `dev-sft-v3`: the 50 dev seeds, settings as `dev-sft-v2`. Main comparison: mean floor, paired by seed, `sft-v3`
minus `sft-v2`. Also: Defend when attacked (17% before, the bot 30%), potions used (185) and held at death (0.38).
Doubt noted beforehand: validation loss barely moved after the first few hundred updates in `sft-v1` and `sft-v2`.

## Limits to state in the paper

- **The `baseline-v1` prompt leaks part of the draw order.** Fixed in `baseline-v2`. The dev runs that
  the prompt was chosen on had the leak too. No measurable effect on the untrained model.
- **The test seeds were played twice** by the LLM, v1 and v2. The second time fixed an error and
  changed no conclusion.
- **The score includes random moves.** 7.8% of the reasoning run's choices were random fallbacks (8.2%
  in v2).
- **One model, one sampling seed, one drop pattern.** The intervals cover luck between seeds, not
  between repeated runs of the LLM.
- **Dev seeds.** Prompts were chosen on these, which biases dev numbers upwards. Headline numbers
  come from the 300 test seeds. Those will be reused after training, so never tune on them.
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

- The 300 test seeds after SFT and after GRPO, with `baseline-v2` settings and new weights.
