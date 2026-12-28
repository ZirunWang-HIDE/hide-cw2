// Example route table wiring the guard + global interceptor (app.config.ts: provideHttpClient(withInterceptors([authInterceptor]))).
import { Routes } from '@angular/router';
import { permissionGuard } from './auth.guard';

export const routes: Routes = [
  { path: 'gallery', loadComponent: () => import('./pages/gallery.component').then(m => m.GalleryComponent) },
  { path: 'report', canActivate: [permissionGuard('create')], loadComponent: () => import('./pages/report.component').then(m => m.ReportComponent) },
  { path: 'verify', canActivate: [permissionGuard('verify')], loadComponent: () => import('./pages/verify.component').then(m => m.VerifyComponent) },
  { path: 'users', canActivate: [permissionGuard('manageUsers')], loadComponent: () => import('./pages/users.component').then(m => m.UsersComponent) },
  { path: '', pathMatch: 'full', redirectTo: 'gallery' },
];
