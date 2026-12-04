"use client";

import { useAuth } from "@/contexts/AuthContext";

/** Active multi-tenant organization context hook. */
export function useOrg() {
  const { currentOrganization, organizations, selectOrganization, loading } = useAuth();
  return {
    currentOrganization,
    organizations,
    selectOrganization,
    loading,
  };
}
