/** The cells of a paste from a spreadsheet, which puts a cell that has line breaks in quotation marks. Blank rows are left out. */
export function cells(text: string): string[][] {
  const rows: string[][] = [[]]
  const lines = text.replace(/\r\n?/g, '\n') + '\n'
  for (const [, quoted, plain, end] of lines.matchAll(/(?:"([^"]*(?:""[^"]*)*)"|([^\t\n]*))([\t\n])/g)) {
    rows.at(-1)!.push((quoted?.replaceAll('""', '"') ?? plain!).trim())
    if (end === '\n') rows.push([])
  }
  return rows.filter(row => row.some(Boolean))
}

export interface Pasted { rows: [string, string][]; problem?: string }

/** Rows of two columns, with the first thing to correct if there is one. */
export function pairs(text: string, most: number): Pasted {
  const found = cells(text)
  const rows = found.map(([first = '', second = '']): [string, string] => [first, second])
  if (!rows.length || rows.length > most) return { rows, problem: `Paste between 1 and ${most} rows.` }
  const wrong = found.findIndex(([first, second, ...rest]) => !first || !second || rest.some(Boolean))
  return { rows, problem: wrong === -1 ? undefined : `Check row ${wrong + 1}. Each row needs two columns and no more.` }
}
