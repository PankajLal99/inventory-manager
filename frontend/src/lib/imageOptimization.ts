/**
 * Image Optimization Utilities
 * Lazy load images, optimize quality, serve WebP
 */

export interface ImageConfig {
  src: string;
  alt: string;
  width?: number;
  height?: number;
  quality?: number; // 0-100
  format?: 'webp' | 'jpeg' | 'png'; // desired format
}

/**
 * Generate optimized image URL
 * In production, use image CDN like Cloudinary or Imgix
 */
export function getOptimizedImageUrl(config: ImageConfig): string {
  // For now, return original
  // TODO: Integrate with CDN in production
  return config.src;
}

/**
 * Lazy load image (Intersection Observer)
 */
export function lazyLoadImage(img: HTMLImageElement, src: string) {
  if (!('IntersectionObserver' in window)) {
    img.src = src;
    return;
  }

  const observer = new IntersectionObserver((entries) => {
    entries.forEach((entry) => {
      if (entry.isIntersecting) {
        const imgElement = entry.target as HTMLImageElement;
        imgElement.src = src;
        observer.unobserve(imgElement);
      }
    });
  });

  observer.observe(img);
}

/**
 * Preload critical images
 */
export function preloadImage(src: string): Promise<void> {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => resolve();
    img.onerror = reject;
    img.src = src;
  });
}
