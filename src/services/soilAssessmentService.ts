import { apiGet } from "@/lib/api";
import { SoilAssessment } from "@/types/crop";

export function analyzeSoil(crop?: string) {
  const params = crop ? `?crop=${encodeURIComponent(crop)}` : "";
  return apiGet<SoilAssessment>(`/soil/analyze${params}`);
}