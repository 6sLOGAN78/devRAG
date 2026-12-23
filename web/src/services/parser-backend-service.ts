import { parserBackendsPath } from "@/constants/api-paths";
import { request } from "./http";

export const EXTERNAL_PDF_BACKENDS = ["docling", "mineru", "tcadp", "somark", "opendataloader", "figure"] as const;
export type ExternalPdfBackend = (typeof EXTERNAL_PDF_BACKENDS)[number];

/** The PDF parsers the workspace may use, reduced to the names this client knows. */
export async function listExternalPdfBackends(tenantId: string): Promise<ExternalPdfBackend[]> {
  const raw = await request<unknown>({ url: parserBackendsPath, method: "GET", params: { tenant_id: tenantId } }, { silent: true });
  const data = typeof raw === "object" && raw !== null ? raw as Record<string, unknown> : {};
  const names = Array.isArray(data.available) ? data.available : [];
  return EXTERNAL_PDF_BACKENDS.filter((name) => names.includes(name));
}
