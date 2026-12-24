/** Resident Settings does not expose owner model, source, or data controls. */

import { render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { Settings } from '../src/pages/Settings'

afterEach(() => vi.unstubAllGlobals())

describe('resident Settings', () => {
  it('keeps the surface to resident preferences', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => new Response(JSON.stringify({}), { status: 200, headers: { 'Content-Type': 'application/json' } }))
    )
    render(<Settings />)
    expect(await screen.findByRole('heading', { name: 'Literature settings' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Case series' })).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: /Model and allowance/i })).not.toBeInTheDocument()
    expect(screen.queryByText('Where your data lives')).not.toBeInTheDocument()
    expect(screen.queryByText(/Add a feed of teaching cases/)).not.toBeInTheDocument()
  })
})
