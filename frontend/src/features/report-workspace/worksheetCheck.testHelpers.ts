import * as api from '../../api/resultsWorksheet';

// Keep the independent Word and draft fixtures (including delayed reads) while
// presenting one response to the editor, exactly as the /check endpoint does.
export const checkedRead: typeof api.checkWorksheet = async (project,matrix,signal) => {
  const [word,drafts]=await Promise.all([
    api.getWorksheetWord(project,matrix,signal),api.getWorksheetDrafts(project,matrix,signal),
  ]);
  return {word,drafts};
};
