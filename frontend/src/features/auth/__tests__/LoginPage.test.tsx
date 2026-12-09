import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';
import { useAuthStore } from '@/shared/api/auth-store';
import { API, server } from '@/test/server';
import { makeUser, renderRoute } from '@/test/utils';
import { LoginPage } from '../pages/LoginPage';

describe('LoginPage', () => {
  it('validates required fields', async () => {
    renderRoute(<LoginPage />, { path: '/login', url: '/login' });
    await userEvent.click(screen.getByRole('button', { name: 'Sign in' }));
    expect(await screen.findByText('Email is required')).toBeInTheDocument();
    expect(screen.getByText('Password is required')).toBeInTheDocument();
  });

  it('signs in, stores the tokens and navigates home', async () => {
    let body: unknown = null;
    server.use(
      http.post(`${API}/auth/login`, async ({ request }) => {
        body = await request.json();
        return HttpResponse.json({ access_token: 'a1', refresh_token: 'r1', token_type: 'bearer', expires_in: 900 });
      }),
      http.get(`${API}/auth/me`, () => HttpResponse.json(makeUser('analyst'))),
    );
    renderRoute(<LoginPage />, { path: '/login', url: '/login', extra: [{ path: '/', element: <div>Home page</div> }] });
    await userEvent.type(screen.getByLabelText('Email'), 'ada@example.com');
    await userEvent.type(screen.getByLabelText('Password'), 'secret-pass');
    await userEvent.click(screen.getByRole('button', { name: 'Sign in' }));
    expect(await screen.findByText('Home page')).toBeInTheDocument();
    expect(body).toEqual({ email: 'ada@example.com', password: 'secret-pass' });
    expect(useAuthStore.getState().accessToken).toBe('a1');
    expect(useAuthStore.getState().refreshToken).toBe('r1');
  });

  it('shows the API error message', async () => {
    server.use(
      http.post(`${API}/auth/login`, () =>
        HttpResponse.json({ error: { code: 'UNAUTHENTICATED', message: 'Invalid email or password', details: {}, request_id: 'r' } }, { status: 401 }),
      ),
    );
    renderRoute(<LoginPage />, { path: '/login', url: '/login' });
    await userEvent.type(screen.getByLabelText('Email'), 'ada@example.com');
    await userEvent.type(screen.getByLabelText('Password'), 'wrong');
    await userEvent.click(screen.getByRole('button', { name: 'Sign in' }));
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('Invalid email or password'));
    expect(useAuthStore.getState().accessToken).toBeNull();
  });
});
