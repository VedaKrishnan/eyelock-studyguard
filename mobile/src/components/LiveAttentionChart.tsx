import React, { useCallback, useMemo, useState } from "react";
import { LayoutChangeEvent, StyleSheet, Text, View } from "react-native";
import Svg, { Circle, Line, Polyline, Rect, Text as SvgText } from "react-native-svg";
import { useTheme } from "@/context/ThemeContext";
import { spacing, ThemePalette } from "@/theme/tokens";

export interface AttentionTimelinePoint {
  time: string;
  score: number;
  stateLabel?: string;
}

interface LiveAttentionChartProps {
  points: AttentionTimelinePoint[];
  height?: number;
}

type TimelineStyles = ReturnType<typeof createStyles>;
const styleCache = new WeakMap<ThemePalette, TimelineStyles>();

function getStyles(colors: ThemePalette): TimelineStyles {
  let cached = styleCache.get(colors);
  if (!cached) {
    cached = createStyles(colors);
    styleCache.set(colors, cached);
  }
  return cached;
}

export const LiveAttentionChart = React.memo(function LiveAttentionChart({
  points,
  height = 156,
}: LiveAttentionChartProps) {
  const { colors } = useTheme();
  const styles = getStyles(colors);
  const [containerWidth, setContainerWidth] = useState(320);

  const handleLayout = useCallback((event: LayoutChangeEvent) => {
    const w = Math.floor(event.nativeEvent.layout.width);
    if (w > 120) {
      setContainerWidth((prev) => (Math.abs(w - prev) > 2 ? w : prev));
    }
  }, []);

  const padLeft = 36;
  const padRight = 12;
  const padTop = 12;
  const padBottom = 22;
  const chartW = Math.max(120, containerWidth - padLeft - padRight);
  const chartH = Math.max(70, height - padTop - padBottom);

  const mapped = useMemo(() => {
    if (points.length === 0) return [];
    const maxIdx = Math.max(1, points.length - 1);
    return points.map((pt, idx) => {
      const clamped = Math.max(0, Math.min(100, pt.score));
      const x =
        points.length === 1
          ? padLeft + chartW / 2
          : padLeft + (idx / maxIdx) * chartW;
      const y = padTop + chartH - (clamped / 100) * chartH;
      const focused = clamped >= 60 && pt.stateLabel !== "no_face" && pt.stateLabel !== "multiple_faces";
      return {
        ...pt,
        clamped,
        x,
        y,
        focused,
      };
    });
  }, [chartH, chartW, points]);

  const polylinePoints = useMemo(
    () => mapped.map((p) => `${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(" "),
    [mapped]
  );

  const latest = mapped.length > 0 ? mapped[mapped.length - 1] : null;
  const thresholdY = padTop + chartH * 0.4; // 60% line

  return (
    <View style={styles.wrap} onLayout={handleLayout}>
      <View style={styles.headerRow}>
        <Text style={styles.title}>Live Attention Timeline</Text>
        <View style={styles.legendRow}>
          <View style={styles.legendItem}>
            <View style={[styles.dot, { backgroundColor: colors.accent }]} />
            <Text style={styles.legendText}>Focused (≥60%)</Text>
          </View>
          <View style={styles.legendItem}>
            <View style={[styles.dot, { backgroundColor: colors.danger }]} />
            <Text style={styles.legendText}>Distracted (&lt;60%)</Text>
          </View>
        </View>
      </View>

      {points.length === 0 ? (
        <View style={[styles.emptyBox, { height }]}>
          <Text style={styles.emptyText}>
            Waiting for first real camera attention sample...
          </Text>
        </View>
      ) : (
        <View>
          <Svg width={containerWidth} height={height}>
            {/* Distracted zone tint (< 60%) */}
            <Rect
              x={padLeft}
              y={thresholdY}
              width={chartW}
              height={padTop + chartH - thresholdY}
              fill={colors.chartZoneBg}
              fillOpacity={0.35}
            />
            {/* Horizontal grid lines */}
            {[0, 60, 100].map((val) => {
              const y = padTop + chartH - (val / 100) * chartH;
              const isThreshold = val === 60;
              return (
                <React.Fragment key={val}>
                  <Line
                    x1={padLeft}
                    y1={y}
                    x2={padLeft + chartW}
                    y2={y}
                    stroke={isThreshold ? colors.warning : colors.border}
                    strokeWidth={isThreshold ? 1.2 : 1}
                    strokeDasharray={isThreshold ? "4,4" : undefined}
                  />
                  <SvgText
                    x={padLeft - 6}
                    y={y + 3}
                    fontSize={10}
                    fill={colors.textMuted}
                    textAnchor="end"
                  >
                    {val}%
                  </SvgText>
                </React.Fragment>
              );
            })}

            {mapped.length >= 2 && (
              <Polyline
                fill="none"
                stroke={colors.primaryLight}
                strokeWidth={2.5}
                strokeLinejoin="round"
                strokeLinecap="round"
                points={polylinePoints}
              />
            )}

            {mapped.map((pt, idx) => (
              <Circle
                key={`${pt.time}-${idx}`}
                cx={pt.x}
                cy={pt.y}
                r={idx === mapped.length - 1 ? 5 : 3.5}
                fill={pt.focused ? colors.accent : colors.danger}
                stroke={colors.surface}
                strokeWidth={1.5}
              />
            ))}

            {/* X-axis timestamps (first and latest) */}
            <SvgText
              x={padLeft}
              y={height - 5}
              fontSize={10}
              fill={colors.textMuted}
              textAnchor="start"
            >
              {points[0]?.time || ""}
            </SvgText>
            {points.length > 1 && (
              <SvgText
                x={padLeft + chartW}
                y={height - 5}
                fontSize={10}
                fill={colors.textMuted}
                textAnchor="end"
              >
                {points[points.length - 1]?.time || ""}
              </SvgText>
            )}
          </Svg>

          {latest && (
            <View style={styles.footerRow}>
              <Text style={styles.footerText}>Samples recorded: {points.length}</Text>
              <Text
                style={[
                  styles.footerBadge,
                  { color: latest.focused ? colors.success : colors.danger },
                ]}
              >
                Latest: {Math.round(latest.clamped)}%
              </Text>
            </View>
          )}
        </View>
      )}
    </View>
  );
});

const createStyles = (colors: ThemePalette) =>
  StyleSheet.create({
    wrap: {
      width: "100%",
    },
    headerRow: {
      flexDirection: "row",
      justifyContent: "space-between",
      alignItems: "center",
      flexWrap: "wrap",
      gap: spacing.xs,
      marginBottom: spacing.xs,
    },
    title: {
      fontSize: 14,
      fontWeight: "700",
      color: colors.text,
    },
    legendRow: {
      flexDirection: "row",
      alignItems: "center",
      gap: spacing.sm,
    },
    legendItem: {
      flexDirection: "row",
      alignItems: "center",
      gap: 4,
    },
    dot: {
      width: 8,
      height: 8,
      borderRadius: 4,
    },
    legendText: {
      fontSize: 11,
      color: colors.textMuted,
    },
    emptyBox: {
      borderRadius: 10,
      backgroundColor: colors.bg,
      borderWidth: 1,
      borderColor: colors.border,
      alignItems: "center",
      justifyContent: "center",
      paddingHorizontal: spacing.md,
    },
    emptyText: {
      fontSize: 12,
      color: colors.textMuted,
      textAlign: "center",
    },
    footerRow: {
      flexDirection: "row",
      justifyContent: "space-between",
      alignItems: "center",
      marginTop: 2,
    },
    footerText: {
      fontSize: 11,
      color: colors.textMuted,
    },
    footerBadge: {
      fontSize: 12,
      fontWeight: "700",
    },
  });
