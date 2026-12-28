# Slay the Spire — LLM Policy with RL Fine-Tuning
### Full project plan, pipeline, structure, and skills reference

---

## 1. What this project is

An agent that plays *Slay the Spire* (a deck-building roguelike) where the **policy is a large language model** fine-tuned with reinforcement learning.

The loop: game state is serialized as text → the model reads it and outputs an action as text → the action is parsed and applied to the game → the model is fine-tuned via RL (GRPO/PPO) to win more games.

This is a scaled-down version of work frontier labs are doing right now — RL fine-tuning of LLMs as agents is the technique behind current reasoning models. It maps directly to the Anthropic Fellows **Reinforcement Learning** workstream, whose listed project examples include creating RL environments and RL algorithms for LLMs.

### Why Slay the Spire works for this
- **Discrete, namable actions** ("Play Strike on Enemy 1", "End turn") — expressible as text.
- **Perfect information** once you see your hand, with real strategic depth.
- **Long-horizon** — a full run is 1000+ decisions, good for studying credit assignment.
- **Deterministic given seeds** — helps reproducibility and controlled experiments.
- **Text-representable state** — which is what makes LLM-as-policy viable at all.

### The key technical decision: why LLM-as-policy with RL
Three ways to build a game agent; only one is right here:
1. **Pure deep RL on game state (PPO/DQN)** — classic, well-trodden, doesn't use LLM skills. Skip.
2. **LLM-as-policy with RL fine-tuning** — the interesting one. Frontier-relevant, enables questions about reasoning, and maps to the RL Fellows workstream. **This is the project.**
3. **LLM-as-policy, prompting/SFT only** — easier but much less RL-relevant.

### Honest difficulty
This is the harder of the two projects considered. **The RL fine-tuning stage is where most projects in this space die** — the LLM-RL stack is finicky, GPU-hungry, and fails *silently* (good loss curves, reasonable outputs, no actual learning). Total realistic scope: **5–9 months part-time** (~10–15 hrs/week), doubled if it's your first serious solo project.

**Critical scoping rule:** be willing to scope down mid-project. If RL won't converge after honest effort, a strong SFT result plus an analysis of *why RL failed* is a legitimate, shippable project. Decide in advance how long you'll fight before falling back. Knowing when to stop is itself a research skill.

