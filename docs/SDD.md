# SDD — Reto Vallcompanys (HackEPS)

> Spec-Driven Development do time. **Fonte da verdade das regras**: os arquivos do repo
> (`GUIA_PARTICIPANTES.md`, `*/REGLAS_RETO_*.md`, `*/GUIA_*.md`). Este SDD traduz essas
> regras em contratos, responsáveis, ordem de trabalho e critérios de pronto.
> Se este documento divergir das regras do repo, **as regras do repo vencem** — corrija o SDD.
>
> Plano de testes manuais: [`QA_PLAN.md`](QA_PLAN.md). Plano de execução (passos/PRs): [`BLUEPRINT.pt-BR.md`](BLUEPRINT.pt-BR.md) (inglês: [`BLUEPRINT.md`](BLUEPRINT.md)).

---

## 0. Prioridade (o que decide a nota)

1. **Obrigatório** — todas as regras obrigatórias de `PedidoPienso` (10) e `Recordatorios` (6).
2. **Desempate 1** — interface do relógio (`watch_chatbot/`), só depois de 1 estar 100%.
3. **Desempate 2** — regras opcionais / melhorias livres dos agentes.
4. **Demo** — o time precisa saber explicar cada decisão (IA é permitida, mas o júri pergunta).

Regra de ouro: **nada opcional entra antes do obrigatório passar no QA_PLAN inteiro.**

---

## 1. Regras do repo que ninguém quebra

| Item | Regra |
|---|---|
| `app.py` | **Não modificar.** Toda lógica vai em `PedidoPienso/` e `Recordatorios/`. |
| `config.py` | Só `DEVICE_ID` (`raton4`) e `PUBLIC_ENDPOINT_URL` (ngrok + `/agent`). `LOCAL_PORT` só se 5000 estiver ocupado. Nunca `BRAIN_*`. **Commitar só `DEVICE_ID`**; a URL do ngrok fica local (`git update-index --skip-worktree config.py`). |
| `call_LLM.py` | Não modificar. |
| Brain / BBDD / OpenAI / TTS | Não acessar direto. Só via `self.brain_api[...]`. Nunca importar funções de `app.py`. |
| Firmware | Só para melhoria opcional, só `watch_ui.cpp` e constantes `CHAT_*` de `watch_app.cpp`. Lista de arquivos proibidos em `watch_chatbot/GUIA_PERSONALIZACION_RELOJ.md`. |
| Dependências | `requirements.txt` só tem Flask + requests. **Usar stdlib** (`difflib`, `unicodedata`, `datetime`, `unittest`). Não adicionar `jellyfish`. |
| Python | 3.8+ compatível: **sem** `match`, sem `X \| None` em anotações, sem `str.removeprefix` em código crítico. |
| Entrega | Fork **público**, URL entregue à organização. |
| Segredos | Token do ngrok nunca vai para o git. `BRAIN_TOKEN` e o padrão de senha do hotspot vêm públicos na plantilha da organização (repo tem de ser público): não são segredo nosso, não rotacionar. `watch_chatbot/ota_secret.h` fica no `.gitignore`. |

---

## 2. Arquitetura (o que já existe)

```text
Relógio ─audio─> Brain (STT, roteamento, estado, TTS) ─POST /agent─> ngrok ─> app.py :5000
                                                                              │
             ┌────────────────────────────────────────────────────────────────┘
             ▼
 run_llm_agent(agent, prompt):
   1. agent = XAgent(payload)            # prevState = previous_state (ou default)
   2. llm_json = call_llm_json(...)      # prompt + "Fecha y hora actual" + prevState + user_text
   3. agent.set_llm_response(llm_json)   # self.chatGPTResponse = proposta do LLM
   4. agent.validateResponse()           # NÓS: estrutura + fluxo + chama validateX()
   5. agent.processResponse()            # NÓS: efeitos (create / list / cancel / exit)
   6. return agent.build_result()        # reply, voice_reply, delete_conversation, agent_state
```

Pontos críticos derivados do código:

- `agent_state` que devolvemos **é** o `previous_state` da próxima mensagem. Então
  `prevState["ModelParms"]["Estado"]` e `["Validado"]` foram escritos **pelo nosso backend**
  → são confiáveis. A proposta do LLM (`chatGPTResponse`) **nunca** é.
- Qualquer exceção não tratada vira HTTP 500 com `"Error interno del agente: ..."` no relógio.
  Chamadas ao Brain dentro do agente têm que estar em `try/except` com mensagem curta.
