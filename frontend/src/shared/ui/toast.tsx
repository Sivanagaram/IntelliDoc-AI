import { toast as sonner, Toaster as SonnerToaster } from 'sonner';
import { errorMessage } from '@/shared/api/client';
import { useTheme } from '@/shared/hooks/useTheme';

export const toast = {
  success: (msg: string) => sonner.success(msg),
  info: (msg: string) => sonner(msg),
  error: (e: unknown, fallback?: string) => sonner.error(fallback ? `${fallback}: ${errorMessage(e)}` : errorMessage(e)),
};

export function Toaster() {
  const theme = useTheme((s) => s.theme);
  return <SonnerToaster theme={theme} richColors closeButton position="top-right" />;
}
