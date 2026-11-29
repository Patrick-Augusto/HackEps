# Blueprint — Vallcompanys Challenge (HackEPS)

> Step-by-step construction plan. Each step is **one PR** with a self-contained *context brief*:
> whoever picks up a step does not need to read the previous ones.
>
> - Contracts and detailed rules: [`SDD.md`](SDD.md) (cited as `SDD §n`)
> - Manual test cases: [`QA_PLAN.md`](QA_PLAN.md) (cited by IDs `PP-xx`, `REM-xx`, `REG-xx`)
> - Source of truth for the rules: `PedidoPienso/REGLAS_RETO_PEDIDO_PIENSO.md`, `Recordatorios/REGLAS_RETO_RECORDATORIOS.md` and the guides `*/GUIA_*.md`
> - Portuguese version: [`BLUEPRINT.pt-BR.md`](BLUEPRINT.pt-BR.md) (keep both in sync)
>
> Mode: **branch + PR** (`origin = github.com/Patrick-Augusto/HackEps`, default branch `main`).
> ⚠️ On 2026-11-28 the active `gh` account (`patrick-augusto-Cadex`) **cannot see the repo** ("Could not resolve
> to a Repository"). Until S01 fixes this, `gh pr create/merge` does not work — fallback: PRs via the web UI.
> The repo is also **not a fork** (its own initial commit), while the guide requires a public fork: decide in S01.

---

## 1. Overview

| Step | Owner | Title | Depends on | Parallel with | Model | Milestone |
|---|---|---|---|---|---|---|
| S01 | C | Infra and demo server | — | S02, S04 | default | M0 |
| S02 | B | Fake Brain + test fixtures | — | S01, S04 | **strong** | M0 |
| S03 | D | QA tools + real fixtures | S01 | S04, S05, S06, S07 | default | M0 |
| S03.5 | B (+D) | Align fake fixtures with real formats | S02, S03 | S04–S07 | default | M1 |
| S04 | A | `pp_rules` stub + farm/feed/silo matching | — | S01, S02, S03 | default | M0/M1 |
| S05 | A | `validate_pedido` R1–R8 | S02, S04, S03.5 | S06, S07 | **strong** | M2 |
| S06 | B | PedidoPienso flow (skeleton) | S02, S04 (stub only, task 0) | S05, S07 | default | M1 |
| S07 | C | Recordatorios mandatory | S02 | S04, S05, S06 | default | M1 |
| S08 | D | QA round 1 (REM + PP exit) | S01, S03, S06, S07 | S05, S09 | — | M1 |
| S09 | B | PedidoPienso: integration, confirmation, create | S05, S06 | S08 | **strong** | M2 |
| S10 | D + all | Full mandatory QA + fixes | S08, S09 | — | — | **M3 (gate)** |
| S11 | A | PP optionals (pure logic): farm `info` + `fecha_entrega` | S10 | S13, S15 | default | M4 |
| S12 | A | PP optionals (rules): secondary feeds + `dividir_pedido` | S11 | S13, S15 | **strong** | M4 |
| S13 | B | PP optionals (agent): queries, messages, show `info` and `FechaPedido` | S10, S11 (interface) | S12, S15 | default | M4 |
| S13.5 | B | PP optional: create N orders (split) in the agent | S12, S13 | S14 | **strong** | M4 |
| S15 | C | Watch UI (tiebreaker 1, SDD §0) | S10 | S11–S13 | default | M4 |
| S15.5 | C | (if kept) Firmware OTA | S15 | S11–S14 | default | M4 |
| S14 | C | Recordatorios optionals: natural language, list, cancel | S15 (same owner; UI first, SDD §0) | S11–S13.5 | default | M4 |
| S16 | D + all | Final regression, freeze and demo | S11–S15.5 (those that landed) | — | — | M5 |

### Dependency graph

```text
S01 ──► S03 ──► S03.5 ──► S05
   └───────────► S08
S02 ──► S03.5
   ├──► S06 ──► S08, S09
   └──► S07 ──► S08
S04 ──► S05 ──► S09 ──► S10
   └──► S06 (stub only)
S08 ──► S10 ══(gate M3)══╦══► S11 ──► S12 ──► S13.5 ──┐
                         ║     └──► S13 ──► S13.5     ├──► S16
                         ╚══► S15 ──► S15.5           │
                               └──► S14 ──────────────┘
```

### Parallelism per person (timeline)

```text
        M0            M1                M2              M3        M4                     M5
A:   S04 ───────────► S05 ──────────────────────────► (fix) ──► S11 ──► S12 ────────► S16
B:   S02 ──► S06 ──► S03.5 ────────────► S09 ───────► (fix) ──► S13 ──► S13.5 ──────► S16
C:   S01 ──► S07 ──────────────────────────────────► (fix) ──► S15 ──► S14 ────────► S16
D:   (S01) ► S03 ──► S08 ──► PP QA in chat.py after each merge ─► S10 ─► optional QA ─► S16
```

Critical path: **(S02 + S04 + S03.5) → S05 → S09 → S10**. Whoever is free helps A (pair on S05).

---

## 2. Invariants (check at the end of **every** step)

A single command, same in PowerShell and bash (created in S01): **`python tools/check.py`** (or `py -3.11 tools/check.py`).
It exits with a non-zero code and prints `FAIL Ix` if any item fails. It compares against the **template commit `f569dcd`**
(not `origin/main`, which moves and would forever "approve" a bad change that was already merged):

| Inv. | Check |
|---|---|
| I1 | `git diff --quiet f569dcd -- app.py call_LLM.py requirements.txt` (organizer files untouched, no new dependency) |
| I2 | in `git diff f569dcd -- config.py`, only `DEVICE_ID`, `PUBLIC_ENDPOINT_URL`, `LOCAL_PORT` lines change |
| I3 | firmware: outside `watch_ui.cpp`/`watch_app.cpp` (`CHAT_*` constants and IDs), nothing in `watch_chatbot/` changes — except on the S15.5 branch |
| I4 | `python -m unittest discover tests` green |
| I5 | `python -m compileall -q PedidoPienso Recordatorios tests tools` |

Skeleton (S01 creates it; ~30 lines, stdlib only — `subprocess`, `unittest`, `compileall`).
To really check Python 3.8, run `check.py` at least once with `py -3.8` if available.

Fixed rules (SDD §1): no `match`, no `X | None` in annotations (Python 3.8); no Brain access outside
`self.brain_api`; no exception reaches `app.py` (it becomes a short message); user-facing messages in Spanish.

## 3. Per-step flow (branch → PR → merge)

```bash
git switch main && git pull
git switch -c <step-branch>
# ... implement ...
python tools/check.py                        # I1–I5
git push -u origin <step-branch>
gh pr create --base main --title "<type>: <step> <title>" --body "Step SNN of docs/BLUEPRINT.md. Exit criteria: ..."
# reviewer: A↔B, C↔D. Merge only with I1–I5 ok.
gh pr merge --squash --delete-branch
```

If the active `gh` account cannot access the repo (see header), open/merge the PR via the web UI.
After the merge, C updates the demo server: `git pull` + restart `app.py` (no reloader).
**Only the demo server runs `app.py` with a live ngrok URL** (SDD §3) — `python app.py` re-registers `raton4`.
D records the tested commit hash in `QA_PLAN.md`.

**Rollback (any step):** `gh pr view <n>` → `git revert <merge-sha>` → `revert:` PR. No step runs a migration or
changes Brain data beyond test orders/reminders, so every step is reversible by revert.

---

## 4. Steps

### S01 — Infra and demo server · C · M0

**Branch:** `chore/infra` · **Depends on:** — · **Model:** default

**Context brief.** The backend is `app.py` (Flask, port 5000), which **must not be edited**. Brain calls
`POST <PUBLIC_ENDPOINT_URL>` through ngrok. There is only one watch (`raton4`, hotspot `HackEPS4`), so only one
backend can be registered at a time: this laptop becomes the "demo server". Registration happens automatically when
`app.py` starts (`AUTO_REGISTER_ON_STARTUP`). Delivery requires a **public** fork.

**Tasks**
0. Access: `gh auth status` / `gh auth switch` to the account that owns the repo (or add the active account as a collaborator).
   `gh repo view Patrick-Augusto/HackEps --json visibility,isFork,parent` must respond. The guide asks for a **public fork**
   of the organizers' repo; the current repo is not a fork → decide with the team/organizers (recreate it as a fork and
   migrate the history, or confirm a standalone public repo is accepted). **Do not** change visibility on your own.
