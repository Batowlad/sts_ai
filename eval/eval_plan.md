# Eval plan

How the eval harness is built, in what order, and how to read its numbers. What to
measure (outcome metrics, prompt-switch ablations) is in `eval/metrics.md`; this file is
the machinery and the statistics behind it.

## What an eval is

Not a benchmark score: a frozen experiment.

- **A frozen policy**: model, checkpoint, prompt variant, sampling params.
- **A frozen list of held-out seeds.**
- Play every seed to the end, write **one row per game**, then compute statistics over
  the rows.

Agent benchmarks (BALROG, the NetHack ones) work the same way. Everything below is about
making those rows trustworthy and the comparison between two sets of rows fair.

It comes in three layers, cheapest first:

1. **Decision-level suite.** A few hundred saved states with a known-good answer: lethal
   on board, block or die, a card you can't afford, rest vs smith at low HP. Scored as %
   correct. Cheap, low noise, and it says *why* the policy fails. Built later (see the
   last section).
2. **Full-run eval.** The headline number. Expensive and noisy. This is what the build
   order below produces.
3. **Training-time eval** (Stage 8). A small fixed seed set every N steps for the
   learning curve, plus collapse diagnostics: action entropy, invalid-output rate,
   reasoning length.

## Status

| Step | What | State |
|---|---|---|
| 0 | `env/` prerequisites | done (2026-11-10) |
| 1 | One episode, random policy | done (2026-12-21) |
| 2 | Crash-safe storage | done (2026-12-21) |
| 3 | Lockstep batching, worker processes | done (2026-12-27) |
| 4 | Seed files | done (2026-12-22) |
| 5 | `eval/metrics.py` | done (2026-12-22) |
| 6 | CLI and config | done (2026-12-27) |

## Build order

Get it working end to end with the random policy before the LLM touches it. The
plumbing then gets debugged on free, fast games, and the random agent is the first
baseline.

### Step 0: `env/` prerequisites (done)

- **Seeded games.** `GameInterface(character, seed, ascension)`, defaults
  `IRONCLAD, 42, 0`. `reset(seed=...)` starts a new run; a bare `reset()` replays the
  same seed. Both used to be hardcoded to seed 42, so every "game" was the same game.
- **Run over vs fight over.** `gi.done` and `gi.run_outcome` read `gc.outcome`, the
  run's result. A fight's result is `bc.outcome` (`Observation.combat.outcome`), where
  `PLAYER_VICTORY` is one battle won. `step()` now raises `RuntimeError` once the run is
  over: a loss leaves gc on the BATTLE screen with bc exited, and `step()` would have
  started a new fight for a dead character.
- **Parse without stepping.** `parse_decision(text, legal_keys) -> key` is pure. It
  raises `ActionFormatError` for no JSON, a malformed object, or a key outside
  `legal_keys`. The runner calls it, then calls `gi.step(key)` itself, so it knows the
  key that was played and can tell a policy mistake from an engine failure.
  `parse_structured_action(text, gi)` still exists as parse-check-step, and now returns
  the key.

Tests: `test_seed_picks_the_game`, `test_done_reads_the_run`,
`test_parse_decision_needs_no_engine` in `tests/test_typed_layer.py`.

### Step 1: one episode, random policy (done)

Fix the policy interface first, batched from day one even when the batch is 1:

```python
@dataclass(frozen=True)
class Query:                    # one game's pending decision
    seed: int
    step: int
    state_text: str             # render(obs)
    legal_text: str             # gi.legal_actions()
    legal_keys: frozenset[str]

@dataclass(frozen=True)
class Completion:
    text: str
    prompt_tokens: int
    completion_tokens: int

class Policy(Protocol):
    def act_batch(self, queries: list[Query]) -> list[Completion]: ...
```

- `RandomPolicy` returns `'{"action": "<random legal key>"}'` as text, so random games
  go through the same parser as the LLM. The parser is exercised on every step, and
  swapping in the LLM changes nothing else.
- Seed each random choice from `(policy_seed, game seed, step)`, e.g.
  `random.Random(f"{policy_seed}:{q.seed}:{q.step}")`. Then a result never depends on
  which games happened to share a batch, which the determinism check below relies on.
- The current `agent/llm_policy.Policy.act` becomes `act_batch`: one
  `llm.generate([...])` call over every query.

`run_episode(seed, policy, cfg) -> (GameRecord, list[StepRecord])`. The loop:

