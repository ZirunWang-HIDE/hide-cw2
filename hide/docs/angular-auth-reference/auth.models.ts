// Reference Angular models matching hide/auth_backend/auth_core.py
export type Role = 'viewer' | 'recorder' | 'warden';
export type Permission = 'read' | 'create' | 'update' | 'delete' | 'verify' | 'manageUsers' | 'upload';

export interface User {
  username: string;
  displayName: string;
  role: Role;
  email?: string;
  active: boolean;
  permissions: Permission[];
}

export interface LoginResponse {
  token: string;
  tokenType: 'Bearer';
  expiresIn: number;
  user: User;
}
