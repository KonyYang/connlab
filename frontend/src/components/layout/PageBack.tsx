import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { ActionButton } from "../common/Actions";
import { useTopBarActionsRoot } from "./TopBarActionsContext";
import "./pageBack.css";

type Props = {
  to: string;
  onBack: () => void;
  disabled?: boolean;
  label?: string;
  pending?: boolean;
  blocked?: boolean;
};

// Place navigation alongside the action slot, outside scrolling/wrapping toolbars.
export function PageBack({ to, onBack, disabled, label, pending, blocked }: Props) {
  const header = useTopBarActionsRoot()?.parentElement;
  const [waiting, setWaiting] = useState(false);
  // Let the owning page finish its existing debounced save. Never confirm or discard here.
  useEffect(() => {
    if (!waiting) return;
    if (blocked || disabled) setWaiting(false);
    else if (!pending) {
      setWaiting(false);
      onBack();
    }
  }, [waiting, pending, blocked, disabled, onBack]);
  useEffect(() => {
    if (!waiting) return;
    const timeout = window.setTimeout(() => setWaiting(false), 5000);
    return () => window.clearTimeout(timeout);
  }, [waiting]);
  function back() {
    if (blocked) {
      window.alert("Your draft could not be saved. Check the highlighted fields or retry saving before leaving.");
    } else if (pending) setWaiting(true);
    else onBack();
  }
  const button = <ActionButton className="page-back" icon="arrow-left" disabled={disabled} busy={waiting}
    title={'Back to ' + to} aria-label={label} onClick={back}>Back</ActionButton>;
  return header ? createPortal(button, header) : button;
}
