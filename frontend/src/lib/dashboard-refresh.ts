import type { QueryClient } from "@tanstack/react-query";
import { lakehouseStatusOptions } from "@/hooks/use-lakehouse-status";

export async function refreshDashboard(client: QueryClient) {
  const monitor = lakehouseStatusOptions();
  const previous = client.getQueryData(monitor.queryKey)?.latestPublication?.executionId;
  const status = client.getQueryCache().find({ queryKey: monitor.queryKey });
  const activeAtStart = client.getQueryCache().findAll({ queryKey: ["dashboard"], type: "active" });
  const pending = new Map(activeAtStart
    .filter((query) => query !== status && query.state.fetchStatus === "fetching")
    .map((query) => [query, query.promise]));
  let failures = 0;
  let latest: string | undefined;

  try {
    await client.invalidateQueries({ queryKey: monitor.queryKey, exact: true, refetchType: "none" });
    latest = (await client.fetchQuery(monitor)).latestPublication?.executionId;
  } catch {
    failures += 1;
  }
  const publicationChanged = Boolean(previous && latest && previous !== latest);
  if (latest && latest !== previous) {
    // Finish pre-publication reads before issuing a fresh request for the new generation.
    await Promise.allSettled(pending.values());
    pending.clear();
  }

  const monitorQuery = client.getQueryCache().find({ queryKey: monitor.queryKey });
  await client.invalidateQueries({
    queryKey: ["dashboard"],
    predicate: (query) => query !== monitorQuery && !pending.has(query),
    refetchType: "none",
  });

  const active = client.getQueryCache().findAll({ queryKey: ["dashboard"], type: "active" });
  active.sort((left, right) =>
    Number(right.queryKey[1] === "sales-summary") - Number(left.queryKey[1] === "sales-summary"));

  for (const query of active) {
    if (query === monitorQuery) continue;
    try {
      if (pending.has(query)) {
        await pending.get(query);
      } else {
        await client.refetchQueries(
          { type: "active", stale: true, predicate: (candidate) => candidate === query },
          { cancelRefetch: false, throwOnError: true },
        );
      }
    } catch {
      failures += 1;
    }
  }

  return { failures, publicationChanged };
}