1. If `gi.done`: finished.
2. `opts = gi.legal_action_options()`. Empty while not done: `engine_error`.
3. Build the `Query`, get the `Completion`.
4. `key = parse_decision(text, {o.key for o in opts})`. On `ActionFormatError`, apply
   the invalid-output rule (step 3 below) and count it.
5. `gi.step(key)`. Anything raised here is `engine_error`, not the policy's fault.
6. Log the step. Past `max_steps`: `truncated`.

Put the runner where both callers can reach it, e.g. `agent/runner.py`.
`data/collect_rollouts.py` becomes a thin wrapper that runs it on training seeds: eval is
rollouts on held-out seeds with no training, so there is one loop, not two.

Built as `agent/interface.py` (`Query`, `Completion`, `Policy`), `agent/random_policy.py`
and `agent/runner.py`. The runner's `Episode` splits the loop into `query()` and `apply()`
so step 3 could advance many games per policy call (step 3 then moved the engine half
into `Game`). `data/collect_rollouts.py` is still a
stub.

Checked with 50 random games (seeds 100-149, one process each): all finished, no wins,
median floor 3, mean 3.7, max 13. Tests: `tests/test_runner.py`. Play one with
`python -m agent.runner --seed 7`.

### Step 2: crash-safe storage (done)

```
results/<run_id>/
  config.yaml     # the resolved RunConfig
  meta.json       # git sha, sts_lightspeed submodule sha, vllm version, GPU, dtype
  games.jsonl     # one GameRecord per finished game
  steps.jsonl     # every StepRecord
```

- Append each game as it finishes, not at the end of the run.
- Resume: read `games.jsonl` on start and skip seeds already in it. A crash or a
  reboot then costs one game, not three hours.
- `steps.jsonl` is the SFT data source too, so keep it complete (prompt, raw output).

Built as `RunStore` in `agent/storage.py`. A game's steps are written before its
`games.jsonl` line, so a crash only leaves a tail that the next open cuts off. Resuming
with a different config or policy is refused; a different commit or vLLM version is a
warning, and `meta.json` lists the versions of every session. One writer per run.

A seed that hangs the engine is recorded as `timeout` by step 3, so resuming skips it.

Checked by killing a 50-game run three times and resuming: same games and steps as an
uninterrupted run. Tests: `tests/test_storage.py`.

### Step 3: lockstep batching and worker processes (done)

Only after step 1 works.

```
live = start K games          # K = concurrency, start at 32
while live or queue:
    queries = [query(g) for g in live]
    completions = policy.act_batch(queries)
    for g, c in zip(live, completions):
        parse -> step (or fallback) -> log
        if g finished: write its GameRecord, start the next seed from the queue
```

- Refill as games end, so the batch stays full when short games finish early.
- **One game per worker process.** The engine can hang forever inside a C++ call
  (seen on seed 1 around step 65), and Python can't interrupt that. The main process
  sends a key over a `multiprocessing` Pipe and waits with `conn.poll(timeout)`. On
  timeout: kill the worker, record `timeout`, move on.
- Start the workers **before** constructing vLLM's `LLM`, or use the `spawn` context.
  Forking a process that has already initialised CUDA breaks.
- **Invalid-output rule.** Start with "fall back to a random legal key and count it";
  put "retry up to N times" behind a config switch for later. Whichever is used is part
  of the eval spec and goes in the config.
- **Forced moves.** With one legal key there is nothing to decide, so it is played without
  asking the policy and logged with `forced: true` and an empty output. Leave those steps out
  of SFT/GRPO data. Rates and tokens are per choice, i.e. over the other steps.
- vLLM prefix caching (on by default in recent versions; check) stores the system
  prompt once for every game, since it is the same prefix on every query.

Built as `play_seeds()` in `agent/parallel.py`. `Game` (engine) runs in the worker and
`Episode` (parsing, logging) in the main process, so a killed worker loses no records. A
worker process plays one game at a time and is reused for the next; it is only replaced
after a hang or a crash. Workers are always spawned, so the script calling `play_seeds()`
must import vLLM inside `main()`.

Checked on Windows with 32 workers: 845 random games in 42 s, all finished, slowest round
0.08 s against the 30 s timeout. The seed 1 hang above no longer reproduces, probably since
each fight gets a fresh BattleContext, so hangs and crashes are only tested with simulated
ones (`tests/test_parallel.py`). Not run on Linux/Docker yet.

