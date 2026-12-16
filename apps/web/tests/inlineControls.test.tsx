import { render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { LocalData } from '../src/components/LocalData'
import { Pronunciations } from '../src/components/Pronunciations'
import { Podcasts } from '../src/pages/Podcasts'
import { api } from '../src/lib/api'
import { markInChat, resetHost } from '../src/lib/host'
import * as normalize from '../src/lib/normalize'

afterEach(() => resetHost())

describe('inline dashboard controls', () => {
  it('keeps pronunciation edits available without offering a direct audio request', async () => {
    markInChat()
    vi.spyOn(api, 'pronunciations').mockResolvedValue({ built_in: [], yours: {}, can_hear: true })
    render(<Pronunciations />)
    expect(await screen.findByRole('heading', { name: 'How the podcast says medical words' })).toBeVisible()
    expect(screen.getByRole('button', { name: 'Keep it' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Hear it' })).not.toBeInTheDocument()
  })

  it('directs file exports and backups to the browser dashboard', () => {
    markInChat()
    render(<LocalData />)
    expect(screen.getByText(/Open the browser dashboard to export/)).toBeVisible()
    expect(screen.queryByRole('button', { name: 'Export as JSON' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Back up the database' })).not.toBeInTheDocument()
  })

  it('shows a recorded episode script without a network audio player', async () => {
    markInChat()
    vi.spyOn(api, 'podcasts').mockResolvedValue(normalize.podcastList({ episodes: [{
      id: 'pod_one', title: 'A recorded episode', status: 'rendered', has_audio: true,
      script: [{ speaker: 'A', text: 'A useful teaching point.' }], words: 5
    }], can_write: false, can_render: false }))
    vi.spyOn(api, 'podcastVoices').mockResolvedValue(normalize.podcastVoices({}))
    vi.spyOn(api, 'encyclopediaList').mockResolvedValue(normalize.encyclopediaList({}))
    vi.spyOn(api, 'preferences').mockResolvedValue(normalize.preferencesPayload({}))
    const { container } = render(<Podcasts />)
    expect(await screen.findByText(/Listen to the recorded audio in the browser dashboard/)).toBeVisible()
    expect(screen.getByText('A useful teaching point.')).toBeInTheDocument()
    expect(container.querySelector('audio')).toBeNull()
    expect(screen.getByRole('button', { name: 'Mark listened' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Remove' })).not.toBeInTheDocument()
  })
})
