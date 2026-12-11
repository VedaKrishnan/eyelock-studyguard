"use client";

import React from "react";

export interface ChartPoint {
  label: string;
  value: number | null;
}

export function BarChart({
  title,
  unit,
  color,
  points,
  maxHint,
}: {
  title: string;
  unit: string;
  color: string;
  points: ChartPoint[];
  maxHint?: number;
}) {
  const hasRealData = points.some((p) => p.value !== null && p.value > 0);
  const maxVal = Math.max(maxHint ?? 1, ...points.map((p) => p.value ?? 0), 1);

  const width = 460;
  const height = 160;
  const padBottom = 26;
  const padTop = 20;
  const usable = height - padBottom - padTop;
  const slot = width / Math.max(points.length, 1);
  const barW = Math.min(34, slot * 0.55);

  return (
    <div>
      <h3 style={{ margin: "0 0 10px", fontSize: 15 }}>{title}</h3>
      {!hasRealData ? (
        <div
          style={{
            background: "var(--bg)",
            borderRadius: 10,
            padding: 18,
            fontSize: 13,
            color: "var(--muted)",
          }}
        >
          No recorded data yet for this period. Real metrics appear automatically after sessions, tasks, or quizzes.
        </div>
      ) : (
        <svg viewBox={`0 0 ${width} ${height}`} style={{ width: "100%", height: 160 }}>
          <line
            x1={0}
            y1={height - padBottom}
            x2={width}
            y2={height - padBottom}
            stroke="var(--sg-chart-grid)"
            strokeWidth={1}
          />
          {points.map((pt, idx) => {
            const val = pt.value ?? 0;
            const barH = Math.max(2, (val / maxVal) * usable);
            const x = idx * slot + (slot - barW) / 2;
            const y = height - padBottom - barH;
            return (
              <g key={`${pt.label}-${idx}`}>
                <rect
                  x={x}
                  y={y}
                  width={barW}
                  height={pt.value === null ? 0 : barH}
                  rx={5}
                  fill={color}
                />
                {pt.value !== null && pt.value > 0 && (
                  <text
                    x={x + barW / 2}
                    y={Math.max(12, y - 5)}
                    fontSize={10}
                    fill="var(--sg-text)"
                    textAnchor="middle"
                  >
                    {`${Math.round(val)}${unit}`}
                  </text>
                )}
                <text
                  x={x + barW / 2}
                  y={height - 8}
                  fontSize={10}
                  fill="var(--sg-chart-tick)"
                  textAnchor="middle"
                >
                  {pt.label}
                </text>
              </g>
            );
          })}
        </svg>
      )}
    </div>
  );
}
