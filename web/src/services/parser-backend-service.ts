import { parserBackendsPath } from "@/constants/api-paths";
import { request } from "./http";

export const EXTERNAL_PDF_BACKENDS = ["docling", "mineru", "tcadp", "somark", "opendataloader", "figure"] as const;
export type ExternalPdfBackend = (typeof EXTERNAL_PDF_BACKENDS)[number];

/** A finite client-side copy of the server's operator-configured names. */
export async function listExternalPdfBackends(): Promise<ExternalPdfBackend[]> {
  const raw = await request<unknown>({ url: parserBackendsPath, method: "GET" }, { silent: true });
  const data = typeof raw === "object" && raw !== null ? raw as Record<string, unknown> : {};
  const names = Array.isArray(data.available) ? data.available : [];
  return EXTERNAL_PDF_BACKENDS.filter((name) => names.includes(name));
}
