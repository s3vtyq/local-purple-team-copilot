# Expected Workflow (sanitized walkthrough)

This example shows the intended loop between a cloud planning model and the
local model, using `examples/sample_fake.log` as the synthetic input. No live
server output is stored in this repository.

## 1. Placeholder skeleton (cloud planner side)

The cloud-side assistant plans the task and prepares an instruction without
reading private raw data into its own context. It writes/points to a path and
invokes the wrapper via the terminal:

```bash
# Preferred: sensitive/raw input already on disk
python <REPO_DIR>/scripts/qwen_auto.py --file "<REPO_DIR>/examples/sample_fake.log" --mode triage

# Or drop a file into the inbox and let the watcher pick it up
#   <REPO_DIR>/inbox/triage_sample_fake.log
#   (watcher started with: python <REPO_DIR>/scripts/qwen_auto.py --watch --notify)
```

Only the one-line confirmation returns to the cloud context:

```text
Saved 412 tokens -> <USER_HOME>/local_outputs/sample_fake_1710000000000.md
```

The cloud assistant reports that path but does NOT read the Markdown file back
unless the user explicitly asks. Optional Hermes delegation uses the bundled
skill (`hermes-skill/SKILL.md`): `/local-qwen` loads the same operating rules
(prefer `--file`, never `--stdout`, never read outputs back).

## 2. CLI difference between the two scripts

| Script | Input flag | System prompt | Use |
| --- | --- | --- | --- |
| `scripts/qwen_auto.py` | `--file <path>` | Auto-injected from `prompts/purple_team.txt` | Primary workflow, modes, inbox watcher |
| `scripts/ask_local.py` | `--prompt-file <path>` | None (minimal fallback) | Single-shot fallback / minimal dependency-free use |

Both accept inline `--prompt "..."` for short non-sensitive instructions, save
to `<USER_HOME>/local_outputs/` (or `LOCAL_OUT_DIR`), and print only
`Saved <N> tokens ...` unless `--stdout` is explicitly passed (never do that
for private work).

## 3. Verification step (`py_compile`)

After any edit, verify syntax offline before running a task:

```bash
python -m py_compile <REPO_DIR>/scripts/qwen_auto.py
python -m py_compile <REPO_DIR>/scripts/ask_local.py
```

## 4. Simulated smoke-test output

These are synthetic placeholders illustrating the expected single-line
confirmations from three benign tests (`--stdout` intentionally omitted):

```text
Saved 4 tokens -> <USER_HOME>/local_outputs/auto_smoke_1710000100000.md
AUTO_OK

Saved 3 tokens -> <USER_HOME>/local_outputs/watch_smoke_1710000200000.md
WATCH_OK

Saved 5 tokens -> <USER_HOME>/local_outputs/hermes_auto_test_1710000300000.md
HERMES_AUTO_OK
```

In the real test, a short local Python snippet checks that the saved file
contains the expected marker and prints only `SMOKE_TEST=PASS` (plus byte
count) so the content does not re-enter cloud context. The temporary smoke-test
output file is deleted afterward on pass.
