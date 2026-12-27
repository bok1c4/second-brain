#!/usr/bin/env bash
# Lažni `claude` za testove. Čita upit sa stdin-a i ispisuje stream-json redove.
# Ponašanje bira FAKE_MODE: (prazno) | error | crash | echo | hang | big | nodelta | maxturns
exec python3 -c '
import json, os, sys, time
mode = os.environ.get("FAKE_MODE", "")
if sys.argv[1:3] == ["auth", "status"]:
    if mode == "crash":
        sys.exit(1)
    leaked = sorted(k for k in os.environ if k.startswith("ANTHROPIC"))
    print(json.dumps({"loggedIn": True, "authMethod": "api_key_leak" if leaked else "claude.ai"}))
    sys.exit(0)
if mode == "nostdin":  # nikad ne pročita upit
    time.sleep(8); sys.exit(0)
prompt = sys.stdin.read()
def out(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n"); sys.stdout.flush()
def delta(text):
    out({"type": "stream_event", "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": text}}})
out({"type": "system", "subtype": "init", "apiKeySource": "none"})
if mode == "crash":
    sys.stderr.write("fatal: not logged in\n"); sys.exit(1)
if mode == "error":
    out({"type": "result", "subtype": "success", "is_error": True, "result": "Usage limit reached"}); sys.exit(1)
if mode == "maxturns":
    out({"type": "result", "subtype": "error_max_turns", "is_error": False}); sys.exit(0)
if mode == "orphan":  # dete nadživi proces i drži njegov stdout otvoren
    import subprocess
    subprocess.Popen(["sleep", "8"])
    delta("poc"); time.sleep(8); sys.exit(0)
if mode == "hang":
    delta("poc"); time.sleep(30); sys.exit(0)
if mode == "echo":
    args = sys.argv[1:]
    rules = open(args[args.index("--system-prompt-file") + 1], encoding="utf-8").read()
    leaked = sorted(k for k in os.environ if k.startswith("ANTHROPIC"))
    out({"type": "result", "subtype": "success", "is_error": False, "result": json.dumps(
        {"stdin": prompt, "cwd": os.getcwd(), "rules": rules, "args": args, "leaked": leaked}, ensure_ascii=False)})
    sys.exit(0)
if mode == "big":
    delta("x" * 300000)
    out({"type": "result", "subtype": "success", "is_error": False, "result": "x" * 300000}); sys.exit(0)
if mode == "preamble":  # tekst pre pretrage, pa pravi odgovor u drugom krugu
    delta("Proveriću na vebu. ")
    out({"type": "stream_event", "event": {"type": "content_block_start", "content_block": {"type": "tool_use"}}})
    delta("Klijent je rekao: ERP")
    out({"type": "result", "subtype": "success", "is_error": False, "result": "Klijent je rekao: ERP"}); sys.exit(0)
if mode == "nodelta":
    out({"type": "result", "subtype": "success", "is_error": False, "result": "Zdravo svima"}); sys.exit(0)
out({"type": "stream_event", "event": {"type": "content_block_delta", "delta": {"type": "thinking_delta", "thinking": "hm"}}})
delta("Zdra"); delta("vo")
out({"type": "assistant", "message": {"content": [{"type": "text", "text": "Zdravo"}]}})
out({"type": "result", "subtype": "success", "is_error": False, "result": "Zdravo"})
' "$@"
