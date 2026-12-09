import type { Role } from '@/shared/api/types';

const RANK: Record<Role, number> = { viewer: 0, reviewer: 1, analyst: 2, admin: 3 };

/** admin > analyst > reviewer > viewer; a higher role satisfies a lower one. */
export function hasRole(actual: Role | null | undefined, required: Role): boolean {
  if (!actual) return false;
  return RANK[actual] >= RANK[required];
}
