// Functional HTTP interceptor (Angular 17+) attaching `Authorization: Bearer <token>` and
// clearing the store on 401. Live vanilla-JS counterpart: `authFetch()` in hide/frontend/app.js.
import { HttpInterceptorFn } from '@angular/common/http';
import { inject } from '@angular/core';
import { catchError, throwError } from 'rxjs';
import { AuthStore } from './auth.store';

export const authInterceptor: HttpInterceptorFn = (req, next) => {
  const store = inject(AuthStore);
  const token = store.token();
  const authReq = token && !req.url.includes('/auth/login') && !req.url.includes('/auth/register')
    ? req.clone({ setHeaders: { Authorization: `Bearer ${token}` } })
    : req;

  return next(authReq).pipe(
    catchError(err => {
      if (err.status === 401) store.clear();
      return throwError(() => err);
    }),
  );
};
