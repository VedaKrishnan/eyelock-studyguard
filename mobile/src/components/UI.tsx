import React, { useCallback, useState } from "react";
import {
  ActivityIndicator,
  StyleSheet,
  Text,
  TextInput,
  TextInputProps,
  TouchableOpacity,
  View,
  ViewStyle,
} from "react-native";
import { Ionicons } from "@expo/vector-icons";
import { useTheme } from "@/context/ThemeContext";
import { radius, spacing, ThemePalette } from "@/theme/tokens";

type UIStyles = ReturnType<typeof createStyles>;
const styleCache = new WeakMap<ThemePalette, UIStyles>();

function getStyles(colors: ThemePalette): UIStyles {
  let cached = styleCache.get(colors);
  if (!cached) {
    cached = createStyles(colors);
    styleCache.set(colors, cached);
  }
  return cached;
}

export const Card = React.memo(function Card({
  children,
  style,
}: {
  children: React.ReactNode;
  style?: ViewStyle;
}) {
  const { colors } = useTheme();
  const styles = getStyles(colors);
  return <View style={[styles.card, style]}>{children}</View>;
});

export const PrimaryButton = React.memo(function PrimaryButton({
  title,
  onPress,
  loading = false,
  disabled = false,
  variant = "primary",
  style,
}: {
  title: string;
  onPress: () => void;
  loading?: boolean;
  disabled?: boolean;
  variant?: "primary" | "secondary" | "danger" | "outline";
  style?: ViewStyle;
}) {
  const { colors } = useTheme();
  const styles = getStyles(colors);

  const bg =
    variant === "primary"
      ? colors.primary
      : variant === "secondary"
      ? colors.accent
      : variant === "danger"
      ? colors.danger
      : "transparent";

  return (
    <TouchableOpacity
      onPress={onPress}
      disabled={disabled || loading}
      activeOpacity={0.82}
      style={[
        styles.button,
        { backgroundColor: bg },
        variant === "outline" && styles.buttonOutline,
        (disabled || loading) && styles.buttonDisabled,
        style,
      ]}
    >
      {loading ? (
        <ActivityIndicator color={variant === "outline" ? colors.primary : "#FFFFFF"} />
      ) : (
        <Text
          numberOfLines={1}
          style={[
            styles.buttonText,
            variant === "outline" && { color: colors.primary },
          ]}
        >
          {title}
        </Text>
      )}
    </TouchableOpacity>
  );
});

export const LabeledInput = React.memo(function LabeledInput({
  label,
  secureTextEntry,
  containerStyle,
  style,
  ...props
}: TextInputProps & { label: string; containerStyle?: ViewStyle }) {
  const { colors } = useTheme();
  const styles = getStyles(colors);
  const [passwordVisible, setPasswordVisible] = useState(false);
  const isPasswordField = Boolean(secureTextEntry);
  const toggleVisibility = useCallback(() => {
    setPasswordVisible((prev) => !prev);
  }, []);

  return (
    <View style={[styles.inputWrap, containerStyle]}>
      <Text style={styles.inputLabel}>{label}</Text>
      {isPasswordField ? (
        <View style={styles.passwordBox}>
          <TextInput
            placeholderTextColor={colors.textMuted}
            secureTextEntry={!passwordVisible}
            textAlignVertical="center"
            style={[styles.passwordInput, style]}
            {...props}
          />
          <TouchableOpacity
            onPress={toggleVisibility}
            accessibilityRole="button"
            accessibilityLabel={passwordVisible ? "Hide password" : "Show password"}
            hitSlop={{ top: 8, bottom: 8, left: 8, right: 8 }}
            style={styles.eyeButton}
          >
            <Ionicons
              name={passwordVisible ? "eye-off-outline" : "eye-outline"}
              size={20}
              color={colors.textMuted}
            />
          </TouchableOpacity>
        </View>
      ) : (
        <TextInput
          placeholderTextColor={colors.textMuted}
          textAlignVertical={props.multiline ? "top" : "center"}
          style={[styles.input, props.multiline && styles.multilineInput, style]}
          {...props}
        />
      )}
    </View>
  );
});