- `self.end_conversation()` → `delete_conversation: true` → Brain apaga a conversa.
- Hora atual do prompt vem de `datetime.now()` **do notebook** → notebook tem que estar
  em `Europe/Madrid` (o relógio usa `SPAIN_TZ`).

---

## 3. Time e ownership

Divisão por **arquivo**, para ninguém editar o mesmo arquivo ao mesmo tempo.

| Pessoa | Papel | Arquivos que é dono | Entrega principal |
|---|---|---|---|
| **A** | Regras de negócio PedidoPienso | `PedidoPienso/pp_rules.py`, `PedidoPienso/pp_matching.py`, `tests/test_pp_rules.py` | `validatePedido()` + matching granja/pienso/silo |
| **B** | Fluxo PedidoPienso | `PedidoPienso/PedidoPiensoAgent.py`, `PedidoPienso/PedidoPiensoPrompt.py`, `tests/fakes.py`, `tests/test_pp_flow.py` | Prompt, `validateResponse()`, `processResponse()`, `createPedido()`, mensagens, consultas |
| **C** | Recordatorios + infra + relógio | `Recordatorios/*`, `tests/test_reminder.py`, `config.py`, `watch_chatbot/watch_ui.cpp` | Agente Recordatorios completo; ngrok/servidor de demo; depois UI do relógio |
| **D** | QA manual + dados + demo | `docs/QA_PLAN.md`, `tools/chat.py`, `tools/fixtures.py` | Fixtures reais, execução do QA_PLAN no relógio, bug reports, roteiro da demo |

Regras de colaboração:

- **A ↔ B** só se tocam pelo contrato da §5.1. A não edita `PedidoPiensoAgent.py`; B não edita `pp_rules.py`.
- **D não corrige código.** Abre bug (template no QA_PLAN) e marca o dono. Dono corrige, D re-testa.
- Quem termina cedo **não** começa opcional: ajuda D a rodar o QA_PLAN ou faz pair com A (a parte mais pesada).
- **Um único notebook "servidor de demo"** (C) roda `app.py` + ngrok registrados para `raton4`.
  Só existe um relógio → só um backend registrado por vez. Para testar código novo no relógio:
  `git pull` no notebook servidor + reiniciar `app.py`.
- ⚠️ **`python app.py` re-registra o endpoint do `raton4` no Brain** (`AUTO_REGISTER_ON_STARTUP`, que não
  pode ser mudado). Se um dev rodar o `app.py` com outra URL, o relógio passa a chamar o notebook dele (ou
  uma URL morta) no meio do QA. Regra: **só o servidor da demo roda `app.py` com URL de ngrok viva**. Os
  devs rodam localmente com `PUBLIC_ENDPOINT_URL` igual à URL viva do servidor (o re-registro fica
  idempotente) ou apontam o `tools/chat.py` para o servidor da demo. D faz `POST /register` no servidor no
  pré-voo de cada rodada.
- Testes de desenvolvimento **sem relógio**: `tools/chat.py` contra `app.py` local (§9.2) e
  `unittest` com Brain falso (§9.1). O relógio é para o QA de D.

---

## 4. Git

- Fork público. `main` = sempre demonstrável.
- Branch por passo do BLUEPRINT (`feat/pp-rules`, `feat/pp-flow`, `feat/reminders`, `qa/tools`, `feat/watch-ui`, …).
- PR pequeno para `main`, revisado por **uma** outra pessoa (A↔B, C↔D). Requisito para merge:
  `python -m unittest discover tests` verde.
- Commits: `feat:`, `fix:`, `test:`, `docs:`.
- Antes de cada rodada de QA no relógio: C faz `git pull` no servidor e reinicia; D anota o hash do commit testado.
- Congelar `main` 1h antes da demo; só `fix:` de bug bloqueante depois disso.

---

## 5. Contratos internos

### 5.1 `validatePedido(pedido) -> dict` (A implementa, B consome)

> **Implementado (2026-11-28, `feat/pedido-pienso`)** — contrato simplificado: como a precedência mostra
> um problema por vez, `pp_rules.validate_pedido` devolve `{"ok", "pedido", "problem", "info"}` com
> `problem = None | {"code", "campo", "text", "voice"}`. Códigos extras: `MISSING` (falta dado),
> `CHOICE` (opções no `text`), `SECONDARY_OVER_PENDING` (opcional 4). Fakes de teste usam o snapshot
> real do Brain (`tests/brain_snapshot.json`): `Silo` e `Etapa` do programa vêm como **string**,
> `Prevista/Real` como float, e o catálogo repete piensos em várias etapas (`CL-01`, `CL-03`).

`PedidoPiensoAgent.validatePedido` vira uma linha que delega a `pp_rules.validate_pedido(pedido, self.brain_api)`.

