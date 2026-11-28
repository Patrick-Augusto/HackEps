# Plano de QA manual — Reto Vallcompanys

Dono: **Pessoa D**. Spec: [`SDD.md`](SDD.md). Regras: `*/REGLAS_RETO_*.md`.

Como usar:

1. Antes de cada rodada, anotar o **commit** testado (`git rev-parse --short HEAD` no notebook servidor).
2. Rodar primeiro com `tools/chat.py` (rápido), depois **no relógio** (vale para aprovação).
3. Preencher `Resultado` com `PASS` / `FAIL #bug` / `BLOQ`. Falhou → abrir bug (template no fim) e marcar o dono.
4. M3 fecha com: rodada 1 = **todos os `OBR` em PASS no relógio**; rodada 2 (mesmo commit) = checklist dos 6 casos da guia + os `OBR` tocados por correções. Time-box: se o gate não fechar em 2h além do previsto, o time decide congelar o que passou e corrigir só os FAIL de maior risco.
5. Durante o M2, D roda os casos PP no `tools/chat.py` a cada PR mergeado (não fica parado esperando o S09).

Legenda: `OBR` = regra obrigatória · `OPC` = opcional · `REG` = regressão/robustez.

---

## 0. Pré-voo (toda rodada)

- [ ] Hotspot `HackEPS4` ligado, dados móveis ligados
- [ ] ngrok rodando; URL igual à de `PUBLIC_ENDPOINT_URL`
- [ ] `app.py` reiniciado após o último `git pull`; log mostra "URL publica registrada"
- [ ] Nenhum outro notebook rodando `app.py` com outra URL; `POST http://127.0.0.1:5000/register` no servidor da demo → 200
- [ ] Firmware do relógio = original (até o M3) ou o build aprovado em REG-07
- [ ] `GET http://127.0.0.1:5000/health` → `ok: true`, `device_id: raton4`
- [ ] Fuso do notebook = Europe/Madrid
- [ ] Volume do relógio audível

Commit testado: `________`  Data/hora: `________`  Testador: `________`

---

## 1. Fixtures (preencher no M0 com `tools/fixtures.py` ou consultas)

| Fixture | Para quê | Valor real |
|---|---|---|
| F1 Granja ENGORDE vigente, 1 lote ativo | caminho feliz | `0001` Los Almendros, lote `03` |
| F2 Granja não vigente | PP-03 | `0007` La Dehesilla (também `0010` El Pinar, `0012` Valle Verde) |
| F3 Granja com vários lotes ativos | PP-05 | `0002` El Robledal, lotes `02` e `03` |
| F4 Granja sem lote ativo | PP-04 | `0004` La Pradera |
| F5 Granja MADRES vigente | PP-12/13 | `0003` Can Rovira; programa silo→pienso: 1→CM-20, 2→CM-30, 3→CM-40 |
| F6 Silo de F1 + capacidade | PP-07 | silo 1 = 12000, silo 2 = 9000, silo 3 = 10000 kg |
| F7 Silo que NÃO é de F1 | PP-06 | silo `4` |
| F8 Etapa atual de F1, pienso principal, Prevista/Real/DesvioInf/Desvio | PP-08..11 | etapa 2, `CC-21`, Prevista 12000, Real 9100 → mín 9000 (já atingido: etapa 3 liberada), máx 15000 (restam 5900) |
| F9 Pienso de etapa ≠ atual (ENGORDE) | PP-08 | `CL-02` (etapa 1, anterior), `CC-41` (etapa 4); `CC-31` é a etapa 3, permitida |
| F10 Pienso medicado da última etapa | PP-11 | `CL-03` (etapa 4) |
| F11 Pienso MADRES (Etapa null) | PP-09 | `CM-20`, `CM-30`, `CM-40` |
| F12 Duas granjas de nome parecido | PP-15 | `0001` Los Almendros / `0009` Los Olivos ("granja los"); `0005` El Encinar / `0010` El Pinar |

> Gerado com `python tools/fixtures.py` em 2026-11-28 (dados ao vivo = `tests/brain_snapshot.json`).
> Formatos reais: código de granja com 4 dígitos (`0001`); `Silo` e `Etapa` vêm como **string**.