### Step 4: seed files (done)

Generate once, commit, never edit:

- `configs/seeds/dev.txt`: ~50 seeds. Iterate prompts and encodings on these.
- `configs/seeds/test.txt`: ~300 seeds. Touched rarely; writeup numbers only.

Draw both from a range training never uses, e.g. eval seeds >= 1,000,000 and training
seeds below. Tuning a prompt until the test set looks good is overfitting to it.

`eval/seeds.py` has the draw, `load_seeds()` and `EVAL_SEED_MIN`. A test fails if either
file is edited. Nothing enforces the training side yet: `data/collect_rollouts.py` should
reject seeds >= `EVAL_SEED_MIN` once it exists.

### Step 5: `eval/metrics.py` (done)

Pure functions over the `games.jsonl` rows, no engine and no model.

- `summarize(games)`:
  - counts per status
  - win rate with a Wilson interval: `scipy.stats.binomtest(k, n).proportion_ci(method="wilson")`
  - floor reached: median, and mean with a bootstrap interval (`scipy.stats.bootstrap`)
  - Act 1 boss kill rate
  - invalid and fallback rates
  - tokens per choice and per run
- `compare(a, b)`, joined on seed:
  - per-seed floor difference: bootstrap interval on the mean difference, plus
    `scipy.stats.wilcoxon`
  - wins: exact binomial test on the *discordant* pairs (won in one arm, lost in the
    other). That is exact McNemar, without adding statsmodels.

Test these on fake data with a known answer before pointing them at real runs.

Unfinished games are not dropped: they score the floor they reached and count as not won.
Tests: `tests/test_metrics.py`, including a simulated check that comparing a policy with
itself comes out significant about 5% of the time.

First look on real games (50 pairs, seeds 100-149, not the dev set): random vs random
with another policy seed, floor difference -0.36 [-1.28, 0.46], p = 0.56; random vs always
the first legal key, -2.68 [-3.54, -2.02], p < 0.001. The checks of record, under "Testing the
eval itself", ran later on the dev seeds: `eval/results.md`.

### Step 6: CLI and config (done)

- An `eval:` section in `RunConfig`: seeds file, concurrency, step timeout, invalid-output
  rule, output dir. Pydantic rejects typos. `max_steps` stays in `rollout:`, since eval and
  rollouts share the runner and two copies would drift apart.
- `python -m eval.evaluate --name random-dev`, with `--config`, `--seeds`, `--limit N`,
  `--concurrency`, `--policy`, `--policy-seed` and `--prompt` to override. The same command again resumes.
- `python -m eval.compare results/A results/B`: both summaries, the paired differences, and
  which settings and versions differ between the two runs.

A resume may change `concurrency` and `out_dir`, which don't affect how games turn out;
anything else that does is refused. `policy.kind: llm` plays `agent/llm_policy.py`, which
`make_policy()` in `eval/evaluate.py` loads; it needs vLLM, so run it in Docker. Tests: `tests/test_eval_cli.py`.

## Records

Start small; add a field when a question needs it.

**`GameRecord`**: seed, status, outcome, floor, act, final HP / max HP, steps, invalid
count, fallback count, forced count, prompt tokens, completion tokens, wall time. Later: the fight
you died in, HP entering each boss.

**`StepRecord`**: seed, step, screen, prompt text, raw output, chosen key, valid?,
fallback?, forced?, finish reason, token counts.

**`status`** is one of:

| status | meaning |
|---|---|
| `finished` | `gi.done`; outcome is `PLAYER_VICTORY` or `PLAYER_LOSS` |
| `truncated` | hit `max_steps` (a policy stuck in a loop) |
| `engine_error` | `step()` raised for a legal key, or no legal options while not done |
| `timeout` | the worker didn't answer in time (engine hang) |

Never drop the non-`finished` games silently. If hangs correlate with how a policy
plays, dropping them biases the comparison; report the counts next to every result.

## Statistics

- **Floor reached is the primary metric at first.** A base 1.5B model will win about
  0 of 200 runs, so win rate says nothing yet. Use floor reached (median and
  distribution) and Act 1 boss kill rate. Deaths cluster at elites and bosses, so the
  floor distribution is lumpy: bootstrap intervals, not mean ± SE.
- **Win rate needs many games.** 10/200 wins has a Wilson interval of [2.7%, 9.0%].
  Telling 5% from 10% with 80% power takes ~435 games per arm, unpaired.
