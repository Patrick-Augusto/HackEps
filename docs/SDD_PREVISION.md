# SDD + Blueprint — Previsão de pedidos (silo que nunca fica vazio)

> Spec-driven: este documento é a fonte da verdade da feature. Código, testes e PRs seguem o que está aqui;
> se a realidade discordar, muda-se primeiro o documento (§12, protocolo de mutação).
> Gerado com ECC `blueprint`. Formato e papéis iguais aos de `docs/SDD.md` e `docs/BLUEPRINT.md`.

## 0. Objetivo em uma frase

O servidor (UNO Q) estima o pienso que resta nos silos de cada granja e, quando ele acabaria antes de um
pedido novo chegar, **avisa o relógio com um recordatorio** e **deixa uma pré-ordem pronta**: ao abrir
"Pedido de pienso", o granjeiro só precisa dizer "sí".

## 1. Decisões já tomadas (com o time, 29/11)

| # | Decisão | Escolha |
|---|---|---|
| D1 | Como saber quanto resta | **Estoque estimado por silo**: nível informado no painel + pedidos entregues − consumo médio/dia |
| D2 | Nível inicial | **Informado no painel interno**; cada ajuste é um **ponto no SQLite** (histórico) |
| D3 | Quando alertar | **dias até vazio ≤ prazo de entrega + 1 dia de folga**; no máximo **1 alerta por granja por dia** |
| D4 | Tamanho da pré-ordem | **Cobrir 7 dias** de consumo, validada pelas regras do reto. Com ~111 kg/dia isso é ~800 kg, então na prática vale o **mínimo de 5000 kg** (~45 dias) |
| D5 | Granjas | **Só engorde com um único lote ativo** (madres e multi-lote: Brain não dá consumo utilizável) |
| D6 | Alerta → chat | **Sem mexer no firmware**: o recordatorio diz para abrir "Pedido de pienso"; o agente começa pela pré-ordem |
| D7 | Demo | Botão **"Verificar ahora"**, **ajuste de nível** no painel, **linha do tempo de 14 dias** no BI |

## 2. Escopo e anti-escopo

**Dentro:** tabela de níveis, motor de estoque e previsão, pré-ordem, alerta via Brain, oferta no agente,
aba "Silos" no painel interno, gráfico no BI, testes, deploy com `tools/unoq/deploy.sh`.