1. Confirm `visibility = PUBLIC`.
2. `python -m pip install -r requirements.txt` (Python 3.11/3.12).
3. `ngrok config add-authtoken <token>` (token **outside** git) → `ngrok http 5000`.
4. `config.py`: `DEVICE_ID = "raton4"` (committed); `PUBLIC_ENDPOINT_URL = "https://<ngrok>/agent"` **local only**
   (`git update-index --skip-worktree config.py`). Post the live URL in the team channel for the devs.
5. Laptop time zone = Europe/Madrid (PowerShell: `Get-TimeZone`; macOS: `sudo systemsetup -gettimezone`).
5b. Create `tests/__init__.py`, `tools/` and `tools/check.py` (§2), so the invariants run from the first PR.
6. `python app.py` → log "URL publica registrada en brain".
7. On the watch: "hola" → must reach `/agent` (current reply = `NotImplementedError` error, expected at this stage).

**Verification**
```powershell
Invoke-RestMethod http://127.0.0.1:5000/health      # ok:true, device_id raton4
Invoke-RestMethod https://<ngrok>/health             # same result through the public URL
python tools/check.py
```

**Exit criteria:** `/health` ok locally and publicly; the `app.py` log shows the request coming from the watch; I1–I3 ok.
**Note:** if the ngrok URL changes → update `config.py` + restart `app.py` (SDD §11).

---

### S02 — Fake Brain + test fixtures · B · M0

**Branch:** `test/fakes` · **Depends on:** — · **Model:** strong (the fixtures define what everyone will test)

**Context brief.** The agents receive `brain_api`, a dict of functions. PedidoPienso uses `get_farms(vigente_only=True)`,
`get_farm(granja)`, `get_farm_lots`, `get_farm_silos`, `get_farm_program`, `get_piensos()` and
`create_pedido(granja, fecha_pedido, lote_granja, lines, metadata=None, observaciones="")`. Recordatorios uses
`list_reminders(include_closed=False, limit=10)`, `create_reminder(text, scheduled_at, tone="tono1", metadata=None)`
and `cancel_reminder(reminder_id)`. Exact return formats are in `PedidoPienso/GUIA_PEDIDO_PIENSO.md`
§"Endpoints de Brain disponibles" and `Recordatorios/GUIA_RECORDATORIOS.md`. The real helpers **raise an exception** on
HTTP errors (e.g. `get_farm` for a nonexistent farm).

