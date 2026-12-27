import type { ClaimStatus } from "../api/types";
import { STATUS_LABEL } from "../format";

export function StatusBadge({ status }: { status: ClaimStatus }) {
  const busy = status === "RECEIVED" || status === "PROCESSING";
  return (
    <span className={`badge badge-${status.toLowerCase()}`}>
      {busy && <span className="spinner spinner-sm" aria-hidden="true" />}
      {STATUS_LABEL[status]}
    </span>
  );
}
