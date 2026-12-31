#!/bin/bash
# run_checks.sh [check ...]: the browser checks (bench/*_check.js), each against its own scripted
# qtless server (a temporary QTLESS_HOME and workspace, the fake model and the store seeding its
# `// needs:` line asks for, never a real key), one line per check and a summary. No argument runs
# every check; the live ones (a real model, a key) only with LIVE=1. Logs and screenshots go under
# OUT (default /tmp/qtless-checks); a failed check keeps its server's home for a look. Needs node,
# a Chromium (`npx playwright-core install chromium`, or CHROME) and the repo's venv (PY).
#   PLAYWRIGHT_CORE  a playwright-core directory. Default: bench/node_modules/playwright-core after
#                    `npm install` in bench/, else the main checkout's copy, so a git worktree runs
#                    the checks without its own install.
#   TMPDIR           node and Chromium get a short temporary directory of their own, removed at the
#                    end: under a long TMPDIR Chromium fails with "Socket path too long".
#   bench/run_checks.sh                      # all
#   bench/run_checks.sh ide_run_check chat_keys_check
# Needs words: fake=<mode> (QTLESS_AI_FAKE, default echo), seed=<bench script> (its last line is
# CHAT), hang (a second server whose model never answers, HANG), suite (a tiny MaxCut suite in the
# store), toml=models (an ai.toml with three Claude models) or toml=budget (a daily cap of 0 on a
# deep path, so every turn is refused with a long error) or toml=cheap (prices of 1, for a search's
# budget), noverify (the providers stay unverified), noserver (the check runs in node alone), live
# (skipped unless LIVE=1).
set -u
# no real key reaches any step: the seeded verified record and the server must see one environment
unset ANTHROPIC_API_KEY ANTHROPIC_AUTH_TOKEN
cd "$(dirname "$0")/.."
PY=${PY:-$( [ -x .venv/bin/python ] && echo .venv/bin/python || echo python3 )}
OUT=${OUT:-/tmp/qtless-checks}; mkdir -p "$OUT"
if [ -z "${PLAYWRIGHT_CORE:-}" ]; then
  main=$(dirname "$(git rev-parse --path-format=absolute --git-common-dir 2>/dev/null || echo .)")
  for d in bench "$main/bench"; do
    [ -d "$d/node_modules/playwright-core" ] && { export PLAYWRIGHT_CORE=$(cd "$d/node_modules/playwright-core" && pwd); break; }
  done
fi
NODE_TMP=$(mktemp -d /tmp/qc.XXXXXX); trap 'rm -r "$NODE_TMP"' EXIT
export PY OUT

