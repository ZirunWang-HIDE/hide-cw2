// AuthService calling the Flask local backend (http://127.0.0.1:5000/api) or the Azure Function mirror.
// Live vanilla-JS counterpart in hide/frontend/app.js: doLogin / doLogout / refreshMe / register handlers.
import { Injectable, inject } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Observable, tap } from 'rxjs';
import { AuthStore } from './auth.store';
import { LoginResponse, Role, User } from './auth.models';

@Injectable({ providedIn: 'root' })
export class AuthService {
  private readonly http = inject(HttpClient);
  private readonly store = inject(AuthStore);
  readonly apiBase = 'http://127.0.0.1:5000/api';

  login(username: string, password: string): Observable<LoginResponse> {
    return this.http.post<LoginResponse>(`${this.apiBase}/auth/login`, { username, password }).pipe(
      tap(res => this.store.setAuth(res.token, res.user)),
    );
  }

  register(username: string, password: string, role: Extract<Role, 'viewer' | 'recorder'>, displayName?: string): Observable<LoginResponse> {
    return this.http.post<LoginResponse>(`${this.apiBase}/auth/register`, { username, password, role, displayName }).pipe(
      tap(res => this.store.setAuth(res.token, res.user)),
    );
  }

  // Logout revokes the JWT jti server-side so the token cannot be reused (returns 401 on next request).
  logout(): Observable<unknown> {
    return this.http.post(`${this.apiBase}/auth/logout`, {}).pipe(
      tap({ next: () => this.store.clear(), error: () => this.store.clear() }),
    );
  }

  me(): Observable<{ user: User }> {
    return this.http.get<{ user: User }>(`${this.apiBase}/auth/me`).pipe(
      tap(res => this.store.updateUser(res.user)),
    );
  }

  listUsers(): Observable<{ users: User[]; count: number }> {
    return this.http.get<{ users: User[]; count: number }>(`${this.apiBase}/users`);
  }

  updateUserRole(username: string, role: Role): Observable<{ user: User }> {
    return this.http.patch<{ user: User }>(`${this.apiBase}/users/${encodeURIComponent(username)}`, { role });
  }

  deleteUser(username: string): Observable<unknown> {
    return this.http.delete(`${this.apiBase}/users/${encodeURIComponent(username)}`);
  }
}
