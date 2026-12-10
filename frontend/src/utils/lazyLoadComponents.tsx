import React, { Suspense, lazy, ComponentType } from 'react';

// Loading fallback component
const LoadingFallback = () => {
  const styles = {
    container: {
      display: 'flex' as const,
      justifyContent: 'center' as const,
      alignItems: 'center' as const,
      height: '100vh'
    },
    text: {
      fontSize: '18px',
      marginBottom: '10px'
    }
  };

  return (
    <div style={styles.container}>
      <div>
        <div style={styles.text}>Loading...</div>
      </div>
    </div>
  );
};

// Error fallback component
interface ErrorFallbackProps {
  error: Error;
  resetErrorBoundary: () => void;
}

const ErrorFallback = ({ error, resetErrorBoundary }: ErrorFallbackProps) => (
  <div style={{ padding: '20px', textAlign: 'center' }}>
    <h2>Something went wrong</h2>
    <p>{error.message}</p>
    <button onClick={resetErrorBoundary}>Try again</button>
  </div>
);

// Higher-order component for lazy loading
export function withLazyLoad<P extends object>(
  Component: React.LazyExoticComponent<ComponentType<P>>,
  fallback = <LoadingFallback />
) {
  return (props: P) => (
    <Suspense fallback={fallback}>
      <Component {...props} />
    </Suspense>
  );
}

// Utility to create lazy-loaded pages
export function createLazyPage(importFn: () => Promise<any>) {
  return lazy(importFn);
}

export { LoadingFallback, ErrorFallback };