export const ErrorBanner = React.memo(function ErrorBanner({
  message,
  onRetry,
}: {
  message: string | null;
  onRetry?: () => void;
}) {
  const { colors } = useTheme();
  const styles = getStyles(colors);
  if (!message) return null;
  return (
    <View style={styles.errorBox}>
      <Text style={styles.errorText}>{message}</Text>
      {onRetry && (
        <TouchableOpacity onPress={onRetry} style={styles.retryBtn}>
          <Text style={styles.retryText}>Retry</Text>
        </TouchableOpacity>
      )}
    </View>
  );
});

export const LoadingState = React.memo(function LoadingState({
  label = "Loading...",
}: {
  label?: string;
}) {
  const { colors } = useTheme();
  const styles = getStyles(colors);
  return (
    <View style={styles.loadingWrap}>
      <ActivityIndicator size="large" color={colors.primary} />
      <Text style={styles.loadingLabel}>{label}</Text>
    </View>
  );
});

const createStyles = (colors: ThemePalette) =>
  StyleSheet.create({
    card: {
      backgroundColor: colors.surface,
      borderRadius: radius.md,
      padding: spacing.md,
      borderWidth: 1,
      borderColor: colors.border,
      marginBottom: spacing.md,
    },
    button: {
      minHeight: 46,
      paddingVertical: 12,
      paddingHorizontal: 16,
      borderRadius: radius.sm,
      alignItems: "center",
      justifyContent: "center",
    },
    buttonOutline: {
      borderWidth: 1.5,
      borderColor: colors.primary,
    },
    buttonDisabled: {
      opacity: 0.55,
    },
    buttonText: {
      color: "#FFFFFF",
      fontSize: 15,
      fontWeight: "600",
    },
    inputWrap: {
      marginBottom: spacing.sm,
    },
    inputLabel: {
      fontSize: 13,
      fontWeight: "600",
      color: colors.text,
      marginBottom: 5,
    },
    input: {
      minHeight: 46,
      backgroundColor: colors.inputBg,
      borderWidth: 1,
      borderColor: colors.border,
      borderRadius: radius.sm,
      paddingHorizontal: 12,
      paddingVertical: 10,
      fontSize: 15,
      color: colors.text,
    },
    multilineInput: {
      minHeight: 84,
      paddingTop: 10,
    },
    passwordBox: {
      minHeight: 46,
      flexDirection: "row",
      alignItems: "center",
      backgroundColor: colors.inputBg,
      borderWidth: 1,
      borderColor: colors.border,
      borderRadius: radius.sm,
      paddingLeft: 12,
      paddingRight: 4,
    },
    passwordInput: {
      flex: 1,
      minHeight: 44,
      paddingVertical: 10,
      paddingRight: 6,
      fontSize: 15,
      color: colors.text,
    },
    eyeButton: {
      width: 40,
      height: 44,
      alignItems: "center",
      justifyContent: "center",
    },
    errorBox: {
      backgroundColor: colors.dangerBg,
      borderColor: colors.dangerBorder,
      borderWidth: 1,
      borderRadius: radius.sm,
      padding: spacing.sm,
      marginBottom: spacing.md,
      flexDirection: "row",
      alignItems: "center",
      justifyContent: "space-between",
      gap: 8,
    },
    errorText: {
      color: colors.dangerText,
      fontSize: 13,
      flex: 1,
      lineHeight: 18,
    },
    retryBtn: {
      paddingHorizontal: 10,
      paddingVertical: 5,
      backgroundColor: colors.danger,
      borderRadius: 6,
    },
    retryText: {
      color: "#FFFFFF",
      fontSize: 12,
      fontWeight: "600",
    },
    loadingWrap: {
      flex: 1,
      backgroundColor: colors.bg,
      paddingVertical: 32,
      alignItems: "center",
      justifyContent: "center",
    },
    loadingLabel: {
      marginTop: 8,
      color: colors.textMuted,
      fontSize: 14,
    },
  });
