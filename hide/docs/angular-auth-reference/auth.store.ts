// Pinia-like shared reactive state using an RxJS BehaviorSubject (Angular equivalent of Pinia).
// Live vanilla-JS counterpart in hide/frontend/app.js: `AuthStore` (state + subscribers + getters).
import { Injectable } from '@angular/core';
import { BehaviorSubject } from 'rxjs';
import { map } from 'rxjs/operators';
import { Permission, User } from './auth.models';

interface AuthState { token: string | null; user: User | null; }

const STORAGE_KEY = 'hide.auth.token';

@Injectable({ providedIn: 'root' })
export class AuthStore {
  private readonly state$ = new BehaviorSubject<AuthState>({
    token: sessionStorage.getItem(STORAGE_KEY),
    user: null,
  });

  // Read-only observables for templates / components (like Pinia state/getters)
  readonly user$ = this.state$.pipe(map(s => s.user));
  readonly isAuthenticated$ = this.state$.pipe(map(s => !!s.token));
  readonly token = () => this.state$.value.token;
  readonly snapshotUser = () => this.state$.value.user;

  setAuth(token: string, user: User): void {
    sessionStorage.setItem(STORAGE_KEY, token);
    this.state$.next({ token, user });
  }

  updateUser(user: User): void {
    const token = this.state$.value.token;
    if (token) this.state$.next({ token, user });
  }

  clear(): void {
    sessionStorage.removeItem(STORAGE_KEY);
    this.state$.next({ token: null, user: null });
  }

  hasPermission(perm: Permission | null): boolean {
    if (!perm) return true;
    return !!this.state$.value.user?.permissions.includes(perm);
  }
}
