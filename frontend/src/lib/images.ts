import { megabytes } from './format.ts';

export const LONG_SIDE = 2000;
export const THUMB_SIDE = 200;
export const QUALITY = 0.85;
export const FALLBACK_QUALITY = 0.7;

export class PhotoError extends Error {}

export function fitWithin(width: number, height: number, max: number): { width: number; height: number } {
  const scale = Math.min(1, max / Math.max(width, height));
  return { width: Math.round(width * scale), height: Math.round(height * scale) };
}

export async function encodeWithin(encode: (quality: number) => Promise<Blob>, limit: number): Promise<Blob | null> {
  for (const quality of [QUALITY, FALLBACK_QUALITY]) {
    const blob = await encode(quality);
    if (blob.size <= limit) return blob;
  }
  return null;
}

interface Decoded {
  source: CanvasImageSource;
  width: number;
  height: number;
  release: () => void;
}

async function decode(file: Blob): Promise<Decoded> {
  if (typeof createImageBitmap === 'function') {
    try {
      const bitmap = await createImageBitmap(file, { imageOrientation: 'from-image' });
      return { source: bitmap, width: bitmap.width, height: bitmap.height, release: () => bitmap.close() };
    } catch {
      // Engines that don't support the options reject here; <img> decoding below still applies EXIF orientation.
    }
  }
  const url = URL.createObjectURL(file);
  const image = new Image();
  image.src = url;
  try {
    await image.decode();
  } catch (e) {
    URL.revokeObjectURL(url);
    throw e;
  }
  return { source: image, width: image.naturalWidth, height: image.naturalHeight, release: () => URL.revokeObjectURL(url) };
}

function draw(source: CanvasImageSource, width: number, height: number): HTMLCanvasElement {
  const canvas = document.createElement('canvas');
  canvas.width = width;
  canvas.height = height;
  const context = canvas.getContext('2d');
  if (!context) throw new Error('Kein Canvas verfügbar.');
  context.fillStyle = '#fff';
  context.fillRect(0, 0, width, height);
  context.drawImage(source, 0, 0, width, height);
  return canvas;
}

function jpeg(canvas: HTMLCanvasElement, quality: number): Promise<Blob> {
  return new Promise((done, fail) =>
    canvas.toBlob((blob) => (blob ? done(blob) : fail(new Error('Das Bild ließ sich nicht umwandeln.'))), 'image/jpeg', quality)
  );
}

function free(canvas: HTMLCanvasElement) {
  canvas.width = 0;
  canvas.height = 0;
}

export async function preparePhoto(file: File, maxBytes: number): Promise<{ page: Blob; thumb: Blob }> {
  const decoded = await decode(file);
  let page: HTMLCanvasElement | undefined;
  let small: HTMLCanvasElement | undefined;
  try {
    const size = fitWithin(decoded.width, decoded.height, LONG_SIDE);
    page = draw(decoded.source, size.width, size.height);
    const thumbSize = fitWithin(size.width, size.height, THUMB_SIDE);
    small = draw(page, thumbSize.width, thumbSize.height);
    const canvas = page;
    const blob = await encodeWithin((q) => jpeg(canvas, q), maxBytes);
    if (!blob) throw new PhotoError(`${file.name} ist auch verkleinert größer als ${megabytes(maxBytes)}.`);
    return { page: blob, thumb: await jpeg(small, QUALITY) };
  } finally {
    decoded.release();
    if (page) free(page);
    if (small) free(small);
  }
}
