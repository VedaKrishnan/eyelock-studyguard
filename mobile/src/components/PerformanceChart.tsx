import React, { useMemo } from "react";
import { StyleSheet, Text, View } from "react-native";
import Svg, { Line, Rect, Text as SvgText } from "react-native-svg";
import { useTheme } from "@/context/ThemeContext";
import { spacing, ThemePalette } from "@/theme/tokens";

export interface ChartPoint {
  label: string;
  value: number | null;
}

type ChartStyles = ReturnType<typeof createStyles>;
const styleCache = new WeakMap<ThemePalette, ChartStyles>();

function getStyles(colors: ThemePalette): ChartStyles {
  let cached = styleCache.get(colors);
  if (!cached) {
    cached = createStyles(colors);
    styleCache.set(colors, cached);
  }
  return cached;
}

export const BarMetricChart = React.memo(function BarMetricChart({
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
  const { colors } = useTheme();
  const styles = getStyles(colors);

  const { hasRealData, maxVal } = useMemo(() => {
    const hasData = points.some((p) => p.value !== null && p.value > 0);
    const nums = points.map((p) => p.value ?? 0);
    return {
      hasRealData: hasData,
      maxVal: Math.max(maxHint ?? 1, ...nums, 1),
    };
  }, [maxHint, points]);

  const chartWidth = 310;
  const chartHeight = 148;
  const paddingBottom = 26;
  const paddingTop = 20;
  const usableHeight = chartHeight - paddingBottom - paddingTop;
  const slotWidth = chartWidth / Math.max(points.length, 1);
  const barWidth = Math.min(26, slotWidth * 0.55);

  return (
    <View style={styles.container}>
      <Text style={styles.title}>{title}</Text>
      {!hasRealData ? (
        <View style={styles.emptyWrap}>
          <Text style={styles.emptyText}>
            No recorded data yet for this period. Real metrics appear automatically after sessions, tasks, or quizzes.
          </Text>
        </View>
      ) : (
        <Svg width="100%" height={chartHeight} viewBox={`0 0 ${chartWidth} ${chartHeight}`}>
          <Line
            x1={0}
            y1={chartHeight - paddingBottom}
            x2={chartWidth}
            y2={chartHeight - paddingBottom}
            stroke={colors.border}
            strokeWidth={1}
          />
          {points.map((pt, idx) => {
            const val = pt.value ?? 0;
            const barH = Math.max(2, (val / maxVal) * usableHeight);
            const x = idx * slotWidth + (slotWidth - barWidth) / 2;
            const y = chartHeight - paddingBottom - barH;
            return (
              <React.Fragment key={`${pt.label}-${idx}`}>
                <Rect
                  x={x}
                  y={y}
                  width={barWidth}
                  height={pt.value === null ? 0 : barH}
                  rx={4}
                  fill={color}
                />
                {pt.value !== null && pt.value > 0 && (
                  <SvgText
                    x={x + barWidth / 2}
                    y={Math.max(12, y - 5)}
                    fontSize={9}
                    fontWeight="600"
                    fill={colors.text}
                    textAnchor="middle"
                  >
                    {`${Math.round(val)}${unit}`}
                  </SvgText>
                )}
                <SvgText
                  x={x + barWidth / 2}
                  y={chartHeight - 8}
                  fontSize={9}
                  fill={colors.textMuted}
                  textAnchor="middle"
                >
                  {pt.label.slice(0, 6)}
                </SvgText>
              </React.Fragment>
            );
          })}
        </Svg>
      )}
    </View>
  );
});

const createStyles = (colors: ThemePalette) =>
  StyleSheet.create({
    container: {
      marginBottom: spacing.sm,
    },
    title: {
      fontSize: 15,
      fontWeight: "700",
      color: colors.text,
      marginBottom: 8,
    },
    emptyWrap: {
      paddingVertical: 20,
      paddingHorizontal: 12,
      backgroundColor: colors.bg,
      borderRadius: 10,
      borderWidth: 1,
      borderColor: colors.border,
    },
    emptyText: {
      fontSize: 13,
      color: colors.textMuted,
      textAlign: "center",
      lineHeight: 18,
    },
  });
