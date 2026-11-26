// Shared admin-page error copy and auth status classification.

import { ApiError } from "./api";

export const ADMIN_FORBIDDEN_MESSAGE =
  "当前登录账号没有管理权限（403），请联系管理员将你加入员工组。";

export function isUnauthorized(error: unknown): boolean {
  return error instanceof ApiError && error.status === 401;
}

export function adminErrorMessage(error: unknown, fallback: string): string {
  if (error instanceof ApiError) {
    return error.status === 403 ? ADMIN_FORBIDDEN_MESSAGE : error.detail;
  }
  return fallback;
}
