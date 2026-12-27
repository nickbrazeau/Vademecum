import { render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ArXive } from '../src/pages/ArXive'

afterEach(() => vi.unstubAllGlobals())

describe('ArXive', () => {
  it('lists reviewed topics that have no open gap', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () =>
        new Response(
          JSON.stringify({
            entries: [{ id: 'ency_1', topic: 'sepsis', title: 'Sepsis', specialty_id: 'critical-care', reviewed_at: '2026-12-20T12:00:00Z', review_count: 2 }]
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        )
      )
    )
    render(<ArXive />)
    expect(await screen.findByRole('heading', { name: 'ArXive' })).toBeInTheDocument()
    expect(screen.getByText('Sepsis')).toBeInTheDocument()
    expect(screen.getByText(/2 reviews/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Read again/ })).toBeNull()
  })

  it('says on the personal copy, which has no study bundles, how topics get there', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ entries: [] }))))
    render(<ArXive />)
    expect(await screen.findByText('Topics appear here once you have read their page and cleared them.')).toBeInTheDocument()
  })
})