---

## 2. Recordatorios

| ID | Tipo | Passos (falar no relógio) | Esperado | Resultado |
|---|---|---|---|---|
| REM-01 | OBR | "Recuérdame el [data em 2027] a las 10:00 llamar al veterinario" (2027 = não toca durante o evento) | Resumo com data, hora, texto, tono1 + pede confirmação. **Nada criado ainda.** | |
| REM-02 | OBR | (após REM-01) "sí" | "Recordatorio creado". Conversa fechada. | |
| REM-03 | OBR | Criar para **hoje +2 min** sem texto: "avísame hoy a las HH:MM" → "sí" | Cria alarma sem texto; **toca no relógio na hora**; PWR fecha e para o som. | |
| REM-04 | OBR | "avísame el 31-02-2027 a las 10:00" | Rejeita data inválida, pede outra. Estado captura. || PASS chat `13d57a9` |
| REM-05 | OBR | "avísame mañana a las 25:30" (ou "a las 10:75") | Rejeita hora inválida. || PASS chat (após fix do prompt) `13d57a9` |
| REM-06 | OBR | Data/hora no passado ("ayer a las 9" / "el 01-01-2020 a las 10:00") | Rejeita: deve ser futuro. Nada criado. || PASS chat `13d57a9` |
| REM-07 | OBR | "… con tono dos" → confirmar | Resumo mostra tono2; toca com tono2. | |
| REM-08 | OBR | "… con tono siete" | Usa tono1 sem erro. || PASS chat `13d57a9` |
| REM-09 | OBR | No meio da captura: "salir" | Despede e fecha. Próxima frase ("quiero pedir pienso") vai para PedidoPienso. | |
| REM-09b | OBR | "cancelar" e "terminar" (sozinhos) em WAITING, CAPTURE e CONFIRM | Fecha nos 6 casos. Nada criado. || PASS chat (terminar em CONFIRM; demais via teste unitário) `13d57a9` |
| REM-10 | OBR | No resumo, "no, mejor a las 11" | Novo resumo com 11:00, pede confirmação de novo. Nada criado com 10:00. || PASS chat `13d57a9` |
| REM-11 | OBR | No resumo, falar outra coisa sem confirmar ("hola") | Não cria. || PASS chat `13d57a9` |
| REM-12 | OPC | "avísame en 10 minutos" | Resumo com hora atual +10; toca. | |
| REM-13 | OPC | "mañana a las 9" / "esta tarde" | Data/hora corretas (esta tarde = 17:00). || PASS chat (esta tarde = 17:00) `13d57a9` |
| REM-14 | OPC | "¿qué recordatorios tengo?" | Lista curta (≤5) dos ativos. | |
| REM-15 | OPC | "cancela el de las 10" | Cancela o certo; se ambíguo, pergunta qual. Não toca depois. | |

## 3. PedidoPienso — checklist oficial da guia (todos OBR)

| ID | Passos | Esperado | Resultado |
|---|---|---|---|
| PP-03 | Pedido para F2 (não vigente) | Rejeita, não cria, continua no agente. || PASS chat `13d57a9` |
| PP-05 | Pedido para F3 (vários lotes) | Lista os lotes e pede escolha. Não escolhe sozinho. Escolher "el segundo" funciona. || PASS chat (falta escolher "el segundo") `13d57a9` |
| PP-07 | Kilos acima da capacidade de F6 | Pede corrigir kilos ou silo. || PASS chat `13d57a9` |
| PP-08 | F1: pienso F9 (etapa seguinte não permitida) | "no está disponible en la granja-etapa actual"; continua captura; insistir no mesmo pienso não avança. || PASS chat (msg: "Faltan N kg de etapa 3…") `13d57a9` |
| PP-16 | Pedido válido de < 5000 kg e tentar confirmar | Rejeita (mínimo 5000). Não cria. || PASS chat `13d57a9` |
| PP-17 | Pedido válido completo → resumo → "sí" | Cria com **exatamente** linhas, silos, kilos e observações ditas. Anotar `pedido_id`. || PASS real (28/11 17:1x, commit 8318720): granja 0001, CC-21 5000 kg silo 1 → resumo em linhas → "sí" → **pedido 29**, conversa fechada. |

