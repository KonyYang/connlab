import type { ReactElement } from "react";
import { ActionButton } from "../../components/common/Actions";

type Props = {
  disabledReason: string;
  busy: boolean;
  onExport: () => void;
};

export function MatrixEditorXlsxExportButton({
  disabledReason,
  busy,
  onExport,
}: Props): ReactElement {
  return (
    <ActionButton icon="file-export" size="compact" busy={busy}
      disabled={Boolean(disabledReason)}
      title={disabledReason || undefined}
      onClick={onExport}
    >
      {busy ? "Exporting..." : "Export Matrix"}
    </ActionButton>
  );
}
