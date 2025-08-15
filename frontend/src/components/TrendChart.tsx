"use client";

import React from "react";
import type { LabPoint } from "@/lib/types";

interface TrendChartProps {
  title: string;
  points: LabPoint[];
  accentColor?: string;
}

/**
 * P08-07 SVG Trend Plotter with dates, UCUM units, and EXPLICIT missing-interval gaps
 * (never interpolates lines across null/missing periods).
 */
export function TrendChart({ title, points, accentColor = "#0f766e" }: TrendChartProps) {
  const numericValues = points.map((p) => p.value).filter((v): v is number => v !== null);
  const minVal = Math.min(...numericValues) * 0.92;
  const maxVal = Math.max(...numericValues) * 1.08;
  const range = Math.max(maxVal - minVal, 0.1);

  const width = 520;
  const height = 180;
  const padX = 44;
  const padY = 24;
  const plotW = width - padX * 2;
  const plotH = height - padY * 2;

  const coords = points.map((p, idx) => {
    const x = padX + (idx / Math.max(points.length - 1, 1)) * plotW;
    const y = p.value === null ? null : padY + (1 - (p.value - minVal) / range) * plotH;
    return { ...p, x, y };
  });

  // Build non-interpolating line segments separated by missing intervals
  const segments: Array<Array<{ x: number; y: number }>> = [];
  let current: Array<{ x: number; y: number }> = [];
  for (const c of coords) {
    if (c.y === null) {
      if (current.length > 0) {
        segments.push(current);
        current = [];
      }
    } else {
      current.push({ x: c.x, y: c.y });
    }
  }
  if (current.length > 0) segments.push(current);

  const unit = points[0]?.unit || "";
  const refRange = points[0]?.refRange || "";

  return (
    <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
      <div className="mb-2 flex items-center justify-between">
        <h3 className="text-sm font-semibold text-slate-900">{title}</h3>
        <span className="text-xs text-slate-500">
          Unit: <strong>{unit}</strong> · Ref: {refRange}
        </span>
      </div>
      <svg viewBox={`0 0 ${width} ${height}`} className="w-full overflow-visible">
        {/* Horizontal guide lines */}
        <line x1={padX} y1={padY} x2={width - padX} y2={padY} stroke="#e2e8f0" strokeDasharray="3 3" />
        <line x1={padX} y1={height - padY} x2={width - padX} y2={height - padY} stroke="#cbd5e1" />

        {/* Missing-interval shaded bands */}
        {coords.map((c, idx) =>
          c.y === null ? (
            <g key={`gap-${idx}`}>
              <rect
                x={c.x - 22}
                y={padY}
                width={44}
                height={plotH}
                fill="#fef3c7"
                fillOpacity={0.65}
                stroke="#f59e0b"
                strokeDasharray="4 2"
              />
              <text x={c.x} y={padY + plotH / 2} textAnchor="middle" fontSize="9" fill="#92400e">
                Gap
              </text>
            </g>
          ) : null
        )}

        {/* Solid segments between consecutive measured points */}
        {segments.map((seg, sIdx) =>
          seg.length >= 2 ? (
            <polyline
              key={`seg-${sIdx}`}
              fill="none"
              stroke={accentColor}
              strokeWidth={2.5}
              points={seg.map((pt) => `${pt.x},${pt.y}`).join(" ")}
            />
          ) : null
        )}

        {/* Measured dots & labels */}
        {coords.map((c, idx) => (
          <g key={`pt-${idx}`}>
            {c.y !== null && (
              <>
                <circle cx={c.x} cy={c.y} r={4.5} fill={accentColor} stroke="#fff" strokeWidth={1.5} />
                <text x={c.x} y={c.y - 9} textAnchor="middle" fontSize="10" fontWeight="600" fill="#0f172a">
                  {c.value} {unit}
                </text>
              </>
            )}
            <text x={c.x} y={height - 6} textAnchor="middle" fontSize="9.5" fill="#64748b">
              {c.date.slice(2)}
            </text>
          </g>
        ))}
      </svg>
      <div className="mt-2 flex flex-wrap gap-2 text-[11px] text-slate-500">
        {points.map((p, i) => (
          <span key={i} className="rounded bg-slate-100 px-1.5 py-0.5">
            {p.date}: {p.value === null ? "Missing interval (no measurement)" : `${p.value} ${p.unit} [${p.sourceRef}]`}
          </span>
        ))}
      </div>
    </div>
  );
}
