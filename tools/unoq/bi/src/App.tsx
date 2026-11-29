import { useEffect, useMemo, useState } from 'react'
import { Area, AreaChart, Bar, BarChart, CartesianGrid, LabelList, ReferenceLine, XAxis, YAxis } from 'recharts'

import { Badge } from '@/components/ui/badge'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import {
  type ChartConfig,
  ChartContainer,
  ChartLegend,
  ChartLegendContent,
  ChartTooltip,
  ChartTooltipContent,
} from '@/components/ui/chart'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'
import type { BI, Granja } from '@/types'

const kg = (v: number | null | undefined) => (v == null ? '-' : Math.round(v).toLocaleString('es-ES'))
const ton = (v: number) => `${(v / 1000).toLocaleString('es-ES', { maximumFractionDigits: 0 })} t`
const t = (v: number) => (v / 1000).toLocaleString('es-ES', { maximumFractionDigits: 1 })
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

const saludo = () => {
  const h = new Date().getHours()
  return h < 13 ? 'Buenos días' : h < 21 ? 'Buenas tardes' : 'Buenas noches'
}
const lista = (xs: string[]) => (xs.length < 2 ? xs.join('') : `${xs.slice(0, -1).join(', ')} y ${xs[xs.length - 1]}`)

function Resumen({ granjas, data }: { granjas: Granja[]; data: BI }) {
  // El día contado en frases: qué se puede pedir, qué cierra antes, si hace calor y qué revisar.
  const pedibles = granjas.filter((g) => g.puede_pedir)
  const proxima = granjas.filter((g) => g.dias_etapa && (g.pendiente ?? 0) > 0).sort((a, b) => a.dias_etapa! - b.dias_etapa!)[0]
  const locs = new Set(granjas.map((g) => g.localidad))
  const calor = data.clima.filter((d) => locs.has(d.localidad) && d.tmax >= data.calor_c).sort((a, b) => b.tmax - a.tmax)[0]
  const revisar = granjas.filter((g) => g.avisos.length)
  const sinPienso = granjas.filter((g) => g.prevision.alerta).sort((a, b) => a.prevision.dias_hasta_vacio! - b.prevision.dias_hasta_vacio!)
  const frases = [
    ...sinPienso.map(
      (g) =>
        `${g.nombre} se queda sin pienso ${vacio(data.hoy, g.prevision.dias_hasta_vacio!)}; ${g.prevision.preorden ? 'hay un pedido preparado' : 'conviene pedir ya'}.`,
    ),
    pedibles.length
      ? `Hoy puedes pedir pienso en ${pedibles.length === 1 ? 'una granja' : `${pedibles.length} granjas`}: ${lista(pedibles.map((g) => g.nombre))}.`
      : 'Hoy ninguna granja de engorde admite un pedido completo.',
    proxima &&
      `La primera en cerrar etapa será ${proxima.nombre}: le faltan ${kg(proxima.pendiente)} kg de ${proxima.pienso}, más o menos hasta el ${fecha(proxima.fecha_etapa!)}.`,
    calor
      ? `Ojo con el calor: ${cap(calor.localidad)} llegará a ${Math.round(calor.tmax)} °C ${dia(calor.fecha, data.hoy).toLowerCase()}; los animales comerán menos.`
      : 'No se espera calor en los próximos días.',
    revisar.length > 0 &&
      `${revisar.length === 1 ? 'Una granja necesita' : `${revisar.length} granjas necesitan`} un vistazo: ${lista(revisar.map((g) => `${g.nombre} (${g.avisos.join(', ').toLowerCase()})`))}.`,
  ].filter(Boolean)
  return (
    <p className="mt-6 max-w-4xl font-heading text-2xl font-light leading-snug md:text-[1.75rem]">{frases.join(' ')}</p>
  )
}

type Tipo = 'TODAS' | 'ENGORDE' | 'MADRES'

// "Previsto" es la referencia (neutro); "consumido" es el dato (color).
const consumoConfig = {
  prevista: { label: 'Previsto', color: 'var(--chart-2)' },
  real: { label: 'Consumido', color: 'var(--chart-1)' },
} satisfies ChartConfig

