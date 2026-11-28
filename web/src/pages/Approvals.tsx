import { useParams } from "react-router-dom";
import ApprovalCard from "../components/ApprovalCard";
import ErrorNote from "../components/ErrorNote";
import { Empty, Loading, PageHeader } from "../components/ui";
import { useApprovals } from "../hooks";

export default function Approvals() {
  const approvals = useApprovals();
  const { approvalId } = useParams();
  const target = approvals.data?.find((a) => a.id === approvalId && a.status === "pending");
  // Pending first, newest first inside each group.
  const sorted = [...(approvals.data ?? [])].sort(
    (a, b) =>
      Number(b.status === "pending") - Number(a.status === "pending") || b.created_at.localeCompare(a.created_at),
  );
  return (
    <section>
      <PageHeader title="Approvals" />
      {approvals.isPending && <Loading />}
      {approvals.isError && <ErrorNote error={approvals.error} onReload={() => approvals.refetch()} />}
      {approvalId && approvals.data && !target && (
        <p className="mb-3 text-sm text-muted">That approval was not found or is no longer pending.</p>
      )}
      {approvals.data?.length === 0 && <Empty>No drafts are waiting for you.</Empty>}
      <div className="space-y-4">
        {sorted.map((a) => (
          <ApprovalCard key={a.id} approval={a} highlighted={a.id === target?.id} onReload={() => approvals.refetch()} />
        ))}
      </div>
    </section>
  );
}