```python
{
  "ok": bool,                 # True só se TODAS as regras obrigatórias passaram
  "pedido": {...},            # pedido NORMALIZADO: códigos oficiais, Kilos numéricos em str,
                              # LoteGranja preenchido se houver só 1 ativo
  "errors": [                 # vazio se ok
    {"code": "FARM_NOT_VIGENTE", "campo": "Granja", "text": "...", "voice": "..."}
  ],
  "choice": None | {          # pedir escolha ao usuário (nunca decidir por ele)
    "campo": "Granja" | "Pienso" | "Silo" | "LoteGranja",
    "opciones": ["0009 - Los Olivos", "0019 - Los Olmos"],
    "text": "...", "voice": "..."
  },
  "missing": ["Pienso", ...], # campos que faltam (pedir o PRIMEIRO)
  "info": None | {"etapa": 3, "pienso_principal": "CC-31", "pendiente": 6050}  # opcional R5
}
```

Precedência quando há mais de um problema: `errors` > `choice` > `missing`. Mostrar **um**
problema por vez (tela pequena).

Códigos de erro (lista fechada — B escreve as mensagens a partir dela se A não escrever):

| code | Regra | Mensagem sugerida (text) |
|---|---|---|
| `MULTI_FARM` | R1 | Un pedido solo puede ser de una granja. ¿Cuál quieres? |
| `FARM_NOT_FOUND` | R3/R7 | No encuentro esa granja. Dime el código o el nombre. |
| `FARM_NOT_VIGENTE` | R3 | La granja X no está vigente. No se puede pedir. |
| `NO_ACTIVE_LOT` | R4 | La granja X no tiene lote activo. No se puede pedir. |
| `LOT_INVALID` | R4 | El lote X no está activo. Elige: ... |
| `SILO_NOT_FOUND` | R5/R7 | El silo X no es de esta granja. Silos: 1, 2, 3. |
| `SILO_OVER_CAPACITY` | R5 | Silo X admite N kg y pides M. Corrige kilos o silo. |
| `PIENSO_NOT_FOUND` | R7 | No encuentro ese pienso. ¿Cuál es? |
| `PIENSO_WRONG_CIRCUIT` | R6 | Este pienso no está disponible para esta granja. |
| `PIENSO_WRONG_SILO` | R6 MADRES | El silo X solo admite el pienso Y. |
| `PIENSO_WRONG_STAGE` | R6 ENGORDE | Este pienso no está disponible en la granja-etapa actual. |
| `STAGE_MIN_NOT_REACHED` | R6 ENGORDE | Faltan N kg de etapa E para pasar a la siguiente. |
| `STAGE_MAX_EXCEEDED` | R6 ENGORDE | Solo quedan N kg hasta el máximo de la etapa E. Reduce kilos o pide pienso de la etapa E+1. (nunca substituir sozinho) |
| `MEDICATED_LAST_STAGE` | R6 ENGORDE | En la última etapa no se permite pienso medicado. |
| `SECONDARY_NOT_ALLOWED` | R6 / opc. 4 | Ese pienso secundario no es de la etapa actual. |
| `KILOS_INVALID` | R8 | Los kilos deben ser un número mayor que cero. |
| `TOTAL_UNDER_MIN` | R8 | El total es N kg. Mínimo 5000 kg. |
| `TOTAL_OVER_MAX` | R8 | El total es N kg. Máximo 27000 kg. |
| `BRAIN_ERROR` | — | No puedo consultar los datos ahora. Inténtalo de nuevo. |

### 5.2 Matching (A) — `pp_matching.py`

```python
resolve(texto, candidatos) -> {"status": "ok"|"choice"|"none", "value": str|None, "opciones": [str]}
# candidatos = [(codigo_oficial, "codigo - descripcion"), ...]
```

Algoritmo (stdlib, determinístico):

1. `norm()`: minúsculas, sem acentos (`unicodedata`), sem pontuação, palavras-número em espanhol
   → dígitos (`uno..veinte`, `treinta`, …), remove ruído (`granja`, `silo`, `pienso`, `el`, `la`, `de`).
2. **Token numérico primeiro**: extrair o(s) número(s) do texto (dígitos ou por extenso até milhares:
   "treinta y cuatro mil trescientos" → 34300; o prompt também pede ao LLM para escrever números em dígitos).
   Comparar com a parte numérica do código (`"9"` == `"0009"`, `"31"` == `CC-31`, `"34300"`). Único → `ok`;
   vários → desempatar pelas palavras restantes contra a descrição; ainda vários → `choice`.