**Fora (não fazer):**
- Criar pedido no Brain sem o "sí" do granjeiro (regra obrigatória: *"Solo se puede crear un pedido completo
  y validado después de que el usuario confirme el resumen"*).
- Mexer no firmware do relógio (guia: `watch_network.cpp`/`watch_runtime.cpp` proibidos; D6).
- Madres e granjas com vários lotes (D5). Sensores reais. Login no painel interno (só rede local).
- Previsão por modelo estatístico: a taxa é a média do lote (`insights.lote`), explicitamente "estimada".

## 3. Regras do repo que continuam valendo

- I1–I5 de `tools/check.py` (organizer files, `config.py`, escopo do firmware, testes, compile).
- `app.py` intocado: dados locais entram pelo `serve.py` (injeção no dict da Brain API), como em `insights`.
- O coletor só fala com o Brain na janela de silêncio (`wait_for_quiet`): o alerta respeita isso.
- O BI público é só leitura e com campos em lista fechada (achado de segurança de 28/11).

**Invariantes novos (checados em todo passo):**
- **I6** Nenhum caminho cria pedido no Brain sem `PP_CONFIRM` + "sí" claro (teste dedicado).
- **I7** No máximo 1 recordatorio de previsão por granja por dia (teste dedicado).
- **I8** `/granja/api/bi` continua sem texto de conversa e só com campos listados (teste existente estendido).
- **I9** Não alerta de novo uma granja com pedido a caminho (pedido do relógio ou pré-ordem `aceptada` com `fecha_entrega >= hoy`).
- `prevision.py` entra no `compileall` do I5 (`tools/check.py`).

## 4. Arquitetura

```
              (a cada ciclo do coletor, ou "Verificar ahora" no painel)
 Brain ──snapshot──▶ collector.py ──▶ SQLite ◀── painel: nível dos silos (POST, rede local)
                         │                 ▲
                         ▼                 │ turns (pedidos do relógio, FechaPedido)
                    prevision.py ──────────┘
                     │   estoque_hoy · dias_hasta_vacio · plazo · serie_14d · preorden
                     ▼
        alerta? ── sim ─▶ Brain create_reminder("Los Almendros: sin pienso en 3 días. Pedido: … BOOT confirma…")
                     │        + preorden(estado=pendiente) + alerta(granja, día)
                     ▼
 relógio ─"pedido"─▶ PedidoPienso: há pré-ordem pendente? → resumo + "¿Lo confirmo?" → "sí" → create_pedido
 BI /granja/ ──GET api/bi──▶ inclui serie_14d por granja → gráfico "Pienso en los silos"
```

Arquivos (um dono por arquivo, como no SDD original):

| Arquivo | Novo/alterado | Dono |
|---|---|---|
| `prevision.py` | novo (funções puras + leitura/escrita SQLite) | A |
| `tools/unoq/collector.py` | alterado: schema + chamada ao job de previsão | C |
| `tools/unoq/serve.py` | alterado: injeta `preorden_pendiente` / `preorden_marcar` na Brain API | C |
| `PedidoPienso/PedidoPiensoAgent.py` | alterado: oferta da pré-ordem | B |
| `tools/unoq/dashboard.py` | alterado: aba "Silos" | C |
| `tools/unoq/granjero.py`, `tools/unoq/bi/src/*` | alterado: série de 14 dias + gráfico | C |
| `tests/test_prevision.py` | novo | A |
| `tests/test_pedido_pienso.py`, `tests/test_unoq_dashboard.py` | estendidos | B / C |
| `docs/QA_PLAN.md` | casos novos | D |

## 5. Dados (SQLite `~/hackeps-data/hackeps.db`)

```sql
-- D2: cada ajuste do painel é um ponto; o nível atual parte do último ponto manual.
CREATE TABLE IF NOT EXISTS silo_nivel (
  ts REAL NOT NULL, granja TEXT NOT NULL, silo TEXT NOT NULL,
  kg REAL NOT NULL, origen TEXT NOT NULL            -- 'manual' (painel)
);
-- Pré-ordens propostas pelo servidor; nunca são pedidos do Brain até o "sí".
CREATE TABLE IF NOT EXISTS preorden (
  id INTEGER PRIMARY KEY, ts REAL NOT NULL, granja TEXT NOT NULL,
  lineas TEXT NOT NULL,                             -- JSON no formato Lineas do contrato do pedido
  kilos REAL NOT NULL, dias_hasta_vacio REAL, fecha_entrega TEXT,
  estado TEXT NOT NULL,                             -- pendiente | aceptada | descartada | caducada
  reminder_id TEXT, pedido_id TEXT
);
-- I7: um alerta por granja por dia. A linha é RESERVADA antes de chamar o Brain (reminder_id NULL),
-- depois preenchida; apagada só se o Brain falhar com certeza. Nunca manter transação aberta durante o HTTP
-- (serve.py grava turns com timeout=5).
CREATE TABLE IF NOT EXISTS alerta (
  dia TEXT NOT NULL, granja TEXT NOT NULL, ts REAL NOT NULL, reminder_id TEXT, preorden_id INTEGER,
  PRIMARY KEY (dia, granja)
);
```

Entradas de estoque que **não** precisam de tabela nova: pedidos criados pelo relógio, lidos de `turns`:
`state_json.ModelParms.Pedido[i].FechaPedido` (YYYYMMDD) e `Lineas[].LineasPienso[].{Kilos (string), Silo}`.
Só `Pedido[:len(Creados)]` foi criado de fato. Reusar e estender `insights.pedidos_reloj`, **deduplicando por
`pedido_id`** (a mensagem de re-tentativa "Creados: …" também contém "cread"). As entregas vêm **só** de `turns`;
`preorden.pedido_id` não soma de novo. Uma entrega conta se `fecha_entrega` for **posterior** ao dia do ponto manual.

**Leitura do snapshot:** o SQLite guarda booleanos como 0/1, mas `validate_pedido` compara com `is True`
(`Vigente`, `Estado` do lote, `Medicado`). O adaptador da Brain API sobre o SQLite converte para `bool`.

## 6. Algoritmos (contratos de `prevision.py`)

Todas as funções recebem dados já carregados (testáveis sem rede nem SQLite); as de I/O são finas.

```python
consumo_diario(granja) -> float | None
    # insights.lote(...)["kg_dia"]; None se madres, sem lote ou vários lotes (D5)

estoque_hoy(puntos, entregas, kg_dia, ahora) -> dict[silo, kg]
    # por silo: último ponto manual + entregas com fecha_entrega entre o ponto e hoje
    #           − kg_dia × dias desde o ponto × (capacidade_silo / capacidade_total)   (rateio por capacidade)
    # nunca < 0; silos sem ponto manual: None → granja fica "sem dados" (não alerta)

plazo_entrega(ahora) -> int            # dias até a entrega: pp_rules.fecha_entrega(ahora) − hoje
dias_hasta_vacio(total_kg, kg_dia) -> float
debe_alertar(dias_vacio, plazo) -> bool          # dias_vacio <= plazo + 1   (D3)

serie_14d(total_kg, kg_dia, entregas_futuras, ahora) -> [{fecha, kg}]   # para o BI

preorden(granja, estoque, kg_dia, brain_api, ahora=None) -> {"lineas", "kilos"} | None
    # preorden_motivo(...) -> (pre-orden | None, motivo | None): o mesmo, com o motivo do None (P3 registra)
    # brain_api = prevision.brain_snapshot(db): Brain API só leitura sobre o SQLite, bools convertidos
    # kg = ceil(kg_dia × 7 / 100) × 100, no mínimo 5000 (KILOS_MIN_PEDIDO)        (D4)
    # teto = min(espaço livre nos silos no dia da entrega, máximo que a etapa admite, 27000)
    # se teto < 5000 → None (motivo registrado: "no cabe un pedido")
    # pienso, hasta e hasta_objetivo: vêm de validate_pedido(pedido só com a granja)["info"] (não reimplementar
    #   a lógica de etapas). Pedido misto (PP-10b, pp_rules) fica fora: se info["sugerencia"] tiver 2 linhas → None
    # repartição: silo com mais espaço primeiro, sem passar a capacidade
    # passa por pp_rules.validate_pedido com uma Brain API sobre o snapshot do SQLite (bools convertidos); se falhar → None
```

**Exemplo com dados reais (0001 Los Almendros, 29/11 às 00:30):** kg_dia = 14550 / 131 = **111,1**;
silos 12000 + 9000 + 10000 = 31000 kg. Painel: silo 1 = 300 kg, silo 2 = 200, silo 3 = 100 → total 600 kg.
dias até vazio = 600 / 111,1 = **5,4**. Domingo antes das 13:00 → entrega segunda 30/11 → prazo **1** dia.
5,4 > 1 + 1 → **não alerta**. Baixando para 200 kg no total: 1,8 ≤ 2 → **alerta**. Pré-ordem:
ceil(111,1 × 7 / 100) × 100 = 800 → sobe a **5000 kg** de CC-21; a etapa 2 admite 5900; espaço livre ≈ 30.900 →
**5000 kg no silo 1** (mais espaço). Valida (CC-21 etapa 2, lote 03, mínimo ok).

## 7. Alerta e pré-ordem (job)

`prevision.verificar(ahora, brain_api, db, quiet=None) -> [resultado por granja]`, chamado:
- no fim de cada `collector.run_once()` (já dentro da janela de silêncio do Brain);
- pelo botão "Verificar ahora" (POST `/silos/verificar` no painel, rede local).

Só roda no coletor depois de um snapshot **bem-sucedido**, fora do `with con`, num try/except próprio (uma exceção
não muda `collector_runs ok=1`). Atualizar o docstring do coletor ("read-only against Brain" deixa de ser verdade).
"Verificar ahora" **pula a janela de silêncio de propósito** (é uma ação manual de demo).

Para cada granja elegível (D5) com dados de nível:
1. calcula estoque, dias até vazio, prazo;
2. **não alerta** se: fora da janela **08:00–21:00** (Madrid); há pedido a caminho (I9); ou já existe linha em `alerta(dia, granja)`;
3. se `debe_alertar`:
   - monta a pré-ordem (só leitura); se `None`, registra o motivo e **não** manda recordatorio;
   - **reserva** `alerta(dia, granja)` com `reminder_id` NULL **antes de tocar nas pré-ordens** (transação curta; se a
     UNIQUE falhar, outro processo já alertou → para sem caducar nem criar pré-ordem);
   - **reusa** a pré-ordem `pendiente` da granja se ainda valida; senão marca a antiga `caducada` e grava uma nova;
     grava o `preorden_id` na reserva;
   - no coletor, chama `wait_for_quiet(con)` de novo logo antes do Brain;
   - `create_reminder(texto, scheduled_at, "tono2", metadata={"tipo": "prevision", "preorden": id})` com
     `scheduled_at = (agora + 2 min).strftime("%Y-%m-%d %H:%M")`, hora local de Madrid, sem fuso (mesmo formato do
     `ReminderAgent`); texto com no máximo **120 caracteres**; nome da granja de `farms.nombre`;
   - sucesso → preenche `reminder_id`. Erro HTTP claro → apaga a reserva (tenta no próximo ciclo).
     **Timeout** → procura em `list_reminders` um com `metadata.preorden == id`; se existir, só preenche; se a lista
     confirma que não está, apaga a reserva; se a lista também falha, **a reserva fica** (`reminder_id` NULL) e não se
     reenvia no mesmo dia (melhor nenhum duplicado que um reenvio).
   - o motivo no resultado é genérico ("Brain falló" / "Brain no respondió a tiempo"); o detalhe do erro vai só ao log.

Texto do recordatorio (cabe na tela, sem jargão):
`"{Nombre}: sin pienso en {N} días. Pedido: {kg} kg {Pienso} silo {S}. BOOT confirma, PWR rechaza."`
(vários silos do mesmo pienso: `silos 2+3`; só o nome é cortado para caber em 120). A marca `BOOT confirma`
(`prevision.MARCA_BOOT`) é o que o firmware usa para reconhecer a alarme de pré-ordem (§8).

Falha do Brain no `create_reminder`: a pré-ordem fica `pendiente` (o agente ainda oferece) e a reserva é apagada
→ tenta de novo no próximo ciclo, **sem** criar outra pré-ordem (exceto timeout não confirmado: ver acima). Nunca derruba o coletor.

## 8. Agente PedidoPienso (oferta)

Nova chave injetada pelo `serve.py` na Brain API (fakes nos testes). **Contrato congelado no P0:**
e `preorden_marcar(id, estado, pedido_id=None, granja=None)` (só muda uma `pendiente`, e da granja quando vem: o `PreordenId` vem do cliente).
e `preorden_marcar(id, estado, pedido_id=None)`.

**Ordem dentro de `_validate_response`:** a oferta vem **depois** das checagens de ruído (`asr`), saída e outro
agente. O LLM já rodou antes (`app.run_llm_agent`): se a frase traz linhas da **mesma** granja, as linhas do usuário
vencem e a pré-ordem não é oferecida. `PreordenId` é copiado do estado **anterior** (`prev`), nunca do LLM, em todo
caminho que reconstrói `ModelParms` (hoje só `Pedido/Estado/Validado` e, no "sí", `Creados`).

| Situação | Comportamento |
|---|---|
| Conversa nova (estado padrão) **e** há pré-ordem pendente **e** a frase não fala de outra granja | Valida as linhas com `validate_pedido`; se ok → `PP_CONFIRM` (Validado "Si") com `PreordenId` e mensagem: `"Tengo preparado un pedido para {Nombre}: {resumen}. Te quedarías sin pienso en {N} días. ¿Lo confirmo? Di sí o no."` |
| A pré-ordem não valida mais (dados mudaram) | Marca `caducada`; segue o fluxo normal sem citar |
| "sí" claro | Cria pelo caminho atual (`PP_CREATE`); em `processResponse`, **no mesmo turno**, depois de `Creados` completo, marca `aceptada` + `pedido_id` (a conversa termina logo depois) |
| "no" | Marca `descartada`, **limpa `Pedido`** (o ramo NO atual mantém as linhas antigas); `"De acuerdo. ¿Qué quieres pedir?"` (`PP_CAPTURE`) |
| Ruído / frase ambígua | Mesmo tratamento de hoje no `PP_CONFIRM` (`asr.py`, "Di sí o no") |
| Fala de outra granja | Ignora a pré-ordem (continua pendente) e segue o fluxo normal |

I6: a criação continua exigindo `PP_CONFIRM` + `_es_si`; a pré-ordem só **preenche** o pedido.

### Botões do relógio na alarme de pré-ordem

O relógio só fala com o Brain, que não tem endpoint de "confirmar pré-ordem": o firmware chama **o nosso**
servidor direto (`PREORDER_URL` em `watch_app.cpp`, `POST /watch/preorden` em `tools/unoq/serve.py`).

| Botão (alarme visível com "BOOT confirma" no texto) | Comportamento |
|---|---|
| 1º BOOT | Mostra "¿Crear el pedido?" + "Pulsa BOOT otra vez" com o resumo na tela; arma por 10 s, depois desarma |
| 2º BOOT em ≤ 10 s | `{"reminder_id", "accion": "confirmar"}` (15 s de timeout); mostra o `mensaje` do servidor (ou "No se pudo confirmar. Inténtalo por voz."), põe no chat e fecha a alarme avisando o Brain |
| PWR | Fecha como hoje e, best effort (5 s), `accion: "rechazar"` |

Servidor: header `X-Preorden-Token` comparado com `HACKEPS_WATCH_TOKEN` (`hmac.compare_digest`; sem a variável → 403
sempre; vive em `~/hackeps-data/app.env`, `chmod 600`, carregado pelo `hackeps-app.service`). `alerta.reminder_id` →
`preorden_id` → pré-ordem; um lock global serializa os pedidos. `confirmar`: só `pendiente`; revalida as linhas com
`validate_pedido` no Brain real (falha de regra → 409 com a mensagem da regra + `caducada`; falha do Brain → 502
genérico, detalhe só no log, a pré-ordem segue `pendiente`), cria com `create_pedido` (`flatten_lines`,
`metadata {"source": "watch-boot", "preorden": id}`), marca `aceptada` + `pedido_id`, grava em `turns` a mesma forma
do `log_turn` (`PP_CREATE`, `delete_conversation 1`, `Pedido` com `FechaPedido` + `Creados`: histórico, BI e I9 a
veem) e anima `leds.ORDER`. Segunda `confirmar` de uma `aceptada` → a mesma mensagem, nunca cria de novo.
`rechazar` → `descartada`. Desconhecida → 404; não pendente → 409. Sem `preorden_secret.h` (CI, repo público) o
firmware compila com a função desligada e a alarme se comporta como qualquer recordatorio.
I6 vale: o pedido só nasce depois do resumo na tela **e** de dois BOOT.

## 9. Painel interno (aba "Silos") e BI

**Painel (`dashboard.py`, porta 8080, só rede local):** tabela por granja elegível → silo, capacidade,
nível estimado hoje, último ponto (quando/quanto), campo "Nuevo nivel (kg)" + "Guardar" (POST grava ponto
`manual`); por granja: dias até vazio, prazo, estado (ok / alerta / sem dados / no elegível + motivo);
botão **"Verificar ahora"**; lista das últimas pré-ordens e alertas. Valida: kg numérico, 0 ≤ kg ≤ capacidade.
**Segurança:** o painel escuta em `0.0.0.0` e a "rede local" é o Wi-Fi da hackathon, compartilhado com outros times.
Um único token, `HACKEPS_DASH_TOKEN` (o mesmo do gate do painel inteiro, #21). Com ele definido, **todo** o painel
exige autenticação (`before_request`): cookie `dash_token` ou `Authorization: Bearer <T>`, comparados com
`hmac.compare_digest`; sem isso, qualquer página responde 401 com o formulário de login. O token **nunca vai numa
URL** (o werkzeug loga a linha da requisição no journald e a aba "Logs" mostra o journald): `?token=` é ignorado (não
autentica, nunca é ecoado) e `POST /silos/login` (campo senha; serve de login geral, volta à aba pedida) grava o
cookie `dash_token` HttpOnly, SameSite=Strict, Path=/. Sem a variável, as páginas de leitura ficam abertas (aviso no
start) mas as escritas (`/silos/nivel`, `/silos/verificar`, login) falham fechadas → 403. Os POSTs aceitam cookie,
Bearer ou o campo do formulário (nunca query string) e recusam `Origin` diferente do host. Defesa em profundidade:
access log do werkzeug em WARNING, `referrer: no-referrer`, a aba "Logs" troca o valor do token por `[token]`
(linhas antigas), `n` dos logs limitado a 1..1000. Sem eco de entrada no HTML.
Estado da granja no painel = o de `verificar`: "en camino" (com o motivo) quando há pedido a caminho (I9,
`prevision.en_transito`).
**Botão "Enviar alerta de prueba"** (só demo, por granja elegível, mesma auth das escritas: `autorizado()` +
`mismo_origen()`, inclusive o modo sem senha em loopback): `POST /silos/prueba` (campo `granja`) →
`prevision.disparar_prueba` grava pontos `manual` com ~1 dia de pienso (`kg_dia × 1,0` rateado pela capacidade,
cada ponto ≤ capacidade), apaga a linha `alerta` de hoje da granja e roda `verificar(solo_granja=…,
forzar_ventana=True)`: **sobrepõe I7 e a janela 08–21 só aqui**; I9 continua bloqueando. Reusa a pré-ordem pendente.
A página mostra "Alerta enviada a <granja>: <resumo>. Mira el reloj." ou o motivo; nada do formulário é ecoado.

**BI (`/granja/api/bi` + React):** campo `prevision` por granja `{kg_dia, estoque, dias_hasta_vacio,
plazo, alerta, serie_14d: [{fecha, kg}], preorden: {kilos, pienso} | null, motivo}` (lista fechada, I8; sempre as
mesmas chaves: sem previsão os campos vêm `null` e `motivo` = `"sin datos"` ou `"no elegible: …"`). Gráfico
**"Pienso en los silos, próximos 14 días"** (shadcn `AreaChart`): área do estoque, linha de referência do
nível de alerta (consumo × (prazo + 1)), marca da data de entrega; frase no resumo do dia
("Los Almendros se queda sin pienso el martes; hay un pedido preparado.").

## 10. Testes (sem rede; `unittest`)

| Teste | Garante |
|---|---|
| `test_prevision.py::estoque` | ponto manual + entrega + consumo, rateio por capacidade, nunca negativo, sem ponto → sem dados |
| `::alerta_umbral` | exemplo §6: 600 kg não alerta, 200 kg alerta; sexta à tarde aumenta o prazo |
| `::preorden` | 5000 kg de CC-21 no silo 1 (exemplo §6); etapa sem espaço → None com motivo; multi-lote/madres → não elegível |
| `::verificar_idempotente` | duas chamadas no mesmo dia → 1 recordatorio (I7); Brain falhando → reserva apagada, a mesma pré-ordem pendente; timeout + recordatorio já no `list_reminders` → não reenvia |
| `::em_transito` | depois de um pedido do relógio (ou pré-ordem aceptada) com entrega futura → não alerta (I9); dedupe por `pedido_id` |
| `::janela` | 00:30 → não alerta; 10:00 → alerta |
| `::coletor_resiliente` | exceção em `verificar` → `collector_runs ok=1` continua |
| `test_pedido_pienso.py::preorden_*` | oferta na conversa nova; `PreordenId` sobrevive até o "sí"; "sí" cria 1 e marca aceptada no mesmo turno; "no" descarta e limpa o pedido; ruído e "me va bien" não criam (I6); outra granja ou linhas próprias ignoram a oferta |
| `test_unoq_dashboard.py::silos_*` | POST com token grava ponto; sem token → 403; kg inválido (texto, negativo, > capacidade) rejeitado; `api/bi` com `prevision` só nos campos listados (I8) |

E2E (D, `QA_PLAN.md`): painel baixa nível → "Verificar ahora" → relógio toca o recordatorio → abrir
"Pedido de pienso" → resumo da pré-ordem → "no" (não cria) → repetir e "sí" só se o time quiser um pedido real.

## 11. Blueprint — passos por agente

Cada passo = 1 branch + 1 PR, com o fluxo de `docs/BLUEPRINT.md §3` (branch → PR → CI verde → merge).
**Executor** = subagente que implementa; **Revisor** = subagente que valida antes do merge.
Modelo: *forte* para contratos/lógica crítica, *padrão* para o resto.

### Grafo de dependências

```
P0 contratos+schema ──┬──▶ P1 motor de estoque ──┬──▶ P2 pré-ordem ──┬──▶ P3 alerta (job) ──┐
                      │                          │                  └──▶ P6 BI: série 14d ──┤
                      │                          └──▶ P5a painel: níveis ──┬────────────────┤
                      │                                                    └──▶ P5b (P3+P5a)┤
                      └──▶ P4 agente: oferta (com fakes) ─────────────────────────────────────┤
                                                                                              ▼
                                                                         P7 QA E2E + segurança + deploy
```
Paralelo depois do P0: **P1 ∥ P4**. Depois do P1: **P2 ∥ P5a**. Depois do P2: **P3 ∥ P6** (P6 usa a `preorden`
do P2). P5b depois de **P3 e P5a** (os dois mexem em `dashboard.py`/testes do painel).
Arquivo compartilhado: `tests/test_unoq_dashboard.py` é tocado por P5a, P5b e P6 → nunca em paralelo.

### P0 — Contratos, schema e esqueleto · A · executor `desenvolvedor` (forte) · revisor `ecc:architect`
- **Contexto:** este SDD §5–§8. `insights.py` é o padrão de módulo top-level com funções puras + SQLite.
- **Tarefas:** schema §5 no `collector.SCHEMA`; `prevision.py` com as assinaturas da §6 levantando
  `NotImplementedError`; chaves `preorden_pendiente`/`preorden_marcar` no `serve.py` (lendo/gravando a tabela) com o
  **dict congelado da §8**; fakes em `tests/fakes.py`; `tests/test_prevision.py` com os testes da §10 marcados `skip`
  até P1/P2; `prevision.py` no `compileall` do I5.
- **Verificação:** `python tools/check.py` (I1–I5) verde; schema cria as tabelas numa base vazia.
- **Saída:** interfaces congeladas; P1 e P4 podem começar em paralelo.
- **Rollback:** reverter o PR (só adiciona tabelas `IF NOT EXISTS` e stubs).

### P1 — Motor de estoque e previsão · A · `desenvolvedor` (forte) · revisor `qualidade`
- **Contexto:** §6 (fórmulas, rateio por capacidade, exemplo 0001), `insights.lote`, `pp_rules.fecha_entrega`.
- **Tarefas:** `consumo_diario`, `estoque_hoy`, `plazo_entrega`, `dias_hasta_vacio`, `debe_alertar`,
  `serie_14d`; leitura das entregas do relógio a partir de `turns` (FechaPedido).
- **Verificação:** `test_prevision.py::estoque`, `::alerta_umbral` verdes; exemplo §6 bate (5,4 / 1,8 dias).
- **Rollback:** reverter; nada consome ainda.

### P2 — Pré-ordem validada · A · `desenvolvedor` (forte) · revisor `qualidade`
- **Contexto:** §6 `preorden`; mesma regra de "cabe" do agente (`pp_rules`, `info["hasta"]`); regras do reto.
- **Tarefas:** cálculo 7 dias → mínimo 5000 → teto → repartição → `validate_pedido` sobre uma Brain API
  construída do snapshot SQLite (sem chamar o Brain).
- **Verificação:** `::preorden` verde (5000 kg CC-21 silo 1 no exemplo; None com motivo quando não cabe).
- **Rollback:** reverter.

### P3 — Alerta (job) · C · `desenvolvedor` · revisor `seguranca` (spam, falhas do Brain)
- **Contexto:** §7; `collector.run_once`/`wait_for_quiet`; `app.create_reminder`.
- **Tarefas:** `prevision.verificar`; chamada no fim do `run_once` (try/except próprio, nunca derruba o coletor);
  caducar pré-ordens antigas; tabela `alerta` com UNIQUE.
- **Verificação:** `::verificar_idempotente` (I7) e caso de falha do Brain verdes.
- **Rollback:** reverter; ou desligar com `PREVISION_OFF=1` no serviço do coletor (variável lida no job).

### P4 — Agente: oferta da pré-ordem · B · `desenvolvedor` · revisor `qualidade`
- **Contexto:** §8; fluxo atual do `PedidoPiensoAgent` (`_validate_response`, `_es_si`, `asr.es_ruido`).
- **Tarefas:** oferta na conversa nova, `PreordenId` no estado, marcar aceptada/descartada/caducada; prompt:
  nada muda (o backend decide); mensagens da tabela §8.
- **Verificação:** `test_pedido_pienso.py::preorden_*` verdes, incluindo **I6** (ruído e "me va bien" não criam).
- **Rollback:** reverter (sem a chave na Brain API o agente se comporta como hoje).

### P5a — Painel: níveis dos silos · C · `desenvolvedor` + skill `frontend-design` · revisor `design`
- **Contexto:** §9; `dashboard.py` (Flask + template, identidade terrosa existente).
- **Tarefas:** aba "Silos" com tabela, formulário de nível (POST, validação 0..capacidade), histórico de pontos.
- **Verificação:** `::silos_*` verdes; no navegador (chrome-devtools) em 1440 px e 390 px: sem rolagem horizontal
  (`scrollWidth == innerWidth`), formulário grava e a tabela mostra o novo nível, console sem erros.
- **Rollback:** reverter.

### P5b — Painel: "Verificar ahora" + listas · C · `desenvolvedor` · revisor `seguranca`
- **Depende de:** P3 e P5a. **Tarefas:** botão POST (com `HACKEPS_DASH_TOKEN`) que chama `prevision.verificar`; listas de pré-ordens e alertas.
- **Verificação:** clique gera no máximo 1 recordatorio por granja/dia (I7) com Brain falso.
- **Rollback:** reverter.

### P6 — BI: "Pienso en los silos, 14 días" · C · `desenvolvedor` + skills `dataviz`, `frontend-design` · revisor `design`
- **Contexto:** §9; `granjero.bi()` (lista fechada de campos), app React em `tools/unoq/bi` (shadcn/Recharts,
  `DESIGN.md`).
- **Tarefas:** campo `prevision` no `api/bi`; `AreaChart` com linha de alerta e data de entrega; frase no
  resumo do dia; estados "sem dados" e "no elegible".
- **Depende de:** P2 (campo `preorden`). **Verificação:** `npm run build`; teste I8; no navegador, claro e escuro,
  1440 px e 390 px: o gráfico renderiza com a linha de alerta, sem rolagem horizontal, console sem erros.
- **Rollback:** reverter (o BI atual continua).

### P7 — QA E2E, segurança e deploy · D · `qualidade` + `seguranca` · deploy pelo time
- **Contexto:** §10 E2E; `tools/unoq/deploy.sh` (barra nos LEDs, testes antes de reiniciar, volta sozinho).
- **Tarefas:** revisão de segurança (POST do painel só LAN, sem eco de entrada, sem spam de recordatorios);
  roteiro E2E no `QA_PLAN.md`; deploy; E2E no relógio real **sem criar pedido** salvo decisão do time.
- **Saída (DoD da feature):** I1–I9 verdes; E2E executado; demo: baixar nível → recordatorio no relógio →
  pré-ordem oferecida → "no".
- **Rollback do deploy:** o `deploy.sh` volta sozinho ao commit anterior se os testes falharem; depois do deploy,
  `deploy.sh` com o bundle do commit anterior, ou `PREVISION_OFF=1` no serviço do coletor para parar os alertas.

## 12. Protocolo de mutação

Dividir, inserir, pular ou reordenar passos: editar este arquivo **no mesmo PR** que motivou a mudança,
com uma linha no registro abaixo (data, passo, o quê, por quê). Abandonar a feature: reverter P3 primeiro
(para de mandar recordatorios), depois o resto em ordem inversa.

| Data | Passo | Mudança | Por quê |
|---|---|---|---|
| 29/11 | — | Documento criado | Pedido do time: previsão para a granja nunca ficar sem pienso |
| 29/11 | §3,5–11 | Revisão adversarial (ecc:architect): I9 (pedido a caminho), reserva do alerta antes do Brain, `PreordenId` do `prev`, bools do SQLite, entregas de `turns` com dedupe, `scheduled_at`/120 chars/janela 08–21, timeouts, ordem da oferta, `DASH_TOKEN`, grafo (P6←P2, P5b←P5a) | 3 críticos + 7 importantes encontrados antes de executar |
| 29/11 | P2 (§6) | `preorden` recebe `brain_api` (o snapshot) em vez de `info_validacion` e calcula o `info` ela mesma; `preorden_motivo` devolve o motivo do `None`; espaço livre = capacidade − estoque projetado até a entrega (consumo rateado) | Um só lugar chama `validate_pedido` (info + validação final) e o contrato `| None` fica intacto |
| 29/11 | P3 (§7) | `verificar` ganha `quiet=None` (o coletor passa `wait_for_quiet`; "Verificar ahora" não); resultado `{granja, nombre, estado, motivo, dias_hasta_vacio, plazo, preorden_id, reminder_id}` com estado `ok/alerta/en camino/sin datos/no elegible/error`; `insights.granjas(hoy=)` para `kg_dia` no dia de `ahora`; texto "en N día(s)" com N = piso dos dias (mín. 1) | Janela de silêncio injetável e testável; o P5b mostra o resultado |
| 29/11 | P6 (§9) | `prevision` ganha a chave `motivo` (null com previsão; "sin datos" / "no elegible: …"); `preorden` do BI = `prevision.preorden` calculada só em alerta | O BI precisa dizer por que não há gráfico sem abrir outro campo; a pré-ordem mostrada é a mesma que o job prepararia |
| 29/11 | P5b (§9) | `motivo_no_elegible` passa do `dashboard.py` para o `prevision.py` (o `granjero.py` não importa mais o painel); `preorden_pendiente(db, granja=None)` filtra por granja; o BI mostra a pré-ordem `pendiente` guardada e só calcula uma quando não há; o resultado do "Verificar ahora" fica em memória no painel (o histórico é a tabela `alerta`) | O BI e o relógio oferecem a mesma pré-ordem; regra D5 é de domínio, não do painel |
| 29/11 | §9 | Login por cookie (`POST /silos/login`, HttpOnly + SameSite=Strict) no lugar de `?token=`; POSTs só por cookie + mesmo Origin; access log do werkzeug desligado, `no-referrer`, aba Logs mascara o token | Revisão de segurança: o token ia nas URLs → journald → aba Logs pública no Wi-Fi |
| 29/11 | §8 | `preorden_marcar(db, id, estado, pedido_id=None, granja=None)` só muda pré-ordem `pendiente` (e da granja, quando vem); o agente passa a granja do pedido validado | `PreordenId` vem do estado público do `/agent`: não se confia no cliente |
| 29/11 | P3 (§7) | A reserva `alerta(dia, granja)` vem antes de caducar/criar pré-ordens | Corrida coletor × painel: um recordatorio nunca aponta para pré-ordem que o outro processo acabou de caducar |
| 29/11 | P3 (§7) | Timeout sem confirmação de `list_reminders` mantém a reserva (`reminder_id` NULL); só apaga se a lista confirma que não está | Preferir nenhum duplicado a um reenvio no mesmo dia |
| 29/11 | §9 | Painel mostra "en camino" + motivo como `verificar` (`prevision.en_transito`, I9 num só lugar); erros do Brain/journalctl aparecem genéricos, detalhe só no log | Painel e job divergiam; `repr(error)` na página vazava detalhes |
| 29/11 | — | Merge de #21 (fix/pente-fino-regressoes) e #23 (fix/pp-split-rem-dup) sobre esta branch, depois `main`: `pedidos_reloj` = filtro `delete_conversation = 1` de #21 + dedupe por `pedido_id` + `entregas` (cai o teste `"cread" in reply`); `_validate_response` = `misma`/`sin_enmienda` + carry de `Creados` de #21 + carry de `PreordenId` e oferta de pré-ordem; fixtures de `turns` ganham `delete_conversation` | Ordem combinada: #21 → #23 → previsão |
| 29/11 | §9 | Um só mecanismo de auth do painel: `HACKEPS_DASH_TOKEN` (some o `DASH_TOKEN`); gate `before_request` de #21 para o painel todo (cookie `dash_token` ou Bearer), mas `?token=` deixa de autenticar: sem auth → 401 com o formulário de login; `POST /silos/login` é o login geral; escritas falham fechadas sem a variável; aba Granjas não quebra com `tmax` NULL | Mudança deliberada combinada com o dono de #21: o token na URL ia para o journald e a aba Logs. Deploy: abrir `?token=` uma vez agora mostra o login |
| 29/11 | §8 | Pedido doble: tras crear un pedido propio, el agente marca `aceptada` la pre-orden pendiente de esa granja aunque no haya `PreordenId` (`preorden_marcar` con granja); `preorden_pendiente` nunca devuelve la de una granja con `en_transito` | QA: la pre-orden seguía pendiente y se ofrecía otra vez en la conversación siguiente |
| 29/11 | §5–7 | Capacidad 0: `ultimos_puntos` excluye silos de capacidad 0; granja sin capacidad → "sin datos"/"sin capacidad" (sin `ZeroDivisionError` en `preorden_motivo`); `estoque_hoy` topa cada silo en su capacidad; `verificar` y `granjero._prevision` aíslan cada granja en su `try` | QA: una granja con todos los silos a 0 tumbaba `verificar` y el BI |
| 29/11 | §8 | "espera" en la oferta de pre-orden no la descarta: sigue pendiente y se vuelve a preguntar; solo "no"/"no gracias" la descartan | QA: "espera" perdía la pre-orden |
| 29/11 | §7–8 | Días: un único `pp_rules.dias_txt` = `max(1, floor(dias))` con singular/plural, en el recordatorio y en el agente | QA: 1,8 días eran "1 día" en el reloj y "2 días" en el agente |
| 29/11 | §8–9 | Menores: si el usuario nombra una granja, se ofrece SU pre-orden (`preorden_pendiente(granja=…)`); `alerta` del BI falsa con `en_transito`; `requests.ConnectionError` tras enviar = timeout (se mira `list_reminders` antes de borrar la reserva) | QA |
| 29/11 | §9 | BI: `cabe`/`puede_pedir` restan los kg de pedidos del reloj aún no entregados y cuentan solo silos del pienso actual (engorde: todos; madres: los del programa); `insights.granjas` lee `turns` una vez y agrupa por granja | Revisión, ítem 5 |
| 29/11 | §7–8 | Confirmar a pré-ordem pela alarme com os botões: texto do recordatorio traz o resumo e "BOOT confirma, PWR rechaza." (≤ 120); `POST /watch/preorden` no `serve.py` (token `HACKEPS_WATCH_TOKEN`, fail closed, idempotente, linha em `turns`, LED ORDER); firmware: 2× BOOT em 10 s confirma, PWR rechaça, token em `preorden_secret.h` (gitignored); I3 ganha `watch_network.cpp`, `watch_runtime.cpp`, `watch_audio.cpp` (decisão do dono do desafio, BLUEPRINT §6) | Pedido do time: confirmar na própria alarme, sem abrir o agente por voz; a regra do desafio (confirmar depois do resumo) fica com os dois BOOT |
| 29/11 | §7–9 | Botão "Enviar alerta de prueba" (`POST /silos/prueba`, `prevision.disparar_prueba`): deixa a granja com ~1 dia de pienso, apaga a `alerta` de hoje e roda `verificar(solo_granja, forzar_ventana=True)`; **override de demo de I7 e da janela 08–21**, I9 segue valendo; `ultimos_puntos` desempata `ts` igual por `rowid` (o último gravado vence); `prevision.resumen(lineas)` sai de `_texto` para o painel | Pedido do time: disparar a alerta de pré-ordem na demo sem esperar o dia seguinte nem a janela |

## 13. Riscos

| Risco | Mitigação |
|---|---|
| Nível inicial errado → alerta falso ou ausente | É do painel e fica no histórico; o BI mostra "estimado" e a data do último ponto |
| Spam de recordatorios no relógio | UNIQUE(dia, granja) (I7); testado |
| Pré-ordem vira pedido sem querer | I6: só `PP_CONFIRM` + "sí" claro cria; testado com ruído e frases vagas |
| Brain lento/fora durante o job | Job dentro da janela de silêncio, try/except próprio, re-tenta no ciclo seguinte |
| Recordatorio toca mas o granjeiro abre o agente errado | Texto diz "Abre «Pedido de pienso»"; o Recordatorios não muda |
| Rateio por capacidade ≠ realidade por silo | Aceito para a demo (D1); documentado como estimativa |
