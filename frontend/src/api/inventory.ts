import type { QueryClient } from "@tanstack/react-query";
import { api, type Params } from "./client";
import type { InventoryData } from "./types";

export const INVENTORY_KEYS = ["vendor", "city", "outfit", "fabric", "dept", "band", "month", "idle", "since", "until"];

/** The request the Inventory page makes for a set of filters. The preload below uses the same function with no
 *  filters, so its answer is the very entry the page reads when it opens (same query key). */
export function inventoryParams(values: Record<string, string[]>): Params {
  return {
    vendor: values.vendor ?? [],
    city: values.city ?? [],
    outfit: values.outfit ?? [],
    fabric: values.fabric ?? [],
    dept: values.dept ?? [],
    band: values.band ?? [],
    month: values.month ?? [],
    idle: values.idle?.[0] ?? "",
    since: values.since?.[0] ?? "",
    until: values.until?.[0] ?? "",
  };
}

/** Loads the Inventory report (data and code) in the background after sign-in, so the page opens instantly. */
export function preloadInventory(qc: QueryClient) {
  const params = inventoryParams({});
  void qc.prefetchQuery({ queryKey: ["/inventory", params], queryFn: () => api<InventoryData>("/inventory", params), staleTime: 60_000 });
  void import("../pages/Inventory");
}