3. Match exato de código ou descrição normalizados → `ok`.
4. `difflib.SequenceMatcher` contra `"codigo descripcion"` normalizado. `best >= 0.80` **e**
   `best - segundo >= 0.10` → `ok`. Senão, candidatos com score `>= 0.60` (top 3) → `choice`.
   Nenhum → `none`.
5. Thresholds são constantes no topo do arquivo (`# ponytail: ajustar com transcrições reais do QA`).

Fontes: granjas **`get_farms(vigente_only=False)`** (todas — senão uma granja não vigente dita pelo nome
casaria com uma vigente parecida e o pedido iria para a granja errada); depois `get_farm(codigo)` para o
`Vigente`. `get_farm` de código inexistente **lança HTTPError 404** → `FARM_NOT_FOUND` (não `BRAIN_ERROR`).
Piensos `get_piensos()`; silos `get_farm_silos(granja)`.
Desempenho: `get_piensos()` e `get_farms()` com cache em memória do processo (TTL ~10 min); em `PP_CAPTURE`,
não revalidar se o pedido normalizado não mudou desde o prev (cada chamada ao Brain tem timeout de 30 s).

### 5.3 `validateReminder(reminder) -> dict` (C)

```python
{"ok": bool, "scheduled_at": "YYYY-MM-DD HH:MM" | None, "tono": "tono1|2|3",
 "errors": [{"code": "...", "text": "...", "voice": "..."}], "missing": ["Fecha"|"Hora"]}
```

Códigos: `DATE_INVALID`, `TIME_INVALID`, `IN_PAST`. Texto vazio **não** é `missing`.

### 5.4 Confirmação (B e C, mesmo padrão nos dois agentes)

Só se cria quando **todas** forem verdade:

1. `prevState.ModelParms.Estado == "*_CONFIRM"` e `prevState.ModelParms.Validado == "Si"` (escritos por nós);
2. LLM propõe `*_CREATE` (usuário disse "sí / confirmo / vale / adelante");
3. **Cria-se a partir do snapshot do `prevState`** (o que o usuário viu e confirmou), **não** da reemissão
   do LLM no "sí" — o LLM pode reordenar linhas, trocar `int`/`str` ou perder `Observaciones`, e exigir
   igualdade travaria o "sí" para sempre. Só se trata como "mudou" se o LLM propuser `*_CAPTURE` ou se a
   mensagem trouxer dado novo (nesse caso: revalida → novo `*_CONFIRM`);
4. Revalidação do snapshot no momento do create passa (dado pode ter mudado no Brain).

Sem campo extra no estado: o snapshot confirmado **é** o `prevState`.

---

## 6. Spec PedidoPienso

### 6.1 Máquina de estados (decidida pelo backend, LLM só sugere)

| Estado atual (prev) | Proposta LLM | Condição backend | Estado final | Efeito |
|---|---|---|---|---|
| qualquer | `PP_EXIT` | — | `PP_EXIT` | `end_conversation()`, "Hasta luego." |
| qualquer | JSON inválido / sem `ModelParms` | — | prev (inalterado) | "No te he entendido. ¿Puedes repetirlo?" |
| qualquer | estado fora de `VALID_STATES` | — | `PP_CAPTURE` (ou `WAITING` se pedido vazio) | — |
| qualquer | `PP_INFO_*` | — | `PP_CAPTURE` (mantém pedido) | consulta, nunca cria |
| `WAITING` | sem pedido | — | `PP_WAITING_REQUEST` | orienta |
| qualquer | `CAPTURE`/`CONFIRM`/`CREATE` com dados | `validatePedido` com erro/choice/missing | `PP_CAPTURE`, `Validado=No` | mensagem do 1º problema |
| qualquer ≠ CONFIRM | `CAPTURE`/`CONFIRM`/`CREATE` | `ok` | `PP_CONFIRM`, `Validado=Si` | resumo + "¿Confirmo?" |
| `CONFIRM` | `PP_CREATE` | §5.4 ok | `PP_CREATE` → criado | `create_pedido`, "Pedido N creado." |
| `CONFIRM` | `PP_CAPTURE` / dado novo | pedido mudou | `PP_CONFIRM` (se válido) | novo resumo |
| `CONFIRM` | negação ("no") | — | `PP_CAPTURE` | "¿Qué quieres cambiar?" |

Pós-create: `should_end_conversation_after_create` → **True** (fecha a conversa; usuário pode
pedir outra tarefa em seguida). Se `create_pedido` lançar exceção: **não** anunciar sucesso,
manter `PP_CONFIRM`, "No he podido crear el pedido. ¿Lo intento otra vez?".