export default function App() {
  const [data, setData] = useState<BI | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [tipo, setTipo] = useState<Tipo>('TODAS')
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

  const granjas = useMemo(
    () => (data?.granjas ?? []).filter((g) => g.vigente && (tipo === 'TODAS' || g.tipo === tipo)),
    [data, tipo],
  )

  if (error) return <Estado texto={`No se pudieron cargar los datos (${error}). Recarga la página.`} />
  if (!data) return <Estado texto="Cargando datos de las granjas…" />

  const engorde = granjas.filter((g) => g.tipo === 'ENGORDE')
  const actual = data.granjas.find((g) => g.granja === sel)

  return (
    <main className="mx-auto max-w-[1440px] px-4 pb-16 pt-6 md:px-8">
      <header className="flex flex-wrap items-end justify-between gap-4 border-b pb-6">
        <div>
          <p className="text-muted-foreground">
            {saludo()} · {new Date(data.hoy + 'T12:00').toLocaleDateString('es-ES', { weekday: 'long', day: 'numeric', month: 'long' })}
          </p>
          <h1 className="mt-1 text-4xl leading-tight md:text-5xl">Así van tus granjas</h1>
        </div>
        <Tabs value={tipo} onValueChange={(v) => setTipo(v as Tipo)}>
          <TabsList>
            <TabsTrigger value="TODAS">Todas</TabsTrigger>
            <TabsTrigger value="ENGORDE">Engorde</TabsTrigger>
            <TabsTrigger value="MADRES">Madres</TabsTrigger>
          </TabsList>
        </Tabs>
      </header>

      <Resumen granjas={granjas} data={data} />
      <Indicadores granjas={granjas} data={data} />

      {engorde.length > 0 && (
        <>
          <section className="mt-8 grid gap-6 lg:grid-cols-12">
            <Calendario className="lg:col-span-8" granjas={engorde} hoy={data.hoy} />
            <PedirAhora className="lg:col-span-4" granjas={engorde} min={data.min_pedido} />
          </section>
          <section className="mt-6 grid gap-6 lg:grid-cols-12">
            <ConsumoPorGranja className="lg:col-span-7" granjas={engorde} />
            <Eficiencia className="lg:col-span-5" granjas={engorde} />
          </section>
        </>
      )}

      <section className="mt-10">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <h2 className="text-3xl">{actual?.nombre ?? 'Granja'}</h2>
            {actual && (
              <p className="text-muted-foreground">
                {actual.tipo === 'MADRES' ? 'Madres' : 'Engorde'} · {cap(actual.localidad)}
                {actual.lotes.length > 0 &&
                  ` · lote ${actual.lotes.join(', ')}, ${kg(actual.animales)} ${actual.tipo === 'MADRES' ? 'madres' : 'animales'}, ${actual.dias_lote} días`}
              </p>
            )}
          </div>
          <Select value={sel} onValueChange={setSel}>
            <SelectTrigger className="w-64" aria-label="Elegir granja">
              <SelectValue placeholder="Elige una granja" />
            </SelectTrigger>
            <SelectContent>
              {data.granjas.map((g) => (
                <SelectItem key={g.granja} value={g.granja}>
                  {g.granja} · {g.nombre}
                  {g.vigente ? '' : ' (no vigente)'}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
        <div className="mt-4 grid gap-6 lg:grid-cols-12">
          <PiensoSilos className="lg:col-span-12" hoy={data.hoy} granja={actual} />
          <Programa className="lg:col-span-8" data={data} granja={actual} />
          <Silos className="lg:col-span-4" data={data} granja={actual} />
        </div>
      </section>

      <section className="mt-10 grid gap-6 lg:grid-cols-12">
        <Calor className="lg:col-span-7" data={data} granjas={granjas} />
        <PedidosReloj className="lg:col-span-5" data={data} />
      </section>

      <Plan granjas={granjas} />

      <footer className="mt-10 text-sm text-muted-foreground">
        {data.actualizado ? `Datos de Brain del ${data.actualizado}. ` : 'Aún no hay datos de Brain. '}
        Los días hasta cerrar la etapa son una estimación con el consumo medio desde la entrada del lote (Brain no da
        histórico). Clima: Open-Meteo. Pedido mínimo {kg(data.min_pedido)} kg; más de {kg(data.max_pedido)} kg se reparte en
        varios pedidos.
      </footer>
    </main>
  )
}

function Estado({ texto }: { texto: string }) {
  return <main className="mx-auto max-w-[1440px] px-8 py-16 text-lg text-muted-foreground">{texto}</main>
}

function Indicadores({ granjas, data }: { granjas: Granja[]; data: BI }) {
  const ids = new Set(granjas.map((g) => g.granja))
  const avisos = granjas.filter((g) => g.avisos.length).length
  const items = [
    { v: kg(granjas.reduce((s, g) => s + g.animales, 0)), l: 'animales en las granjas' },
    { v: `${t(granjas.reduce((s, g) => s + g.real, 0))} t`, l: 'pienso consumido (engorde)' },
    { v: `${t(granjas.reduce((s, g) => s + (g.pendiente ?? 0), 0))} t`, l: 'faltan para acabar las etapas de ahora' },
    { v: String(granjas.filter((g) => g.puede_pedir).length), l: 'granjas donde cabe un pedido hoy' },
    { v: `${t(data.pedidos.filter((p) => ids.has(p.granja)).reduce((s, p) => s + p.kilos, 0))} t`, l: 'pedidos hablando al reloj' },
    { v: String(avisos), l: 'granjas para revisar', alerta: avisos > 0 },
  ]
  return (
    <dl className="mt-6 grid grid-cols-2 gap-y-2 border-b pb-2 md:grid-cols-3 xl:grid-cols-6">
      {items.map((i) => (
        <div key={i.l} className="py-3 pr-4">
          <dd className={`text-3xl font-semibold leading-none ${i.alerta ? 'text-oxide' : ''}`}>{i.v}</dd>
          <dt className="mt-1 text-sm text-muted-foreground">{i.l}</dt>
        </div>
      ))}
    </dl>
  )
}

function Calendario({ granjas, hoy, className }: { granjas: Granja[]; hoy: string; className?: string }) {
  const filas = granjas
    .filter((g) => g.dias_etapa != null && (g.pendiente ?? 0) > 0)
    .sort((a, b) => (a.dias_etapa ?? 0) - (b.dias_etapa ?? 0))
    .map((g) => ({ nombre: g.nombre, dias: g.dias_etapa, etiqueta: `${g.pienso} · ${fecha(g.fecha_etapa!)}` }))
  const sinEstimacion = granjas.filter((g) => g.dias_etapa == null && g.pendiente)
  const config = { dias: { label: 'Días hasta cerrar la etapa', color: 'var(--chart-1)' } } satisfies ChartConfig
  return (
    <Card className={className}>
      <CardHeader>
        <CardTitle className="text-2xl">Cuándo se acaba cada etapa</CardTitle>
        <CardDescription>Días hasta consumir lo previsto de la etapa actual, al ritmo medio del lote. Hoy es {fecha(hoy)}.</CardDescription>
      </CardHeader>
      <CardContent>
        {filas.length === 0 ? (
          <p className="text-muted-foreground">Ninguna granja de engorde con estimación.</p>
        ) : (
          <ChartContainer config={config} className="aspect-auto" style={{ height: 44 * filas.length + 40 }}>
            <BarChart data={filas} layout="vertical" margin={{ left: 8, right: 130 }}>
              <CartesianGrid horizontal={false} />
              <XAxis type="number" dataKey="dias" tickLine={false} axisLine={false} unit=" d" />
              <YAxis type="category" dataKey="nombre" tickLine={false} axisLine={false} width={110} />
              <ChartTooltip cursor={false} content={<ChartTooltipContent hideIndicator />} />
              <Bar isAnimationActive={false} dataKey="dias" fill="var(--color-dias)" radius={4} barSize={18}>
                <LabelList dataKey="etiqueta" position="right" className="fill-foreground" fontSize={13} />
              </Bar>
            </BarChart>
          </ChartContainer>
        )}
        {sinEstimacion.length > 0 && (
          <p className="mt-2 text-sm text-muted-foreground">
            Sin estimación (varios lotes activos): {sinEstimacion.map((g) => g.nombre).join(', ')}.
          </p>
        )}
      </CardContent>
    </Card>
  )
}

function PedirAhora({ granjas, min, className }: { granjas: Granja[]; min: number; className?: string }) {
  const orden = granjas.filter((g) => g.etapa).sort((a, b) => Number(b.puede_pedir) - Number(a.puede_pedir))
  return (
    <Card className={className}>
      <CardHeader>
        <CardTitle className="text-2xl">Qué se puede pedir hoy</CardTitle>
        <CardDescription>Pienso de la etapa actual: del mínimo por pedido a lo que admiten la etapa y los silos.</CardDescription>
      </CardHeader>
      <CardContent>
        <ul className="divide-y">
          {orden.map((g) => (
            <li key={g.granja} className="py-3">
              <div className="flex items-baseline justify-between gap-3">
                <span className="font-semibold">{g.nombre}</span>
                <span className="text-sm text-muted-foreground">
                  Etapa {g.etapa} · {g.pienso}
                </span>
              </div>
              {g.puede_pedir ? (
                <p className="font-semibold text-field">
                  De {kg(min)} a {kg(g.cabe)} kg
                </p>
              ) : g.pendiente ? (
                <p className="text-muted-foreground">
                  La etapa ya no admite {kg(min)} kg{g.siguiente ? `: pasa a ${g.siguiente}` : ''}
                </p>
              ) : (
                <p className="text-muted-foreground">Etapa completa{g.siguiente ? `: siguiente ${g.siguiente}` : ''}</p>
              )}
            </li>
          ))}
        </ul>
      </CardContent>
    </Card>
  )
}

function ConsumoPorGranja({ granjas, className }: { granjas: Granja[]; className?: string }) {
  const filas = granjas.filter((g) => g.prevista).map((g) => ({ nombre: g.nombre, real: g.real, prevista: g.prevista }))
  return (
    <Card className={className}>
      <CardHeader>
        <CardTitle className="text-2xl">Consumido frente a previsto</CardTitle>
        <CardDescription>Todo el programa de engorde de cada granja.</CardDescription>
      </CardHeader>
      <CardContent>
        <ChartContainer config={consumoConfig} className="aspect-auto h-80">
          <BarChart data={filas} margin={{ top: 8 }}>
            <CartesianGrid vertical={false} />
            <XAxis dataKey="nombre" tickLine={false} axisLine={false} interval={0} fontSize={12} />
            <YAxis tickLine={false} axisLine={false} tickFormatter={ton} width={48} />
            <ChartTooltip content={<ChartTooltipContent />} />
            <ChartLegend content={<ChartLegendContent />} />
            <Bar isAnimationActive={false} dataKey="prevista" fill="var(--color-prevista)" radius={[4, 4, 0, 0]} />
            <Bar isAnimationActive={false} dataKey="real" fill="var(--color-real)" radius={[4, 4, 0, 0]} />
          </BarChart>
        </ChartContainer>
      </CardContent>
    </Card>
  )
}

function Eficiencia({ granjas, className }: { granjas: Granja[]; className?: string }) {
  const filas = granjas
    .filter((g) => g.kg_animal)
    .sort((a, b) => (b.kg_animal ?? 0) - (a.kg_animal ?? 0))
    .map((g) => {
      const v = Math.round((g.kg_animal ?? 0) * 10) / 10
      return { nombre: g.nombre, kg_animal: v, etiqueta: `${v.toLocaleString('es-ES')} kg` }
    })
  const config = { kg_animal: { label: 'kg por animal', color: 'var(--chart-1)' } } satisfies ChartConfig
  return (
    <Card className={className}>
      <CardHeader>
        <CardTitle className="text-2xl">Pienso por animal</CardTitle>
        <CardDescription>kg consumidos por cada animal del lote activo, entre granjas de engorde.</CardDescription>
      </CardHeader>
      <CardContent>
        <ChartContainer config={config} className="aspect-auto" style={{ height: Math.max(44 * filas.length + 30, 160) }}>
          <BarChart data={filas} layout="vertical" margin={{ left: 8, right: 64 }}>
            <XAxis type="number" hide />
            <YAxis type="category" dataKey="nombre" tickLine={false} axisLine={false} width={110} />
            <ChartTooltip cursor={false} content={<ChartTooltipContent hideIndicator />} />
            <Bar isAnimationActive={false} dataKey="kg_animal" fill="var(--color-kg_animal)" radius={4} barSize={18}>
              <LabelList dataKey="etiqueta" position="right" className="fill-foreground" fontSize={13} />
            </Bar>
          </BarChart>
        </ChartContainer>
      </CardContent>
    </Card>
  )
}

function Programa({ data, granja, className }: { data: BI; granja?: Granja; className?: string }) {
  const filas = data.programa
    .filter((e) => e.granja === granja?.granja)
    .map((e) => ({ ...e, nombre: `E${e.etapa} ${e.pienso}` }))
  return (
    <Card className={className}>
      <CardHeader>
        <CardTitle className="text-2xl">Programa de pienso por etapa</CardTitle>
        <CardDescription>Consumido frente a previsto. La tabla da el rango permitido de cada etapa.</CardDescription>
      </CardHeader>
      <CardContent>
        {!filas.length ? (
          <p className="text-muted-foreground">
            {granja?.tipo === 'MADRES' ? 'Granja de madres: cada silo lleva su pienso y Brain no da consumo.' : 'Sin programa en Brain.'}
          </p>
        ) : (
          <>
            <ChartContainer config={consumoConfig} className="aspect-auto h-64">
              <BarChart data={filas} margin={{ top: 8 }}>
                <CartesianGrid vertical={false} />
                <XAxis dataKey="nombre" tickLine={false} axisLine={false} />
                <YAxis tickLine={false} axisLine={false} tickFormatter={ton} width={48} />
                <ChartTooltip content={<ChartTooltipContent />} />
                <ChartLegend content={<ChartLegendContent />} />
                <Bar isAnimationActive={false} dataKey="prevista" fill="var(--color-prevista)" radius={[4, 4, 0, 0]} />
                <Bar isAnimationActive={false} dataKey="real" fill="var(--color-real)" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ChartContainer>
            <Table className="mt-4">
              <TableHeader>
                <TableRow>
                  <TableHead>Etapa</TableHead>
                  <TableHead>Pienso</TableHead>
                  <TableHead className="text-right">Consumido</TableHead>
                  <TableHead className="text-right">Previsto</TableHead>
                  <TableHead className="text-right">Permitido</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {filas.map((e) => (
                  <TableRow key={e.etapa}>
                    <TableCell>
                      {e.etapa}
                      {granja?.etapa === e.etapa && <Badge className="ml-2 bg-field text-background">ahora</Badge>}
                    </TableCell>
                    <TableCell>
                      {e.pienso} <span className="text-muted-foreground">{e.descripcion}</span>
                    </TableCell>
                    <TableCell className="text-right">{kg(e.real)} kg</TableCell>
                    <TableCell className="text-right">{kg(e.prevista)} kg</TableCell>
                    <TableCell className="text-right text-muted-foreground">
                      {kg(e.min)}–{kg(e.max)} kg
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </>
        )}
      </CardContent>
    </Card>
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

function Silos({ data, granja, className }: { data: BI; granja?: Granja; className?: string }) {
  const filas = data.silos
    .filter((s) => s.granja === granja?.granja)
    .map((s) => ({
      nombre: `Silo ${s.silo}`,
      capacidad: s.capacidad,
      etiqueta: `${kg(s.capacidad)} kg${s.piensos.length ? ` · ${s.piensos.join(' o ')}` : ''}`,
    }))
  const config = { capacidad: { label: 'Capacidad (kg)', color: 'var(--chart-4)' } } satisfies ChartConfig
  return (
    <Card className={className}>
      <CardHeader>
        <CardTitle className="text-2xl">Silos</CardTitle>
        <CardDescription>
          Capacidad total {kg(granja?.capacidad_silos)} kg
          {granja?.cabe != null && ` · la etapa actual admite ${kg(granja.cabe)} kg más`}
        </CardDescription>
      </CardHeader>
      <CardContent>
        {filas.length === 0 ? (
          <p className="text-muted-foreground">Sin silos en Brain.</p>
        ) : (
          <ChartContainer config={config} className="aspect-auto" style={{ height: Math.max(40 * filas.length + 30, 140) }}>
            <BarChart data={filas} layout="vertical" margin={{ left: 4, right: 150 }}>
              <XAxis type="number" hide />
              <YAxis type="category" dataKey="nombre" tickLine={false} axisLine={false} width={56} />
              <ChartTooltip cursor={false} content={<ChartTooltipContent hideIndicator />} />
              <Bar isAnimationActive={false} dataKey="capacidad" fill="var(--color-capacidad)" radius={4} barSize={16}>
                <LabelList dataKey="etiqueta" position="right" className="fill-foreground" fontSize={12} />
              </Bar>
            </BarChart>
          </ChartContainer>
        )}
      </CardContent>
    </Card>
  )
}

function Calor({ data, granjas, className }: { data: BI; granjas: Granja[]; className?: string }) {
  const dias = [...new Set(data.clima.map((d) => d.fecha))].sort()
  const tope = Math.max(...data.clima.map((d) => d.tmax), data.calor_c)
  // Secuencial de un solo tono (paja): más intenso con más calor. Desde el umbral, óxido y el aviso escrito.
  const tono = (v: number) =>
    v >= data.calor_c
      ? 'color-mix(in oklab, var(--oxide) 35%, transparent)'
      : `color-mix(in oklab, var(--straw) ${Math.round((Math.max(v, 0) / tope) * 40)}%, transparent)`
  return (
    <Card className={className}>
      <CardHeader>
        <CardTitle className="text-2xl">Temperatura máxima por granja</CardTitle>
        <CardDescription>
          Próximos {dias.length} días. Con {data.calor_c} °C o más los animales comen menos: ajusta el pedido.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Granja</TableHead>
              {dias.map((d) => (
                <TableHead key={d} className="text-center">
                  {dia(d, data.hoy)}
                </TableHead>
              ))}
            </TableRow>
          </TableHeader>
          <TableBody>
            {granjas.map((g) => (
              <TableRow key={g.granja}>
                <TableCell>
                  {g.nombre} <span className="text-muted-foreground">{cap(g.localidad)}</span>
                </TableCell>
                {dias.map((d) => {
                  const v = data.clima.find((c) => c.localidad === g.localidad && c.fecha === d)
                  return (
                    <TableCell key={d} className="text-center font-semibold" style={v ? { background: tono(v.tmax) } : undefined}>
                      {v ? `${Math.round(v.tmax)}°${v.tmax >= data.calor_c ? ' ⚠' : ''}` : '-'}
                    </TableCell>
                  )
                })}
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </CardContent>
    </Card>
  )
}

function PedidosReloj({ data, className }: { data: BI; className?: string }) {
  const nombre = Object.fromEntries(data.granjas.map((g) => [g.granja, g.nombre]))
  const totales: Record<string, number> = {}
  for (const p of data.pedidos) totales[p.granja] = (totales[p.granja] ?? 0) + p.kilos
  const porGranja = Object.entries(totales).map(([g, kilos]) => ({ nombre: nombre[g] ?? g, kilos, etiqueta: `${kg(kilos)} kg` }))
  const config = { kilos: { label: 'kg pedidos', color: 'var(--chart-1)' } } satisfies ChartConfig
  return (
    <Card className={className}>
      <CardHeader>
        <CardTitle className="text-2xl">Pedidos desde el reloj</CardTitle>
        <CardDescription>
          {data.pedidos.length} pedidos, {kg(data.pedidos.reduce((s, p) => s + p.kilos, 0))} kg en total.
        </CardDescription>
      </CardHeader>
      <CardContent>
        {data.pedidos.length === 0 ? (
          <p className="text-muted-foreground">Ninguno todavía. Se hacen hablando al reloj.</p>
        ) : (
          <>
            <ChartContainer config={config} className="aspect-auto" style={{ height: 40 * porGranja.length + 30 }}>
              <BarChart data={porGranja} layout="vertical" margin={{ left: 4, right: 80 }}>
                <XAxis type="number" hide />
                <YAxis type="category" dataKey="nombre" tickLine={false} axisLine={false} width={110} />
                <ChartTooltip cursor={false} content={<ChartTooltipContent hideIndicator />} />
                <Bar isAnimationActive={false} dataKey="kilos" fill="var(--color-kilos)" radius={4} barSize={16}>
                  <LabelList dataKey="etiqueta" position="right" className="fill-foreground" fontSize={12} />
                </Bar>
              </BarChart>
            </ChartContainer>
            <Table className="mt-2">
              <TableBody>
                {data.pedidos.slice(0, 6).map((p) => (
                  <TableRow key={p.ids}>
                    <TableCell>Pedido {p.ids}</TableCell>
                    <TableCell>{nombre[p.granja] ?? p.granja}</TableCell>
                    <TableCell>{p.piensos.join(' + ')}</TableCell>
                    <TableCell className="text-right">{kg(p.kilos)} kg</TableCell>
                    <TableCell className="text-right text-muted-foreground">
                      {p.fecha.slice(8, 10)}/{p.fecha.slice(5, 7)} {p.fecha.slice(11)}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </>
        )}
      </CardContent>
    </Card>
  )
}

function Plan({ granjas }: { granjas: Granja[] }) {
  return (
    <section className="mt-10">
      <h2 className="text-3xl">Todas las granjas, de un vistazo</h2>
      <p className="mb-3 text-muted-foreground">Lote, etapa, lo que falta, lo que se puede pedir, silos, calor y avisos, juntos.</p>
      <div className="overflow-x-auto rounded-md border bg-card">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Granja</TableHead>
              <TableHead className="text-right">Animales</TableHead>
              <TableHead>Etapa</TableHead>
              <TableHead className="text-right">Faltan</TableHead>
              <TableHead className="text-right">Pedible hoy</TableHead>
              <TableHead>Cierra etapa</TableHead>
              <TableHead className="text-right">kg/día</TableHead>
              <TableHead className="text-right">Silos</TableHead>
              <TableHead className="text-right">Máx. °C</TableHead>
              <TableHead>Avisos</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {granjas.map((g) => (
              <TableRow key={g.granja}>
                <TableCell>
                  <span className="font-semibold">{g.nombre}</span>{' '}
                  <span className="text-muted-foreground">
                    {g.granja} · {g.tipo === 'MADRES' ? 'madres' : 'engorde'}
                  </span>
                </TableCell>
                <TableCell className="text-right">{g.animales ? kg(g.animales) : '-'}</TableCell>
                <TableCell>{g.etapa ? `${g.etapa} · ${g.pienso}` : '-'}</TableCell>
                <TableCell className="text-right">{g.pendiente ? `${kg(g.pendiente)} kg` : g.etapa ? 'completa' : '-'}</TableCell>
                <TableCell className="text-right">{g.puede_pedir ? `${kg(g.cabe)} kg` : '-'}</TableCell>
                <TableCell>{g.fecha_etapa ? `${fecha(g.fecha_etapa)} (~${g.dias_etapa} d)` : '-'}</TableCell>
                <TableCell className="text-right">{g.kg_dia ? kg(g.kg_dia) : '-'}</TableCell>
                <TableCell className="text-right">
                  {g.silos} · {kg(g.capacidad_silos)} kg
                </TableCell>
                <TableCell className="text-right">{g.tmax != null ? `${Math.round(g.tmax)}°` : '-'}</TableCell>
                <TableCell>
                  {g.avisos.map((a) => (
                    <Badge key={a} variant="destructive" className="mr-1">
                      ⚠ {a}
                    </Badge>
                  ))}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
    </section>
  )
}
