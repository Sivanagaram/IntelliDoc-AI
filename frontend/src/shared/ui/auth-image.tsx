import { useEffect, useState, type ImgHTMLAttributes } from 'react';
import { refreshAccessToken, tokenUrl, type QueryParams } from '@/shared/api/client';
import { useAuthStore } from '@/shared/api/auth-store';

export interface AuthImageProps extends Omit<ImgHTMLAttributes<HTMLImageElement>, 'src'> {
  /** API path, e.g. /documents/{id}/pages/1/image */
  path: string;
  query?: QueryParams;
}

/**
 * <img> pointing at an API path with `?access_token=`. If the image fails to load
 * (typically an expired token) it refreshes once and retries.
 */
export function AuthImage({ path, query, onError, ...props }: AuthImageProps) {
  const token = useAuthStore((s) => s.accessToken);
  const [retried, setRetried] = useState(false);
  useEffect(() => setRetried(false), [path]);
  return (
    <img
      {...props}
      src={tokenUrl(path, query, token)}
      onError={(e) => {
        if (!retried) {
          setRetried(true);
          void refreshAccessToken();
          return;
        }
        onError?.(e);
      }}
    />
  );
}
