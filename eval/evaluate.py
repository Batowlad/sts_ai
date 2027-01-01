"""Play a policy on a list of seeds and report how it did.

    python -m eval.evaluate --name random-dev
    python -m eval.evaluate --name random-dev --limit 5       # just the first 5 seeds
    python -m eval.evaluate --name mine --config configs/mine.yaml --seeds configs/seeds/test.txt

Everything lands in results/<name>/. The same command again resumes the run, or just
prints the report if it is complete. Compare two runs with `python -m eval.compare`.
"""
# Every worker process re-imports this file, so heavy imports (vLLM, scipy) stay inside
# the functions that need them.
from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]


def make_policy(cfg):
    """(policy, what identifies it beyond the config) for the `policy` section."""
    policy, identity = _base_policy(cfg)
    if cfg.policy.drop_rate > 0:
        from agent.drop_answers import DropAnswers

        policy = DropAnswers(policy, cfg.policy.drop_rate, cfg.policy.seed)
    return policy, identity


def _base_policy(cfg):
    if cfg.policy.kind == "random":
        from agent.random_policy import RandomPolicy

        return RandomPolicy(cfg.policy.seed), {"kind": "random"}
    if cfg.policy.kind == "first_legal":
        from agent.random_policy import FirstLegalPolicy

        return FirstLegalPolicy(), {"kind": "first_legal"}
    if cfg.policy.kind == "llm":
        from agent.llm_policy import LLMPolicy

        policy = LLMPolicy(cfg)
        # The config only names the prompt. The hash stops a resume after its text changed.
        prompt_sha = hashlib.sha256(policy.system_prompt.encode()).hexdigest()[:12]
        identity = {"kind": "llm", "dtype": "bfloat16", "prompt_sha": prompt_sha}
        if policy.adapter_dir:
            # Likewise for the adapter: training again writes new weights to the same path.
            weights = (policy.adapter_dir / "adapter_model.safetensors").read_bytes()
            identity["adapter_sha"] = hashlib.sha256(weights).hexdigest()[:12]
        return policy, identity
    raise SystemExit(f"unknown policy.kind {cfg.policy.kind!r}")


def resolve_config(args):
    """The config file with the command line on top, so that config.yaml in the run
    directory records what was really used."""
    from configs.config import RunConfig, load_config

    raw = load_config(args.config).model_dump()
    for section, key, value in (("eval", "seeds", args.seeds),
                                ("eval", "concurrency", args.concurrency),
                                ("policy", "kind", args.policy),
                                ("policy", "seed", args.policy_seed),
                                ("policy", "adapter", args.adapter),
                                ("policy", "system_prompt", args.prompt),
                                ("policy", "drop_rate", args.drop_rate)):
        if value is not None:
            raw[section][key] = value
    return RunConfig.model_validate(raw)


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(prog="python -m eval.evaluate",
                                     description="Play a policy on a list of seeds.")
    parser.add_argument("--name", required=True, help="run directory under eval.out_dir; "
                        "an existing one is resumed")
    parser.add_argument("--config", default=None, help="YAML config (default: configs/default.yaml)")
    parser.add_argument("--seeds", default=None, help="seed file (overrides eval.seeds)")
    parser.add_argument("--limit", type=int, default=None, help="only the first N seeds of the file")
    parser.add_argument("--concurrency", type=int, default=None, help="overrides eval.concurrency")
    parser.add_argument("--policy", default=None, help="overrides policy.kind")
    parser.add_argument("--adapter", default=None, help="overrides policy.adapter: "
                        "directory of a LoRA from training/sft.py")
    parser.add_argument("--prompt", default=None, help="overrides policy.system_prompt "
                        "(agent/prompts.py)")
    parser.add_argument("--drop-rate", type=float, default=None, help="overrides "
                        "policy.drop_rate: share of answers replaced by random moves")
    parser.add_argument("--policy-seed", type=int, default=None, help="overrides policy.seed")
    args = parser.parse_args(argv)
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be at least 1")
    if Path(args.name).name != args.name or args.name in (".", ".."):
        parser.error("--name is a plain directory name, not a path")

    from agent.parallel import play_seeds
    from agent.storage import RunStore
    from eval.seeds import load_seeds

    try:
        cfg = resolve_config(args)
        # Paths are relative to the repo root, like load_config's; absolute ones pass through.
        seeds = load_seeds(_REPO_ROOT / cfg.eval.seeds)[:args.limit]
        policy, identity = make_policy(cfg)
        store = RunStore(_REPO_ROOT / cfg.eval.out_dir / args.name, cfg, policy=identity)
    except (ValueError, FileNotFoundError) as exc:
        raise SystemExit(f"error: {exc}") from None

    done = len(store.done.intersection(seeds))
    print(f"{store.dir}: {done} of {len(seeds)} games already played", flush=True)

    def show(game) -> None:
        nonlocal done
        done += 1
        detail = game.outcome if game.status == "finished" else f"{game.status}: {game.error}"
        print(f"[{done}/{len(seeds)}] seed {game.seed}: floor {game.floor}, "
              f"{game.steps} steps, {detail}", flush=True)

    try:
        play_seeds(seeds, policy, cfg, store, concurrency=cfg.eval.concurrency,
                   step_timeout=cfg.eval.step_timeout, on_game=show)
    except KeyboardInterrupt:
        print("\ninterrupted; run the same command again to resume", file=sys.stderr)
        raise SystemExit(130) from None

    from eval.metrics import summarize
    from eval.report import format_summaries

    print("\n" + format_summaries([(args.name, summarize(store.games()))]))


if __name__ == "__main__":
    main()
