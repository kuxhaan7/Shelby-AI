import ApprovalCard from "../components/ApprovalCard";
import ErrorNote from "../components/ErrorNote";
import { Empty, Loading, PageHeader } from "../components/ui";
import { useApprovals } from "../hooks";

export default function Approvals() {
  const approvals = useApprovals();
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
      {approvals.data?.length === 0 && <Empty>No drafts are waiting for you.</Empty>}
      <div className="space-y-4">
        {sorted.map((a) => (
          <ApprovalCard key={a.id} approval={a} onReload={() => approvals.refetch()} />
        ))}
      </div>
    </section>
  );
}
