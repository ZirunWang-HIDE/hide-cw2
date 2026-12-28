// Route guard (`CanActivateFn`) protecting routes by role/permission.
// Live vanilla-JS counterpart: `canActivate(view)` with `ROUTE_PERMISSIONS` in hide/frontend/app.js.
import { inject } from '@angular/core';
import { CanActivateFn, Router } from '@angular/router';
import { AuthStore } from './auth.store';
import { Permission } from './auth.models';

export function permissionGuard(perm: Permission): CanActivateFn {
  return () => {
    const store = inject(AuthStore);
    const router = inject(Router);
    if (!store.token()) {
      return router.createUrlTree(['/gallery'], { queryParams: { login: 1, reason: '401 unauthenticated' } });
    }
    if (!store.hasPermission(perm)) {
      return router.createUrlTree(['/gallery'], { queryParams: { reason: '403 forbidden' } });
    }
    return true;
  };
}
