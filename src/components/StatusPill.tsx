import type { Integration } from "../api";
import { Check } from "lucide-react";

export default function StatusPill({ item }: { item: Integration | undefined }) {
  const ready = item?.status === "ready";
  const label = ready
    ? "Connected"
    : item?.status === "configured"
      ? "Configured"
      : item?.status === "unavailable"
        ? "Unavailable"
        : "Status unknown";
  return (
    <span className={`status-pill ${ready ? "is-ready" : "is-offline"}`}>
      {ready ? <Check size={11} aria-hidden="true" /> : <span className="status-dot" />}
      {label}
    </span>
  );
}
