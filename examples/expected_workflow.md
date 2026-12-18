# Expected Workflow (sanitized walkthrough)

This example shows the intended loop between a cloud planning model and the
local model, using `examples/sample_fake.log` as the synthetic input. No live
server output is stored in this repository.

Placeholders: `<REPO_DIR>` is the full path to your clone, `<USER_HOME>` is your
home folder.

## 1. Cloud planner side

The cloud-side assistant plans the task and prepares an instruction without
reading private raw data into its own context. It points at a file path and
calls the wrapper from the repo root:

```bash
# Preferred: sensitive/raw input already on disk
python scripts/qwen_auto.py --file examples/sample_fake.log --mode triage

# Or drop a file into the inbox and let the watcher pick it up
#   <REPO_DIR>/inbox/triage_sample_fake.log
#   (watcher started with: python scripts/qwen_auto.py --watch --notify)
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

| Script | Input flag | System prompt | Truncation | Use |
| --- | --- | --- | --- | --- |
| `scripts/qwen_auto.py` | `--file <path>` | Auto-injected from `prompts/purple_team.txt` | 28000 chars (tail for `.log`) | Primary workflow, modes, inbox watcher |
| `scripts/ask_local.py` | `--prompt-file <path>` | None | None | Single-shot fallback |

Both accept inline `--prompt "..."` for short non-sensitive instructions, save
to `<USER_HOME>/local_outputs/` (or `LOCAL_OUT_DIR`), and print only a
`Saved ...` line unless `--stdout` is explicitly passed (never do that for
private work). `qwen_auto.py` prints `Saved <N> tokens -> <path>` and
`ask_local.py` prints `Saved <N> tokens to <path>`.

## 3. Verification step (`py_compile` and tests)

After any edit, verify syntax and tests offline before running a task:

```bash
python -m py_compile <REPO_DIR>/scripts/qwen_auto.py
python -m py_compile <REPO_DIR>/scripts/ask_local.py
python -m unittest discover -s <REPO_DIR>/tests -v
```

## 4. Simulated smoke-test output

This is a synthetic example of what the terminal prints for one benign test
(`--stdout` intentionally omitted). The script prints only the `Saved ...`
line, and the marker `AUTO_OK` is the text inside the saved file, checked by a
small local snippet that prints `SMOKE_TEST=PASS` (or `FAIL`) plus a byte count.

```text
Saved 4 tokens -> <USER_HOME>/local_outputs/local_1710000100000.md
```

The saved file would contain `AUTO_OK`. Other example markers are `WATCH_OK`
and `HERMES_AUTO_OK`, also checked from the saved files. On pass, the temporary
smoke-test output file is deleted.
