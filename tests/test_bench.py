"""bench/: the browser checks share one library and one runner, and the stale scripts are gone."""
import json
import os
import re
import subprocess
from pathlib import Path

BENCH = Path(__file__).resolve().parents[1] / "bench"
NEED = re.compile(r"fake=\w+|seed=\w+|toml=\w+|hang|suite|live|noverify|noserver")


def test_browser_checks_share_one_library():
    """The browser, the page-error watch, the ok/FAIL lines and colour contrast come from
    bench/lib.js: no check copies them, and the workflow probes reach it through workflow_lib.js."""
    copies = ("require(process.env.PLAYWRIGHT_CORE", "chromium.launch(", 'page.on("pageerror"', "function lum(", "const check = (name, ok")
    lib = (BENCH / "lib.js").read_text()
    assert all(c in lib for c in copies[:4])
    for f in sorted(BENCH.glob("*.js")):
        if f.name == "lib.js":
            continue
        src = f.read_text()
        for c in copies:
            assert c not in src, f"{f.name} copies {c!r}"
        if "newPage(" in src:
            assert 'require("./lib.js")' in src or 'require("./workflow_lib' in src, f"{f.name} opens a page without lib.js"
    assert 'require("./lib.js")' in (BENCH / "workflow_lib.js").read_text()


def test_the_runner_pins_its_tools_and_handles_every_need():
    """bench/run_checks.sh runs each check on its own scripted server, as the check's `// needs:`
    line asks; bench/package.json pins playwright-core; the README says what to install."""
    pkg = json.loads((BENCH / "package.json").read_text())
    assert re.fullmatch(r"\d+\.\d+\.\d+", pkg["devDependencies"]["playwright-core"])
    sh = BENCH / "run_checks.sh"
    assert os.access(sh, os.X_OK)
    subprocess.run(["bash", "-n", str(sh)], check=True)
    runner = sh.read_text()
    for word in ("fake=", "seed=", "toml=", "hang", "suite", "live", "noverify", "noserver"):
        assert word in runner
    needs = {}
    for f in BENCH.glob("*_check.js"):
        m = re.search(r"^// needs: (.*)$", f.read_text(), re.M)
        needs[f.name] = m.group(1).split() if m else []
        for w in needs[f.name]:
            assert NEED.fullmatch(w), f"{f.name}: unknown need {w!r}"
    assert "hang" in needs["chat_keys_check.js"] and "live" in needs["chat_stream_check.js"]
    assert "fake=search" in needs["ide_search_check.js"] and "suite" in needs["ide_search_check.js"]
    readme = (BENCH.parent / "README.md").read_text()
    assert "bench/run_checks.sh" in readme and "npm install" in readme


def test_stale_scripts_are_gone_and_experiments_are_listed():
    for gone in ("chat_e2e.py", "ide_parity_check.js"):
        assert not (BENCH / gone).exists()
    readme = (BENCH / "experiments" / "README.md").read_text()
    for name in ("fusion_sweep.py", "mps_fidelity.py", "pauliprop_gpu.py", "gb10_stack.py"):
        assert (BENCH / "experiments" / name).is_file() and not (BENCH / name).exists()
        assert name in readme


def _git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True,
                   env={**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
                        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"})


def test_the_runner_gives_node_a_short_tmpdir_and_the_main_checkouts_playwright(tmp_path):
    """Chrome fails with "Socket path too long" under a long TMPDIR, so node gets a short one that
    the runner removes; a worktree without bench/node_modules uses the main checkout's copy."""
    main = tmp_path / "main"
    (main / "bench").mkdir(parents=True)
    (main / "bench" / "run_checks.sh").write_text((BENCH / "run_checks.sh").read_text())
    (main / "bench" / "stub_check.js").write_text("// needs: noserver\n")
    (main / ".gitignore").write_text("node_modules/\n")
    _git(main, "init", "-q", "-b", "main")
    _git(main, "add", "-A")
    _git(main, "commit", "-q", "-m", "base")
    (main / "bench" / "node_modules" / "playwright-core").mkdir(parents=True)
    wt = tmp_path / "wt"
    _git(main, "worktree", "add", "-q", str(wt), "-b", "wt")
    stub = tmp_path / "bin"
    stub.mkdir()
    (stub / "node").write_text('#!/bin/sh\necho "tmp=$TMPDIR"\necho "pwc=$PLAYWRIGHT_CORE"\n'
                               '[ -d "$TMPDIR" ] && echo "tmp exists"\necho "1 passed"\n')
    (stub / "node").chmod(0o755)
    long_tmp = tmp_path / ("x" * 120)
    long_tmp.mkdir()
    env = {**os.environ, "PATH": f"{stub}:{os.environ['PATH']}", "TMPDIR": str(long_tmp),
           "OUT": str(tmp_path / "out")}
    env.pop("PLAYWRIGHT_CORE", None)
    r = subprocess.run(["bash", str(wt / "bench" / "run_checks.sh"), "stub_check"], env=env,
                       capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stdout + r.stderr
    log = (tmp_path / "out" / "stub_check.log").read_text()
    tmp = re.search(r"^tmp=(.*)$", log, re.M).group(1)
    assert "tmp exists" in log and len(tmp) <= 24 and not Path(tmp).exists(), log
    assert f"pwc={main}/bench/node_modules/playwright-core" in log

    env["PLAYWRIGHT_CORE"] = "/given/playwright-core"
    subprocess.run(["bash", str(wt / "bench" / "run_checks.sh"), "stub_check"], env=env,
                   capture_output=True, text=True, check=True)
    assert "pwc=/given/playwright-core" in (tmp_path / "out" / "stub_check.log").read_text()


def test_the_flaky_checks_wait_for_the_server_and_share_one_ide_timeout():
    """ide_shell, ide_theme and chat_attach poll /api/info first and use lib.js's one
    IDE_TIMEOUT; no bare waitForFunction(window.qtlessIDE) is left in them."""
    lib = (BENCH / "lib.js").read_text()
    assert re.search(r"IDE_TIMEOUT\s*=\s*\d+", lib) and "/api/info" in lib
    assert re.search(r"IDE_TIMEOUT\s*=\s*(\d+)", lib) and int(re.search(r"IDE_TIMEOUT\s*=\s*(\d+)", lib).group(1)) >= 60000
    for name in ("ide_shell_check", "ide_theme_check", "chat_attach_check"):
        src = (BENCH / f"{name}.js").read_text()
        assert "waitServer(" in src, name
        assert "waitForFunction(() => window.qtlessIDE)" not in src, name
        assert "waitIDE(" in src or "IDE_TIMEOUT" in src, name


def test_the_runner_drops_the_key_variables_before_any_step():
    """The verified record is fingerprinted by the seed step and checked by the server: both must see
    the same (keyless) environment, or a shell with ANTHROPIC_API_KEY makes every AI check fail."""
    runner = (BENCH / "run_checks.sh").read_text()
    unset = runner.find("unset ANTHROPIC_API_KEY ANTHROPIC_AUTH_TOKEN")
    assert 0 < unset < runner.find("$PY "), "the key variables must be unset before the first helper step"
