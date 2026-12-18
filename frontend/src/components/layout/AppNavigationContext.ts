import { createContext } from "react";

export const AppNavigationContext = createContext<((path: string) => void) | null>(null);
