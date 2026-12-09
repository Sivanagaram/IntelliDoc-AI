import { Link } from 'react-router-dom';
import { Button } from '@/shared/ui';

export function NotFound() {
  return (
    <div className="mx-auto max-w-md py-20 text-center">
      <p className="text-sm font-semibold text-primary">404</p>
      <h1 className="mt-2 text-2xl font-semibold">Page not found</h1>
      <p className="mt-2 text-sm text-muted-foreground">The page you are looking for does not exist or was moved.</p>
      <Button asChild className="mt-6">
        <Link to="/">Go to dashboard</Link>
      </Button>
    </div>
  );
}
