// Contrato de /granja/api/bi (tools/unoq/granjero.py: bi()).
export type Granja = {
  granja: string
  nombre: string
  tipo: 'ENGORDE' | 'MADRES' | string
  localidad: string
  vigente: boolean
  lotes: string[]
  animales: number
  dias_lote: number | null
  real: number
  prevista: number
  kg_animal: number | null
  kg_dia: number | null
  etapa: number | null
  pienso: string | null
  pendiente: number | null
  siguiente: string | null
  dias_etapa: number | null
  fecha_etapa: string | null
  cabe: number | null
  puede_pedir: boolean
  capacidad_silos: number
  silos: number
  tmax: number | null
  pedidos_kg: number
  pedidos: number
  avisos: string[]
  prevision: Prevision
}

// Pienso en los silos (SDD_PREVISION §9). motivo: null con previsión, "sin datos" o "no elegible: …" sin ella.
export type Prevision = {
  kg_dia: number | null
  estoque: number | null
  dias_hasta_vacio: number | null
  plazo: number | null
  alerta: boolean | null
  serie_14d: { fecha: string; kg: number }[] | null
  preorden: { kilos: number; pienso: string } | null
  motivo: string | null
}

export type Etapa = {
  granja: string
  etapa: number
  pienso: string
  descripcion: string
  prevista: number
  real: number
  min: number
  max: number
}

export type Silo = { granja: string; silo: string; capacidad: number; piensos: string[] }
export type Dia = { localidad: string; fecha: string; tmax: number; tmin: number }
export type Pedido = { ts: number; fecha: string; granja: string; ids: string; kilos: number; piensos: string[] }

export type BI = {
  actualizado: string | null
  hoy: string
  calor_c: number
  min_pedido: number
  max_pedido: number
  granjas: Granja[]
  programa: Etapa[]
  silos: Silo[]
  clima: Dia[]
  pedidos: Pedido[]
}
