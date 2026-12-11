"use client";

import { useEffect, useState } from "react";

import PageHeader from "@/components/layout/PageHeader";
import LoadingSpinner from "@/components/shared/LoadingSpinner";
import EmptyState from "@/components/shared/EmptyState";
import SoilSummaryCard from "@/components/soil/SoilSummaryCard";
import CropRankingCard from "@/components/soil/CropRankingCard";
import SuitabilityTable from "@/components/soil/SuitabilityTable";

import { useSoilAssessment } from "@/hooks/useSoilAssessment";
import { apiGet } from "@/lib/api";

type BackendSettings = {
  current_crop: string | null;
};

const SCAN_MESSAGES = [
  "Initializing soil sensors...",
  "Reading moisture levels...",
  "Measuring pH balance...",
  "Analyzing nitrogen content...",
  "Analyzing phosphorus content...",
  "Analyzing potassium content...",
  "Measuring electrical conductivity...",
  "Computing soil quality score...",
  "Generating recommendations...",
  "Finalizing assessment...",
];

export default function SoilAssessmentPage() {
  const {
    assessment,
    recommendation,
    loading,
    error,
    scanning,
    scanProgress,
    startAssessment,
  } = useSoilAssessment();

  const [currentCrop, setCurrentCrop] = useState<string | null>(null);
  const [settingsLoaded, setSettingsLoaded] = useState(false);

  // Fetch the current crop from backend settings
  useEffect(() => {
    apiGet<BackendSettings>("/settings/")
      .then((s) => {
        setCurrentCrop(s.current_crop);
        setSettingsLoaded(true);
      })
      .catch(() => setSettingsLoaded(true));
  }, []);

  // Pick a scanning status message based on progress
  const scanMessageIndex = Math.min(
    Math.floor((scanProgress / 100) * SCAN_MESSAGES.length),
    SCAN_MESSAGES.length - 1
  );

  if (loading && !assessment) {
    return <LoadingSpinner />;
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title="Soil Assessment"
        description="Analyze soil conditions and crop suitability before planting"
      />

      {/* Scanning overlay */}
      {scanning && (
        <div className="bg-white rounded-xl shadow p-8">
          <div className="text-center space-y-4">
            <div className="inline-flex items-center justify-center w-16 h-16 rounded-full bg-green-50 mb-2">
              <svg
                className="w-8 h-8 text-green-600 animate-spin"
                fill="none"
                viewBox="0 0 24 24"
              >
                <circle
                  className="opacity-25"
                  cx="12"
                  cy="12"
                  r="10"
                  stroke="currentColor"
                  strokeWidth="4"
                />
                <path
                  className="opacity-75"
                  fill="currentColor"
                  d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z"
                />
              </svg>
            </div>

            <h3 className="text-lg font-semibold text-gray-800">
              Analyzing Soil Conditions
            </h3>

            <p className="text-sm text-gray-500">
              {SCAN_MESSAGES[scanMessageIndex]}
            </p>

            {/* Progress bar */}
            <div className="w-full max-w-md mx-auto">
              <div className="flex items-center justify-between text-xs text-gray-500 mb-1">
                <span>Progress</span>
                <span>{scanProgress}%</span>
              </div>
              <div className="w-full bg-gray-200 rounded-full h-2.5">
                <div
                  className="bg-green-600 h-2.5 rounded-full transition-all duration-300"
                  style={{ width: `${scanProgress}%` }}
                />
              </div>
            </div>

            <p className="text-xs text-gray-400 mt-2">
              Estimated time: ~30 seconds
            </p>
          </div>
        </div>
      )}

      {/* Results section — hidden during scanning */}
      {!scanning && (
        <>
          {/* Error or no data state */}
          {(error || !assessment) && !scanning ? (
            <EmptyState
              title="No sensor data yet"
              message="Upload sensor readings first, then run a soil assessment to see results."
            />
          ) : assessment ? (
            <>
              {/* Overall quality card */}
              <div className="bg-white rounded-xl shadow p-6 flex items-center justify-between">
                <div>
                  <p className="text-gray-500 text-sm">
                    Overall Soil Quality
                    {currentCrop ? ` for ${currentCrop}` : ""}
                  </p>

                  <p
                    className={`text-3xl font-bold mt-1 ${
                      assessment.soil_quality === "Excellent"
                        ? "text-green-700"
                        : assessment.soil_quality === "Good"
                        ? "text-yellow-600"
                        : "text-red-600"
                    }`}
                  >
                    {assessment.soil_quality}
                  </p>

                  <p className="text-gray-600 mt-2">
                    {assessment.recommendation}
                  </p>
                </div>

                <div className="text-right">
                  <p className="text-gray-500 text-sm">Score</p>

                  <p
                    className={`text-4xl font-bold ${
                      assessment.soil_score >= 80
                        ? "text-green-700"
                        : assessment.soil_score >= 60
                        ? "text-yellow-600"
                        : "text-red-600"
                    }`}
                  >
                    {assessment.soil_score}
                  </p>
                </div>
              </div>

              {/* Improvement recommendations when soil is poor */}
              {assessment.soil_quality === "Poor" && (
                <div className="bg-red-50 border border-red-200 rounded-xl p-5">
                  <h3 className="text-red-800 font-semibold text-lg mb-2">
                    ⚠ Soil Improvement Required
                  </h3>
                  <p className="text-red-700 text-sm mb-3">
                    The soil is not yet suitable for planting. Consider the
                    following improvements before selecting a crop:
                  </p>
                  <ul className="space-y-2 text-sm text-red-700">
                    {assessment.soil_moisture < 40 && (
                      <li className="flex items-start gap-2">
                        <span className="mt-0.5">💧</span>
                        <span>
                          <strong>Low moisture ({assessment.soil_moisture}%)</strong> —
                          Irrigate the field or add organic mulch to retain water.
                        </span>
                      </li>
                    )}
                    {(assessment.soil_ph < 5.5 || assessment.soil_ph > 8.0) && (
                      <li className="flex items-start gap-2">
                        <span className="mt-0.5">🧪</span>
                        <span>
                          <strong>pH out of range ({assessment.soil_ph})</strong> —
                          {assessment.soil_ph < 5.5
                            ? " Apply agricultural lime to raise pH."
                            : " Add sulfur or organic compost to lower pH."}
                        </span>
                      </li>
                    )}
                    {assessment.nitrogen < 30 && (
                      <li className="flex items-start gap-2">
                        <span className="mt-0.5">🌿</span>
                        <span>
                          <strong>Low nitrogen ({assessment.nitrogen} mg/kg)</strong> —
                          Apply urea or ammonium-based fertilizer, or add composted
                          manure.
                        </span>
                      </li>
                    )}
                    {assessment.phosphorus < 20 && (
                      <li className="flex items-start gap-2">
                        <span className="mt-0.5">🌱</span>
                        <span>
                          <strong>Low phosphorus ({assessment.phosphorus} mg/kg)</strong> —
                          Apply single superphosphate (SSP) or bone meal.
                        </span>
                      </li>
                    )}
                    {assessment.potassium < 30 && (
                      <li className="flex items-start gap-2">
                        <span className="mt-0.5">⚡</span>
                        <span>
                          <strong>Low potassium ({assessment.potassium} mg/kg)</strong> —
                          Apply muriate of potash (MOP) or wood ash.
                        </span>
                      </li>
                    )}
                  </ul>
                </div>
              )}

              {/* Soil summary metrics */}
              <SoilSummaryCard
                moisture={assessment.soil_moisture}
                ph={assessment.soil_ph}
                nitrogen={assessment.nitrogen}
                phosphorus={assessment.phosphorus}
                potassium={assessment.potassium}
              />

              {/* Crop ranking and suitability */}
              <div className="grid lg:grid-cols-2 gap-6">
                <CropRankingCard
                  crops={recommendation?.ranking ?? []}
                />
                <SuitabilityTable
                  crops={recommendation?.ranking ?? []}
                />
              </div>
            </>
          ) : null}

          {/* Run Assessment button */}
          {settingsLoaded && !scanning && (
            <div className="flex justify-center">
              <button
                onClick={() => startAssessment(currentCrop ?? undefined)}
                disabled={scanning}
                className="px-6 py-3 bg-green-600 text-white font-medium rounded-lg hover:bg-green-700 transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
              >
                {assessment ? "Run New Assessment" : "Start Soil Assessment"}
              </button>
            </div>
          )}
        </>
      )}
    </div>
  );
}