checks=("$@")
[ ${#checks[@]} = 0 ] && checks=($(cd bench && ls *_check.js | sed 's/\.js$//'))

free_port() { python3 -c "import socket;s=socket.socket();s.bind(('127.0.0.1',0));print(s.getsockname()[1])"; }
start_server() {  # start_server <fake> <port> <home> <log>: a scripted server; echoes its pid
  env QTLESS_AI_FAKE=$1 QTLESS_HOME=$3 QTLESS_WORKSPACE=$3/ws \
    QTLESS_AI_CONFIG=$cfg QTLESS_AI_KEYS=$3/keys.json QTLESS_AI_VERIFIED=$3/verified.json \
    $PY -m qtless.server --port $2 > "$4" 2>&1 &
  echo $!
}
wait_for() { for i in $(seq 150); do curl -s -o /dev/null "http://127.0.0.1:$1/ide.html" && return 0; sleep 0.2; done; return 1; }

pass=0; fail=0; skipped=0; failed=()
for name in "${checks[@]}"; do
  js=bench/$name.js
  [ -f "$js" ] || { echo "FAIL $name (no bench/$name.js)"; fail=$((fail + 1)); failed+=("$name"); continue; }
  needs=$(grep -m1 '^// needs:' "$js" | sed 's|^// needs: *||')
  has() { [[ " $needs " == *" $1 "* ]]; }
  val() { echo " $needs " | grep -o " $1=[^ ]*" | sed "s/ $1=//"; }
  if has live && [ "${LIVE:-0}" != 1 ]; then echo "skip $name (live: needs LIVE=1 and a key)"; skipped=$((skipped + 1)); continue; fi
  log=$OUT/$name.log
  if has noserver; then
    TMPDIR=$NODE_TMP timeout 120 node "$js" > "$log" 2>&1; rc=$?
  else
    H=$(mktemp -d "${TMPDIR:-/tmp}/qtless-check-$name-XXXX"); mkdir -p "$H/ws"
    fake=$(val fake); fake=${fake:-echo}
    cfg=$H/ai.toml
    case "$(val toml)" in
      models) printf 'default = "anthropic:claude-sonnet-5-5"\n\n[[provider]]\nname = "anthropic"\nkind = "anthropic"\nmodels = ["claude-sonnet-5-5", "claude-opus-5-5", "claude-haiku-5-5"]\n\n[prices]\n"claude-sonnet-5-5" = {input = 10000, output = 0}\n' > "$cfg";;
      budget) cfg=$H/a/path/deep/enough/that/the/refusal/naming/it/must/wrap/in/the/pane/ai.toml; mkdir -p "$(dirname "$cfg")"  # daily cap 0: every turn is refused
              printf '[budget]\ndaily = 0\n\n[prices]\n"claude-sonnet-5-5" = {input = 3, output = 15}\n' > "$cfg";;
      cheap) printf '[prices]\n"claude-sonnet-5-5" = {input = 1, output = 1}\n' > "$cfg";;  # a search's own budget never trips
      *) printf '[prices]\n"claude-sonnet-5-5" = {input = 10000, output = 0}\n' > "$cfg";;
    esac
    E=(QTLESS_HOME=$H QTLESS_AI_CONFIG=$cfg QTLESS_AI_KEYS=$H/keys.json QTLESS_AI_VERIFIED=$H/verified.json)
    has noverify || env "${E[@]}" $PY bench/seed_verified.py > /dev/null
    has suite && env "${E[@]}" $PY -c 'from qtless import store, suites; suites.create(store.Store(), {"suite": 1, "name": "tiny", "graphs": {"kind": "ring", "n": [4, 5, 6, 6]}, "held_out": 0.5})' > /dev/null
    chat=; seed=$(val seed); [ -n "$seed" ] && chat=$(env "${E[@]}" $PY bench/$seed.py 2> "$H/seed.err" | tail -1)
    port=$(free_port); srv=$(start_server $fake $port $H "$H/server.log")
    hang=; hsrv=
    if has hang; then hport=$(free_port); hsrv=$(start_server hang $hport $H "$H/hang.log"); hang=http://127.0.0.1:$hport; fi
    wait_for $port && { [ -z "$hsrv" ] || wait_for $hport; } || { echo "FAIL $name (server did not start; $H/server.log)"; fail=$((fail + 1)); failed+=("$name"); kill $srv $hsrv 2>/dev/null; continue; }
    env "${E[@]}" BASE=http://127.0.0.1:$port HANG=$hang CHAT=$chat FAKE=$fake WS=$H/ws AI_TOML=$cfg KEYS=$H/keys.json \
      TMPDIR=$NODE_TMP timeout "${CHECK_TIMEOUT:-400}" node "$js" > "$log" 2>&1; rc=$?
    kill $srv $hsrv 2>/dev/null; wait $srv $hsrv 2>/dev/null
    rm -f "$H/keys.json"
  fi
  if [ $rc = 0 ]; then echo "ok   $name  $(grep -E 'passed$|cases ok|probes,' "$log" | tail -1)"; pass=$((pass + 1)); [ -n "${H:-}" ] && rm -r "$H"
  else echo "FAIL $name (exit $rc)  $log${H:+  server home $H}"; fail=$((fail + 1)); failed+=("$name"); fi
  H=
done
echo "$pass passed, $fail failed, $skipped skipped${failed:+: ${failed[*]}}"
[ $fail = 0 ]
