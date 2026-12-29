import {ApiRequestError} from './client';

export async function previewWhenReady<T>(read:()=>Promise<T>):Promise<T> {
  // The previous save can still own the project snapshot lock. Only retry a
  // read-only preview explicitly refused *before* it reached the handler.
  const delays = [100, 250, 500];
  for (let attempt = 0; ; attempt++) {
    try {
      return await read();
    } catch (error) {
      if (attempt >= delays.length || !(error instanceof ApiRequestError) || error.status !== 409 ||
          !error.detail || typeof error.detail !== 'object' || !('code' in error.detail) ||
          error.detail.code !== 'project_registry_busy') throw error;
      await new Promise(resolve => setTimeout(resolve, delays[attempt]));
    }
  }
}