### Hard prerequisite
This assumes you have **already completed the small-LLM warm-up** (nanoGPT → TinyStories → DPO, via Karpathy's "Neural Networks: Zero to Hero"). That is not optional — several stages assume you already understand tokenization, training loops, and preference optimization. It's also how you learn transformers properly, and it front-loads the raw PyTorch that later libraries will hide from you.

---

## 2. The research question (what makes this research, not a demo)

**Do not aim to "make an agent that plays well."** That's a demo. The gap between a demo and research is the whole difference between what most student projects deliver and what a reviewer finds interesting.

Aim to answer a **specific question** with a clear answer and clean experimental setup. Candidates:

- **Does chain-of-thought reasoning help, and does it survive RL fine-tuning?** Or does the model learn to skip reasoning and just emit actions? *(Strongest option — most frontier-relevant and genuinely open for this game.)*
- **How does performance scale with model size?** Run the pipeline at 0.5B / 1.5B / 3B. If you build model-agnostic, this is nearly free.
- **Does game-knowledge pretraining help?** Continue-pretrain on wikis/strategy guides before RL vs. RL alone.
- **How much comes from SFT vs. RL?** Where's the marginal value?

---

## 3. Project structure

```
sts-llm-agent/
├── README.md
├── requirements.txt
├── env/
│   ├── game_interface.py      # wraps sts_lightspeed
│   ├── state_encoder.py       # game state → text
│   └── action_parser.py       # model text → legal game action
├── agent/
│   ├── llm_policy.py          # the LLM-as-policy wrapper
│   └── prompts.py             # prompt templates / system prompts
├── data/
│   ├── collect_rollouts.py    # generate gameplay data
│   └── (generated datasets land here)
├── training/
│   ├── sft.py                 # supervised fine-tuning
│   ├── rl.py                  # GRPO/PPO fine-tuning
│   └── reward.py              # game outcome → reward signal
├── eval/
│   ├── evaluate.py            # run N games, compute metrics
│   └── metrics.py             # win rate, floors climbed, etc.
├── configs/
│   └── (yaml/json config files)
└── notebooks/
    └── (exploration, plotting)
```

The separation matters. Keeping game interface, agent, training, and evaluation as distinct modules is what makes the project debuggable — and it signals good engineering in the writeup.

---

## 4. The pipeline

> Where it says **"the learning gap,"** that's intentional. Work it from the docs and first principles before hunting for a complete example. Those stuck moments are the learning.

### Stage 0 — Environment and orientation (1 week)
**Goal:** get the simulator and model running *separately*, before connecting anything.

**Technologies:**
- **`sts_lightspeed`** — build from source (C++ with Python bindings); you'll need a C++ toolchain (gcc/clang, CMake) to compile it
- **Python 3.10–3.12** — settled version, not newest (newer Pythons often lack wheels)
- **venv or conda** — isolated environment; keep the project's dependencies separate from system Python
- **PyTorch** — installed with the explicit CUDA index URL, version pinned
- **Hugging Face Transformers** — `AutoModelForCausalLM` and `AutoTokenizer` to load and run a small model
- **Hugging Face Hub** — downloading model weights (`huggingface_hub`, model cards, possibly `hf auth login` for gated models)
- **Git** — initialize the repo on day one, not later
- **Google Colab / Kaggle** — free GPU for this verification stage; don't rent yet
- **`nvidia-smi`** — check driver version and GPU visibility on any machine you use

**Do:** Build the simulator. Write a throwaway script that plays a game with random legal actions. Separately load a small model and generate from a trivial prompt. Read the simulator's API carefully — what's in a game state, what's an action, how do you query legal actions, how do you detect game-over.

**Learning gap:** The simulator's API is your foundation and there's no tutorial. Spend real time in its source and examples working out the data model.

**Success:** A random agent plays complete games; you can print the outcome (won/lost, floor reached).

---

### Stage 1 — Game interface layer (part of the ~2–4 week plumbing phase)
**Goal:** a clean wrapper so nothing else in the codebase touches simulator internals.

**Technologies:**
- **`sts_lightspeed` Python bindings** — the only place in the codebase that imports these directly
- **Plain Python** — no ML libraries needed at all in this stage
- **`dataclasses`** or **Pydantic** — for typed state/action objects rather than raw dicts; makes downstream code far easier to reason about
- **Type hints** (`typing`) — worth using seriously here since this interface is consumed everywhere else
- **pytest** — write tests for the interface now; it's the layer everything depends on, so bugs here are expensive later
- **Gymnasium** — as a *design reference* for `reset()`/`step()` conventions, not necessarily as a dependency

**Do:** Design a class exposing something like `reset()`, `get_state()`, `get_legal_actions()`, `step(action)`, `is_terminal()`, `get_result()`. This is your abstraction boundary.

**Learning gap:** The interface design is yours. Look at how Gymnasium structures environments for inspiration, but you're not bound to it. Deciding what to expose vs. hide is real software design, and getting it right is what makes later stages tractable.

**Success:** You can play a random game using *only* your interface class.

---

### Stage 2 — State encoding: game → text
**Goal:** turn game state into a prompt the model can reason about.

**Technologies:**
- **Plain Python string formatting** — f-strings for simple cases
- **Jinja2** — worth considering if your templates get complex; lets you keep prompt templates as separate files rather than buried in code, which makes iterating on encodings much easier
- **The model's tokenizer** (HF Transformers `AutoTokenizer`) — critical here, not optional. Use it to *count tokens* on your encodings so you know your context budget empirically rather than guessing
- **`tokenizer.apply_chat_template()`** — for instruct models, formats your prompt into the chat structure the model was trained on; getting this wrong quietly degrades performance
- **Plain text files / YAML** — store prompt and encoding templates outside the code so you can version and compare them

**Do:** Write the function producing a clear textual description — HP, energy, hand (and what each card does), enemies and intents, relics, the decision being asked. **One of the two highest-leverage parts of the whole project**: the model can only reason about what you tell it.

**Learning gap (deep):** No right answer, real tradeoffs. More detail helps reasoning but costs context (and a run is 1000+ decisions, so context pressure is constant). Include card descriptions every turn or assume known? Represent the deck fully or summarized? How do you make enemy intents legible? Expect to iterate many times as you watch the model fail in ways traceable to bad encoding. Treat v1 as a draft: design → watch failures → trace back to encoding → revise.

**Success:** Print an encoding and a knowledgeable *human* could play correctly from it alone. If a person can't, the model certainly can't.

---

### Stage 3 — Action parsing: text → game
**Goal:** turn model output into a legal action, handling imperfect text.

**Technologies:**
- **Python `re`** — regex for extracting actions from free-form text; the baseline approach
- **`json`** — if you have the model emit structured output (e.g. `{"action": "play_card", "card": "Strike", "target": 0}`), which is often more robust than parsing prose
- **Pydantic** — validate parsed actions against a schema; catches malformed output cleanly and gives you good error messages
- **Constrained/structured generation** *(consider)* — libraries like **Outlines**, **Guidance**, or HF Transformers' own constrained-decoding options can force the model to emit only valid, parseable output. This eliminates a whole class of parsing failures, at the cost of some flexibility and speed. Worth evaluating as an alternative to permissive parsing + retries
- **pytest** — test the parser against a corpus of real and deliberately-broken model outputs

**Do:** Parse output into an action. Handle malformed output, references to nonexistent things, and illegal-but-well-formed actions (playing an unaffordable card).

**Learning gap:** How to handle invalid output — re-prompt, constrain generation to legal actions, or default/penalize. Each has consequences for both play quality and *training dynamics* (penalties become part of your reward signal later). Also a parser-robustness craft question: too strict and good decisions die on formatting; too loose and you misread intent.

**Success:** Feed the parser varied outputs (including deliberately broken ones); it extracts the right action or fails gracefully by design.

---

### Stage 4 — Agent loop and prompt design
**Goal:** wire encoder → model → parser → game into a loop that plays full games. No training yet.

**Technologies:**
- **HF Transformers** — `model.generate()` for inference; learn its key arguments (`max_new_tokens`, `temperature`, `top_p`, `do_sample`, `stop_strings`)
- **`torch.no_grad()` / `torch.inference_mode()`** — wrap inference to avoid building a gradient graph you don't need; saves memory
- **Batched generation** — generating for multiple games at once is a large speedup; worth building in from the start since every later stage depends on rollout throughput
- **KV caching** — on by default in Transformers, but understand it, since it's why generation speed varies with context length
- **vLLM** *(optional, strongly consider later)* — dramatically faster batched inference than vanilla Transformers. Adds setup complexity, but rollout speed is your bottleneck for the rest of the project
- **Hydra** or **OmegaConf** or plain **YAML** — config management. You want the CoT-vs-direct switch, model name, sampling params, etc. as config, not hardcoded, because these become your experimental variables in Stage 9
- **`logging`** — structured logs of prompts, raw outputs, and parsed actions. You will read these constantly when diagnosing bad play

**Do:** Assemble the loop. Design the system prompt (who the model is, the game, the response format). **Decide the chain-of-thought question now** — reasoning before acting, or direct action? Make it *configurable*; it's your best research variable later.

**Learning gap:** Prompt design is empirical and underspecified — small wording changes shift play quality measurably. If you allow reasoning, how do you separate reasoning from the final action so the parser can find it? That output-format design is a real puzzle.

**Success:** The base model plays full games end to end. Quality will be poor — that's expected. The loop working is the milestone.

---

### Stage 5 — Baseline evaluation (2–3 weeks)
**Goal:** measure the un-fine-tuned model, with metrics you reuse everywhere.

**Technologies:**
- **NumPy** — computing metrics, means, standard deviations across runs
- **SciPy** (`scipy.stats`) — confidence intervals on proportions (win rate is a proportion — use a proper binomial CI, not a naive standard error), and significance tests when comparing conditions
- **pandas** — tabulating per-game results; makes slicing by seed/condition trivial
- **Weights & Biases** — log every evaluation run with its full config so results are traceable to the exact setup that produced them
- **matplotlib** / **seaborn** — plots with error bars; these become your writeup figures
- **`multiprocessing`** or **`concurrent.futures`** — parallelize game evaluation across CPU cores; you'll be running hundreds of games repeatedly
- **Fixed random seeds** — `random.seed()`, `numpy.random.seed()`, `torch.manual_seed()`, plus the simulator's own seeding. Make evaluation reproducible and hold seed sets constant across conditions
- **JSON / Parquet** — persist raw per-game results so you can re-analyze without re-running games

**Do:** Run many games across varied seeds. Compute win rate, average floors climbed, score. Build this harness carefully — every later claim depends on it. Test prompt variations here (does CoT help the base model? few-shot?) and record each.

**Learning gap:** The *statistical* thinking is the lesson. How many games before you trust a win rate? (It's a proportion — think confidence intervals.) How do you control seed variance for fair comparison? This is the empirical-rigor skill that matters for both quant and research. Don't shortcut it.

**Success:** A documented baseline with uncertainty, e.g. "base model + CoT: 4% win rate over 200 games, average floor 6."

> **Note:** Stages 1–5 are inference-only. A hosted API could serve these (develop on a laptop, no GPU) — but keep model identity consistent with what you later fine-tune locally, or re-run the baseline locally for a clean comparison.

---

### Stage 6 — Supervised fine-tuning / SFT (3–5 weeks)
**Goal:** improve play by training on good gameplay examples.

**Technologies:**
- **TRL `SFTTrainer`** and **`SFTConfig`** — the training entry point
- **PEFT `LoraConfig`** and **`get_peft_model()`** — the LoRA setup. Key parameters to understand: `r` (rank), `lora_alpha`, `target_modules`, `lora_dropout`
- **bitsandbytes** + **`BitsAndBytesConfig`** — 4-bit quantized base model (QLoRA) if VRAM is tight
- **HF Datasets** — `Dataset.from_list()` / `from_json()` to build your training set; `.map()` for formatting
- **HF Transformers** — `AutoModelForCausalLM`, `AutoTokenizer`, `DataCollatorForLanguageModeling`
- **Memory-efficiency settings in `SFTConfig`** — `gradient_checkpointing`, `gradient_accumulation_steps`, `per_device_train_batch_size`, `bf16`/`fp16`. These are what make a 24GB card sufficient; learn what each trades off
- **`AdamW` / paged optimizers** — `optim="paged_adamw_8bit"` from bitsandbytes saves significant optimizer memory
- **Weights & Biases** — TRL integrates directly (`report_to="wandb"`); log loss curves and eval metrics
- **`safetensors`** — the checkpoint format; adapters save as small files (a LoRA adapter is megabytes, not gigabytes)
- **`transformers.set_seed()`** — reproducible training runs

**Do:** Collect demonstrations — the base model's winning/strong runs, and/or a heuristic or MCTS agent if the simulator offers one. Format as state→action (or state→reasoning→action). Fine-tune with LoRA.

**Learning gaps:** *Data quality* is the big one — you're defining what counts as a "good" example, and garbage in means garbage out. How do you filter? How much is enough? Then *format*: does each example carry reasoning or just the action, and how does that interact with your Stage 4 choice? Then *LoRA config* (rank, target modules, learning rate) — knobs you learn from the PEFT/TRL docs. TRL's `SFTTrainer` quickstart shows the skeleton; mapping your game data into its expected dataset format is yours to work out.

**Success:** The SFT model beats the Stage 5 baseline on the same metrics.

**This is also your fallback.** A strong SFT result is shippable on its own if RL proves intractable.

---

### Stage 7 — Reward design
**Goal:** define the signal RL optimizes.

**Technologies:**
- **Plain Python / NumPy** — the reward function itself is usually simple arithmetic over game outcomes; the difficulty is conceptual, not technical
- **TRL's reward function interface** — GRPO expects reward functions with a specific signature (taking completions and returning a list of floats). Design your reward to fit that contract from the start rather than retrofitting
- **Reward normalization** — normalizing rewards across a batch stabilizes training; GRPO does group-relative normalization internally, but understand what it's doing
- **Weights & Biases** — log reward components *separately*, not just the total. When reward hacking happens, you'll spot it as one component climbing while win rate stays flat. This single habit will save you significant debugging time
- **pytest** — unit-test the reward function against hand-constructed game outcomes; a subtly wrong reward silently poisons all of Stage 8

**Do:** Map game outcomes to reward. Choose between:
- **Sparse** (win/loss, floors) — honest but little signal.
- **Dense/shaped** (damage, survival, progress) — learns faster, invites reward hacking.
- **Shaped compromise** — sparse outcomes plus mild dense shaping. Best practical start.

**Learning gap:** Conceptually central to RL, no clean answer. You'll likely start shaped, watch for hacking, adjust. Designing a reward that produces the behavior you *want* rather than what you literally *specified* is one of RL's deepest lessons, and you'll feel it directly here.

**Success:** A reward function you can defend, **plus a hypothesis about how it might be gamed** so you know what to watch for.

---

### Stage 8 — RL fine-tuning (1–3 months) — THE HARD STAGE
**Goal:** improve play through RL on game outcomes.

**Technologies:**
- **TRL `GRPOTrainer`** and **`GRPOConfig`** — the core. Key parameters: `num_generations` (group size for group-relative advantage), `beta` (KL coefficient), `max_completion_length`, `num_iterations`
- **TRL `PPOTrainer`** — the alternative if you go PPO; requires an additional value/critic model, hence heavier
- **PEFT** — continue training the LoRA adapter from your SFT checkpoint (`PeftModel.from_pretrained()`), not from the base model
- **A reference model for KL** — TRL handles this, but understand that a frozen copy of the SFT model is being kept to measure drift. With PEFT you can often use the base model with adapters disabled instead of a second full copy, saving memory
- **vLLM** — at this stage it stops being optional in practice. TRL supports vLLM-backed generation for GRPO, and since rollout generation dominates your wall-clock time and GPU spend, this is likely the single highest-impact optimization available
- **`accelerate`** — device placement and mixed precision; TRL uses it underneath, and you may need to configure it (`accelerate config`)
- **Gradient checkpointing + accumulation** — same memory tools as SFT, more necessary here since you're holding a policy, a reference, and generation buffers
- **Weights & Biases** — non-negotiable at this stage. Log reward mean/std, KL divergence, completion length, gradient norms, and your actual game metrics (win rate, floors). **KL divergence is your early-warning signal**: if it spikes, the policy is drifting into degeneracy; if it's near zero, nothing is being learned
- **Checkpointing** — save frequently. RL runs crash, and interruptible rented instances get reclaimed
- **`torch.cuda.memory_allocated()` / `nvidia-smi`** — you'll be watching VRAM constantly

**Why GRPO over PPO:** GRPO removes the separate critic/value model PPO requires, cutting overhead — which matters a lot on a single GPU.

**Do:** Set up the loop where the model plays, receives reward, and updates. Connect your reward function as the trainer's reward signal. Keep **KL regularization** so the model doesn't drift into degeneracy. **Start from your SFT checkpoint**, not the base model.

**Learning gaps (the richest in the project):** GRPO expects a reward over *generated outputs* — but your "output" is a whole multi-step game. Reconciling that is the central wiring puzzle and most of the intellectual content of this stage. Rollout cost is brutal (each step = full games), so efficiency thinking is forced on you.

**Failure modes to expect:**
- *Silent failure* — loss fine, output fine, no actual improvement. Hardest to diagnose.
- *Reward hacking* — maximizing your reward without playing well.
- *Mode collapse* — same action regardless of state.
- *Instability* — improves, then crashes.
- *Expense* — rollout generation dominates cost and wall-clock time.

**Success:** Performance improves over the SFT baseline, shown as a curve over RL training steps.

---

### Stage 9 — Experiments (1–2 months)
**Goal:** answer your research question rigorously. **This is the stage that determines portfolio value.**

**Technologies:**
- **Hydra** or **OmegaConf** — sweep across experimental conditions from config rather than editing code per run. Makes the "same pipeline, different variable" discipline structurally easy
- **Weights & Biases Sweeps** — run and organize multi-seed, multi-condition experiments; the comparison UI is built for exactly this
- **SciPy `stats`** — significance testing between conditions; confidence intervals on every reported number
- **pandas** — aggregate results across seeds and conditions into comparison tables
- **matplotlib** / **seaborn** — final figures. Error bars are mandatory. Label axes. Caption what the plot shows
- **Jupyter notebooks** — analysis and plotting only; keep the actual pipeline in `.py` modules so experiments stay reproducible
- **Fixed, documented seed sets** — the same seeds across conditions so comparisons are fair; record which seeds were used with each result

**Do:** Controlled experiments. **Multiple seeds per condition — at least 3, ideally 5.** RL on LLMs is *very* noisy; a single run is not evidence, and reporting one seed gets your work dismissed by anyone knowledgeable. Report mean and spread. Interpret honestly.

**Learning gap:** Experimental design itself — proper controls, sample sizes, error bars, and resisting the urge to over-read noise.

**Success:** Plots that answer the question with quantified uncertainty, plus an explanation of *why*.

---

### Stage 10 — Writeup (2–3 weeks)
**Technologies:**
- **GitHub** — clean repo, real README, `results/` folder with key plots, permissive license (MIT/Apache 2.0)
- **Markdown** — README and the post itself
- **matplotlib** — publication-quality versions of your figures (readable font sizes, labeled axes, error bars)
- **A Dockerfile** *(if you built one)* — "reproducible via included Dockerfile" is a real credibility signal
- **`requirements.txt` with pinned versions** — so someone can actually rerun your work
- **Weights & Biases public reports** *(optional)* — you can publish run comparisons publicly and link them; shows the actual experimental record rather than just your summary of it
- **A publishing platform** — your own site, Substack, or LessWrong (the last if you frame an alignment/safety angle)
- **Hugging Face Hub** *(optional)* — publishing your LoRA adapter and a model card. Adapters are small, this is cheap, and it's a genuine portfolio artifact
- **A short screen recording** *(optional)* — CommunicationMod running your trained agent in the real game, for a visual the writeup otherwise lacks

**Structure:** research question → setup → method → results with labeled plots and error bars → honest failures → limitations → next steps. **1500–3000 words.**

**Bad:** "I built an AI that plays Slay the Spire! Here's the code."

**Good:** "I represented Slay the Spire state as text and fine-tuned [model] with [SFT + GRPO]. Baseline prompt-only play won N% of runs; after fine-tuning, M% (n=200, 5 seeds). I tested whether chain-of-thought survives RL and found [result]. Here's the comparison, my hypothesis for why, and the next experiment."

**Crucially — engage with existing StS AI work.** Cite it, compare, position your contribution. "Existing approaches used MCTS and classical RL; I explored whether an LLM policy fine-tuned with RL can reason about deck strategy, and specifically whether that reasoning survives RL — which prior work didn't address." Same project, completely different signal.

---

### Stage 11 — Stretch goals (optional)
- Head-to-head against existing MCTS/classical baselines.
- CoT-survival experiment across multiple model sizes.
- Interpretability: what patterns appear in the model's reasoning?
- Open-source the state-to-text harness as a standalone tool.

---

## 5. Where the real learning concentrates

If you route around anything, don't route around these three. **Stage 2 (state encoding)**, **Stage 7 (reward design)**, and **Stage 8 (RL wiring)** hold the genuine intellectual content. The interface and parsing stages are good practice but more mechanical. Resist hardest the temptation to copy a complete example for 2, 7, or 8 — working those out yourself is most of what this project teaches and most of what you'll have to defend in an interview.

---

## 6. Tooling

### Technology by stage — quick reference

| Stage | Primary technologies |
|---|---|
| **0** Setup | `sts_lightspeed` build (C++/CMake), Python 3.10–3.12, venv, PyTorch, Transformers, HF Hub, Git, Colab/Kaggle |
| **1** Game interface | Plain Python, dataclasses/Pydantic, type hints, pytest, Gymnasium *(as reference)* |
| **2** State encoding | f-strings/Jinja2, tokenizer (token counting), `apply_chat_template()`, YAML templates |
| **3** Action parsing | `re`, `json`, Pydantic, Outlines/Guidance *(optional constrained generation)*, pytest |
| **4** Agent loop | Transformers `generate()`, `inference_mode()`, batching, KV cache, vLLM *(optional)*, Hydra/YAML, logging |
| **5** Baseline eval | NumPy, SciPy stats, pandas, W&B, matplotlib, multiprocessing, seed control, JSON/Parquet |
| **6** SFT | TRL `SFTTrainer`, PEFT `LoraConfig`, bitsandbytes, HF Datasets, gradient checkpointing, paged optimizers, safetensors |
| **7** Reward design | Python/NumPy, TRL reward-function interface, W&B component logging, pytest |
| **8** RL | TRL `GRPOTrainer`, PEFT, reference model + KL, **vLLM**, accelerate, checkpointing, W&B, VRAM monitoring |
| **9** Experiments | Hydra/OmegaConf, W&B Sweeps, SciPy stats, pandas, matplotlib/seaborn, Jupyter, fixed seed sets |
| **10** Writeup | GitHub, Markdown, matplotlib, Dockerfile, pinned requirements, HF Hub *(adapter)*, CommunicationMod *(visuals)* |

Note the shape of this: the first half is mostly **plain Python and software engineering**, and the ML libraries only arrive at Stage 6. That's not an accident — the game harness is a software problem, and treating it as one is what makes the ML stages tractable.

### Core stack
| Tool | Role |
|---|---|
| **PyTorch** | Foundation. Tensors, debugging, custom ops. |
| **HF Transformers** | Load models, tokenizers, generation. |
| **TRL** | SFT, GRPO/PPO, reward modeling. Main fine-tuning workhorse. |
| **PEFT** | LoRA/QLoRA — what makes training fit on one GPU. |
| **bitsandbytes** | Quantization for memory efficiency. |
| **HF Datasets** | Data loading/processing. |
| **Accelerate** | Device placement; used indirectly by TRL. |
| **vLLM** *(optional)* | Fast rollout generation. |
| **Weights & Biases** | Experiment tracking. Non-negotiable habit. |
| **Git/GitHub** | Version control + public portfolio. |
| **`sts_lightspeed`** | The game environment. |

**Note:** TRL alone is *not* enough — it sits on top of Transformers + PEFT + bitsandbytes + Datasets + PyTorch. TRL is the conductor, not the orchestra.

### Model choice
Target the **0.5B–3B** range. Below that, the model can't reason about deck synergies no matter how you train it. Above ~3B, inference cost during RL rollouts becomes painful on a single 24GB card.

- **Start at ~1.5B** for development — roughly 2× faster inference than 3B, so iterations are ~2× faster and GPU cost ~half. When you're debugging an RL loop that fails ten times before working, this saves days and real money.
- **Scale to 3B** later as an experiment.
- **Preferred families:** Qwen small instruct models (Apache 2.0, huge ecosystem, first-class TRL/PEFT support) or SmolLM3-3B (fully open, reasoning-capable, HF-native — relevant if your question is about CoT). Llama 3.2 1B/3B works but its license carries an MAU cap and EU restrictions (irrelevant for personal research, but a wrinkle Qwen/SmolLM don't have).
- Build model-agnostic and the scaling experiment costs you almost nothing extra.

### Why local weights, not a hosted API
The project *is* weight modification, and inference APIs don't expose weights. RL needs token-level log-probs, needs to update the policy and generate from the updated version in a tight loop, and needs a reference model for KL. None of that exists through a chat endpoint. Stages 6, 8, 9 must be local. (Stages 1–5 are inference-only and *could* use an API — see the note under Stage 5.)

### Environment: `sts_lightspeed`, not CommunicationMod
Run headless via the simulator, not the live game with CommunicationMod.
- **Speed** — the decisive factor. RL needs tens of thousands of playthroughs; the live game runs at real-time with graphics and would take weeks of wall-clock time.
- **Parallelism** — easy with headless instances, painful with game clients.
- **Determinism/reproducibility** — seed control gives clean held-out-seed experiments.
- **No GUI fragility** — CommunicationMod hooks a running game; updates break it, animations desync state.

*Use CommunicationMod only at the very end, optionally, to produce nice visuals of your trained agent for the writeup.*

**Verify first:** `sts_lightspeed` is a community reimplementation and may not cover every card/relic/interaction. Before building your harness around it, spend an afternoon confirming it covers what your research question needs (which characters, acts, relics). Check its README and issues.

### Docker (optional, add when it earns its place)
Don't start with it. Introduce it at two natural trigger points:
1. **The `sts_lightspeed` build** — the strongest case. A C++ project with a fiddly compile; containerize once and it runs identically everywhere.
2. **Rented GPU environments** — bake the stack into an image so provisioning a new box is a pull, not a reinstall. Most GPU rental platforms are Docker-native.

Also nice: shipping a Dockerfile makes your results reproducible, which is a credibility signal in the writeup.

*Skip NGC images.* Their advantages (multi-node, TensorRT, max-throughput production training) are ones you won't use, they're ~10GB pulls, and their **customized non-standard PyTorch build breaks third-party packages** that pin against official releases — exactly your TRL/PEFT/bitsandbytes stack. Use the official PyTorch image or a clean CUDA base.

---

## 7. Cost

The GPU is the only real expense.

- **Target:** ≥24GB VRAM (RTX 4090 class) for comfortable LoRA fine-tuning of a 1.5B–3B model.
- **Rental pricing:** ~$0.30–0.50/hr for a 4090 (interruptible toward the low end, on-demand higher) on Vast.ai / RunPod.
- **Budget:** SFT ~10–30 GPU-hrs; RL experimentation (the long, failure-prone part) ~100–300 GPU-hrs; final multi-seed experiments ~50–150 GPU-hrs. **Realistically $150–400 total**, most of it in the RL stage.
- **Don't buy a GPU.** Break-even against rental is ~8–12 months of constant use; you'd use a $1,500+ card a few percent of the time.

**Cost-control habits:** develop and debug on free Colab/Kaggle, rent only for real training runs; checkpoint frequently so a reclaimed interruptible instance costs nothing; use interruptible/spot for training and on-demand only when you need guaranteed uptime; **shut instances down the moment a run finishes** — billing is per-second and a forgotten idle box is the most common way people waste money.

---

## 8. Skills you'll build

### Tools/libraries (resume line items)
Python · PyTorch · Reinforcement learning (GRPO/PPO, reward modeling, policy optimization) · LLM fine-tuning / post-training (SFT, preference optimization, RLHF-style pipelines) · Hugging Face ecosystem (Transformers, TRL, PEFT, Datasets) · LoRA/QLoRA · Model quantization · Weights & Biases · Git · GPU training and CUDA memory management · Docker/containerization *(if you use it)*

### Conceptual/methodological skills (the more valuable half)
- **Empirical experimental rigor** — hypothesis → controlled experiment → multiple seeds → uncertainty → honest interpretation. *The crown jewel and most transferable thing here.*
- **Reasoning about noise, variance, sample size** — is this difference real or noise? How many samples to trust a number? Maps almost one-to-one onto quant research, where separating signal from noise *is* the job.
- **Reward/objective design and specification failure** — systems optimize what you literally specify, not what you intend. Generalizes far past RL.
- **Debugging opaque systems** — RL fails silently; you learn to instrument, hypothesize, and isolate. Among the most valuable and least teachable engineering skills.
- **Systems thinking / clean architecture** — decomposing a complex system into debuggable modules with clean boundaries.
- **The full ML training pipeline, conceptually** — pretrained → SFT → preference/RL → evaluation.
- **Working from primary sources with sparse guidance** — no single tutorial covers this; you assemble from docs, papers, and first principles. That *is* the researcher's skill.
- **Technical communication** — explaining complex work clearly and presenting data honestly.

### How to phrase it (the phrasing matters more than the list)
**Weak — technology dump:**
> Built a Slay the Spire AI using Python, PyTorch, TRL, and reinforcement learning.

**Strong — specific, quantified, defensible:**
> Built an LLM agent that plays Slay the Spire, fine-tuning a 1.5B-parameter model via supervised learning and GRPO reinforcement learning; improved win rate from X% (prompted baseline) to Y% across 200-game evaluations.
> Designed controlled experiments across multiple random seeds to test whether chain-of-thought reasoning survives RL fine-tuning, reporting results with quantified uncertainty.
> Engineered a modular pipeline (game-state encoding, action parsing, reward design, evaluation) and diagnosed silent RL training failures through systematic instrumentation.

**Only list what you can defend.** A resume line is an invitation to be interviewed on that topic, and quant and AI-lab interviewers probe hard. Do the project properly and all of the above is honestly yours.

### Emphasis by target
- **For quant** — lead with empirical rigor and statistical reasoning, not the LLM tooling. "Controlled experiments across multiple seeds with quantified uncertainty" is the line that lands, because it maps onto what quant research *is*. The RL/LLM specifics are supporting detail.
- **For AI labs** — the whole thing is on-target. Emphasize the fine-tuning pipeline and RL: "fine-tuned via SFT and GRPO," "implemented reward modeling," "studied whether reasoning survives RL" is literally the language of post-training and alignment teams.

Same project, different emphasis. Tailor deliberately.

---

## 9. Does existing Slay the Spire AI diminish this?

**No, with caveats.** "Someone already did X" is rarely a reason not to do X. What matters:

- **Did they do it your way?** Existing StS AI is mostly classical — MCTS, hand-engineered heuristics, traditional deep RL. **LLM-as-policy with RL fine-tuning is not well-explored.** Genuinely open angle.
- **Did they answer your specific question?** Nobody has answered "does CoT survive RL" for this game. The existence of *some* StS AI is irrelevant to that.
- **Can you build on it?** Existing infrastructure and baselines are *gifts* — they make your result legible and comparable.

**The research standard: novelty is in the contribution, not the domain.** Every chess paper exists in a 70-year-old domain.

Two real caveats: (1) you *must* know and cite the existing work, or you look uninformed; (2) the non-expert "wow factor" is partly captured by others — but the technical reviewers who matter care about contribution, not domain novelty.

---

## 10. Honest positioning

- **Frontier relevance:** the closest of the considered projects to current frontier research.
- **Fellows mapping:** maps directly to the Anthropic RL workstream. Higher upside than the Isaac project for that target.
- **Quant relevance:** this is the more *AI-lab-specific* project in terms of tooling. The **skills** (rigor, noise reasoning, debugging, architecture) transfer strongly to quant; the **libraries** (TRL, PEFT) largely don't. You're mining this mainly for general skills — worth being clear-eyed about, and it means Isaac would be marginally more quant-aligned in tooling. But a project you'll actually *finish* beats a marginally better-aligned one you abandon.
- **Not a quant centerpiece:** for quant recruiting specifically, this complements rather than replaces the higher-leverage work — math/probability depth (e.g. Stat 110), competitive programming, strong quantitative coursework. Don't let it crowd those out.

### The meta-point, worth repeating
**A great writeup of a modest result beats a mediocre writeup of an ambitious one, every time.** The real question is never "which project is more impressive" but "which will I actually finish well." A finished project is a portfolio anchor; an unfinished one is a liability you'll be asked about. Everything in this document is contingent on shipping.

### And on planning
There's a point where mapping the territory stops helping and becomes its own form of procrastination. This document exists so you don't have to hold it all in your head — not so you can keep refining it. Start building; consult the map when you hit a wall.