**Tasks**
1. `tests/__init__.py` (empty) and `tests/fakes.py` with `fake_pp_api(data=None)` and `fake_rem_api(data=None)`:
   same keys and signatures as the real helpers, reading in-memory dicts; `calls` (list of `(name, args, kwargs)`);
   `fail=set()` flag to simulate an exception per helper (for the `BRAIN_ERROR` test).
2. Default fixtures in `tests/fakes.py`:
   - `0001` ENGORDE in force (vigente), 1 active lot, silos 1/2/3 (capacities 10000/8000/12000), 4-stage program with
     the guide's example at stage 3 (`Prevista=25000, DesvioInf=25, Desvio=40, Real=12700`), stages 1–2 complete, stage 4 `Real=0`;
   - `0002` not in force; `0003` in force with 2 active lots; `0004` in force with no active lot;
   - `0005` MADRES in force, silo→feed program;
   - `0009 Los Olivos` and `0019 Los Olmos` (name ambiguity);
   - feed catalog: one main feed per stage (1–4), one medicated feed for stage 4, one secondary feed for stage 3, two MADRES feeds (`Etapa=None`).
3. `tests/test_fakes.py`: smoke test that calls each fake helper once and checks the format.

**Verification:** `python -m unittest discover tests -v`
**Exit criteria:** anyone can write `api = fake_pp_api()` and test without network; the format matches
the guides; I1–I5 ok.

---

### S03 — QA tools + real fixtures · D · M0

**Branch:** `qa/tools` · **Depends on:** S01 · **Model:** default

**Context brief.** The tester needs two channels: the watch (official approval) and a fast terminal chat.
`tools/chat.py` mimics Brain: it sends `{device_id, agent, selected_agent, user_text, previous_state}` to
`http://127.0.0.1:5000/agent` and feeds back `agent_state`. The real LLM is called through Brain, so **confirmed
orders and reminders become real data**. Direct Brain calls outside the flow returned 403 on 2026-11-28
with no endpoint registered; try again once S01 is up.

**Tasks**
1. `tools/chat.py`: copy from SDD §9.2.
2. `tools/fixtures.py`: imports the helpers from `app.py` **read-only**, prints farms (`vigente_only=False`),
   type, lots, silos, program and feed catalog. (It is a QA script; agents are still forbidden from importing `app.py`.)
3. Fill table §1 of `QA_PLAN.md` (F1–F12) with real data. If it returns 403, record it and use the S08 fallback (task 2b) — it must be done **before** S10.
4. Run the `QA_PLAN.md` §0 pre-flight and record the result.

**Verification:** `python tools/chat.py Recordatorios` responds (even with a not-implemented error); `python tools/fixtures.py` prints data or a documented 403.
**Exit criteria:** fixture table filled in or blocker documented; I1–I5 ok.

---

### S03.5 — Align fake fixtures with real formats · B (+D) · M1

**Branch:** `test/fakes-real` · **Depends on:** S02, S03 · **Model:** default

**Context brief.** The S02 fixtures were invented before real data existed (codes `0001`, `0009`).
The real reference farm is `34300` (5 digits). Wrong formats in the fakes pass the tests and break on the
watch. D delivers the fixture table from `QA_PLAN.md` §1; B adjusts `tests/fakes.py` to the **same formats**
(number of digits in farm codes, feed code format, `Silo`/`Capacidad` types, similar real names)
while keeping the S02 scenarios.

**Tasks:** copy the real formats into the fakes; add a real-like 5-digit farm; tell A if any
format changes the matching.
**Exit criteria:** `python tools/check.py` green; no fake format diverges from table F1–F12.

---

### S04 — `pp_rules` stub + farm/feed/silo matching · A · M0/M1

**Branch:** `feat/pp-matching` · **Depends on:** — (pure function) · **Model:** default

