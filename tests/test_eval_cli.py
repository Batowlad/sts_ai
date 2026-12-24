"""End-to-end tests for `eval.evaluate` and `eval.compare`, run as the commands they are.

    python tests/test_eval_cli.py
"""
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from agent.storage import read_run
from configs.config import RunConfig, load_config
from eval.metrics import compare, summarize
from eval.report import format_comparison, format_summaries


def _run(module, *args, code=0):
    p = subprocess.run([sys.executable, "-m", module, *map(str, args)], cwd=REPO_ROOT,
                       capture_output=True, text=True, timeout=60)
    assert p.returncode == code, f"exit {p.returncode}\n{p.stdout}\n{p.stderr}"
    return p.stdout + p.stderr


def _setup(tmp, **sections):
    """A config writing to `tmp`, with its own seeds: the dev and test files stay unplayed."""
    import yaml

    (tmp / "seeds.txt").write_text("".join(f"{s}\n" for s in range(100, 112)))
    raw = {"eval": {"seeds": str(tmp / "seeds.txt"), "out_dir": str(tmp), "concurrency": 3}}
    for name, values in sections.items():
        raw.setdefault(name, {}).update(values)
    path = tmp / "config.yaml"
    path.write_text(yaml.safe_dump(raw))
    return path


def test_default_yaml_matches_the_code():
    """The YAML spells out the defaults; the two must not drift apart unnoticed."""
    assert load_config().eval == RunConfig().eval


def test_evaluate_resume_compare(tmp):
    config = _setup(tmp)
    ev = lambda name, *more: _run("eval.evaluate", "--config", config, "--name", name, *more)
    with ThreadPoolExecutor(2) as pool:
        first, other = pool.map(lambda a: ev(*a), [("a", "--limit", 4), ("b", "--policy-seed", 1)])
    assert "0 of 4 games already played" in first and "[4/4]" in first and "floor, mean" in first
    assert "[12/12]" in other

    with ThreadPoolExecutor(2) as pool:
        # A resume may use another concurrency, but not another policy seed.
        resumed = pool.submit(ev, "a", "--concurrency", 2)
        refused = pool.submit(_run, "eval.evaluate", "--config", config, "--name", "b", code=1)
        resumed, refused = resumed.result(), refused.result()
    assert "4 of 12 games already played" in resumed and "[12/12]" in resumed
    assert "policy.seed: 1 -> 0" in refused and "Traceback" not in refused

    a, b = read_run(tmp / "a"), read_run(tmp / "b")
    assert sorted(g.seed for g in a.games) == list(range(100, 112))
    assert b.config.policy.seed == 1            # the override made it into config.yaml

    before = {p: p.read_bytes() for p in tmp.rglob("*") if p.is_file()}
    out = _run("eval.compare", tmp / "a", tmp / "b")
    assert "b minus a, on 12 shared seeds" in out
    assert "settings that differ: policy.seed: 0 -> 1" in out
    assert {p: p.read_bytes() for p in tmp.rglob("*") if p.is_file()} == before     # read-only


def test_mistakes_get_a_message_not_a_traceback(tmp):
    config = _setup(tmp)
    llm = tmp / "llm.yaml"
    llm.write_text("policy:\n  kind: llm\n")
    cases = [
        (("eval.evaluate", "--config", llm, "--name", "x"), 1, "act_batch"),
        (("eval.evaluate", "--config", config, "--name", "x", "--seeds", "nope.txt"), 1, "nope.txt"),
        (("eval.evaluate", "--config", config, "--name", "../x"), 2, "not a path"),
        (("eval.evaluate", "--config", config, "--name", "x", "--limit", "0"), 2, "at least 1"),
        (("eval.evaluate", "--config", config, "--name", "x", "--concurrency", "0"), 1, "concurrency"),
        (("eval.compare", tmp / "x", tmp / "y"), 1, "no games in"),
    ]
    with ThreadPoolExecutor(3) as pool:
        outputs = list(pool.map(lambda c: _run(*c[0], code=c[1]), cases))
    for (_, _, message), out in zip(cases, outputs):
        assert message in out and "Traceback" not in out, out
    assert not (tmp / "x").exists()             # nothing half-created


def test_half_written_game_is_ignored(tmp):
    _run("eval.evaluate", "--config", _setup(tmp), "--name", "a", "--limit", 2)
    path = tmp / "a" / "games.jsonl"
    path.write_bytes(path.read_bytes() + b'{"seed": 1')
    assert len(read_run(tmp / "a").games) == 2


def test_report_warnings():
    from types import SimpleNamespace

    def games(n, **changes):
        base = dict(floor=5, act=1, status="finished", outcome="PLAYER_LOSS", steps=10, invalid=0,
                    fallbacks=0, prompt_tokens=0, completion_tokens=0)
        return [SimpleNamespace(seed=i, **{**base, **changes}) for i in range(n)]

    good, bad = games(3), games(2, fallbacks=2, status="timeout")
    text = format_summaries([("good", summarize(good)), ("bad", summarize(bad))])
    assert "warning: bad fell back to a random move on 20% of steps" in text
    assert "warning: 2 of 2 games in bad did not finish" in text and "warning: good" not in text
    assert "1 seeds only good has" in format_comparison("good", "bad", compare(good, bad))
    assert "no interval" in format_summaries([("one", summarize(games(1)))])


def main():
    import inspect

    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            with tempfile.TemporaryDirectory() as tmp:
                fn(*[Path(tmp)] * len(inspect.signature(fn).parameters))
            print(f"  ok  {name}", flush=True)
    print("all eval CLI tests passed")


if __name__ == "__main__":
    main()
