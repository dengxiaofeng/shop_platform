"use client"

import { createContext, useContext } from "react"

export const PermissionsContext = createContext<string[]>([])
export const usePermissions = () => useContext(PermissionsContext)
