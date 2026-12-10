// Excel 编辑页（2026-10-26 网页版第 2 期）服务端交回来的几种形状。字段名与 web/server/routers/excel.py、
// web/server/excel_work.py 里的一致。

export interface ExcelMeta {
  title: string
  names: Record<string, string>
  /** 几句结果与「样子」（{n} / {rows} / {cols} / {name} / {sheet} / {cell} 是空位，浏览器填） */
  said: Record<string, string>
  image_row_min_px: number
  accept: string
}

export interface CellStyle {
  bg?: string
  fg?: string
  bold?: boolean
  italic?: boolean
  size?: number
  align?: string
  wrap?: boolean
}

export interface ExcelImage {
  row: number
  col: number
  ref: string
}

export interface ExcelGrid {
  sheet: string
  n_rows: number
  n_cols: number
  columns: string[]
  rows: string[][]
  styles: [number, number, CellStyle][]
  merges: [number, number, number, number][]
  col_widths: [number, number][]
  row_heights: [number, number][]
  formulas: [number, number, string][]
  images: ExcelImage[]
  image_cells: [number, number][]
  image_count: number
  focus: { row: number; col: number } | null
}

export interface ExcelBook {
  ok: boolean
  said: string
  sid?: string
  file_id?: number
  name?: string
  base_sha?: string
  sheets?: string[]
  sheet?: string
  editable?: boolean
  convertible?: boolean
  lossy?: string[]
  lossy_body?: string
  grid?: ExcelGrid | null
  reopened?: boolean
}

export interface ExcelSaved {
  ok: boolean
  said: string
  sid?: string
  base_sha?: string
  saved?: number
  reload?: boolean
  conflict?: boolean
  lossy?: string[]
}
