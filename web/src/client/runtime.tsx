// SPDX-FileCopyrightText: 2026 yangbobo2021
import { createContext, useContext } from "react"
import { type Client, useResource } from "../api"
import type { CustomerGrant } from "./scope"

export type Environment = {
  grant: CustomerGrant
  api: Client
  revision: number
  refresh: () => void
  notice: (message: string) => void
}

export const PortalContext = createContext<Environment | null>(null)
export function usePortal() {
  const value = useContext(PortalContext)
  if (!value) throw new Error("Client access context required")
  return value
}
export function useClientData<T>(path: string | null) {
  const { api, revision } = usePortal()
  return useResource<T>(api, path === null ? null : path ? "client/" + path : "client", revision)
}
