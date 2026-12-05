// @vitest-environment jsdom

import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, test, vi } from 'vitest'
import { App } from './App'

const profile = {
  skills: ['Python'],
  interests: [],
  hours_per_week: 10,
  weeks_available: 12,
  team_size: 1,
  compute: 'laptop',
  goal: 'portfolio',
  version: 1,
}

afterEach(() => {
  cleanup()
  sessionStorage.clear()
  vi.unstubAllGlobals()
})

test('registers, signs in, edits the profile and signs out', async () => {
  const fetchMock = vi.fn()
    .mockResolvedValueOnce(Response.json({}, { status: 201 }))
    .mockResolvedValueOnce(Response.json({ access_token: 'test-token' }))
    .mockResolvedValueOnce(Response.json(profile))
    .mockResolvedValueOnce(Response.json({ ...profile, skills: ['Python', 'React'], version: 2 }))
  vi.stubGlobal('fetch', fetchMock)
  const user = userEvent.setup()
  render(<App />)

  await user.click(screen.getByRole('button', { name: 'Create an account' }))
  await user.type(screen.getByLabelText('Email'), 'student@example.com')
  await user.type(screen.getByLabelText('Password'), 'synthetic-password')
  await user.click(screen.getByRole('button', { name: 'Create account' }))
  expect((await screen.findByRole('status')).textContent).toContain('Account created')
  expect(fetchMock.mock.calls[0][0]).toBe('/api/auth/register')

  await user.type(screen.getByLabelText('Password'), 'synthetic-password')
  await user.click(screen.getByRole('button', { name: 'Sign in' }))
  const skills = await screen.findByLabelText('Skills')
  await user.type(skills, ', React')
  await user.click(screen.getByRole('button', { name: 'Save profile' }))

  expect((await screen.findByRole('status')).textContent).toBe('Profile saved.')
  const [path, request] = fetchMock.mock.calls[3]
  expect(path).toBe('/api/profile')
  expect(request.method).toBe('PUT')
  expect(request.headers.get('Authorization')).toBe('Bearer test-token')
  expect(JSON.parse(request.body)).toMatchObject({ skills: ['Python', 'React'], hours_per_week: 10 })

  await user.click(screen.getByRole('button', { name: 'Sign out' }))
  expect(screen.getByRole('heading', { name: 'Sign in' })).toBeTruthy()
  expect(sessionStorage.getItem('idea-validator-token')).toBeNull()
})

test('clears an expired session when the profile request returns 401', async () => {
  sessionStorage.setItem('idea-validator-token', 'expired')
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json({}, { status: 401 })))
  render(<App />)

  expect(await screen.findByText('Your session ended. Sign in again.')).toBeTruthy()
  expect(sessionStorage.getItem('idea-validator-token')).toBeNull()
})

test('shows the gateway error when sign-in fails', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json({
    error: { message: 'Invalid email or password' },
  }, { status: 401 })))
  const user = userEvent.setup()
  render(<App />)

  await user.type(screen.getByLabelText('Email'), 'student@example.com')
  await user.type(screen.getByLabelText('Password'), 'incorrect')
  await user.click(screen.getByRole('button', { name: 'Sign in' }))

  expect((await screen.findByRole('alert')).textContent).toBe('Invalid email or password')
})