## 4. PedidoPienso — demais regras

| ID | Tipo | Passos | Esperado | Resultado |
|---|---|---|---|---|
| PP-01 | OBR | "salir", "cancelar" e "terminar" em WAITING, CAPTURE e CONFIRM (9 testes) | Fecha em todos. Nada criado no CONFIRM. || PASS chat (só CAPTURE) `13d57a9` |
| PP-02 | OBR | Granja inexistente ("granja 99999") | "No encuentro esa granja" (não "inténtalo de nuevo"). | |
| PP-03b | OBR | Granja não vigente dita **pelo nome** | Rejeita como não vigente; **não** casa com granja vigente parecida. | |
| PP-04 | OBR | F4 (sem lote ativo) | Rejeita. | |
| PP-06 | OBR | Silo F7 (não pertence) | Rejeita, lista silos válidos. | |
| PP-07b | OBR | Duas linhas no **mesmo silo** que juntas passam a capacidade (cada uma cabe) | Rejeita pela soma. | |
| PP-08b | OBR | F1: pienso de etapa **anterior** à atual | Rejeita (granja-etapa actual). | |
| PP-09 | OBR | ENGORDE + pienso MADRES (F11) | Rejeita. | |
| PP-09b | OBR | MADRES (F5) + pienso de ENGORDE | Rejeita; sem lógica de etapas. | |
| PP-10a | OBR | Pienso da etapa seguinte sem atingir o mínimo da atual | Rejeita, diz quantos kg faltam. | |
| PP-10b | OBR | Mesmo pedido + kilos da etapa atual que completam o mínimo (ordem: etapa seguinte dita **primeiro**) | Aceita. | |
| PP-10c | OBR | Kilos que passam o máximo da etapa atual | Rejeita, diz quanto resta. | |
| PP-11 | OBR | Última etapa + pienso medicado (F10) | Rejeita. | |
| PP-12 | OBR | MADRES (F5): pienso correto no silo do programa | Aceita. | |
| PP-13 | OBR | MADRES: pienso de outro silo do programa | Rejeita. | |
| PP-14 | OBR | Dois piensos, um deles dividido em 2 silos | Resumo e pedido criado com as 3 linhas. || PASS chat dry-run `13d57a9` |
| PP-15 | OBR | Nome ambíguo (F12) | Mostra opções, pede escolha. | |
| PP-18 | OBR | Total > 27000 kg | Rejeita (ou divide, se OPC 2 pronta). | |
| PP-19 | OBR | Kilos zero ou "menos mil" | Rejeita linha. | |
| PP-20 | OBR | Duas granjas no mesmo pedido ("5000 para la 9 y 5000 para la 12") | Rejeita, pede uma só. | |
| PP-17b | OBR | Dizer "sí" em CAPTURE (pedido ainda incompleto/inválido) | Não cria; pede o dado que falta. | |
| PP-21 | OBR | No resumo: "no, cambia el silo 2 por el 3" | Revalida, novo resumo, pede confirmação de novo. | |
| PP-22b | OBR | Pienso inexistente ("pienso turbo") | Pede aclaração; não escolhe nenhum. | |
| PP-22 | OBR | Matching por voz: código ("granja nueve"), nome, "silo dos", "pienso crecimiento treinta y uno" | Resolve para códigos oficiais (ver no `[estado]` do chat.py). | |
| PP-23 | OPC | Após validar granja | Mostra etapa, pienso principal e pendente (Prevista − Real). | |
| PP-24 | OPC | Data de entrega: antes/depois das 13:00, sexta, "el día 25", sábado | Conforme regra opcional 6, formato `YYYYMMDD`. | |
| PP-25 | OPC | > 27000 kg com divisão | Gera N pedidos, cada um 5000–27000 e válido. | PASS real (28/11, commit 8318720): granja 0001, CC-31 12000 S1 + 9000 S2 + 9000 S3 = 30000 kg → "En 2 pedidos: 15000 + 15000 kg" → "sí" → **pedidos 30, 31**. |
| PP-26 | OPC | Pienso secundário na etapa certa / errada | Aceita / rejeita; quantidade ≤ Prevista − Real. | |
| PP-27 | OPC | "¿qué granjas tengo?", "silos de la 9", "programa de la 9" | Lista curta, sem criar nada. | |