### 6.2 Regras obrigatórias → implementação (A)

Ordem de validação em `validate_pedido` (para no primeiro bloqueio de cada etapa):

1. **R1 uma granja**: `len({p["Granja"] for p in Pedido if p["Granja"]}) > 1` → `MULTI_FARM`.
2. **R7+R3 granja**: resolve contra **todas** as granjas (§5.2) → `get_farm(codigo)`; nenhum match ou 404 → `FARM_NOT_FOUND`; `Vigente is False` → `FARM_NOT_VIGENTE`; outro erro → `BRAIN_ERROR`.
3. **R4 lote**: `get_farm_lots` filtrando `Estado is True`. 0 → `NO_ACTIVE_LOT`; 1 → preencher;
   >1 e `LoteGranja` vazio/inválido → `choice` com os lotes. **Nunca** escolher.
4. Carregar uma vez: `get_farm_silos`, `get_farm_program`, `get_piensos` (cache em dict local da chamada).
5. **R7 pienso/silo**: resolver cada `Pienso` e cada `Silo` para código oficial.
6. **R8 kilos por linha**: `float(Kilos) > 0`, senão `KILOS_INVALID`.
7. **R5 capacidade**: somar kilos **por silo em todo o pedido** (todas as linhas de todos os piensos) ≤ `Capacidad`.
8. **R6 programa** — tipo por `program["program_type"]` (fallback `farm["TipoGranja"]`):
   - **MADRES**: pienso com `Etapa is None` (senão `PIENSO_WRONG_CIRCUIT`); existir linha do programa
     com `Silo == int(silo)` e `Pienso == pienso` (senão `PIENSO_WRONG_SILO`).
   - **ENGORDE**:
     - pienso com `Etapa is None` → `PIENSO_WRONG_CIRCUIT`.
     - `etapa_actual` = maior `Etapa` com `Real > 0`; se nenhuma, a menor etapa (1).
     - `min(e) = Prevista*(1-DesvioInf/100)`, `max(e) = Prevista*(1+Desvio/100)`.
     - `proj(e) = Real(e) + soma kilos do pedido com pienso de etapa e` (ordem das linhas não importa).
     - Pienso de etapa `e` é permitido se `e == etapa_actual`, ou `e > etapa_actual` **e** para
       todo `k` em `[etapa_actual, e-1]`: `proj(k) >= min(k)` (senão `STAGE_MIN_NOT_REACHED` com faltante).
       `e < etapa_actual` → `PIENSO_WRONG_STAGE`.
     - **Antes** das checagens de principal/secundário: `e == max(Etapa do programa)` e `Medicado is True`
       → `MEDICATED_LAST_STAGE` (senão o código ficaria inalcançável, mascarado por `PIENSO_WRONG_STAGE`).
     - Principal: deve ser o `Pienso` da linha do programa da etapa `e` (senão `PIENSO_WRONG_STAGE`).
       Secundário (`Principal is False`): rejeitar `SECONDARY_NOT_ALLOWED` até a opcional 4 ser feita.
     - `proj(e) > max(e)` → `STAGE_MAX_EXCEEDED` com `max(e) - Real(e) - outras linhas` restante.
9. **R8 total**: `5000 <= total <= 27000` (inclusive), senão `TOTAL_UNDER_MIN` / `TOTAL_OVER_MAX`.
10. `FechaPedido`: se vazio → hoje `YYYYMMDD` (opcional 6 substitui por cálculo de entrega).

Teste de mesa obrigatório (vem da guia, vira `unittest`): `Prevista=25000, DesvioInf=25, Desvio=40`
→ min 18750, max 35000. `Real=12700` + 5000 kg etapa 3 → etapa 4 rejeitada; + 6050 → permitida.
`Real=33000` + 5000 → `STAGE_MAX_EXCEEDED` (restam 2000).

### 6.3 Fluxo/LLM (B)

- `validateResponse()`:
  1. Estrutura: `dict` com `ModelParms` dict; `Pedido` lista; cada pedido com as 5 chaves e `Lineas`
     no formato do contrato. Faltando chave → preencher com default (`build_default_pedido`), não explodir.
  2. Forçar `ModelName = "PedidoPienso"`. Ignorar `Validado` do LLM (sempre recalculado).
  3. Kilos: aceitar `"6.000"`, `"6000 kg"`, `6000` → `"6000"`.
  4. Aplicar a tabela §6.1.
- `processResponse()`: `PP_EXIT` → `end_conversation()`; `PP_CREATE` → recheca `Validado=="Si"` → `createPedido`;
  `PP_INFO_*` → `handle_info_state`; demais → nada.
