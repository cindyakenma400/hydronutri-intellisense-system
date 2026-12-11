"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { SoilAssessment } from "@/types/crop";
import { CropRecommendation } from "@/types/recommendation";
import { analyzeSoil } from "@/services/soilAssessmentService";
import { getCropRecommendation } from "@/services/recommendationService";

const SCAN_DURATION_MS = 30_000;

export function useSoilAssessment() {
  const [assessment, setAssessment] = useState<SoilAssessment | null>(null);
  const [recommendation, setRecommendation] =
    useState<CropRecommendation | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Scanning state for the 30-second animation
  const [scanning, setScanning] = useState(false);
  const [scanProgress, setScanProgress] = useState(0);
  const scanTimer = useRef<ReturnType<typeof setInterval> | null>(null);

  const clearScanTimer = useCallback(() => {
    if (scanTimer.current) {
      clearInterval(scanTimer.current);
      scanTimer.current = null;
    }
  }, []);

  // Start a new assessment with the 30-second scanning animation
  const startAssessment = useCallback(
    async (crop?: string) => {
      setScanning(true);
      setScanProgress(0);
      setError(null);

      // Animate progress over ~30 seconds (update every 300ms)
      const startTime = Date.now();
      scanTimer.current = setInterval(() => {
        const elapsed = Date.now() - startTime;
        const progress = Math.min((elapsed / SCAN_DURATION_MS) * 100, 95);
        setScanProgress(Math.round(progress));
      }, 300);

      try {
        // Fire the API call — it will return while the animation runs
        const [soilData, recData] = await Promise.all([
          analyzeSoil(crop),
          getCropRecommendation(),
        ]);

        // Wait for the remaining scan duration so the farmer sees the
        // full 30-second process
        const elapsed = Date.now() - startTime;
        const remaining = SCAN_DURATION_MS - elapsed;
        if (remaining > 0) {
          await new Promise((resolve) => setTimeout(resolve, remaining));
        }

        clearScanTimer();
        setScanProgress(100);
        setAssessment(soilData);
        setRecommendation(recData);
      } catch (err) {
        clearScanTimer();
        setError(
          err instanceof Error ? err.message : "Assessment failed"
        );
      } finally {
        setScanning(false);
      }
    },
    [clearScanTimer]
  );

  // Simple refresh without the scanning animation (for page load)
  const refresh = useCallback(async (crop?: string) => {
    setLoading(true);
    try {
      const [soilData, recData] = await Promise.all([
        analyzeSoil(crop),
        getCropRecommendation(),
      ]);
      setAssessment(soilData);
      setRecommendation(recData);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load");
    } finally {
      setLoading(false);
    }
  }, []);

  // Load existing assessment on mount (no animation)
  useEffect(() => {
    refresh();
  }, [refresh]);

  // Cleanup timer on unmount
  useEffect(() => {
    return () => clearScanTimer();
  }, [clearScanTimer]);

  return {
    assessment,
    recommendation,
    loading,
    error,
    scanning,
    scanProgress,
    startAssessment,
    refresh,
  };
}