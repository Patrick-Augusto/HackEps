import { type ReactNode, useEffect, useMemo, useState } from 'react'
import { Area, AreaChart, CartesianGrid, ReferenceLine, XAxis, YAxis } from 'recharts'

import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { type ChartConfig, ChartContainer, ChartTooltip, ChartTooltipContent } from '@/components/ui/chart'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'
import type { BI, Granja } from '@/types'

const kg = (v: number | null | undefined) => (v == null ? '-' : Math.round(v).toLocaleString('es-ES', { useGrouping: 'always' } as Intl.NumberFormatOptions))
const dec = (v: number) => v.toLocaleString('es-ES', { minimumFractionDigits: 1, maximumFractionDigits: 1 })
const fecha = (iso: string) => new Date(iso + 'T12:00').toLocaleDateString('es-ES', { day: 'numeric', month: 'short' })
const dia = (iso: string, hoy: string) =>
  iso === hoy ? 'Hoy' : new Date(iso + 'T12:00').toLocaleDateString('es-ES', { weekday: 'short', day: 'numeric' })
const cap = (s: string) => s.charAt(0) + s.slice(1).toLowerCase()
const masDias = (iso: string, n: number) => {
  const d = new Date(iso + 'T12:00')
  d.setDate(d.getDate() + n)
  return d.toISOString().slice(0, 10)
}
const semana = (iso: string) => new Date(iso + 'T12:00').toLocaleDateString('es-ES', { weekday: 'long' })
// Día en que se vacían los silos, contado como lo diría el granjero: "hoy", "mañana", "el martes".
const vacio = (hoy: string, dias: number) => {
  const n = Math.floor(dias)
  return n <= 0 ? 'hoy' : n === 1 ? 'mañana' : n < 7 ? `el ${semana(masDias(hoy, n))}` : `el ${fecha(masDias(hoy, n))}`
}
const lista = (xs: string[]) => (xs.length < 2 ? xs.join('') : `${xs.slice(0, -1).join(', ')} y ${xs[xs.length - 1]}`)
const suma = <T,>(xs: T[], f: (x: T) => number) => xs.reduce((s, x) => s + f(x), 0)

// Cuatro páginas, como el informe de Power BI: la URL guarda la página (#granja) para recargar y volver atrás.
const PAGINAS = [
  { id: 'general', label: 'Visión general' },
  { id: 'granja', label: 'Detalle de la granja' },
  { id: 'pedidos', label: 'Pedidos' },
  { id: 'clima', label: 'Clima y calor' },
] as const
type Pagina = (typeof PAGINAS)[number]['id']
const paginaDeUrl = (): Pagina => PAGINAS.find((p) => `#${p.id}` === location.hash)?.id ?? 'general'

type Tipo = 'TODAS' | 'ENGORDE' | 'MADRES'
type Tono = 'ok' | 'no' | 'neutro'
const TEXTO: Record<Tono, string> = { ok: 'text-field', no: 'text-oxide', neutro: 'text-muted-foreground' }

export default function App() {
  const [data, setData] = useState<BI | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [pagina, setPagina] = useState<Pagina>(paginaDeUrl)
  const [sel, setSel] = useState('')

  useEffect(() => {
    fetch('api/bi')
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(`HTTP ${r.status}`))))
      .then((d: BI) => {
        setData(d)
        setSel(d.granjas.find((g) => g.tipo === 'ENGORDE' && g.vigente && g.etapa)?.granja ?? d.granjas[0]?.granja ?? '')
      })
      .catch((e: Error) => setError(e.message))
  }, [])

  useEffect(() => {
    const cambio = () => setPagina(paginaDeUrl())
    window.addEventListener('hashchange', cambio)
    return () => window.removeEventListener('hashchange', cambio)
  }, [])

  if (error) return <Estado texto={`No se pudieron cargar los datos (${error}). Recarga la página.`} />
  if (!data) return <Estado texto="Cargando datos de las granjas…" />

  return (
    <div className="flex min-h-screen flex-col md:flex-row">
      <nav
        aria-label="Páginas"
        className="flex shrink-0 flex-col gap-1 border-b bg-secondary px-4 py-5 md:w-56 md:border-b-0 md:border-r md:py-7"
      >
        <div className="px-3 pb-3 md:pb-6">
          <p className="font-heading text-2xl leading-none">Pienso</p>
          <p className="mt-1 text-xs text-muted-foreground">Planificación de granjas</p>
        </div>
        <div className="flex gap-1 overflow-x-auto md:flex-col">
          {PAGINAS.map((p) => (
            <a
              key={p.id}
              href={`#${p.id}`}
              aria-current={pagina === p.id ? 'page' : undefined}
              className="flex min-h-11 shrink-0 items-center rounded-full border border-transparent px-4 text-sm whitespace-nowrap hover:text-field aria-[current=page]:border-border aria-[current=page]:bg-card aria-[current=page]:font-semibold"
            >
              {p.label}
            </a>
          ))}
        </div>
        <p className="mt-auto hidden px-3 pt-6 text-xs leading-relaxed text-muted-foreground md:block">
          Datos de Brain y del reloj
          <br />
          {data.actualizado ? `Actualizado ${data.actualizado}` : 'Aún sin datos de Brain'}
        </p>
      </nav>

      <main className="min-w-0 flex-1 px-4 pb-12 pt-6 md:px-8 md:pt-7">
        {pagina === 'general' && <General data={data} />}
        {pagina === 'granja' && <DetalleGranja data={data} sel={sel} setSel={setSel} />}
        {pagina === 'pedidos' && <Pedidos data={data} />}
        {pagina === 'clima' && <Clima data={data} />}
        <footer className="mt-10 max-w-4xl text-sm text-muted-foreground">
          Los días hasta cerrar la etapa son una estimación con el consumo medio desde la entrada del lote (Brain no da
          histórico). Clima: Open-Meteo. Pedido mínimo {kg(data.min_pedido)} kg; más de {kg(data.max_pedido)} kg se reparte en
          varios pedidos.
        </footer>
      </main>
    </div>
  )
}

