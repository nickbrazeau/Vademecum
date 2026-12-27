import { expect, it } from 'vitest'
import { cells, pairs } from '../src/lib/paste'

it('reads the cells of a spreadsheet, with quoted cells that hold line breaks, tabs and quotation marks', () => {
  expect(cells('Masking\t"Hide the treatment.\r\n\r\nSay ""blind""\tor not."\r\nBias\tAny slant\r\n')).toEqual([
    ['Masking', 'Hide the treatment.\n\nSay "blind"\tor not.'], ['Bias', 'Any slant']])
  expect(cells('Bias\t"Selection" bias, a 5" gap\n"Chance"\t""')).toEqual([['Bias', '"Selection" bias, a 5" gap'], ['Chance', '']])
  expect(cells('\n\t\n Bias \tText\t\n\n')).toEqual([['Bias', 'Text', '']])
  expect(cells('')).toEqual([])
})

it('names the first row that is not a pair and keeps every row for the list', () => {
  expect(pairs('One\tText\n\nTwo\tText\t\n', 2)).toEqual({ rows: [['One', 'Text'], ['Two', 'Text']], problem: undefined })
  for (const row of ['Two', '\tText', 'Two\tText\tMore']) {
    expect(pairs('One\tText\n' + row, 2).problem).toBe('Check row 2. Each row needs two columns and no more.')
  }
  expect(pairs('One\tText\nTwo', 2).rows).toEqual([['One', 'Text'], ['Two', '']])
  for (const text of ['', ' \n', 'One\tText\n'.repeat(3)]) expect(pairs(text, 2).problem).toBe('Paste between 1 and 2 rows.')
})
