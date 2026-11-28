# Blueprint — Reto Vallcompanys (HackEPS) · pt-BR

> Plano de construção passo a passo. Cada passo é **um PR** e tem um *context brief*
> autocontido: quem pega o passo não precisa ler os anteriores.
>
> - Contratos e regras detalhadas: [`SDD.md`](SDD.md) (citado como `SDD §n`)
> - Casos de teste manuais: [`QA_PLAN.md`](QA_PLAN.md) (citado pelos IDs `PP-xx`, `REM-xx`, `REG-xx`)
> - Fonte da verdade das regras: `PedidoPienso/REGLAS_RETO_PEDIDO_PIENSO.md`, `Recordatorios/REGLAS_RETO_RECORDATORIOS.md` e as guias `*/GUIA_*.md`
> - Versão em inglês (principal): [`BLUEPRINT.md`](BLUEPRINT.md) (manter as duas sincronizadas)
>
> Modo: **branch + PR** (`origin = github.com/Patrick-Augusto/HackEps`, `main` padrão).
> ⚠️ Em 2026-11-28 a conta ativa do `gh` (`patrick-augusto-Cadex`) **não enxerga o repo** ("Could not resolve
> to a Repository"). Até o S01 resolver isso, `gh pr create/merge` não funciona — fallback: PRs pela web.
> O repo também **não é um fork** (commit inicial próprio), e a guia exige fork público: decidir no S01.

---

## 1. Visão geral

| Passo | Dono | Título | Depende de | Paralelo com | Modelo | Marco |
|---|---|---|---|---|---|---|
| S01 | C | Infra e servidor da demo | — | S02, S04 | padrão | M0 |
| S02 | B | Brain falso + fixtures de teste | — | S01, S04 | **forte** | M0 |
| S03 | D | Ferramentas de QA + fixtures reais | S01 | S04, S05, S06, S07 | padrão | M0 |
| S03.5 | B (+D) | Alinhar fixtures falsas com os formatos reais | S02, S03 | S04–S07 | padrão | M1 |
| S04 | A | Stub `pp_rules` + matching granja/pienso/silo | — | S01, S02, S03 | padrão | M0/M1 |
| S05 | A | `validate_pedido` R1–R8 | S02, S04, S03.5 | S06, S07 | **forte** | M2 |
| S06 | B | Fluxo PedidoPienso (esqueleto) | S02, S04 (só o stub, tarefa 0) | S05, S07 | padrão | M1 |
| S07 | C | Recordatorios obrigatório | S02 | S04, S05, S06 | padrão | M1 |
| S08 | D | QA rodada 1 (REM + saída PP) | S01, S03, S06, S07 | S05, S09 | — | M1 |
| S09 | B | PedidoPienso: integração, confirmação, create | S05, S06 | S08 | **forte** | M2 |
| S10 | D + todos | QA obrigatório completo + correções | S08, S09 | — | — | **M3 (gate)** |
| S11 | A | Opcionais PP (lógica pura): `info` da granja + `fecha_entrega` | S10 | S13, S15 | padrão | M4 |
| S12 | A | Opcionais PP (regras): secundários + `dividir_pedido` | S11 | S13, S15 | **forte** | M4 |
| S13 | B | Opcionais PP (agente): consultas, mensagens, exibir `info` e `FechaPedido` | S10, S11 (interface) | S12, S15 | padrão | M4 |
| S13.5 | B | Opcional PP: criar N pedidos (divisão) no agente | S12, S13 | S14 | **forte** | M4 |
| S15 | C | UI do relógio (desempate 1, SDD §0) | S10 | S11–S13 | padrão | M4 |
| S15.5 | C | (se mantido) OTA do firmware | S15 | S11–S14 | padrão | M4 |
| S14 | C | Opcionais Recordatorios: natural, listar, cancelar | S15 (mesmo dono; UI vem antes, SDD §0) | S11–S13.5 | padrão | M4 |
| S16 | D + todos | Regressão final, congelamento e demo | S11–S15.5 (os que entraram) | — | — | M5 |

### Grafo de dependências

```text
S01 ──► S03 ──► S03.5 ──► S05
   └───────────► S08
S02 ──► S03.5
   ├──► S06 ──► S08, S09
   └──► S07 ──► S08
S04 ──► S05 ──► S09 ──► S10
   └──► S06 (só o stub)
S08 ──► S10 ══(gate M3)══╦══► S11 ──► S12 ──► S13.5 ──┐
                         ║     └──► S13 ──► S13.5     ├──► S16
                         ╚══► S15 ──► S15.5           │
                               └──► S14 ──────────────┘
```

### Paralelismo por pessoa (linha do tempo)

```text
        M0            M1                M2              M3        M4                     M5
A:   S04 ───────────► S05 ──────────────────────────► (fix) ──► S11 ──► S12 ────────► S16
B:   S02 ──► S06 ──► S03.5 ────────────► S09 ───────► (fix) ──► S13 ──► S13.5 ──────► S16
C:   S01 ──► S07 ──────────────────────────────────► (fix) ──► S15 ──► S14 ────────► S16
D:   (S01) ► S03 ──► S08 ──► QA PP no chat.py a cada merge ─► S10 ─► QA opcionais ─► S16
```

Caminho crítico: **(S02 + S04 + S03.5) → S05 → S09 → S10**. Quem ficar livre ajuda A (pair em S05).

---

## 2. Invariantes (verificar ao final de **todo** passo)

Um comando só, igual em PowerShell e bash (criado no S01): **`python tools/check.py`** (ou `py -3.11 tools/check.py`).
Ele sai com código ≠ 0 e imprime `FAIL Ix` se qualquer item falhar. Compara com o **commit da plantilha `f569dcd`**
(não com `origin/main`, que se move e "aprovaria" para sempre uma mudança ruim já mergeada):

| Inv. | Checagem |
|---|---|
| I1 | `git diff --quiet f569dcd -- app.py call_LLM.py requirements.txt` (organização intocada, sem dependência nova) |
| I2 | em `git diff f569dcd -- config.py`, só linhas `DEVICE_ID`, `PUBLIC_ENDPOINT_URL`, `LOCAL_PORT` mudam |
| I3 | firmware: fora de `watch_ui.cpp`/`watch_app.cpp` (constantes `CHAT_*` e IDs), nada em `watch_chatbot/` muda — exceto no branch do S15.5 |
| I4 | `python -m unittest discover tests` verde |
| I5 | `python -m compileall -q PedidoPienso Recordatorios tests tools` |

Esqueleto (S01 cria; ~30 linhas, só stdlib — `subprocess`, `unittest`, `compileall`).
Para checar Python 3.8 de verdade, rodar o `check.py` ao menos uma vez com `py -3.8` se disponível.

Regras fixas (SDD §1): sem `match`, sem `X | None` em anotações (Python 3.8); sem acessar o Brain fora de
`self.brain_api`; nenhuma exceção sobe até o `app.py` (vira mensagem curta); mensagens ao usuário em espanhol.

## 3. Fluxo de cada passo (branch → PR → merge)

```bash
git switch main && git pull
git switch -c <branch-do-passo>
# ... implementar ...
python tools/check.py                        # I1–I5
git push -u origin <branch-do-passo>
gh pr create --base main --title "<tipo>: <passo> <título>" --body "Passo SNN do docs/BLUEPRINT.md. Critérios de saída: ..."
# revisor: A↔B, C↔D. Merge só com I1–I5 ok.
gh pr merge --squash --delete-branch
```

Se a conta ativa do `gh` não acessar o repo (ver cabeçalho), abrir/mergear o PR pela web.
Depois do merge, C atualiza o servidor da demo: `git pull` + reiniciar `app.py` (sem reloader).
**Só o servidor da demo roda `app.py` com URL de ngrok viva** (SDD §3) — `python app.py` re-registra o `raton4`.
D anota o hash testado no `QA_PLAN.md`.

**Rollback (qualquer passo):** `gh pr view <n>` → `git revert <sha-do-merge>` → PR `revert:`. Nenhum passo
faz migração nem altera dados do Brain além de pedidos/lembretes de teste, então todo passo é reversível por revert.

---

## 4. Passos

### S01 — Infra e servidor da demo · C · M0

**Branch:** `chore/infra` · **Depende:** — · **Modelo:** padrão

**Context brief.** O backend é `app.py` (Flask, porta 5000), que **não pode ser editado**. O Brain chama
`POST <PUBLIC_ENDPOINT_URL>` via ngrok. Só existe um relógio (`raton4`, hotspot `HackEPS4`), portanto só um
backend registrado por vez: este notebook vira o "servidor da demo". O registro é automático ao iniciar o
`app.py` (`AUTO_REGISTER_ON_STARTUP`). A entrega exige um fork **público**.

**Tarefas**
0. Acesso: `gh auth status` / `gh auth switch` para a conta dona do repo (ou adicionar a conta ativa como colaboradora).
   `gh repo view Patrick-Augusto/HackEps --json visibility,isFork,parent` tem de responder. A guia pede **fork público**
   do repo da organização; o repo atual não é fork → decidir com o time/organização (refazer como fork e
   migrar o histórico, ou confirmar que repo público próprio é aceito). **Não** mudar visibilidade sozinho.
1. Confirmar `visibility = PUBLIC`.
2. `python -m pip install -r requirements.txt` (Python 3.11/3.12).
3. `ngrok config add-authtoken <token>` (token **fora** do git) → `ngrok http 5000`.
4. `config.py`: `DEVICE_ID = "raton4"` (commitado); `PUBLIC_ENDPOINT_URL = "https://<ngrok>/agent"` **só local**
   (`git update-index --skip-worktree config.py`). Publicar a URL viva no canal do time para os devs.
5. Fuso do notebook = Europe/Madrid (PowerShell: `Get-TimeZone`; macOS: `sudo systemsetup -gettimezone`).
5b. Criar `tests/__init__.py`, `tools/` e `tools/check.py` (§2), para os invariantes rodarem desde o primeiro PR.
6. `python app.py` → log "URL publica registrada en brain".
7. Ao relógio: "hola" → deve chegar ao `/agent` (resposta atual = erro `NotImplementedError`, esperado nesta fase).

**Verificação**
```powershell
Invoke-RestMethod http://127.0.0.1:5000/health      # ok:true, device_id raton4
Invoke-RestMethod https://<ngrok>/health             # mesmo resultado pela URL pública
python tools/check.py
```

**Critérios de saída:** `/health` ok local e público; o log do `app.py` mostra a requisição vinda do relógio; I1–I3 ok.
**Nota:** se a URL do ngrok mudar → atualizar `config.py` + reiniciar `app.py` (SDD §11).

---

### S02 — Brain falso + fixtures de teste · B · M0

**Branch:** `test/fakes` · **Depende:** — · **Modelo:** forte (as fixtures definem o que todos vão testar)

**Context brief.** Os agentes recebem `brain_api`, um dict de funções. PedidoPienso usa `get_farms(vigente_only=True)`,
`get_farm(granja)`, `get_farm_lots`, `get_farm_silos`, `get_farm_program`, `get_piensos()` e
`create_pedido(granja, fecha_pedido, lote_granja, lines, metadata=None, observaciones="")`. Recordatorios usa
`list_reminders(include_closed=False, limit=10)`, `create_reminder(text, scheduled_at, tone="tono1", metadata=None)`
e `cancel_reminder(reminder_id)`. Formatos de retorno exatos em `PedidoPienso/GUIA_PEDIDO_PIENSO.md`
§"Endpoints de Brain disponibles" e `Recordatorios/GUIA_RECORDATORIOS.md`. Os helpers reais **lançam exceção** em
caso de erro HTTP (ex.: `get_farm` de granja inexistente).

**Tarefas**
1. `tests/__init__.py` (vazio) e `tests/fakes.py` com `fake_pp_api(data=None)` e `fake_rem_api(data=None)`:
   mesmas chaves e assinaturas dos helpers reais, lendo dicts em memória; `calls` (lista de `(nome, args, kwargs)`);
   flag `fail=set()` para simular exceção por helper (para o teste do `BRAIN_ERROR`).
2. Fixtures padrão em `tests/fakes.py`:
   - `0001` ENGORDE vigente, 1 lote ativo, silos 1/2/3 (capacidades 10000/8000/12000), programa de 4 etapas com
     o exemplo da guia na etapa 3 (`Prevista=25000, DesvioInf=25, Desvio=40, Real=12700`), etapas 1–2 completas, etapa 4 `Real=0`;
   - `0002` não vigente; `0003` vigente com 2 lotes ativos; `0004` vigente sem lote ativo;
   - `0005` MADRES vigente, programa silo→pienso;
   - `0009 Los Olivos` e `0019 Los Olmos` (ambiguidade de nome);
   - catálogo de piensos: principal por etapa (1–4), um medicado da etapa 4, um secundário da etapa 3, dois de MADRES (`Etapa=None`).
3. `tests/test_fakes.py`: smoke test que chama cada helper falso uma vez e confere o formato.

**Verificação:** `python -m unittest discover tests -v`
**Critérios de saída:** qualquer pessoa consegue escrever `api = fake_pp_api()` e testar sem rede; o formato bate
com as guias; I1–I5 ok.

---

### S03 — Ferramentas de QA + fixtures reais · D · M0

**Branch:** `qa/tools` · **Depende:** S01 · **Modelo:** padrão

**Context brief.** O testador precisa de dois canais: o relógio (aprovação oficial) e um chat de terminal rápido.
O `tools/chat.py` imita o Brain: envia `{device_id, agent, selected_agent, user_text, previous_state}` para
`http://127.0.0.1:5000/agent` e realimenta o `agent_state`. O LLM real é chamado via Brain, então **pedidos e
lembretes confirmados viram dados reais**. Chamadas diretas ao Brain fora do fluxo deram 403 em 2026-11-28
sem endpoint registrado; testar de novo com o S01 no ar.

**Tarefas**
1. `tools/chat.py`: copiar de SDD §9.2.
2. `tools/fixtures.py`: importa os helpers de `app.py` **somente para leitura**, imprime granjas (`vigente_only=False`),
   tipo, lotes, silos, programa e catálogo de piensos. (É um script de QA; os agentes continuam proibidos de importar `app.py`.)
3. Preencher a tabela §1 do `QA_PLAN.md` (F1–F12) com dados reais. Se der 403, registrar e usar o fallback do S08 (tarefa 2b) — precisa terminar **antes** do S10.
4. Rodar o pré-voo §0 do `QA_PLAN.md` e anotar o resultado.

**Verificação:** `python tools/chat.py Recordatorios` responde (mesmo com erro de não implementado); `python tools/fixtures.py` imprime dados ou 403 documentado.
**Critérios de saída:** tabela de fixtures preenchida ou bloqueio documentado; I1–I5 ok.

---

### S03.5 — Alinhar fixtures falsas com os formatos reais · B (+D) · M1

**Branch:** `test/fakes-real` · **Depende:** S02, S03 · **Modelo:** padrão

**Context brief.** As fixtures do S02 foram inventadas antes de existir dado real (códigos `0001`, `0009`).
A granja de referência real é `34300` (5 dígitos). Formatos errados nos fakes passam nos testes e quebram no
relógio. D entrega a tabela de fixtures do `QA_PLAN.md` §1; B ajusta `tests/fakes.py` para os **mesmos formatos**
(nº de dígitos dos códigos de granja, formato dos códigos de pienso, tipos de `Silo`/`Capacidad`, nomes reais
parecidos) mantendo os cenários do S02.

**Tarefas:** copiar formatos reais para os fakes; adicionar uma granja real-like de 5 dígitos; avisar A se algum
formato muda o matching.
**Critérios de saída:** `python tools/check.py` verde; nenhum formato dos fakes diverge da tabela F1–F12.

---

### S04 — Stub `pp_rules` + matching granja/pienso/silo · A · M0/M1

**Branch:** `feat/pp-matching` · **Depende:** — (função pura) · **Modelo:** padrão

**Context brief.** O usuário fala; a transcrição chega com erros ("granja nueve", "silo dos", "pienso crecimiento
treinta y uno"). A regra 7 exige resolver o **código oficial** a partir dos dados do Brain e, se houver ambiguidade
ou nenhuma correspondência confiável, **perguntar**, nunca escolher sozinho. Só stdlib (sem `jellyfish`). Contrato
e algoritmo: SDD §5.2.

**Tarefas**
0. **Primeiro PR (≈15 min, desbloqueia o S06):** `PedidoPienso/pp_rules.py` com `validate_pedido(pedido_list, brain_api)`
   retornando o dict de SDD §5.1 com `ok=False, missing=["Granja"]`. Só A edita esse arquivo depois.
1. `PedidoPienso/pp_matching.py`: `norm(texto)`, `resolve(texto, candidatos) -> {"status","value","opciones"}`,
   thresholds como constantes no topo do arquivo.
2. Números por extenso em espanhol **até milhares** ("treinta y cuatro mil trescientos" → 34300); extrair o token
   numérico e comparar com a parte numérica do código; desempatar pelas palavras restantes (SDD §5.2).
3. `tests/test_pp_matching.py`: `"granja 9"`→`0009`; `"treinta y cuatro mil trescientos"`→`34300`; `"los olivos"`→`0009`;
   `"los ol"`→`choice` [0009, 0019]; `"silo dos"`→`2`; `"crecimiento treinta y uno"`→`CC-31`; `"xyz"`→`none`;
   acentos/maiúsculas ignorados.

**Verificação:** `python -m unittest tests.test_pp_matching -v`
**Critérios de saída:** todos os casos acima passam; função sem I/O; I1–I5 ok.

---

### S05 — `validate_pedido` R1–R8 · A · M2

**Branch:** `feat/pp-rules` · **Depende:** S02, S04, S03.5 · **Modelo:** forte (lógica de etapas é a parte mais avaliada)

**Context brief.** `validate_pedido(pedido_list, brain_api) -> dict` concentra **toda** a regra de negócio
obrigatória do PedidoPienso. Não cria nada e não altera estado do agente. O contrato de retorno
(`ok/pedido/errors/choice/missing/info`) e a lista fechada de códigos de erro estão em SDD §5.1; a ordem das
validações e as fórmulas MADRES/ENGORDE estão em SDD §6.2. Pontos que mais quebram:
a capacidade soma **por silo em todo o pedido**; os limites de etapa usam o **consumo projetado**
(`Real + kilos do pedido daquela etapa`), independente da ordem das linhas; a etapa atual é a maior com `Real > 0`
(ou 1); medicado proibido só na **última** etapa; nunca escolher lote, granja ou silo pelo usuário.
Total entre 5000 e 27000, inclusive. A granja é casada contra **`get_farms(vigente_only=False)`** (senão uma não
vigente dita pelo nome casa com uma vigente parecida); `get_farm` com **HTTPError 404 → `FARM_NOT_FOUND`**;
qualquer outra exceção do Brain → `BRAIN_ERROR`, nunca propagar. `MEDICATED_LAST_STAGE` é checado **antes** de
principal/secundário (SDD §6.2), senão fica inalcançável.

**Tarefas**
1. `PedidoPienso/pp_rules.py` com `validate_pedido` seguindo os passos 1–10 de SDD §6.2; buscar os dados do Brain no
   máximo uma vez por chamada; cache de processo (TTL ~10 min) para `get_piensos`/`get_farms`.
2. Normalização: `Kilos` → número (aceitar `"6.000"`, `"6000 kg"`); `Silo` comparado como `int`; códigos oficiais no `pedido` retornado.
3. `FechaPedido` vazio → hoje em `YYYYMMDD` (S11 substitui).
4. `tests/test_pp_rules.py`: um teste por código de erro de SDD §5.1 + o teste de mesa (18750/35000; 12700+5000 bloqueia etapa 4; 12700+6050 libera; 33000+5000 → `STAGE_MAX_EXCEEDED` com restante 2000) + o mesmo teste com as linhas em ordem invertida + pedido válido MADRES + pedido válido ENGORDE com dois piensos e um deles em dois silos + granja não vigente
   **pelo nome** → `FARM_NOT_VIGENTE` + `get_farm` 404 → `FARM_NOT_FOUND` + medicado (fora do programa) na última
   etapa → `MEDICATED_LAST_STAGE` + pienso de ENGORDE em granja MADRES + pienso de etapa anterior.

**Verificação:** `python -m unittest tests.test_pp_rules -v`
**Critérios de saída:** todos os códigos cobertos; nenhuma chamada a `create_pedido` em `calls`; I1–I5 ok.
**Mutação prevista:** se S05 passar de cerca de 3h, dividir em S05a (R1, R3, R4, R5, R7, R8) e S05b (R6 MADRES/ENGORDE).

---

### S06 — Fluxo PedidoPienso (esqueleto) · B · M1

**Branch:** `feat/pp-flow` · **Depende:** S02, S04 tarefa 0 (stub de `pp_rules.py`) · **Modelo:** padrão

**Context brief.** O `app.py` faz: `agent = PedidoPiensoAgent(payload)` → LLM → `set_llm_response` →
`validateResponse()` → `processResponse()` → `build_result()`. O `agent_state` retornado volta como
`previous_state` na próxima mensagem; logo, `prevState.ModelParms.Estado/Validado` foram escritos por nós
(confiáveis) e a proposta do LLM nunca é. Neste passo, **sem** regra de negócio: `validatePedido` delega para
`pp_rules.validate_pedido` (stub do S04 tarefa 0, que retorna `missing` até S05 entrar; B não edita `pp_rules.py`). Estados e transições: SDD §6.1.
Responsabilidades: SDD §6.3.

**Tarefas**
1. `PedidoPiensoAgent.validateResponse()`: valida a estrutura (completa as chaves faltantes com default), força
   `ModelName`, ignora o `Validado` do LLM, normaliza o estado inválido, trata JSON quebrado (mantém prev + "No te he entendido").
2. Fallback de saída determinístico: `userMessageText` normalizado = `salir|cancelar|terminar|adios|fin` → `PP_EXIT`,
   seja qual for a proposta do LLM (SDD §6.3).
2b. `processResponse()`: `PP_EXIT` → `end_conversation()` + "Hasta luego."; `PP_INFO_*` → `handle_info_state` (mensagem "pronto em breve"); demais → nada. `PP_CREATE` **bloqueado** até S09.
3. Prompt (`PedidoPiensoPrompt.py`): primeira versão com as instruções de SDD §6.3 (preservar o pedido, não inventar códigos, saída em qualquer estado, espanhol curto).
4. `tests/test_pp_flow.py`: EXIT ("salir", "cancelar", "terminar") em WAITING/CAPTURE/CONFIRM, inclusive com o LLM propondo outro estado; JSON sem `ModelParms` não gera exceção; estado inventado → CAPTURE/WAITING; `Validado="Si"` do LLM é ignorado.

**Verificação:** `python -m unittest tests.test_pp_flow -v`; `tools/chat.py PedidoPienso`: "hola" → orienta; "salir" → `[conversa encerrada]`.
**Critérios de saída:** nenhum caminho do `app.py` gera 500 para PedidoPienso; I1–I5 ok.

---

### S07 — Recordatorios obrigatório · C · M1

**Branch:** `feat/reminders` · **Depende:** S02 · **Modelo:** padrão

> **Estado em 2026-11-28 (mutação M-02):** já existe trabalho não commitado no working tree
> (`ReminderAgent.py` +~290 linhas, `ReminderPrompt.py`, `Recordatorios/test_reminder_agent.py`) que inclui
> partes do S14 (linguagem natural, listar, cancelar). O dono deve: mover os testes para `tests/test_reminder.py`
> no formato `unittest` (senão o I4 não os executa); conferir cada critério deste passo; e escolher entre manter as
> partes do S14 (registrar no §6 que S07+S14 foram fundidos e rodar REM-12…15 já no M1) ou isolá-las atrás do gate.

**Context brief.** As 6 regras obrigatórias: criar com data + hora (texto opcional, alarme sem texto válido);
data/hora reais (`strptime` rejeita 31-02 e 25:00); **no futuro** em relação a `datetime.now()` do notebook
(mesmo relógio que o `app.py` injeta no prompt); tom em `tono1|2|3`, inválido ou ausente → `tono1` sem erro;
resumo + confirmação antes de criar; sair a qualquer momento. `scheduled_at` = `YYYY-MM-DD HH:MM`.
Contrato `validateReminder`: SDD §5.3. Confirmação segura: SDD §5.4. Estados: SDD §7.1.

**Tarefas**
1. `ReminderAgent.validateResponse/validateReminder/processResponse/createReminder` conforme SDD §7.
2. Confirmação: só cria se `prev.Estado == REM_CONFIRM`, `prev.Validado == "Si"` e o LLM propõe `REM_CREATE`; se o usuário trouxer dado novo → novo resumo.
3. Erro do `create_reminder` → não anunciar sucesso, manter CONFIRM.
4. Após criar: guardar `ReminderId`, mensagem curta, `end_conversation()`.
5. Prompt: estrutura fixa, `Fecha` `DD-MM-YYYY`, `Hora` `HH:MM`, "sí/confirmo" com prev CONFIRM → `REM_CREATE`.
5b. Saída determinística: "salir/terminar/cancelar" **sozinhos** → `REM_EXIT`; "cancela el de las 10" → `REM_CANCEL`.
5c. Hora de Espanha = `datetime.now()` do servidor em Madrid; **sem `zoneinfo`** (SDD §7.2).
5d. Create a partir do snapshot do `prevState` (SDD §5.4).
6. `tests/test_reminder.py`: 31-02-2027, 25:30, passado, sem texto ok, tono7 → tono1, create sem CONFIRM prévio não chama `create_reminder`, mudança no CONFIRM → novo resumo, exceção do Brain → sem sucesso.

**Verificação:** `python tools/check.py`; `tools/chat.py Recordatorios` com data +5 min → "sí" (único lembrete de teste que toca; os demais em 2027).
**Critérios de saída:** testes verdes; lembrete criado pelo chat aparece e toca no relógio; I1–I5 ok.

---

### S08 — QA rodada 1 · D · M1

**Branch:** `qa/round-1` (só `QA_PLAN.md`) · **Depende:** S01, S03, S06, S07

**Context brief.** Primeira validação no relógio real. Objetivo: provar o encadeamento ponta a ponta
(relógio → Brain → ngrok → `app.py` → resposta com voz) e as regras obrigatórias de Recordatorios antes de as
regras de pedido ficarem prontas. D não corrige código: abre bug com o template §7 do `QA_PLAN.md` e marca o dono.

**Tarefas**
1. Pré-voo §0. Anotar o commit.
2. Executar REM-01…REM-11 (incl. REM-09b) e PP-01 no relógio (e antes no `chat.py`, se quiser agilizar).
2b. Fallback de fixtures (se o S03 deu 403): rodar `tools/fixtures.py` no servidor da demo com o `app.py` registrado, ou
    branch descartável `debug/dump` (nunca mergeada) — precisa terminar **antes** do S10.
3. Executar REG-01, REG-02, REG-03 (troca de agente nos dois sentidos).
4. Registrar no `QA_PLAN.md` as transcrições ruins recebidas (vão para A ajustar o matching).

Depois do S08, D **não espera** o S09: a cada PR mergeado do PedidoPienso, roda no `chat.py` os casos PP já cobertos.

**Critérios de saída:** todos os casos listados com resultado; bugs abertos como issues (`gh issue create --label bug`) com o dono; o REM-03 confirma o fuso (o alarme toca na hora certa).

---

### S09 — PedidoPienso: integração, confirmação e create · B · M2

**Branch:** `feat/pp-create` · **Depende:** S05, S06 · **Modelo:** forte (o gate de criação é onde um bug custa a nota)

**Context brief.** Com `validate_pedido` real (S05), ligar o fluxo completo. Precedência das mensagens:
`errors` > `choice` > `missing`, um problema por vez. `ok` → `PP_CONFIRM` + `Validado="Si"` + resumo. Criar
**somente** se as condições de SDD §5.4 valerem (prev CONFIRM/Si, LLM propõe CREATE, revalidação ok) e **a partir do
snapshot do `prevState`**, não da reemissão do LLM no "sí" (o LLM pode reordenar linhas ou trocar tipos — exigir
igualdade travaria o "sí" para sempre). `create_pedido` recebe `lines` achatadas
`[{"pienso","kilos": número,"silo"}]` com códigos oficiais. Falha no create → sem anúncio de sucesso.
Após o sucesso: mensagem com `pedido_id` + `kilos_totales` e `end_conversation()`.

**Tarefas**
1. `validateResponse`: chamar `validatePedido` nos estados CAPTURE/CONFIRM/CREATE com dados; aplicar a tabela de SDD §6.1.
2. Montar resumo e voz (formato de SDD §6.3).
3. `createPedido` + `should_end_conversation_after_create = True`.
4. Proteção: se o LLM apagou linhas que existiam no prev sem o usuário pedir remoção, restaurar a partir do prev (SDD §11).
5. Prompt: tratar `choice` ("la primera", "el lote 03"), "no" no CONFIRM → CAPTURE.
6. `tests/test_pp_flow.py` (estender): os 6 casos do checklist da guia com o Brain falso; "não cria sem CONFIRM"; "'sí' em CAPTURE não cria";
   "LLM reordena linhas/troca tipos no 'sí' → cria mesmo assim, com as linhas do snapshot"; "LLM propõe CAPTURE com dado novo → novo resumo"; "exceção no create"; `lines` enviadas exatamente iguais ao pedido.

**Verificação:** `python -m unittest discover tests -v`; `tools/chat.py PedidoPienso` com o pedido válido F1 → `pedido_id`.
**Critérios de saída:** testes verdes; PP-17 passa no `chat.py`; I1–I5 ok.

---

### S10 — QA obrigatório completo + correções · D + todos · **Gate M3**

**Branch:** `qa/round-2` + branches `fix/*` dos donos · **Depende:** S08, S09

**Context brief.** Nenhum opcional começa antes deste gate. Ele fecha com (QA_PLAN, "Como usar" item 4): rodada 1 = **todos os `OBR` em PASS no relógio**; rodada 2, no mesmo
commit = checklist dos 6 casos da guia + os `OBR` tocados por correções. Time-box de 2h além do previsto; estourou →
o time decide o que congelar. Ciclo: D roda → abre bugs →
dono corrige em `fix/<bug>` com teste que reproduz → merge → C atualiza o servidor → D re-testa.

**Tarefas**
1. D: rodada completa — todos os casos `OBR` do QA_PLAN (REM-01…REM-11 + REM-09b; PP-01…PP-22 com os sufixos
   b: 03b, 07b, 08b, 09b, 17b, 22b; REG-01…REG-04, REG-06). REG-05 é coberto por teste automático.
2. Donos: corrigir na causa raiz, sempre com teste automático novo que falha antes da correção.
3. A: ajustar os thresholds do matching com as transcrições reais coletadas.
4. Duas rodadas limpas → `git tag v1-obrigatorio && git push --tags`.
5. C: cancelar via `cancel_reminder` os lembretes de teste que restaram (QA_PLAN §6).

**Critérios de saída:** tag `v1-obrigatorio` publicada; `QA_PLAN.md` com as 2 rodadas anotadas; zero issues `bug` abertas em casos `OBR`.

---

### S11 — Opcionais PP: info da granja + data de entrega · A · M4

**Branch:** `feat/pp-opt-info-fecha` · **Depende:** S10 · **Modelo:** padrão

**Context brief.** Só **lógica pura** (arquivos de A); a exibição no agente é do S13 (B), para A e B não editarem
o mesmo arquivo. Regra opcional 5: preencher `info` (etapa atual, pienso principal, pendente `Prevista - Real`) no
retorno de `validate_pedido`. Regra opcional 6: calcular `FechaPedido` com a hora de
Espanha e corte às 13:00 (antes → +1 dia, depois → +2; fim de semana → próximo dia útil; sexta: antes das 13 →
segunda, depois → terça; data do usuário em fim de semana → segunda/terça conforme a hora; "día 25" → mês atual
ou o próximo, se já passou). Formato `YYYYMMDD`. Texto completo em `REGLAS_RETO_PEDIDO_PIENSO.md` opcional 6.
"Agora" = `datetime.now()` do servidor em Madrid (SDD §7.2), **injetado** como parâmetro.

**Tarefas**
1. `pp_rules.py`: preencher `info`.
2. `PedidoPienso/pp_fecha.py`: `fecha_entrega(ahora, fecha_usuario=None) -> "YYYYMMDD"` (função pura, `ahora` injetado).
3. Testes: seg 12:59, seg 13:00, qui 13:00 (→ segunda), sex 12:00, sex 14:00, sáb, dom 13:00 (→ terça), data do usuário
   em sábado antes/depois das 13, "día 25" já passado, "día 25" = hoje, "día 31" em mês de 30 dias.

**Critérios de saída:** testes verdes; interface (`info`, `fecha_entrega`) comunicada a B; I1–I5 ok. (PP-23/PP-24 no relógio fecham no S13.)

---

### S12 — Opcionais PP: secundários + divisão de pedidos · A · M4

**Branch:** `feat/pp-opt-split` · **Depende:** S11 · **Modelo:** forte

**Context brief.** Opcional 4: pienso secundário (`Principal=False`) de ENGORDE só na etapa que lhe corresponde,
com quantidade ≤ `Prevista - Real` daquela etapa; nunca em MADRES. Substitui o `SECONDARY_NOT_ALLOWED` cego de S05.
Opcional 2: acima de 27000 kg, dividir em N pedidos **da mesma granja**, cada um entre 5000 e 27000 e válido
em todas as regras (capacidade por silo de cada pedido, limites de etapa considerando o acumulado). Isso muda
`ModelParms.Pedido` para N elementos — R1 (`MULTI_FARM`) continua valendo só para granjas diferentes. A parte do
agente (`createPedido` iterando N pedidos) é o **S13.5 de B**; este passo só mexe em `pp_rules.py`.

**Tarefas**
1. `pp_rules.py`: regra de secundários + `dividir_pedido(pedido) -> [pedidos]`.
2. Testes: secundário na etapa certa/errada/excedendo; 30000 kg → 2 pedidos válidos; 60000 kg; divisão que geraria um pedido < 5000 kg → redistribuir ou rejeitar.

**Critérios de saída:** testes verdes; PP-26 PASS (PP-25 fecha no S13.5); regressão `OBR` PASS; I1–I5 ok.

---

### S13 — Opcionais PP: consultas + mensagens naturais · B · M4

**Branch:** `feat/pp-opt-info` · **Depende:** S10, S11 (interface `info`/`fecha_entrega`) · **Modelo:** padrão

**Context brief.** Opcional 1: estados `PP_INFO_FARMS`, `PP_INFO_SILOS`, `PP_INFO_PROGRAM`, `PP_INFO_PEDIDO`
em `handle_info_state` — só leitura, voltam para CAPTURE **mantendo** o pedido em construção, no máximo 5 itens
por mensagem (tela pequena). Opcional 3: revisar todas as mensagens com as regras de SDD §8 (≤200 caracteres,
uma ação pedida por vez, voz de uma frase).

**Tarefas**
0. Exibir a `info` do S11 logo após validar a granja, antes de pedir o pienso (opcional 5); preencher `FechaPedido`
   com `fecha_entrega` (opcional 6) e mostrá-la no resumo.
1. Implementar as 4 consultas com `brain_api` (reusar o matching de S04 para "silos de la granja nueve").
2. Revisar as mensagens de erro de SDD §5.1 no relógio real (D lê a tela e escuta a voz).
3. Testes: cada consulta não chama `create_pedido` e não perde o pedido do prev.

**Critérios de saída:** PP-23, PP-24, PP-27 e REG-06 PASS; regressão `OBR` PASS; I1–I5 ok.

---

### S13.5 — Opcional PP: criar N pedidos (divisão) · B · M4

**Branch:** `feat/pp-opt-split-agent` · **Depende:** S12, S13 · **Modelo:** forte

**Context brief.** Com `dividir_pedido` do S12, o agente mostra um resumo dos N pedidos, pede **uma** confirmação e
cria os N a partir do snapshot do `prevState`. Se o pedido k falhar: informar quais foram criados (com `pedido_id`)
e quais não; no retry, **nunca** recriar os já criados (guardar os ids criados no estado).

**Tarefas:** `createPedido` iterando; resumo de N pedidos ≤ ~200 caracteres; testes com falha no 2º de 3 pedidos.
**Critérios de saída:** PP-25 PASS; regressão `OBR` PASS; I1–I5 ok.

---

### S14 — Opcionais Recordatorios: natural, listar, cancelar · C · M4

**Branch:** `feat/rem-opt` · **Depende:** S10; vem depois do S15 na fila de C (UI é desempate 1, SDD §0). Se o S07
já trouxe estas partes (mutação M-02), este passo vira só verificação. · **Modelo:** padrão

**Context brief.** Linguagem natural ("en 10 minutos", "mañana a las 9", "esta tarde" = 17:00) fica **no prompt**:
o `app.py` já injeta "Fecha y hora actual"; o LLM converte para `Fecha`/`Hora` absolutos e o backend continua
validando. Listar: `list_reminders(limit=5)`, resposta curta. Cancelar: por `ReminderId` ou casando
`Hora`/`Fecha`/`Texto` com a lista; único → `cancel_reminder`; vários → perguntar qual; nenhum → avisar
(SDD §7.2). Exceção do Brain → não anunciar o cancelamento.

**Tarefas**
1. Prompt: regras de expressões relativas + exemplos.
2. `handle_info_state` e `handle_cancel_state`.
3. Testes: cancelar com 0/1/2 correspondências; a lista não altera o reminder em captura.

**Critérios de saída:** REM-12…REM-15 PASS; regressão `OBR` PASS; I1–I5 ok.

---

### S15 — UI do relógio · C · M4

**Branch:** `feat/watch-ui` · **Depende:** S10 · **Modelo:** padrão

**Context brief.** Desempate, nunca à custa do obrigatório. Editar **apenas** `watch_chatbot/watch_ui.cpp` e as
constantes `CHAT_*` de `watch_app.cpp`. Arquivos e constantes proibidos: `watch_chatbot/GUIA_PERSONALIZACION_RELOJ.md`.
`DEVICE_ID`/SSID/senha: só trocar `X` por `4` (`raton4`, `HackEPS4`, `reto.vallcompanys4`) — e **não commitar** essa troca se
o repo deve manter a plantilha (decidir com o time; padrão: commitar, já que o fork é do time). Arduino IDE 2,
placa `ESP32S3 Dev Module`, libs `ArduinoJson` e `Arduino GFX Library`.

**Tarefas**
1. Guardar o firmware atual (binário/estado) antes de gravar o primeiro build.
2. Ancorar o visual no domínio (granja, pienso, silo), sem cara de template; mudanças pequenas e reversíveis.
3. Cada build gravado → D roda REG-07 inteiro.

**Verificação:** `git diff --stat f569dcd -- watch_chatbot/` mostra só `watch_ui.cpp` (e `watch_app.cpp` com `CHAT_*`/IDs).
**Critérios de saída:** REG-07 PASS; regressão `OBR` PASS com o firmware novo; se algo falhar → regravar o firmware anterior (rollback físico).

---

### S15.5 — (se mantido) OTA do firmware · C · M4

**Branch:** `feat/watch-ota` · **Depende:** S15 · **Modelo:** padrão

**Context brief (mutação M-03).** Já existe no working tree, sem commit, um trabalho de OTA: `watch_ota.cpp`
(ArduinoOTA, `verifyRollbackLater()`, `esp_ota_mark_app_invalid_rollback_and_reboot()` após 180 s sem Wi-Fi) e
alterações em `watch_chatbot.ino`/`watch_app.h`. Isso **sai do escopo permitido** pela
`GUIA_PERSONALIZACION_RELOJ.md` (só `watch_ui.cpp` + constantes `CHAT_*`) e, se gravado, uma perda do hotspot pode
reiniciar ou reverter o relógio no meio do QA ou da demo.

**Tarefas**
1. Agora: mover o trabalho para a branch `feat/watch-ota` (o autor faz isso; ninguém apaga trabalho alheio).
   Firmware **original** no relógio até o M3.
2. Decidir com o time se o OTA vale o risco (não pontua; é só conveniência de gravação).
3. Se mantido: conferir que o esquema de partições não apaga `/sounds/`; rodar REG-07 completo + teste de "hotspot
   cai por 4 min" antes de usar na demo.

**Critérios de saída:** branch isolada; decisão registrada no §6; se gravado, REG-07 PASS.

---

### S16 — Regressão final, congelamento e demo · D + todos · M5

**Branch:** `qa/final` · **Depende:** S11–S15.5 que entraram (os que não entraram ficam fora da demo)

**Context brief.** Uma hora antes da demo, `main` congela: só `fix:` de bug bloqueante. A demo segue SDD §12 e
cada dono explica sua parte (A regras/etapas, B máquina de estados, C recordatorios/relógio, D estratégia de QA).
O júri precisa conseguir abrir o fork público.

**Tarefas**
1. Rodada completa `OBR` + os `OPC` que entraram + `REG`, no commit final.
2. `git tag v2-final && git push --tags`; conferir que o fork está público (`gh repo view --json visibility`).
3. Ensaio cronometrado da demo; preparar os dados (lembrete +2 min, granja inválida, granja ENGORDE válida);
   cancelar os lembretes de teste restantes para nada tocar durante a apresentação.
4. Confirmar ngrok + `app.py` estáveis; não reiniciar durante a apresentação.

**Critérios de saída:** tag `v2-final`; ensaio sem falha; URL do fork entregue à organização.

---

## 5. Protocolo de mutação do plano

Qualquer mudança no plano é registrada na tabela §6 (data, passo, tipo, motivo, quem aprovou).

| Tipo | Quando | Como |
|---|---|---|
| **Dividir** | Passo passa de ~3h ou o PR passa de ~400 linhas | `SNNa`/`SNNb`, cada um com brief próprio; dependências herdadas |
| **Inserir** | Bug sistêmico do QA ou dependência descoberta | `SNN.5` entre passos; atualizar o grafo |
| **Pular** | Opcional sem tempo | Marcar `PULADO` + motivo; nunca pular passo obrigatório (S01–S10) |
| **Reordenar** | Bloqueio externo (Brain fora, relógio indisponível) | Só entre passos sem dependência entre si |
| **Abandonar** | Opcional que quebra a regressão `OBR` sem correção em 1h | `git revert` do PR + `ABANDONADO` |

O gate M3 (S10) não pode ser removido nem reordenado.

## 6. Registro de mutações

| Data | Passo | Tipo | Motivo | Aprovado por |
|---|---|---|---|---|
| 2026-11-28 | M-01: S03.5, S13.5, S15.5 + stub no S04 | Inserir | Revisão adversarial: paralelismo falso (A/B no mesmo arquivo), fixtures falsas ≠ formatos reais, OTA sem dono | pendente (time) |
| 2026-11-28 | M-02: S07/S14 | Fundir | S07 e S14 entraram juntos em `feat/reminders`; S14 virou só verificação (testes unitários de cancelar com 0/1/2 correspondências e listar-não-altera-captura adicionados; REM-12…15 no relógio ainda por rodar) | C |
| 2026-11-28 | M-03: S15.5 | Inserir | OTA mantido (já está na main; permite atualizar o firmware pela HackEPS4 sem cabo). O I3 passa a liberar também `watch_app.h`, `watch_fonts.h`, `watch_chatbot.ino`, `watch_ota.cpp` (`tools/check.py`). Falta o envio OTA real + teste de queda do hotspot | C |
| 2026-11-28 | S01 | Desvio | A URL viva do ngrok em `config.py` (`PUBLIC_ENDPOINT_URL`) foi commitada, contra o "só local". Aceito: a URL não é segredo (o token fica fora do git); atualizar em `config.py` se o ngrok reiniciar | C |
| 2026-11-28 | I3 / escopo do firmware | Mudança de regra | Dona do desafio (Vallcompanys): pode-se modificar qualquer arquivo desde que tudo funcione no relógio e as regras obrigatórias sejam cumpridas. O limite "só `watch_ui.cpp` + `CHAT_*`" do template era uma regra interna mais rígida; o I3 passa a aplicar a lista liberada em `tools/check.py`, e o REG-07 no relógio é o gate real das mudanças de firmware | Patrick (time), conforme a dona do desafio |
| 2026-11-28 | S14 ⇄ S15 | Reordenar | SDD §0: UI do relógio é desempate 1, antes dos opcionais | pendente (time) |
| 2026-11-28 | M-04: S12 (divisão) + S13.5 | Fundir | B fez a parte de divisão do S12 (`dividir_pedido` em `pp_rules.py`, arquivo de A) junto com o S13.5: > 27000 kg vira N pedidos iguais (≥ 13500 kg cada), capacidade e etapas checadas sobre o total; ids criados ficam em `ModelParms.Creados` e o retry não recria. Consultas `PP_INFO_*` limitadas a 5 itens. A segue dono das regras de secundários (já em `pp_rules.py`). PP-25 ainda por rodar no relógio | B |
| 2026-11-28 | S15.5 / `watch_network.cpp` | Mudança de firmware | Teste de queda do hotspot: um envio sem Wi-Fi abria a lista de redes, e a reconexão automática de 15 s só roda no chat, então o relógio ficava preso nela. Fix: ficar no chat ("Sin WiFi: espera y repite") e deixar a reconexão agir. O arquivo está na lista proibida do GUIA; liberado pela regra da dona do desafio (linha acima), incluído no I3 em `tools/check.py`. Coberto pelo teste de queda/reconexão. Trade-off: uma senha salva ERRADA agora fica tentando para sempre, sem caminho no relógio de volta à lista (precisa regravar); risco baixo para o raton4, as credenciais vêm compiladas | C (hackeps-fb), revisado por hackeps-82 |