- `createPedido`: achatar `Lineas[].LineasPienso[]` em `lines=[{"pienso","kilos": int/float,"silo"}]`
  com códigos oficiais; chamar `create_pedido(...)`; mensagem com `pedido_id` e `kilos_totales` da resposta.
- **Resumo de confirmação** (texto ≤ ~200 chars; voz 1 frase):
  `Granja 0009 · Lote 03 · CC-31: 6000 kg silo 1, 4000 kg silo 2 · Total 10000 kg. ¿Confirmo?`
  Voz: `Pedido de 10000 kilos para la granja 9. ¿Confirmo?`
- Prompt (`PedidoPiensoPrompt.py`) deve instruir o LLM a:
  - nunca inventar códigos; copiar o que o usuário disse em `Granja/Pienso/Silo` (o backend resolve);
  - **manter** todo o pedido do estado anterior e só aplicar a mudança da mensagem nova;
  - se o usuário citar duas granjas, colocar dois elementos em `Pedido` (backend rejeita);
  - "sí/confirmo/vale/adelante" com estado anterior `PP_CONFIRM` → `PP_CREATE`; "no" → `PP_CAPTURE`;
  - "salir/cancelar/terminar/adiós" → `PP_EXIT` em qualquer estado;
  - **fallback determinístico no backend** (não confiar só no LLM): se `userMessageText` normalizado for só
    uma palavra de saída (`salir`, `cancelar`, `terminar`, `adios`, `fin`) → `PP_EXIT` independentemente da
    proposta do LLM. Em Recordatorios, "cancelar" **com** referência a um lembrete ("cancela el de las 10")
    → `REM_CANCEL`; "cancelar" sozinho → `REM_EXIT`;
  - responder sempre em espanhol, curto;
  - se o estado anterior trouxe uma `choice` (opções no `Message_text`), interpretar "la primera"/"el 03".
- Consultas opcionais (`PP_INFO_FARMS/SILOS/PROGRAM/PEDIDO`): máx. 5 itens por mensagem.

---

## 7. Spec Recordatorios (C)

### 7.1 Estados

| Proposta LLM | Condição backend | Estado final | Efeito |
|---|---|---|---|
| `REM_EXIT` | — | `REM_EXIT` | `end_conversation()` |
| `REM_CAPTURE`/`CONFIRM`/`CREATE` | `validateReminder` falha / falta | `REM_CAPTURE` | pede 1 dado |
| idem | ok e prev ≠ CONFIRM | `REM_CONFIRM`, `Validado=Si` | "Alarma el 20/08/2027 a las 10:00, tono 1. ¿Confirmo?" |
| `REM_CREATE` | §5.4 ok | `REM_CREATE` | `create_reminder`, guarda `ReminderId`, fecha conversa |
| `REM_INFO_LIST` | — | `REM_CAPTURE` | `list_reminders(limit=5)` (opcional) |
| `REM_CANCEL` | id resolvido | `REM_CAPTURE` | `cancel_reminder` (opcional) |

### 7.2 Validação

- `Fecha` aceita `DD-MM-YYYY`, `DD/MM/YYYY`, `YYYY-MM-DD`; `Hora` aceita `HH:MM`, `H:MM`, `HH.MM`, `HH:MM:SS`.
  Parse com `datetime.strptime` (pega 31-02, 25:00 etc.).
- Futuro: `dt > datetime.now()` (mesmo relógio do notebook usado no prompt).
- **Uma única fonte de "hora de Espanha"**: `datetime.now()` com o notebook servidor em Europe/Madrid
  (checado no S01). **Não** usar `zoneinfo` (não existe em 3.8 e no Windows precisa de `tzdata`, que não
  podemos adicionar); o fallback silencioso para hora local criaria dois relógios diferentes.
- Tom: `tono1|tono2|tono3`; também mapear "tono dos" → `tono2`; vazio/inválido → `tono1` (sem erro).
- `scheduled_at = dt.strftime("%Y-%m-%d %H:%M")`.
- Opcional "linguagem natural" (mañana a las 9, en 10 minutos, esta tarde): o **prompt** instrui o LLM a
  converter para `Fecha`/`Hora` absolutos usando a "Fecha y hora actual" que o `app.py` já injeta.
  O backend continua validando. Definir "esta tarde" = 17:00 no prompt.
- Cancelar (opcional): se `ReminderId` vazio, `list_reminders` e casar por `Hora`/`Fecha`/`Texto`
  propostos; único → cancela; vários → listar e pedir qual; nenhum → avisar.

---

## 8. Mensagens (os dois agentes)