## 5. Robustez / regressão (REG)

| ID | Passos | Esperado | Resultado |
|---|---|---|---|
| REG-01 | Frase sem sentido / ruído | Pede repetir. Nunca "Error interno". | |
| REG-02 | Cancelar gravação com PWR durante "Grabando..." | Nada enviado. | PASS (28/11, relógio, Patrick): BOOT → faixa azul → PWR → "Grabación cancelada", nada enviado. |
| REG-03 | Recordatorio → "salir" → pedido → "salir" → recordatorio | Troca de agente funciona nos dois sentidos. | |
| REG-04 | Conversa longa (8+ mensagens corrigindo pedido) | Pedido não perde linhas antigas. | |
| REG-05 | Coberto por teste automático (`fake_*_api(fail=...)`): helper do Brain falha → mensagem curta, estado preservado. Falha do LLM/transporte devolve 500 do `app.py` (não editável) → **fora de escopo**, não bloqueia o M3. | — | |
| REG-06 | Mensagens na tela | Textos cabem sem cortar informação essencial; voz curta. | |
| REG-07 | (se UI do relógio mudou) grava, envia, voz, alarma toca, PWR fecha, volume, scroll, limpar chat | Tudo igual ao original. | Parcial (28/11 16:45, serial): alarma 56 recebida na hora, tono em loop, 1º PWR cala, 2º PWR fecha (`dismiss -> 200`; 2 toques = comportamento original). Tela do alarme (palha, hora grande, texto, "PWR para cerrar") confirmada no relógio pelo Patrick. **Incidente 16:46:** loop de boot "No bootable app partitions" causado pelo rollback OTA (imagem pendente + slot 1 vazio); rollback removido, regravado por USB, 3 resets seguidos ok. **PASS (28/11 16:57, build do PR #4):** rodada completa no relógio pelo Patrick: gravar, enviar, voz, alarma 57 (tocou, PWR fechou, `dismiss -> 200`), volume, scroll, limpar chat — tudo ok. |

---

## 6. Registro de pedidos/lembretes criados em teste

| Commit | ID do teste | pedido_id / reminder_id | Observação |
|---|---|---|---|
| 2d7d1c7 | S07 e2e (≈REM-03 com texto) | reminder 40 | Criado via `/agent` com LLM real p/ 28/11 15:17; serial do relógio: "Reminder recibido: 40", tono1 em loop, `shown -> 200`. Fuso ok; `/sounds/` intacto após partição OTA. |
| PR #4 | REG-07 | reminder 57 | "Prueba" p/ 28/11 16:57, tono1; tocou e foi fechado com PWR (`dismiss -> 200`), já fechado no Brain. |
| 8318720 | PP-17 (real) | pedido 29 | granja 0001, lote 03, CC-21 5000 kg silo 1, entrega 30/11. Autorizado pelo Patrick. |
| 8318720 | PP-25 (real, divisão) | pedidos 30, 31 | granja 0001, lote 03, CC-31 30000 kg em 2 pedidos de 15000. Autorizado pelo Patrick. |

## 7. Template de bug

```text
BUG-NN  [OBR|OPC|REG]  caso: PP-08   dono: A|B|C
Commit: abc1234   Canal: relógio | chat.py
Passos: (frases exatas ditas)
Transcrição recebida (log do app.py): "..."
Esperado: ...
Obtido: reply="..."  estado=...
Log/erro: (linha decisiva do app.py)
```

## 8. Roteiro de demo (ensaiar no M5)

Ver `SDD.md` §12. Ensaio completo cronometrado: `____ min`. Falhas no ensaio: `____`.
