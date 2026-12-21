import type { TemperatureResultsFolder } from '../../api/temperature';

type FolderPickerWindow = Window & {
  showDirectoryPicker?: (options: { id: string; mode: 'readwrite' }) => Promise<FileSystemDirectoryHandle>;
};

export async function pickTemperatureResultsDirectory(): Promise<FileSystemDirectoryHandle | null> {
  const browser = window as FolderPickerWindow;
  if (!browser.showDirectoryPicker) {
    throw new Error('Folder saving requires a browser with writable folder access, such as Microsoft Edge or Chrome.');
  }
  try {
    return await browser.showDirectoryPicker({ id: 'temperature-results', mode: 'readwrite' });
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') return null;
    throw error;
  }
}

export async function saveTemperatureResults(parent: FileSystemDirectoryHandle, results: TemperatureResultsFolder): Promise<string> {
  // A fresh name prevents repeated exports or concurrent windows from replacing earlier results.
  const name = `${results.name}_${crypto.randomUUID().slice(0, 8)}`;
  try {
    await parent.getDirectoryHandle(name);
    throw new Error('This results folder already exists. Retry to save to a new folder.');
  } catch (error) {
    if (!(error instanceof DOMException) || error.name !== 'NotFoundError') throw error;
  }

  const folder = await parent.getDirectoryHandle(name, { create: true });
  const created: string[] = [];
  try {
    // Keep the settings manifest last so an incomplete set is never offered as importable results.
    for (const file of results.files) {
      const handle = await folder.getFileHandle(file.name, { create: true });
      created.push(file.name);
      const stream = await handle.createWritable();
      try {
        await stream.write(file.content);
        await stream.close();
      } catch (error) {
        await stream.abort().catch(() => undefined);
        throw error;
      }
    }
  } catch (error) {
    let cleanedUp = true;
    try {
      await Promise.allSettled(created.map(fileName => folder.removeEntry(fileName)));
      await parent.removeEntry(name);
    } catch {
      cleanedUp = false;
    }
    const detail = error instanceof Error ? error.message : String(error);
    throw new Error(cleanedUp
      ? `Could not save temperature results. ${detail}`
      : `Could not save temperature results. A partial folder named "${name}" may remain. ${detail}`);
  }
  return name;
}