- Idioma: **espanhol** (usuário final é granjeiro espanhol).
- `text` ≤ ~200 caracteres, 1 problema por vez, sempre termina dizendo **o que o usuário deve dizer agora**.
- `voice` curta (TTS lento no relógio): 1 frase, sem códigos longos.
- Nunca mostrar stack trace / exceção crua ao usuário.

---

## 9. Testes

### 9.1 Automáticos (cada dono escreve os seus) — `unittest`, sem rede

`tests/fakes.py` (B cria no M0, todos usam): `fake_pp_api(data=None)` / `fake_rem_api(data=None)` → dicts com as mesmas
chaves de `build_pedido_pienso_brain_api()` / `build_recordatorios_brain_api()`, lendo de dicts
em memória e registrando chamadas (`calls`) para asserts como "`create_pedido` NÃO foi chamado".

Padrão de teste de fluxo (não precisa de LLM real):

```python
agent = PedidoPiensoAgent(payload={"user_text": "sí", "previous_state": prev}, brain_api=fake)
agent.set_llm_response(llm_json_simulado)
agent.validateResponse(); agent.processResponse()
out = agent.build_result()
```

Mínimo obrigatório:

- **A**: um teste por código de erro da §5.1 + o teste de mesa da §6.2 + matching (`"granja 9"→0009`, `"silo dos"→2`, ambíguo → `choice`).
- **B**: tabela §6.1 linha a linha; "não cria sem CONFIRM prévio"; "não cria se pedido mudou"; "exceção no create não anuncia sucesso"; JSON do LLM quebrado não gera 500.
- **C**: data inválida (`31-02-2027`), hora inválida, passado, sem texto ok, tono inválido → tono1, mesmo padrão de confirmação.

Rodar: `python tools/check.py` (gate de PR: invariantes + `unittest` + `compileall`; funciona em PowerShell e bash). Testes ficam **só** em `tests/`, no formato `unittest`.

### 9.2 Manual sem relógio — `tools/chat.py` (D)

Fala com o `app.py` local mantendo o estado como o Brain faria (o LLM real é chamado via Brain):

```python
import json, sys, requests
agent = sys.argv[1] if len(sys.argv) > 1 else "PedidoPienso"   # ou Recordatorios
state = None
while True:
    text = input("> ").strip()
    if not text: break
    r = requests.post("http://127.0.0.1:5000/agent", json={
        "device_id": "raton4", "agent": agent, "selected_agent": agent,
        "user_text": text, "previous_state": state}).json()
    print(r.get("reply")); print("  [voz]", r.get("voice_reply"))
    print("  [estado]", json.dumps((r.get("agent_state") or {}).get("ModelParms"), ensure_ascii=False))
    if r.get("delete_conversation"): print("  [conversa encerrada]"); state = None
    else: state = r.get("agent_state")
```

> ⚠️ `tools/chat.py` contra um backend com `create` implementado **cria pedidos/lembretes reais** no Brain.
> Lembretes de teste que não precisam tocar: marcar para **2027**. Só REM-03 toca de verdade.
> `create_pedido` real só em PP-17 e PP-14. Anotar todo id em QA_PLAN §6; C cancela os lembretes restantes antes da demo.

### 9.3 Manual no relógio — `QA_PLAN.md` (D)

Fonte da aprovação final. Cada caso tem ID, passos, esperado, resultado e commit testado.

---

## 10. Marcos e Definition of Done

Horas relativas ao início (ajustar à duração real do hackathon).

| Marco | Quando | Entregas | DoD |
|---|---|---|---|
| **M0 Setup** | T+1h | C: fork, `config.py`, ngrok, `app.py` registrado, `/health` ok. D: `tools/chat.py`, `tools/fixtures.py`, tabela de fixtures no QA_PLAN. B: `tests/fakes.py`. A: esqueleto `pp_rules.py`/`pp_matching.py` com assinatura §5.1. | Relógio fala com o backend (resposta qualquer, sem 500). Fixtures reais anotadas. |
| **M1 Esqueleto** | T+4h | B: `validateResponse`/`processResponse` com EXIT, WAITING, CAPTURE (pedido sem validação). C: Recordatorios EXIT + validação de data + confirmação + create. | QA: REM-01..REM-11 e PP-01 passam no relógio. |
| **M2 Regras** | T+10h | A: R1–R8 + matching com testes. B: integra `validate_pedido`, resumo, confirmação §5.4, `createPedido`. | `unittest` verde. QA: checklist dos 6 casos da guia passa. |
| **M3 Obrigatório fechado** | T+14h | Todos: corrigir bugs do QA. | **QA_PLAN obrigatório 100% PASS no relógio**, 2 rodadas seguidas, commit anotado. Tag `v1-obrigatorio`. |
| **M4 Desempate** | T+20h | C: UI do relógio. A/B: opcionais PP (5 info granja, 6 data entrega, 2 divisão, 4 secundários, 1 consultas). C: opcionais REM (lista, cancelar, natural). | Cada opcional entra só com testes + regressão obrigatória PASS. |
| **M5 Demo** | T−1h | D: roteiro + ensaio. Todos: saber explicar sua parte. | `main` congelada. Ensaio completo sem falha. |

