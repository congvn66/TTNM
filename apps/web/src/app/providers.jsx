import { QueryClientProvider } from "@tanstack/react-query";
import { queryClient } from "../shared/api/queryCache.js";
import { ThemeProvider } from "../features/theme/ThemeProvider.jsx";

export function AppProviders({ children }) {
  return <QueryClientProvider client={queryClient}><ThemeProvider>{children}</ThemeProvider></QueryClientProvider>;
}