function Estado({ texto }: { texto: string }) {
  return <main className="mx-auto max-w-[1440px] px-8 py-16 text-lg text-muted-foreground">{texto}</main>
}

function Cabecera({ titulo, texto, children }: { titulo: string; texto?: string; children?: ReactNode }) {
  return (
    <header className="flex flex-wrap items-end justify-between gap-4">
      <div className="max-w-3xl">
        <h1 className="text-3xl leading-tight">{titulo}</h1>
        {texto && <p className="mt-2 text-muted-foreground">{texto}</p>}
      </div>
      {children}
    </header>
  )
}

type Dato = { l: string; v: string; sub?: ReactNode; tono?: Tono }
function Indicadores({ items }: { items: Dato[] }) {
  return (
    <dl className="mt-5 grid grid-cols-2 gap-3 lg:grid-cols-(--n)" style={{ '--n': `repeat(${items.length}, minmax(0, 1fr))` } as object}>
      {items.map((i) => (
        <div key={i.l} className="flex flex-col rounded-[20px] border bg-card px-4 py-3">
          <dt className="text-sm text-muted-foreground">{i.l}</dt>
          <dd className={`text-2xl font-semibold ${i.tono ? TEXTO[i.tono] : ''}`}>{i.v}</dd>
          {i.sub && <dd className="text-xs text-muted-foreground">{i.sub}</dd>}
        </div>
      ))}
    </dl>
  )
}

function Panel({ titulo, nota, className, children }: { titulo: string; nota?: string; className?: string; children: ReactNode }) {
  return (
    <Card className={className}>
      <CardHeader>
        <CardTitle className="text-xl">{titulo}</CardTitle>
        {nota && <CardDescription>{nota}</CardDescription>}
      </CardHeader>
      <CardContent>{children}</CardContent>
    </Card>
  )
}

// Barra horizontal; `marca` es una línea de referencia (mínimo de pedido, umbral de calor) en %.
function Barra({ pct, color = 'bg-field', marca }: { pct: number; color?: string; marca?: number }) {
  return (
    <div className="relative h-3 rounded-full bg-muted">
      <div className={`h-3 rounded-full ${color}`} style={{ width: `${Math.min(100, pct > 0 ? Math.max(pct, 1) : 0)}%` }} />
      {marca != null && <div aria-hidden className="absolute -top-1 h-5 w-px bg-foreground" style={{ left: `${marca}%` }} />}
    </div>
  )
}

function Barras({ filas }: { filas: { label: string; v: number; txt: string }[] }) {
  const tope = Math.max(...filas.map((f) => f.v), 1)
  return (
    <ul className="space-y-2">
      {filas.map((f) => (
        <li key={f.label} className="grid grid-cols-[7rem_1fr_6rem] items-center gap-3 text-sm">
          <span className="truncate">{f.label}</span>
          <Barra pct={(f.v / tope) * 100} />
          <span className="text-right">{f.txt}</span>
        </li>
      ))}
    </ul>
  )
}

function Icono({ tono }: { tono: Tono }) {
  if (tono === 'neutro') return null
  return (
    <svg aria-hidden width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round">
      <path d={tono === 'ok' ? 'M5 12l5 5L20 7' : 'M6 6l12 12M18 6L6 18'} />
    </svg>
  )
}

function Aviso() {
  return (
    <svg aria-hidden width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" className="mt-0.5 shrink-0 text-oxide">
      <path d="M12 3l10 18H2z" />
      <path d="M12 10v5M12 18v.5" />
    </svg>
  )
}

// Qué puede hacer hoy cada granja con un pedido, en palabras. Una granja no vigente no pide aunque le quepa.
function estado(g: Granja): { txt: string; tono: Tono } {
  if (!g.vigente) return { txt: 'No vigente', tono: 'neutro' }
  if (g.tipo === 'ENGORDE' && !g.lotes.length) return { txt: 'Sin lote', tono: 'neutro' }
  if (g.puede_pedir) return { txt: 'Puede pedir', tono: 'ok' }
  if (g.cabe) return { txt: 'Bajo el mínimo', tono: 'no' }
  if (g.cabe === 0) return { txt: 'No cabe más', tono: 'no' }
  return { txt: 'Sin datos', tono: 'neutro' }
}