Ordem sugerida dos opcionais (valor/esforço): REM natural (só prompt) → PP 5 info granja →
REM listar/cancelar → PP 6 data de entrega → PP 1 consultas → PP 4 secundários → PP 2 divisão.

---

## 11. Riscos e armadilhas conhecidas

| Risco | Mitigação |
|---|---|
| LLM devolve `Validado="Si"` / `PP_CREATE` sem confirmação | §5.4 — backend ignora `Validado` do LLM e exige `prevState` CONFIRM. |
| LLM "esquece" linhas do pedido entre mensagens | Prompt manda preservar; B compara com `prevState` e, se o LLM apagou linhas sem o usuário pedir, restaura do prev. |
| Transcrição ruim ("silo dos", "ce ce treinta y uno") | Matching §5.2 com números por extenso; D coleta transcrições reais e passa para A ajustar thresholds. |
| `Kilos`/`Silo` como `str` vs `int` | Normalizar em um lugar só (A); comparação de silo sempre `int(silo)`. |
| Chamada ao Brain falha / timeout 30s | `try/except` → `BRAIN_ERROR`, estado preservado, nunca 500. |
| ngrok muda de URL | Atualizar `PUBLIC_ENDPOINT_URL` + reiniciar `app.py` (C). Não fechar o ngrok durante o evento. |
| Brain devolve 403 em chamadas diretas fora do fluxo (visto em 2026-11-28 sem endpoint registrado) | Rodar `fixtures.py` **no servidor da demo** logo após o `app.py` registrar; se continuar 403, branch descartável `debug/dump` cujo `handle_info_state` imprime os dados no log (nunca mergeada). Precisa ser **antes** do gate M3. |
| `python app.py` em outro notebook sequestra o relógio | §3: só o servidor da demo roda com URL viva; `POST /register` no pré-voo. |
| ~6 chamadas sequenciais ao Brain por turno (timeout 30 s cada) | Cache de `get_piensos`/`get_farms` + não revalidar em CAPTURE sem mudança (§5.2). |
| Falha do LLM/transporte (`call_llm_json` lança antes do agente) | `serve.py` captura a exceção, registra `llm_error` em `turns` e devolve `{}` (sem `ModelParms`): estado preservado e "No te he entendido", sem 500 nem host. Leituras do Brain têm cache de 30 s no `serve.py`. |
| Firmware fora do escopo permitido no relógio antes do M3 (ex.: OTA com rollback automático) | Firmware original no relógio até o M3; mudanças de firmware só em branch própria e com REG-07 (BLUEPRINT S15/S15.5). |
| Fuso do notebook ≠ Madrid | D cria lembrete para +2 min no M1 e confirma que toca na hora certa. |
| Celular sem dados / hotspot desligado | Relógio sem rede: checar hotspot `HackEPS4` antes de cada rodada. |
| Código novo não carregado | Sempre reiniciar `app.py` após `git pull` (sem reloader). |
| `/agent` público sem autenticação (Brain não envia token/header identificador; os `X-Brain-*` são só saída nossa) | Risco aceito: bloquear quebraria a demo. Quem souber a URL do ngrok pode forjar `previous_state` e criar pedidos. Mitigação parcial: URL não divulgada; `/register` só aceita localhost sem `X-Forwarded-For` (`serve.py`). |
| Pedidos de teste poluem o Brain | Inevitável; D anota `pedido_id` criados no QA_PLAN. |

---

## 12. Demo (D conduz, todos explicam)

1. Recordatorio: "avísame hoy a las HH:MM+2 con tono dos que mire los silos" → resumo → "sí" → toca no relógio → PWR fecha.
2. "salir" → troca de agente.
3. Pedido inválido (granja não vigente) → rejeição clara.
4. Pedido ENGORDE com pienso de etapa errada → rejeição; corrige → resumo → "sí" → `pedido_id`.
5. Opcionais que estiverem prontos (info da granja, data de entrega, UI do relógio).
6. Perguntas: cada dono explica sua parte (A regras/etapas, B máquina de estados, C recordatorios/relógio, D estratégia de QA).
