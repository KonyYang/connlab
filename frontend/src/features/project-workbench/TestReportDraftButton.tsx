import type { ReactElement } from "react";
import { ActionButton } from "../../components/common/Actions";

type TestReportDraftButtonProps = {
  onOpen: () => void;
  primary?: boolean;
};

export function TestReportDraftButton({
  onOpen,
  primary,
}: TestReportDraftButtonProps): ReactElement {
  return (
    <ActionButton
      size="compact"
      icon="reports"
      variant={primary ? "primary" : "secondary"}
      onClick={onOpen}
      title="Open Report Workspace"
    >
      Report
    </ActionButton>
  );
}