function General({ data }: { data: BI }) {
  const [tipo, setTipo] = useState<Tipo>('TODAS')
  const granjas = useMemo(() => data.granjas.filter((g) => tipo === 'TODAS' || g.tipo === tipo), [data, tipo])
  const vigentes = granjas.filter((g) => g.vigente)
  const pedibles = vigentes.filter((g) => estado(g).tono === 'ok')
  const engorde = granjas.filter((g) => g.tipo === 'ENGORDE')
  const ids = new Set(granjas.map((g) => g.granja))
  const pedidos = data.pedidos.filter((p) => ids.has(p.granja))
  const real = suma(engorde, (g) => g.real)
  const prevista = suma(engorde, (g) => g.prevista)

  const locs = new Set(vigentes.map((g) => g.localidad))
  const calor = data.clima.filter((d) => locs.has(d.localidad) && d.tmax >= data.calor_c).sort((a, b) => b.tmax - a.tmax)[0]
  const avisos = granjas.filter((g) => g.avisos.length)
  const sinPienso = vigentes.filter((g) => g.prevision.alerta).sort((a, b) => a.prevision.dias_hasta_vacio! - b.prevision.dias_hasta_vacio!)
  const cambios = vigentes.filter((g) => g.dias_etapa != null && g.siguiente).sort((a, b) => a.dias_etapa! - b.dias_etapa!)
  const texto = [
    ...sinPienso.map(
      (g) =>
        `${g.nombre} se queda sin pienso ${vacio(data.hoy, g.prevision.dias_hasta_vacio!)}; ${g.prevision.preorden ? 'hay un pedido preparado' : 'conviene pedir ya'}.`,
    ),
    avisos.length > 0 && `${avisos.length === 1 ? 'Una granja tiene' : `${avisos.length} granjas tienen`} avisos.`,
    cambios[0]?.dias_etapa === 0 && `${cambios[0].nombre} cambia hoy a ${cambios[0].siguiente}.`,
    calor
      ? `Ojo con el calor: ${cap(calor.localidad)} llegará a ${Math.round(calor.tmax)} °C ${dia(calor.fecha, data.hoy).toLowerCase()}; los animales comerán menos.`
      : `Ningún pueblo llega a ${data.calor_c} °C en los próximos días.`,
  ].filter(Boolean)

  const filas = [...granjas].sort((a, b) => Number(b.vigente) - Number(a.vigente) || (b.cabe ?? -1) - (a.cabe ?? -1))
  const topeCabe = Math.max(...filas.map((g) => g.cabe ?? 0), data.min_pedido)

  return (
    <>
      <Cabecera
        titulo={
          pedibles.length
            ? `Hoy ${pedibles.length === 1 ? 'puede' : 'pueden'} pedir ${pedibles.length} de las ${vigentes.length} granjas vigentes.`
            : 'Hoy no puede pedir ninguna granja.'
        }
        texto={texto.join(' ')}
      >
        <Tabs value={tipo} onValueChange={(v) => setTipo(v as Tipo)}>
          <TabsList>
            <TabsTrigger value="TODAS">Todas</TabsTrigger>
            <TabsTrigger value="ENGORDE">Engorde</TabsTrigger>
            <TabsTrigger value="MADRES">Madres</TabsTrigger>
          </TabsList>
        </Tabs>
      </Cabecera>

      <Indicadores
        items={[
          {
            l: 'Animales en granja',
            v: kg(suma(vigentes, (g) => g.animales)),
            sub: `en ${vigentes.filter((g) => g.lotes.length).length} granjas con lote`,
          },
          {
            l: 'Pueden pedir hoy',
            v: `${pedibles.length} ${pedibles.length === 1 ? 'granja' : 'granjas'}`,
            sub: `pedido mínimo ${kg(data.min_pedido)} kg, máximo ${kg(data.max_pedido)}`,
            tono: pedibles.length ? 'ok' : undefined,
          },
          {
            l: 'Pienso de engorde consumido',
            v: `${kg(real)} kg`,
            sub: prevista ? `${Math.round((real / prevista) * 100)} % de ${kg(prevista)} previstos` : undefined,
          },
          {
            l: 'Pedidos desde el reloj',
            v: String(pedidos.length),
            sub: `${kg(suma(pedidos, (p) => p.kilos))} kg en ${new Set(pedidos.map((p) => p.granja)).size} granjas`,
          },
        ]}
      />

      <div className="mt-4 grid grid-cols-1 gap-4 lg:grid-cols-12">
        <Panel className="lg:col-span-7" titulo="Lo que cabe hoy, por granja" nota={`kg · la línea marca el mínimo de ${kg(data.min_pedido)}`}>
          <div className="overflow-x-auto">
            <Table className="min-w-[34rem]">
              <TableHeader>
                <TableRow>
                  <TableHead>Granja</TableHead>
                  <TableHead>Tipo</TableHead>
                  <TableHead className="w-1/3">Cabe hoy</TableHead>
                  <TableHead className="text-right">kg</TableHead>
                  <TableHead>Estado</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {filas.map((g) => {
                  const e = estado(g)
                  return (
                    <TableRow key={g.granja}>
                      <TableCell className="font-medium">{g.nombre}</TableCell>
                      <TableCell className="text-muted-foreground">{g.tipo === 'MADRES' ? 'Madres' : 'Engorde'}</TableCell>
                      <TableCell>
                        <Barra
                          pct={((g.cabe ?? 0) / topeCabe) * 100}
                          color={e.tono === 'ok' ? 'bg-field' : 'bg-straw'}
                          marca={(data.min_pedido / topeCabe) * 100}
                        />
                      </TableCell>
                      <TableCell className="text-right">{g.cabe == null ? '—' : kg(g.cabe)}</TableCell>
                      <TableCell>
                        <span className={`flex items-center gap-1.5 ${TEXTO[e.tono]}`}>
                          <Icono tono={e.tono} />
                          {e.txt}
                        </span>
                      </TableCell>
                    </TableRow>
                  )
                })}
              </TableBody>
            </Table>
          </div>
        </Panel>

        <div className="flex flex-col gap-4 lg:col-span-5">
          <Panel titulo="Avisos">
            {avisos.length === 0 ? (
              <p className="text-muted-foreground">Ninguna granja tiene avisos.</p>
            ) : (
              <ul className="divide-y">
                {avisos.map((g) => (
                  <li key={g.granja} className="flex gap-2.5 py-2">
                    <Aviso />
                    <div>
                      <p className="font-semibold">
                        {g.nombre}, {cap(g.localidad)}
                      </p>
                      <p className="text-muted-foreground">{lista(g.avisos.map((a, i) => (i ? a.charAt(0).toLowerCase() + a.slice(1) : a)))}</p>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </Panel>
          <Panel titulo="Próximos cambios de pienso" nota="Al ritmo medio del lote.">
            {cambios.length === 0 ? (
              <p className="text-muted-foreground">Ninguna granja con estimación de cambio de etapa.</p>
            ) : (
              <ul className="divide-y">
                {cambios.map((g) => (
                  <li key={g.granja} className="grid grid-cols-[4.5rem_1fr_auto] items-baseline gap-3 py-2">
                    <span className={`font-semibold ${g.dias_etapa === 0 ? 'text-oxide' : ''}`}>
                      {g.dias_etapa === 0 || !g.fecha_etapa ? 'Hoy' : fecha(g.fecha_etapa)}
                    </span>
                    <span>{g.nombre}</span>
                    <span className="text-muted-foreground">
                      {g.pienso} → {g.siguiente}
                      {g.dias_etapa ? `, ${g.dias_etapa} días` : ''}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </Panel>
        </div>
      </div>
    </>
  )
}

// La etapa actual en dos frases: dónde va, cuánto comió frente a lo previsto y si cabe un pedido.
function frasesGranja(g: Granja, data: BI): [string, string] {
  const e = data.programa.find((p) => p.granja === g.granja && p.etapa === g.etapa)
  const cabe = g.puede_pedir
    ? `Hoy caben ${kg(g.cabe)} kg.`
    : g.cabe === 0
      ? 'Hoy no cabe más pienso de esta etapa.'
      : g.cabe != null
        ? `Hoy solo caben ${kg(g.cabe)} kg, menos que el pedido mínimo.`
        : ''
  if (g.tipo === 'MADRES') return [`${g.nombre} es una granja de madres: cada silo lleva su pienso.`, cabe]
  if (!e) return [`${g.nombre} no tiene una etapa en marcha.`, g.avisos.join('. ')]
  const titulo =
    g.pendiente === 0 && g.siguiente
      ? `${g.nombre} terminó el ${e.pienso} y pasa${g.dias_etapa === 0 ? ' hoy' : ''} al ${g.siguiente}.`
      : `${g.nombre} va por la etapa ${e.etapa}, con ${e.pienso}.`
  const dif = e.prevista ? Math.round((e.real / e.prevista - 1) * 100) : 0
  const comio = `Comió ${kg(e.real)} kg de ${e.pienso}, ${
    dif > 0 ? `un ${dif} % más que` : dif < 0 ? `un ${-dif} % menos que` : 'lo mismo que'
  } lo previsto (máximo ${kg(e.max)}).`
  return [titulo, `${comio} ${cabe}`]
}

function DetalleGranja({ data, sel, setSel }: { data: BI; sel: string; setSel: (v: string) => void }) {
  const g = data.granjas.find((x) => x.granja === sel)
  if (!g) return <p className="text-muted-foreground">Elige una granja.</p>
  const [titulo, texto] = frasesGranja(g, data)
  const clima = data.clima.filter((d) => d.localidad === g.localidad)
  const tmax = Math.max(...clima.map((d) => d.tmax))
  const e = estado(g)
  return (
    <>
      <Cabecera titulo={titulo} texto={texto}>
        <Select value={sel} onValueChange={setSel}>
          <SelectTrigger className="w-64" aria-label="Elegir granja">
            <SelectValue placeholder="Elige una granja" />
          </SelectTrigger>
          <SelectContent>
            {data.granjas.map((x) => (
              <SelectItem key={x.granja} value={x.granja}>
                {x.granja} · {x.nombre}
                {x.vigente ? '' : ' (no vigente)'}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </Cabecera>

      <Indicadores
        items={[
          { l: 'Lote', v: g.lotes.join(', ') || '—', sub: `${g.dias_lote != null ? `${g.dias_lote} días, ` : ''}${cap(g.localidad)}` },
          {
            l: g.tipo === 'MADRES' ? 'Madres' : 'Animales',
            v: kg(g.animales),
            sub: `${g.tipo === 'MADRES' ? 'madres' : 'engorde'}, ${g.vigente ? 'vigente' : 'no vigente'}`,
          },
          { l: 'Pienso por animal', v: g.kg_animal != null ? `${dec(g.kg_animal)} kg` : '—', sub: 'en todo el lote' },
          { l: 'Consumo al día', v: g.kg_dia != null ? `${kg(g.kg_dia)} kg` : '—', sub: 'toda la granja' },
          {
            l: 'Lo que cabe hoy',
            v: g.cabe != null ? `${kg(g.cabe)} kg` : '—',
            tono: e.tono === 'neutro' ? undefined : e.tono,
            sub: (
              <span className={`flex items-center gap-1 ${TEXTO[e.tono]}`}>
                <Icono tono={e.tono} />
                {e.tono === 'no' ? `No llega a ${kg(data.min_pedido)}` : e.txt}
              </span>
            ),
          },
        ]}
      />

      <div className="mt-4 grid grid-cols-1 gap-4 lg:grid-cols-12">
        <Etapas className="lg:col-span-8" data={data} granja={g} />
        <div className="flex flex-col gap-4 lg:col-span-4">
          <Silos data={data} granja={g} />
          {clima.length > 0 && (
            <Card>
              <CardContent className="flex items-center gap-3">
                <svg
                  aria-hidden
                  width="22"
                  height="22"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="2"
                  className={`shrink-0 ${tmax >= data.calor_c ? 'text-oxide' : 'text-field'}`}
                >
                  <path d="M14 14.8V4a2 2 0 1 0-4 0v10.8a4 4 0 1 0 4 0z" />
                </svg>
                <div>
                  <p className="font-semibold">{tmax >= data.calor_c ? 'Calor' : 'Sin calor'} en {cap(g.localidad)}</p>
                  <p className="text-muted-foreground">
                    Máxima de {dec(tmax)} °C en {clima.length} días; el aviso salta a {data.calor_c} °C.
                  </p>
                </div>
              </CardContent>
            </Card>
          )}
        </div>
        <PiensoSilos className="lg:col-span-12" hoy={data.hoy} granja={g} />
      </div>
    </>
  )
}

// Columnas por etapa: previsto (ocre) y consumido (oliva; arcilla si pasa un 10 % de lo previsto) sobre la franja permitida.
function Etapas({ data, granja, className }: { data: BI; granja: Granja; className?: string }) {
  const etapas = data.programa.filter((e) => e.granja === granja.granja)
  if (!etapas.length)
    return (
      <Panel className={className} titulo="Consumo por etapa">
        <p className="text-muted-foreground">
          {granja.tipo === 'MADRES' ? 'Granja de madres: cada silo lleva su pienso y Brain no da consumo.' : 'Sin programa en Brain.'}
        </p>
      </Panel>
    )
  const paso = 10000
  const tope = Math.max(paso, Math.ceil(Math.max(...etapas.flatMap((e) => [e.max, e.real])) / paso) * paso)
  const pct = (v: number) => `${(v / tope) * 100}%`
  const marcas = Array.from({ length: tope / paso + 1 }, (_, i) => tope - i * paso)
  return (
    <Panel className={className} titulo="Consumo por etapa: real frente a lo previsto">
      <div className="mb-4 flex flex-wrap gap-4 text-xs text-muted-foreground">
        <span className="flex items-center gap-1.5">
          <span className="size-2.5 rounded-sm bg-field" />
          Consumido
        </span>
        <span className="flex items-center gap-1.5">
          <span className="size-2.5 rounded-sm bg-straw" />
          Previsto
        </span>
        <span className="flex items-center gap-1.5">
          <span className="size-2.5 rounded-sm border border-dashed border-straw bg-straw/15" />
          Franja permitida
        </span>
      </div>
      <div className="flex gap-3">
        <div aria-hidden className="flex h-64 w-10 shrink-0 flex-col justify-between text-right text-xs text-muted-foreground">
          {marcas.map((m) => (
            <span key={m} className="-my-2">
              {m ? `${m / 1000} t` : '0'}
            </span>
          ))}
        </div>
        <ul className="grid flex-1 gap-4" style={{ gridTemplateColumns: `repeat(${etapas.length}, minmax(0, 1fr))` }}>
          {etapas.map((e) => {
            const pasa = e.real > e.prevista * 1.1
            return (
              <li
                key={e.etapa}
                aria-label={`Etapa ${e.etapa}, ${e.pienso}: consumido ${kg(e.real)} kg, previsto ${kg(e.prevista)} kg, permitido de ${kg(e.min)} a ${kg(e.max)} kg`}
              >
                <div className="relative h-64 border-b border-foreground" aria-hidden>
                  <div
                    className="absolute inset-x-[10%] rounded-[6px] border border-dashed border-straw bg-straw/15"
                    style={{ bottom: pct(e.min), height: pct(e.max - e.min) }}
                  />
                  <div className="absolute bottom-0 left-[22%] w-[26%] rounded-t-[4px] bg-straw" style={{ height: pct(e.prevista) }} />
                  <div
                    className={`absolute bottom-0 left-[52%] w-[26%] rounded-t-[4px] ${pasa ? 'bg-oxide' : 'bg-field'}`}
                    style={{ height: pct(e.real) }}
                  />
                  <span
                    className={`absolute left-1/2 -translate-x-1/2 text-xs font-semibold whitespace-nowrap ${pasa ? 'text-oxide' : ''}`}
                    style={{ bottom: `calc(${pct(Math.max(e.real, e.max))} + 4px)` }}
                  >
                    {e.real ? `${kg(e.real)} kg` : 'Aún nada'}
                  </span>
                </div>
                <p className="mt-2 text-sm font-semibold">
                  Etapa {e.etapa}, {e.pienso}
                </p>
                <p className="text-xs text-muted-foreground">
                  {e.descripcion}
                  {granja.etapa === e.etapa ? ' (actual)' : ''}
                </p>
              </li>
            )
          })}
        </ul>
      </div>
    </Panel>
  )
}

function Silos({ data, granja }: { data: BI; granja: Granja }) {
  const silos = data.silos.filter((s) => s.granja === granja.granja)
  const tope = Math.max(...silos.map((s) => s.capacidad), 1)
  return (
    <Panel titulo="Silos" nota={`${kg(granja.capacidad_silos)} kg en ${silos.length} silos`}>
      {silos.length === 0 ? (
        <p className="text-muted-foreground">Sin silos en Brain.</p>
      ) : (
        <>
          <ul className="space-y-2">
            {silos.map((s) => (
              <li key={s.silo} className="grid grid-cols-[3.5rem_1fr_auto] items-center gap-3 text-sm">
                <span className="text-muted-foreground">Silo {s.silo}</span>
                <Barra pct={(s.capacidad / tope) * 100} color="bg-chart-4" />
                <span className="text-right">
                  {kg(s.capacidad)}
                  {s.piensos.length > 0 && <span className="text-muted-foreground"> · {s.piensos.join(' o ')}</span>}
                </span>
              </li>
            ))}
          </ul>
          {!silos.some((s) => s.piensos.length) && (
            <p className="mt-3 text-xs text-muted-foreground">Brain no asigna pienso a los silos de esta granja.</p>
          )}
        </>
      )}
    </Panel>
  )
}

function Pedidos({ data }: { data: BI }) {
  const pedidos = data.pedidos
  if (!pedidos.length)
    return <Cabecera titulo="Todavía no hay pedidos desde el reloj." texto="Se hacen hablando al reloj y aparecen aquí en cuanto entra el primero." />

  const nombre = Object.fromEntries(data.granjas.map((g) => [g.granja, g.nombre]))
  const total = suma(pedidos, (p) => p.kilos)
  const agrupa = (clave: (p: BI['pedidos'][number]) => string, label = (k: string) => k) => {
    const m = new Map<string, number>()
    for (const p of pedidos) m.set(clave(p), (m.get(clave(p)) ?? 0) + p.kilos)
    return [...m].map(([k, v]) => ({ label: label(k), v, txt: `${kg(v)} kg` }))
  }
  const porGranja = agrupa((p) => p.granja, (k) => nombre[k] ?? k).sort((a, b) => b.v - a.v)
  const porPienso = agrupa((p) => p.piensos.join(' + ')).sort((a, b) => b.v - a.v)
  const porDia = agrupa((p) => p.fecha.slice(0, 10), (k) => dia(k, data.hoy)) // pedidos llegan del más nuevo al más viejo
  const hoy = pedidos.filter((p) => p.fecha.startsWith(data.hoy))
  const kilos = pedidos.map((p) => p.kilos)
  const casiTodos = porGranja.length > 1 && porGranja[0].v / total > 0.6 ? `, casi todos de ${porGranja[0].label}` : ''

  return (
    <>
      <Cabecera
        titulo={`${pedidos.length} ${pedidos.length === 1 ? 'pedido' : 'pedidos'} desde el reloj${casiTodos}.`}
        texto={`${kg(total)} kg en ${porDia.length} ${porDia.length === 1 ? 'día' : 'días'}. El pedido mínimo es de ${kg(data.min_pedido)} kg y el máximo de ${kg(data.max_pedido)}.`}
      />
      <Indicadores
        items={[
          { l: 'Pedidos', v: String(pedidos.length), sub: `${hoy.length} hoy` },
          { l: 'Kilos pedidos', v: `${kg(total)} kg`, sub: `${kg(suma(hoy, (p) => p.kilos))} hoy` },
          { l: 'Media por pedido', v: `${kg(total / pedidos.length)} kg`, sub: `entre ${kg(Math.min(...kilos))} y ${kg(Math.max(...kilos))}` },
          { l: 'Granjas que pidieron', v: `${porGranja.length} de ${data.granjas.length}`, sub: lista(porGranja.map((g) => g.label)) },
        ]}
      />
      <div className="mt-4 grid grid-cols-1 gap-4 lg:grid-cols-12">
        <div className="flex flex-col gap-4 lg:col-span-5">
          <Panel titulo="Kilos por granja">
            <Barras filas={porGranja} />
          </Panel>
          <Panel titulo="Kilos por pienso">
            <Barras filas={porPienso} />
          </Panel>
          <Panel titulo="Kilos por día">
            <Barras filas={porDia} />
          </Panel>
        </div>
        <Panel className="lg:col-span-7" titulo="Todos los pedidos">
          <div className="max-h-[32rem] overflow-auto">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Fecha</TableHead>
                  <TableHead>Granja</TableHead>
                  <TableHead>Nº</TableHead>
                  <TableHead>Pienso</TableHead>
                  <TableHead className="text-right">Kilos</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {pedidos.map((p) => (
                  <TableRow key={p.ids}>
                    <TableCell className="text-muted-foreground">
                      {p.fecha.slice(8, 10)}/{p.fecha.slice(5, 7)} {p.fecha.slice(11)}
                    </TableCell>
                    <TableCell>{nombre[p.granja] ?? p.granja}</TableCell>
                    <TableCell className="text-muted-foreground">{p.ids}</TableCell>
                    <TableCell>{p.piensos.join(' + ')}</TableCell>
                    <TableCell className="text-right">{kg(p.kilos)}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        </Panel>
      </div>
    </>
  )
}

function Clima({ data }: { data: BI }) {
  if (!data.clima.length)
    return <Cabecera titulo="Aún no hay previsión del tiempo." texto="Llega de Open-Meteo con la próxima recogida de datos." />
  const calor = data.calor_c
  const dias = [...new Set(data.clima.map((d) => d.fecha))].sort()
  const locs = [...new Set(data.granjas.map((g) => g.localidad))]
    .map((l) => ({ l, max: Math.max(...data.clima.filter((d) => d.localidad === l).map((d) => d.tmax)) }))
    .filter((x) => Number.isFinite(x.max))
    .sort((a, b) => b.max - a.max)
  const calientes = new Set(locs.filter((x) => x.max >= calor).map((x) => x.l))
  const conCalor = data.granjas.filter((g) => calientes.has(g.localidad))
  const alta = data.clima.reduce((a, b) => (b.tmax > a.tmax ? b : a))
  const baja = data.clima.reduce((a, b) => (b.tmin < a.tmin ? b : a))
  const tope = Math.max(calor + 5, alta.tmax)
  // Secuencial de un solo tono (paja): más intenso con más calor. Desde el umbral, óxido y el aviso escrito.
  const tono = (v: number) =>
    v >= calor
      ? 'color-mix(in oklab, var(--oxide) 35%, transparent)'
      : `color-mix(in oklab, var(--straw) ${Math.round((Math.max(v, 0) / tope) * 45)}%, transparent)`
  const ok: Tono = conCalor.length ? 'no' : 'ok'
  return (
    <>
      <Cabecera
        titulo={
          conCalor.length
            ? `Calor en ${conCalor.length} ${conCalor.length === 1 ? 'granja' : 'granjas'}: ${cap(alta.localidad)} llegará a ${dec(alta.tmax)} °C.`
            : `Sin riesgo de calor: la máxima más alta es ${dec(alta.tmax)} °C, en ${cap(alta.localidad)}.`
        }
        texto={
          conCalor.length
            ? `Con ${calor} °C o más los animales comen menos: ajusta el pedido de ${lista(conCalor.map((g) => g.nombre))}.`
            : `El aviso de calor salta a ${calor} °C. Ninguna localidad se acerca en los próximos ${dias.length} días; en el peor caso faltan ${dec(calor - alta.tmax)} °C.`
        }
      />
      <Indicadores
        items={[
          { l: 'Máxima más alta', v: `${dec(alta.tmax)} °C`, sub: `${cap(alta.localidad)}, ${dia(alta.fecha, data.hoy).toLowerCase()}` },
          { l: 'Mínima más baja', v: `${dec(baja.tmin)} °C`, sub: `${cap(baja.localidad)}, ${dia(baja.fecha, data.hoy).toLowerCase()}` },
          {
            l: 'Granjas con calor',
            v: `${conCalor.length} de ${data.granjas.length}`,
            tono: ok,
            sub: (
              <span className={`flex items-center gap-1 ${TEXTO[ok]}`}>
                <Icono tono={ok} />
                {conCalor.length ? `Llegan a ${calor} °C` : `Ninguna llega a ${calor} °C`}
              </span>
            ),
          },
          { l: 'Umbral de calor', v: `${calor} °C`, sub: 'el mismo que usa el agente' },
        ]}
      />
      <div className="mt-4 grid grid-cols-1 gap-4 lg:grid-cols-12">
        <Panel className="lg:col-span-5" titulo={`Máxima de los ${dias.length} días`} nota="°C · la línea es el umbral de calor">
          <ul className="space-y-2">
            {locs.map((x) => (
              <li key={x.l} className="grid grid-cols-[6rem_1fr_3rem] items-center gap-3 text-sm">
                <span className="truncate">{cap(x.l)}</span>
                <Barra pct={(x.max / tope) * 100} color={x.max >= calor ? 'bg-oxide' : 'bg-straw'} marca={(calor / tope) * 100} />
                <span className={`text-right ${x.max >= calor ? 'font-semibold text-oxide' : ''}`}>{dec(x.max)}</span>
              </li>
            ))}
          </ul>
        </Panel>
        <Panel className="lg:col-span-7" titulo="Mínima y máxima por día">
          <div className="overflow-x-auto">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Localidad</TableHead>
                  <TableHead>Granja</TableHead>
                  {dias.map((d) => (
                    <TableHead key={d} className="text-center">
                      {dia(d, data.hoy)}
                    </TableHead>
                  ))}
                </TableRow>
              </TableHeader>
              <TableBody>
                {data.granjas.map((g) => (
                  <TableRow key={g.granja}>
                    <TableCell>{cap(g.localidad)}</TableCell>
                    <TableCell className="text-muted-foreground">{g.nombre}</TableCell>
                    {dias.map((d) => {
                      const v = data.clima.find((c) => c.localidad === g.localidad && c.fecha === d)
                      return (
                        <TableCell key={d} className="text-center whitespace-nowrap" style={v ? { background: tono(v.tmax) } : undefined}>
                          {v ? `${dec(v.tmin)} – ${dec(v.tmax)}${v.tmax >= calor ? ' ⚠' : ''}` : '-'}
                        </TableCell>
                      )
                    })}
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        </Panel>
      </div>
    </>
  )
}

function PiensoSilos({ granja, hoy, className }: { granja?: Granja; hoy: string; className?: string }) {
  const p = granja?.prevision
  const serie = p?.serie_14d
  const aviso = p?.kg_dia != null && p.plazo != null ? Math.round(p.kg_dia * (p.plazo + 1)) : null
  const llega = p?.plazo != null ? masDias(hoy, p.plazo) : null
  const config = { kg: { label: 'Pienso en los silos (kg)', color: 'var(--chart-1)' } } satisfies ChartConfig
  return (
    <Card className={className}>
      <CardHeader>
        <CardTitle className="text-2xl">Pienso en los silos, próximos 14 días</CardTitle>
        {p && serie && (
          <CardDescription>
            Quedan unos {kg(p.estoque)} kg: al ritmo de {kg(p.kg_dia)} kg al día se acaban {vacio(hoy, p.dias_hasta_vacio!)}. Un
            pedido hecho hoy llegaría {p.plazo === 1 ? 'mañana' : `el ${semana(llega!)}`}.
          </CardDescription>
        )}
      </CardHeader>
      <CardContent>
        {!p || !serie ? (
          <p className="text-muted-foreground">
            {p?.motivo?.startsWith('no elegible')
              ? `Esta granja no entra en la previsión: ${p.motivo.replace(/^no elegible:\s*/, '')}.`
              : 'Aún no hay nivel de silos: lo indica el equipo en el panel.'}
          </p>
        ) : (
          <>
            {p.alerta && (
              <p className="mb-4 font-semibold text-oxide">
                ⚠ Se quedará sin pienso antes de que llegue otro pedido.{' '}
                {p.preorden
                  ? `Hay un pedido preparado: ${kg(p.preorden.kilos)} kg de ${p.preorden.pienso}. Abre «Pedido de pienso» en el reloj y di sí.`
                  : 'Pide pienso hoy desde el reloj.'}
              </p>
            )}
            <ChartContainer config={config} className="aspect-auto h-64">
              <AreaChart data={serie} margin={{ top: 32, right: 12, left: 0 }}>
                <CartesianGrid vertical={false} />
                <XAxis dataKey="fecha" tickLine={false} axisLine={false} tickFormatter={(v: string) => dia(v, hoy)} minTickGap={16} />
                <YAxis tickLine={false} axisLine={false} tickFormatter={(v: number) => kg(v)} width={56} />
                <ChartTooltip
                  content={<ChartTooltipContent labelFormatter={(_, items) => dia(String(items[0]?.payload?.fecha ?? ''), hoy)} />}
                />
                <Area
                  isAnimationActive={false}
                  dataKey="kg"
                  type="linear"
                  stroke="var(--color-kg)"
                  strokeWidth={2}
                  fill="var(--color-kg)"
                  fillOpacity={0.18}
                />
                {aviso != null && (
                  <ReferenceLine
                    y={aviso}
                    ifOverflow="extendDomain"
                    stroke="var(--oxide)"
                    strokeDasharray="4 4"
                    label={{ value: `Aviso: ${kg(aviso)} kg`, position: 'insideBottomRight', fill: 'var(--foreground)', fontSize: 12 }}
                  />
                )}
                {llega && (
                  <ReferenceLine
                    x={llega}
                    stroke="var(--muted-foreground)"
                    strokeDasharray="2 3"
                    label={{ value: 'Llegaría el pedido', position: 'top', offset: 14, fill: 'var(--muted-foreground)', fontSize: 12 }}
                  />
                )}
              </AreaChart>
            </ChartContainer>
            <p className="mt-2 text-sm text-muted-foreground">
              Estimado con el último nivel que indicó el equipo, lo que llega de los pedidos del reloj y el consumo medio del lote.
            </p>
          </>
        )}
      </CardContent>
    </Card>
  )
}