- **Pair by seed.** The seed fixes the map, Neow and the encounter list, so two policies
  on the same seed largely face the same run even after their choices diverge. Compare
  per-seed differences; it removes most of the seed-to-seed noise.
- **Report the fallback rate beside every number.** If a bad parse falls back to a random
  legal key, a broken model looks exactly like the random agent.
- **Two noise sources: seeds and sampling.** Fix sampling params for eval and keep them
  identical across arms. vLLM is not bit-for-bit reproducible even at temperature 0
  (batch composition changes the numerics), so "reproducible" means the same
  distribution, not the same game.
- **Anchors.** The random policy is the floor. `sts.Agent` (MCTS, `ScumSearchAgent2`,
  `docs/slaythespire_api.md`) is a ceiling, not a fair opponent: it searches copies of the
  real game state, so it likely uses information a player doesn't have. Check before
  calling it a baseline.

## Testing the eval itself (all four passed 2026-12-27, see `eval/results.md`)

Before trusting any number from it:

- **A/A test.** The random policy twice on the same seeds, with different policy seeds.
  `compare` should find *no* significant difference. If it does, the stats or the pairing
  are broken. This is the most important check.
- **Determinism.** Same policy seed, run twice: identical `games.jsonl`. Proves the env
  side is reproducible.
- **Power check.** A crippled policy (always the first legal key) vs random should show a
  clear difference. Proves the harness can detect something.
- **Spot check.** Play one seed by hand in the REPL (`env/game_test.py`) and confirm the
  record matches: floor, outcome, where it died.

## Milestones

1. Step 0 (done).
2. Random policy, one game (done).
3. Random policy, 50 dev seeds, with the summary table: the random baseline (done).
4. A/A test passes (done).
5. Batching and workers (done).
6. LLM on 5 seeds, then 50.

## Metrics for the research question

For "does chain-of-thought survive RL", a reasoning-length plot isn't enough:

- **Consistency.** Does the action match what the reasoning concluded?
- **Intervention.** Truncate or corrupt the reasoning and see whether the action
  changes. If it doesn't, the reasoning is decoration. This is the setup of Lanham et
  al. (2023), *Measuring Faithfulness in Chain-of-Thought Reasoning*.

Track both over RL training, not just at the end.

## Later: the decision-level suite

- The engine is deterministic, so any state is reachable by replaying its seed plus the
  logged action keys from `steps.jsonl`. No save/restore needed.
- Pick states from real rollouts where the right move is unambiguous, and label them by
  hand. `sts.Agent` can label more automatically, with the hidden-information caveat
  above.
- Score % correct per category (lethal, survival, card pick, pathing). It's the
  cheapest way to see what a prompt or training change actually fixed.

## Hardware

As of 2026-11: RTX 4060 (8 GB), i7-7700K (4 cores / 8 threads).

- **Eval of a 1.5B model fits.** bf16 weights are ~3 GB. At
  `gpu_memory_utilization=0.7` that leaves ~2.5 GB of KV cache. Qwen2.5-1.5B needs
  ~28 KB per token (28 layers × 2 KV heads × 128 dims × K and V × 2 bytes), so ~85k
  tokens fit: a few dozen concurrent games. The CPU isn't the bottleneck; the engine is
  fast C++ and the model is the slow part.
- **Rough cost.** A 200-game Act 1-level eval should take hours, not days, *with*
  lockstep batching. Measure it. Expect ~5x once the agent survives into Acts 2-3.
- **Doesn't fit.** GRPO on 1.5B (policy, reference, optimizer state and generation in
  8 GB). 3B in bf16 (~6 GB of weights leaves almost no KV cache; a 4-bit 3B is a
  different model from the one you'd fine-tune).

What invalidates a baseline is changing the prompt, state text, parser or model
precision, not the GPU. So:

1. Now: build the harness and run small dev-set batches on this machine.
2. Don't run the 300-game baseline of record until prompt, state text and parser are
   frozen.
3. When the new machine arrives: same Docker image, run the dev set on both machines,
   and check the results agree within their intervals.
4. Run the baseline of record on the machine that will also eval the fine-tuned models,
   with the same vLLM version and dtype. Re-running it costs hours, so nothing done now
   locks anything in.

For the new machine, VRAM matters for training (>= 16 GB, ideally 24 GB); eval doesn't
need it.