**Context brief.** The user speaks; the transcript arrives with errors ("granja nueve", "silo dos", "pienso crecimiento
treinta y uno"). Rule 7 requires resolving the **official code** from Brain data and, if there is ambiguity
or no reliable match, **asking** — never choosing on the user's behalf. Stdlib only (no `jellyfish`). Contract
and algorithm: SDD §5.2.

**Tasks**
0. **First PR (≈15 min, unblocks S06):** `PedidoPienso/pp_rules.py` with `validate_pedido(pedido_list, brain_api)`
   returning the SDD §5.1 dict with `ok=False, missing=["Granja"]`. Only A edits this file afterwards.
1. `PedidoPienso/pp_matching.py`: `norm(texto)`, `resolve(texto, candidatos) -> {"status","value","opciones"}`,
   thresholds as constants at the top of the file.
2. Spanish number words **up to thousands** ("treinta y cuatro mil trescientos" → 34300); extract the numeric
   token and compare it with the numeric part of the code; break ties with the remaining words (SDD §5.2).
3. `tests/test_pp_matching.py`: `"granja 9"`→`0009`; `"treinta y cuatro mil trescientos"`→`34300`; `"los olivos"`→`0009`;
   `"los ol"`→`choice` [0009, 0019]; `"silo dos"`→`2`; `"crecimiento treinta y uno"`→`CC-31`; `"xyz"`→`none`;
   accents/case ignored.

**Verification:** `python -m unittest tests.test_pp_matching -v`
**Exit criteria:** all cases above pass; function has no I/O; I1–I5 ok.

---

### S05 — `validate_pedido` R1–R8 · A · M2

**Branch:** `feat/pp-rules` · **Depends on:** S02, S04, S03.5 · **Model:** strong (stage logic is the most evaluated part)

**Context brief.** `validate_pedido(pedido_list, brain_api) -> dict` holds **all** of PedidoPienso's mandatory
business rules. It creates nothing and does not change agent state. The return contract
(`ok/pedido/errors/choice/missing/info`) and the closed list of error codes are in SDD §5.1; the validation order
and the MADRES/ENGORDE formulas are in SDD §6.2. The points that break most often:
capacity is summed **per silo across the whole order**; stage limits use **projected consumption**
(`Real + order kilos for that stage`), regardless of line order; the current stage is the highest with `Real > 0`
(or 1); medicated feed is forbidden only in the **last** stage; never pick a lot, farm or silo for the user.
Total between 5000 and 27000, inclusive. The farm is matched against **`get_farms(vigente_only=False)`** (otherwise a
non-vigente farm said by name matches a similar vigente one); `get_farm` with **HTTPError 404 → `FARM_NOT_FOUND`**;
any other Brain exception → `BRAIN_ERROR`, never propagated. `MEDICATED_LAST_STAGE` is checked **before**
main/secondary (SDD §6.2), otherwise it is unreachable.

**Tasks**
1. `PedidoPienso/pp_rules.py` with `validate_pedido` following steps 1–10 of SDD §6.2; fetch Brain data at most
   once per call; process cache (TTL ~10 min) for `get_piensos`/`get_farms`.
2. Normalization: `Kilos` → number (accept `"6.000"`, `"6000 kg"`); `Silo` compared as `int`; official codes in the returned `pedido`.
3. Empty `FechaPedido` → today as `YYYYMMDD` (S11 replaces this).
4. `tests/test_pp_rules.py`: one test per SDD §5.1 error code + the desk check (18750/35000; 12700+5000 blocks stage 4;
   12700+6050 allows it; 33000+5000 → `STAGE_MAX_EXCEEDED` with 2000 remaining) + the same test with lines in reverse order
   + valid MADRES order + valid ENGORDE order with two feeds, one of them across two silos + non-vigente farm
   **by name** → `FARM_NOT_VIGENTE` + `get_farm` 404 → `FARM_NOT_FOUND` + medicated feed (not in the program) in the last
   stage → `MEDICATED_LAST_STAGE` + ENGORDE feed on a MADRES farm + feed from an earlier stage.

**Verification:** `python -m unittest tests.test_pp_rules -v`
**Exit criteria:** all codes covered; no `create_pedido` call in `calls`; I1–I5 ok.
**Planned mutation:** if S05 goes beyond ~3h, split into S05a (R1, R3, R4, R5, R7, R8) and S05b (R6 MADRES/ENGORDE).

---

### S06 — PedidoPienso flow (skeleton) · B · M1

**Branch:** `feat/pp-flow` · **Depends on:** S02, S04 task 0 (`pp_rules.py` stub) · **Model:** default

**Context brief.** `app.py` does: `agent = PedidoPiensoAgent(payload)` → LLM → `set_llm_response` →
`validateResponse()` → `processResponse()` → `build_result()`. The returned `agent_state` comes back as
`previous_state` on the next message; therefore `prevState.ModelParms.Estado/Validado` were written by us
(trustworthy) and the LLM's proposal never is. In this step, **no** business rules: `validatePedido` delegates to
`pp_rules.validate_pedido` (the S04 task 0 stub, which returns `missing` until S05 lands; B does not edit `pp_rules.py`).
States and transitions: SDD §6.1. Responsibilities: SDD §6.3.

**Tasks**
1. `PedidoPiensoAgent.validateResponse()`: validates the structure (fills missing keys with defaults), forces
   `ModelName`, ignores the LLM's `Validado`, normalizes an invalid state, handles broken JSON (keeps prev + "No te he entendido").
2. Deterministic exit fallback: normalized `userMessageText` = `salir|cancelar|terminar|adios|fin` → `PP_EXIT`,
   whatever the LLM proposes (SDD §6.3).
2b. `processResponse()`: `PP_EXIT` → `end_conversation()` + "Hasta luego."; `PP_INFO_*` → `handle_info_state` ("coming soon" message); everything else → nothing. `PP_CREATE` **blocked** until S09.
3. Prompt (`PedidoPiensoPrompt.py`): first version with the SDD §6.3 instructions (preserve the order, don't invent codes, exit from any state, short Spanish).
4. `tests/test_pp_flow.py`: EXIT ("salir", "cancelar", "terminar") in WAITING/CAPTURE/CONFIRM, including when the LLM proposes another state; JSON without `ModelParms` does not raise; invented state → CAPTURE/WAITING; the LLM's `Validado="Si"` is ignored.

**Verification:** `python -m unittest tests.test_pp_flow -v`; `tools/chat.py PedidoPienso`: "hola" → guides the user; "salir" → `[conversa encerrada]`.
**Exit criteria:** no `app.py` path returns 500 for PedidoPienso; I1–I5 ok.

---

### S07 — Recordatorios mandatory · C · M1

**Branch:** `feat/reminders` · **Depends on:** S02 · **Model:** default

> **State on 2026-11-28 (mutation M-02):** there is already uncommitted work in the working tree
> (`ReminderAgent.py` +~290 lines, `ReminderPrompt.py`, `Recordatorios/test_reminder_agent.py`) that includes
> parts of S14 (natural language, list, cancel). The owner must: move the tests to `tests/test_reminder.py`
> in `unittest` format (otherwise I4 does not run them); check every criterion of this step; and choose between keeping
> the S14 parts (log in §6 that S07+S14 were merged and run REM-12…15 already in M1) or isolating them behind the gate.

**Context brief.** The 6 mandatory rules: create with date + time (text optional, alarm without text is valid);
real date/time (`strptime` rejects 31-02 and 25:00); **in the future** relative to the laptop's `datetime.now()`
(the same clock `app.py` injects into the prompt); tone in `tono1|2|3`, invalid or missing → `tono1` with no error;
summary + confirmation before creating; exit at any time. `scheduled_at` = `YYYY-MM-DD HH:MM`.
`validateReminder` contract: SDD §5.3. Safe confirmation: SDD §5.4. States: SDD §7.1.

**Tasks**
1. `ReminderAgent.validateResponse/validateReminder/processResponse/createReminder` per SDD §7.
2. Confirmation: only create if `prev.Estado == REM_CONFIRM`, `prev.Validado == "Si"` and the LLM proposes `REM_CREATE`; if the user brings new data → new summary.
3. `create_reminder` error → do not announce success, stay in CONFIRM.
4. After creating: store `ReminderId`, short message, `end_conversation()`.
5. Prompt: fixed structure, `Fecha` `DD-MM-YYYY`, `Hora` `HH:MM`, "sí/confirmo" with prev CONFIRM → `REM_CREATE`.
5b. Deterministic exit: "salir/terminar/cancelar" **on their own** → `REM_EXIT`; "cancela el de las 10" → `REM_CANCEL`.
5c. Spain time = `datetime.now()` on the server in Madrid; **no `zoneinfo`** (SDD §7.2).
5d. Create from the `prevState` snapshot (SDD §5.4).
6. `tests/test_reminder.py`: 31-02-2027, 25:30, past, no text ok, tono7 → tono1, create without a prior CONFIRM does not call `create_reminder`, change during CONFIRM → new summary, Brain exception → no success.

**Verification:** `python tools/check.py`; `tools/chat.py Recordatorios` with date +5 min → "sí" (the only test reminder that rings; all others in 2027).
**Exit criteria:** tests green; the reminder created via chat shows up and rings on the watch; I1–I5 ok.

---

### S08 — QA round 1 · D · M1

**Branch:** `qa/round-1` (`QA_PLAN.md` only) · **Depends on:** S01, S03, S06, S07

**Context brief.** First validation on the real watch. Goal: prove the end-to-end chain
(watch → Brain → ngrok → `app.py` → reply with voice) and the mandatory Recordatorios rules before the
order rules are ready. D does not fix code: opens a bug using template §7 of `QA_PLAN.md` and tags the owner.

**Tasks**
1. Pre-flight §0. Record the commit.
2. Run REM-01…REM-11 (incl. REM-09b) and PP-01 on the watch (and first in `chat.py`, to go faster).
2b. Fixture fallback (if S03 got 403): run `tools/fixtures.py` on the demo server with `app.py` registered, or a
    throwaway `debug/dump` branch (never merged) — must be done **before** S10.
3. Run REG-01, REG-02, REG-03 (agent switching in both directions).
4. Record in `QA_PLAN.md` the bad transcripts received (they go to A to tune the matching).

After S08, D **does not wait** for S09: after each merged PedidoPienso PR, run the already-covered PP cases in `chat.py`.

**Exit criteria:** every listed case has a result; bugs filed as issues (`gh issue create --label bug`) with the owner; REM-03 confirms the time zone (the alarm rings at the right time).

---

### S09 — PedidoPienso: integration, confirmation and create · B · M2

**Branch:** `feat/pp-create` · **Depends on:** S05, S06 · **Model:** strong (the creation gate is where a bug costs the grade)

**Context brief.** With the real `validate_pedido` (S05), wire the full flow. Message precedence:
`errors` > `choice` > `missing`, one problem at a time. `ok` → `PP_CONFIRM` + `Validado="Si"` + summary. Create
**only** if the SDD §5.4 conditions hold (prev CONFIRM/Si, LLM proposes CREATE, revalidation ok) and **from the
`prevState` snapshot**, not from the LLM's re-emission on "sí" (the LLM may reorder lines or change types — requiring
equality would block "sí" forever). `create_pedido` receives flattened `lines`
`[{"pienso","kilos": number,"silo"}]` with official codes. Create failure → no success announcement.
After success: message with `pedido_id` + `kilos_totales` and `end_conversation()`.

**Tasks**
1. `validateResponse`: call `validatePedido` in CAPTURE/CONFIRM/CREATE states with data; apply the SDD §6.1 table.
2. Build summary and voice (SDD §6.3 format).
3. `createPedido` + `should_end_conversation_after_create = True`.
4. Safeguard: if the LLM dropped lines that existed in prev without the user asking to remove them, restore them from prev (SDD §11).
5. Prompt: handle `choice` ("la primera", "el lote 03"), "no" during CONFIRM → CAPTURE.
6. `tests/test_pp_flow.py` (extend): the guide's 6 checklist cases with the fake Brain; "does not create without CONFIRM"; "'sí' in CAPTURE does not create";
   "LLM reorders lines/changes types on 'sí' → still creates, with the snapshot's lines"; "LLM proposes CAPTURE with new data → new summary"; "exception in create"; `lines` sent exactly matching the order.

**Verification:** `python -m unittest discover tests -v`; `tools/chat.py PedidoPienso` with the valid F1 order → `pedido_id`.
**Exit criteria:** tests green; PP-17 passes in `chat.py`; I1–I5 ok.

---

### S10 — Full mandatory QA + fixes · D + all · **Gate M3**

**Branch:** `qa/round-2` + the owners' `fix/*` branches · **Depends on:** S08, S09

**Context brief.** No optional work starts before this gate. It closes with (QA_PLAN, "Como usar" item 4): round 1 =
**every `OBR` case PASS on the watch**; round 2, on the same commit = the guide's 6-case checklist + the `OBR` cases
touched by fixes. Time-box of 2h beyond plan; if exceeded → the team decides what to freeze. Cycle: D runs → files bugs →
owner fixes in `fix/<bug>` with a test that reproduces it → merge → C updates the server → D retests.

**Tasks**
1. D: full round — every `OBR` case in QA_PLAN (REM-01…REM-11 + REM-09b; PP-01…PP-22 with the
   b-suffixed ones: 03b, 07b, 08b, 09b, 17b, 22b; REG-01…REG-04, REG-06). REG-05 is covered by an automated test.
2. Owners: fix at the root cause, always with a new automated test that fails before the fix.
3. A: tune the matching thresholds with the real transcripts collected.
4. Two clean rounds → `git tag v1-obrigatorio && git push --tags`.
5. C: cancel leftover test reminders via `cancel_reminder` (QA_PLAN §6).

**Exit criteria:** tag `v1-obrigatorio` pushed; `QA_PLAN.md` with both rounds recorded; zero open `bug` issues on `OBR` cases.

---

### S11 — PP optionals: farm info + delivery date · A · M4

**Branch:** `feat/pp-opt-info-fecha` · **Depends on:** S10 · **Model:** default

**Context brief.** **Pure logic only** (A's files); showing it in the agent is S13 (B), so A and B do not edit
the same file. Optional rule 5: fill `info` (current stage, main feed, pending `Prevista - Real`) in the
`validate_pedido` return. Optional rule 6: compute `FechaPedido` using Spain time and a 13:00 cutoff
(before → +1 day, after → +2; weekend → next business day; Friday: before 13:00 →
Monday, after → Tuesday; user date on a weekend → Monday/Tuesday depending on the time; "día 25" → current month
or the next one if it has passed). Format `YYYYMMDD`. Full text in `REGLAS_RETO_PEDIDO_PIENSO.md` optional 6.
"Now" = the server's `datetime.now()` in Madrid (SDD §7.2), **injected** as a parameter.

**Tasks**
1. `pp_rules.py`: fill `info`.
2. `PedidoPienso/pp_fecha.py`: `fecha_entrega(ahora, fecha_usuario=None) -> "YYYYMMDD"` (pure function, `ahora` injected).
3. Tests: Mon 12:59, Mon 13:00, Thu 13:00 (→ Monday), Fri 12:00, Fri 14:00, Sat, Sun 13:00 (→ Tuesday), user date
   on Saturday before/after 13:00, "día 25" already past, "día 25" = today, "día 31" in a 30-day month.

**Exit criteria:** tests green; interface (`info`, `fecha_entrega`) communicated to B; I1–I5 ok. (PP-23/PP-24 on the watch close in S13.)

---

### S12 — PP optionals: secondary feeds + order splitting · A · M4

**Branch:** `feat/pp-opt-split` · **Depends on:** S11 · **Model:** strong

**Context brief.** Optional 4: a secondary feed (`Principal=False`) for ENGORDE only in its own stage,
with quantity ≤ `Prevista - Real` for that stage; never on MADRES. Replaces S05's blanket `SECONDARY_NOT_ALLOWED`.
Optional 2: above 27000 kg, split into N orders **for the same farm**, each between 5000 and 27000 and valid
under every rule (per-silo capacity of each order, stage limits considering the cumulative amount). This changes
`ModelParms.Pedido` to N elements — R1 (`MULTI_FARM`) still applies only to different farms. The agent part
(`createPedido` iterating N orders) is **B's S13.5**; this step only touches `pp_rules.py`.

**Tasks**
1. `pp_rules.py`: secondary-feed rule + `dividir_pedido(pedido) -> [pedidos]`.
2. Tests: secondary feed in the right/wrong stage/exceeding; 30000 kg → 2 valid orders; 60000 kg; a split that would produce an order < 5000 kg → redistribute or reject.

**Exit criteria:** tests green; PP-26 PASS (PP-25 closes in S13.5); `OBR` regression PASS; I1–I5 ok.

---

### S13 — PP optionals: queries + natural messages · B · M4

**Branch:** `feat/pp-opt-info` · **Depends on:** S10, S11 (`info`/`fecha_entrega` interface) · **Model:** default

**Context brief.** Optional 1: states `PP_INFO_FARMS`, `PP_INFO_SILOS`, `PP_INFO_PROGRAM`, `PP_INFO_PEDIDO`
in `handle_info_state` — read-only, they return to CAPTURE **keeping** the order being built, at most 5 items
per message (small screen). Optional 3: review every message against the SDD §8 rules (≤200 characters,
one requested action at a time, one-sentence voice).

**Tasks**
0. Show S11's `info` right after the farm is validated, before asking for the feed (optional 5); fill `FechaPedido`
   with `fecha_entrega` (optional 6) and show it in the summary.
1. Implement the 4 queries with `brain_api` (reuse S04's matching for "silos de la granja nueve").
2. Review the SDD §5.1 error messages on the real watch (D reads the screen and listens to the voice).
3. Tests: no query calls `create_pedido` or loses the prev order.

**Exit criteria:** PP-23, PP-24, PP-27 and REG-06 PASS; `OBR` regression PASS; I1–I5 ok.

---

### S13.5 — PP optional: create N orders (split) · B · M4

**Branch:** `feat/pp-opt-split-agent` · **Depends on:** S12, S13 · **Model:** strong

**Context brief.** With S12's `dividir_pedido`, the agent shows a summary of the N orders, asks for **one** confirmation and
creates the N orders from the `prevState` snapshot. If order k fails: report which ones were created (with `pedido_id`)
and which were not; on retry, **never** recreate the ones already created (store the created ids in the state).

**Tasks:** `createPedido` iterating; summary of N orders ≤ ~200 characters; tests with a failure on the 2nd of 3 orders.
**Exit criteria:** PP-25 PASS; `OBR` regression PASS; I1–I5 ok.

---

### S14 — Recordatorios optionals: natural language, list, cancel · C · M4

**Branch:** `feat/rem-opt` · **Depends on:** S10; comes after S15 in C's queue (UI is tiebreaker 1, SDD §0). If S07
already brought these parts (mutation M-02), this step becomes verification only. · **Model:** default

**Context brief.** Natural language ("en 10 minutos", "mañana a las 9", "esta tarde" = 17:00) lives **in the prompt**:
`app.py` already injects "Fecha y hora actual"; the LLM converts to absolute `Fecha`/`Hora` and the backend still
validates. List: `list_reminders(limit=5)`, short reply. Cancel: by `ReminderId` or by matching
`Hora`/`Fecha`/`Texto` against the list; single match → `cancel_reminder`; several → ask which; none → say so
(SDD §7.2). Brain exception → do not announce the cancellation.

**Tasks**
1. Prompt: relative-expression rules + examples.
2. `handle_info_state` and `handle_cancel_state`.
3. Tests: cancel with 0/1/2 matches; listing does not change the reminder being captured.

**Exit criteria:** REM-12…REM-15 PASS; `OBR` regression PASS; I1–I5 ok.

---

### S15 — Watch UI · C · M4

**Branch:** `feat/watch-ui` · **Depends on:** S10 · **Model:** default

**Context brief.** Tiebreaker, never at the expense of the mandatory part. Edit **only** `watch_chatbot/watch_ui.cpp` and the
`CHAT_*` constants in `watch_app.cpp`. Forbidden files and constants: `watch_chatbot/GUIA_PERSONALIZACION_RELOJ.md`.
`DEVICE_ID`/SSID/password: only replace `X` with `4` (`raton4`, `HackEPS4`, `reto.vallcompanys4`) — and **do not commit** that change if
the repo must keep the template (decide with the team; default: commit it, since the fork belongs to the team). Arduino IDE 2,
board `ESP32S3 Dev Module`, libraries `ArduinoJson` and `Arduino GFX Library`.

**Tasks**
1. Save the current firmware (binary/state) before flashing the first build.
2. Anchor the visuals in the domain (farm, feed, silo), no template look; small, reversible changes.
3. Every flashed build → D runs the full REG-07.

**Verification:** `git diff --stat f569dcd -- watch_chatbot/` shows only `watch_ui.cpp` (and `watch_app.cpp` with `CHAT_*`/IDs).
**Exit criteria:** REG-07 PASS; `OBR` regression PASS with the new firmware; if anything fails → reflash the previous firmware (physical rollback).

---

### S15.5 — (if kept) Firmware OTA · C · M4

**Branch:** `feat/watch-ota` · **Depends on:** S15 · **Model:** default

**Context brief (mutation M-03).** There is already uncommitted OTA work in the working tree: `watch_ota.cpp`
(ArduinoOTA, `verifyRollbackLater()`, `esp_ota_mark_app_invalid_rollback_and_reboot()` after 180 s without Wi-Fi) and
changes to `watch_chatbot.ino`/`watch_app.h`. This **goes beyond the scope allowed** by
`GUIA_PERSONALIZACION_RELOJ.md` (only `watch_ui.cpp` + `CHAT_*` constants) and, if flashed, losing the hotspot could
reboot or roll back the watch in the middle of QA or the demo.

**Tasks**
1. Now: move the work to the `feat/watch-ota` branch (the author does it; nobody deletes someone else's work).
   **Original** firmware on the watch until M3.
2. Decide with the team whether OTA is worth the risk (it scores nothing; it is only a flashing convenience).
3. If kept: check the partition scheme does not wipe `/sounds/`; run the full REG-07 + a "hotspot
   drops for 4 min" test before using it in the demo.

**Exit criteria:** branch isolated; decision recorded in §6; if flashed, REG-07 PASS.

---

### S16 — Final regression, freeze and demo · D + all · M5

**Branch:** `qa/final` · **Depends on:** the S11–S15.5 steps that landed (those that did not stay out of the demo)

**Context brief.** One hour before the demo, `main` freezes: only `fix:` for blocking bugs. The demo follows SDD §12 and
each owner explains their part (A rules/stages, B state machine, C reminders/watch, D QA strategy).
The jury must be able to open the public fork.

**Tasks**
1. Full round: `OBR` + the `OPC` cases that landed + `REG`, on the final commit.
2. `git tag v2-final && git push --tags`; check the fork is public (`gh repo view --json visibility`).
3. Timed demo rehearsal; prepare the data (reminder +2 min, invalid farm, valid ENGORDE farm);
   cancel leftover test reminders so nothing rings during the presentation.
4. Confirm ngrok + `app.py` are stable; do not restart during the presentation.

**Exit criteria:** tag `v2-final`; rehearsal without failures; fork URL delivered to the organizers.

---

## 5. Plan mutation protocol

Every change to the plan is recorded in table §6 (date, step, type, reason, who approved).

| Type | When | How |
|---|---|---|
| **Split** | Step exceeds ~3h or the PR exceeds ~400 lines | `SNNa`/`SNNb`, each with its own brief; dependencies inherited |
| **Insert** | Systemic QA bug or newly discovered dependency | `SNN.5` between steps; update the graph |
| **Skip** | Optional with no time left | Mark `SKIPPED` + reason; never skip a mandatory step (S01–S10) |
| **Reorder** | External blocker (Brain down, watch unavailable) | Only between steps with no dependency on each other |
| **Abandon** | Optional that breaks the `OBR` regression with no fix within 1h | `git revert` the PR + `ABANDONED` |

Gate M3 (S10) cannot be removed or reordered.

## 6. Mutation log

| Date | Step | Type | Reason | Approved by |
|---|---|---|---|---|
| 2026-11-28 | M-01: S03.5, S13.5, S15.5 + stub in S04 | Insert | Adversarial review: false parallelism (A/B in the same file), fake fixtures ≠ real formats, OTA with no owner | pending (team) |
| 2026-11-28 | M-02: S07/S14 | Merge | S07 and S14 landed together in `feat/reminders`; S14 became verification only (unit tests for cancel 0/1/2 matches and list-keeps-capture added; REM-12…15 on the watch still to run) | C |
| 2026-11-28 | M-03: S15.5 | Insert | OTA kept (already on main; lets us update the firmware over HackEPS4 without a cable). I3 now also allows `watch_app.h`, `watch_fonts.h`, `watch_chatbot.ino`, `watch_ota.cpp` (`tools/check.py`). Real OTA send + hotspot-drop test still to run | C |
| 2026-11-28 | S01 | Deviation | The live ngrok URL in `config.py` (`PUBLIC_ENDPOINT_URL`) was committed, against "local only". Accepted: the URL is not a secret (token stays outside git); update it in `config.py` if ngrok restarts | C |
| 2026-11-28 | I3 / firmware scope | Rule change | Challenge owner (Vallcompanys): any file may be modified as long as everything works on the watch and the mandatory rules hold. The template's "only `watch_ui.cpp` + `CHAT_*`" limit was our stricter internal rule; I3 now enforces the allowed list in `tools/check.py`, and REG-07 on the watch is the real gate for firmware changes | Patrick (team), per the challenge owner |
| 2026-11-28 | S14 ⇄ S15 | Reorder | SDD §0: watch UI is tiebreaker 1, before the optionals | pending (team) |
| 2026-11-28 | M-04: S12 (split) + S13.5 | Merge | B did the split part of S12 (`dividir_pedido` in `pp_rules.py`, A's file) together with S13.5: > 27000 kg becomes N equal orders (≥ 13500 kg each), capacity and stage limits checked on the total; created ids kept in `ModelParms.Creados` so a retry never re-creates. `PP_INFO_*` queries capped at 5 items. A still owns the secondary-feed rule (already in `pp_rules.py`). PP-25 still to run on the watch | B |
| 2026-11-28 | S15.5 / `watch_network.cpp` | Firmware change | Hotspot-drop test: an upload with no Wi-Fi opened the network list, and the 15 s auto-retry only runs in chat, so the watch stayed stuck there. Fix: stay in chat ("Sin WiFi: espera y repite") and let the retry reconnect. The file is on the GUIA's forbidden list; allowed by the challenge owner's ruling (row above), added to I3 in `tools/check.py`. Covered by the drop/reconnect test. Trade-off: a WRONG saved password now retries forever with no on-watch way back to the list (reflash needed); low risk for raton4, its credentials are compiled in | C (hackeps-fb), reviewed by hackeps-82 |
| 29/11 | Previsão de pedidos | Nova feature planejada à parte em `docs/SDD_PREVISION.md` (passos P0–P7, invariantes I6–I9) | Pedido do time: a granja nunca ficar sem pienso |
