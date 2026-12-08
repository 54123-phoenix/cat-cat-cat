import { act, cleanup, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, expect, it, vi } from 'vitest'
import Layout from '../components/Layout'
import { ApiError } from '../api'
import * as api from '../api'
import { updateUser } from '../App'

vi.mock('../api', async importOriginal => ({
  ...await importOriginal<typeof import('../api')>(), getUserProfile: vi.fn(),
}))
vi.mock('../App', () => ({ useUserStore: () => ({ nickname: 'Test' }), updateUser: vi.fn() }))
vi.mock('../hooks/useEventStream', () => ({ useEventStream: vi.fn() }))
afterEach(() => { cleanup(); localStorage.clear(); vi.restoreAllMocks(); vi.unstubAllGlobals() })

it.each([new TypeError('Failed to fetch'), new ApiError('Temporary error', 503)])('keeps the user signed in when profile loading fails transiently (%#)', async error => {
  localStorage.setItem('token', 'still-valid')
  vi.mocked(api.getUserProfile).mockRejectedValue(error)
  render(<QueryClientProvider client={new QueryClient()}><MemoryRouter><Layout /></MemoryRouter></QueryClientProvider>)
  await act(async () => { await Promise.resolve() })
  expect(localStorage.getItem('token')).toBe('still-valid')
})

it('clears the session for an explicit unauthorized profile response', async () => {
  localStorage.setItem('token', 'expired')
  vi.mocked(api.getUserProfile).mockRejectedValue(new ApiError('Expired', 401))
  render(<QueryClientProvider client={new QueryClient()}><MemoryRouter><Layout /></MemoryRouter></QueryClientProvider>)
  await waitFor(() => expect(localStorage.getItem('token')).toBeNull())
})

it('leaves protected content when another request revokes the user session first', async () => {
  api.setToken('revoked-session', { id: 1 })
  api.setAdminToken('separate-admin-session')
  let finishProfile!: (value: object) => void
  vi.mocked(api.getUserProfile).mockReturnValue(new Promise(resolve => { finishProfile = resolve }))
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('{"detail":"Revoked"}', { status: 401 })))
  const queryClient = new QueryClient()
  queryClient.setQueryData(['private-data'], { value: 'old user' })
  render(<QueryClientProvider client={queryClient}><MemoryRouter><Routes>
    <Route element={<Layout />}><Route path="/" element={<p>受保护页面</p>} /></Route>
    <Route path="/login" element={<p>登录入口</p>} />
  </Routes></MemoryRouter></QueryClientProvider>)

  await act(async () => { await expect(api.getNotifications()).rejects.toThrow('Revoked') })
  expect(await screen.findByText('登录入口')).toBeVisible()
  expect(screen.queryByText('受保护页面')).not.toBeInTheDocument()
  expect(queryClient.getQueryData(['private-data'])).toBeUndefined()
  expect(updateUser).toHaveBeenLastCalledWith(null)
  expect(api.getAdminToken()).toBe('separate-admin-session')

  await act(async () => { finishProfile({ id: 1, nickname: 'Expired user' }) })
  expect(api.getToken()).toBeNull()
  expect(api.getStoredUser()).toBeNull()
})
