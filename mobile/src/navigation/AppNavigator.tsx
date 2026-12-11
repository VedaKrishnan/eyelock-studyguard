import React, { useMemo } from "react";
import { DarkTheme, DefaultTheme, NavigationContainer } from "@react-navigation/native";
import { createBottomTabNavigator } from "@react-navigation/bottom-tabs";
import { createNativeStackNavigator } from "@react-navigation/native-stack";
import { Ionicons } from "@expo/vector-icons";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { LoadingState } from "@/components/UI";
import { useAuth } from "@/context/AuthContext";
import { useTheme } from "@/context/ThemeContext";
import {
  AuthStackParamList,
  ParentStackParamList,
  StudentStackParamList,
  StudentTabParamList,
} from "@/navigation/types";
import { ParentAuthScreen } from "@/screens/auth/ParentAuthScreen";
import { RoleSelectScreen } from "@/screens/auth/RoleSelectScreen";
import { StudentAuthScreen } from "@/screens/auth/StudentAuthScreen";
import { ParentDashboardScreen } from "@/screens/parent/ParentDashboardScreen";
import { StudentReportDetailScreen } from "@/screens/parent/StudentReportDetailScreen";
import { AccountSecurityScreen } from "@/screens/shared/AccountSecurityScreen";
import { ActiveStudySessionScreen } from "@/screens/student/ActiveStudySessionScreen";
import { AIChatScreen } from "@/screens/student/AIChatScreen";
import { GazeCalibrationScreen } from "@/screens/student/GazeCalibrationScreen";
import { HomeScreen } from "@/screens/student/HomeScreen";
import { PerformanceScreen } from "@/screens/student/PerformanceScreen";
import { PlannerScreen } from "@/screens/student/PlannerScreen";
import { PrivacyDashboardScreen } from "@/screens/student/PrivacyDashboardScreen";
import { ProfileScreen } from "@/screens/student/ProfileScreen";
import { QuizScreen } from "@/screens/student/QuizScreen";
import { StudySessionSummaryScreen } from "@/screens/student/StudySessionSummaryScreen";
import { StudySetupScreen } from "@/screens/student/StudySetupScreen";

const AuthStack = createNativeStackNavigator<AuthStackParamList>();
const StudentTab = createBottomTabNavigator<StudentTabParamList>();
const StudentStack = createNativeStackNavigator<StudentStackParamList>();
const ParentStack = createNativeStackNavigator<ParentStackParamList>();

function StudentTabNavigator() {
  const { colors } = useTheme();
  const insets = useSafeAreaInsets();
  const bottomPad = Math.max(insets.bottom, 6);

  return (
    <StudentTab.Navigator
      screenOptions={({ route }) => ({
        lazy: true,
        headerShown: false,
        tabBarActiveTintColor: colors.primary,
        tabBarInactiveTintColor: colors.textMuted,
        tabBarHideOnKeyboard: true,
        tabBarAllowFontScaling: false,
        tabBarItemStyle: {
          paddingHorizontal: 0,
        },
        tabBarLabelStyle: {
          fontSize: 10,
          fontWeight: "600",
          marginBottom: 2,
        },
        tabBarStyle: {
          backgroundColor: colors.tabBarBg,
          borderTopColor: colors.border,
          borderTopWidth: 1,
          height: 58 + bottomPad,
          paddingTop: 6,
          paddingBottom: bottomPad,
        },
        tabBarIcon: ({ color, size, focused }) => {
          const iconMap: Record<
            keyof StudentTabParamList,
            [keyof typeof Ionicons.glyphMap, keyof typeof Ionicons.glyphMap]
          > = {
            Home: ["home", "home-outline"],
            ExamPlanner: ["calendar", "calendar-outline"],
            Quiz: ["clipboard", "clipboard-outline"],
            AIChat: ["chatbubble-ellipses", "chatbubble-ellipses-outline"],
            Performance: ["stats-chart", "stats-chart-outline"],
            Profile: ["person", "person-outline"],
          };
          const [activeIcon, inactiveIcon] = iconMap[route.name];
          return (
            <Ionicons
              name={focused ? activeIcon : inactiveIcon}
              size={Math.min(size, 20)}
              color={color}
            />
          );
        },
      })}
    >
      <StudentTab.Screen name="Home" component={HomeScreen} />
      <StudentTab.Screen
        name="ExamPlanner"
        component={PlannerScreen}
        options={{ title: "Planner" }}
      />
      <StudentTab.Screen
        name="Quiz"
        component={QuizScreen}
        options={{ title: "Quiz" }}
      />
      <StudentTab.Screen
        name="AIChat"
        component={AIChatScreen}
        options={{ title: "AI Chat" }}
      />
      <StudentTab.Screen name="Performance" component={PerformanceScreen} />
      <StudentTab.Screen name="Profile" component={ProfileScreen} />
    </StudentTab.Navigator>
  );
}

function useStackHeaderOptions() {
  const { colors } = useTheme();
  return useMemo(
    () => ({
      headerStyle: { backgroundColor: colors.headerBg },
      headerTintColor: colors.text,
      headerTitleStyle: { fontWeight: "700" as const, color: colors.text },
      headerShadowVisible: false,
      contentStyle: { backgroundColor: colors.bg },
    }),
    [colors]
  );
}

function StudentNavigator() {
  const headerOpts = useStackHeaderOptions();
  return (
    <StudentStack.Navigator screenOptions={headerOpts}>
      <StudentStack.Screen
        name="StudentTabs"
        component={StudentTabNavigator}
        options={{ headerShown: false }}
      />
      <StudentStack.Screen
        name="StudySetup"
        component={StudySetupScreen}
        options={{ title: "Study Session Setup" }}
      />
      <StudentStack.Screen
        name="GazeCalibration"
        component={GazeCalibrationScreen}
        options={{ title: "Eye-Gaze Calibration" }}
      />
      <StudentStack.Screen
        name="ActiveStudySession"
        component={ActiveStudySessionScreen}
        options={{
          title: "Focus Session",
          headerBackVisible: false,
          gestureEnabled: false,
        }}
      />
      <StudentStack.Screen
        name="StudySessionSummary"
        component={StudySessionSummaryScreen}
        options={{ title: "Session Summary", headerBackVisible: false }}
      />
      <StudentStack.Screen
        name="Quiz"
        component={QuizScreen}
        options={{ title: "Topic Quiz", headerBackVisible: true }}
      />
      <StudentStack.Screen
        name="PrivacyDashboard"
        component={PrivacyDashboardScreen}
        options={{ title: "Privacy Dashboard" }}
      />
      <StudentStack.Screen
        name="AccountSecurity"
        component={AccountSecurityScreen}
        options={{ title: "Account Security" }}
      />
    </StudentStack.Navigator>
  );
}

function ParentNavigator() {
  const headerOpts = useStackHeaderOptions();
  return (
    <ParentStack.Navigator screenOptions={headerOpts}>
      <ParentStack.Screen
        name="ParentDashboard"
        component={ParentDashboardScreen}
        options={{ title: "Parent Dashboard" }}
      />
      <ParentStack.Screen
        name="StudentReportDetail"
        component={StudentReportDetailScreen}
        options={{ title: "Student Report" }}
      />
      <ParentStack.Screen
        name="AccountSecurity"
        component={AccountSecurityScreen}
        options={{ title: "Account Security" }}
      />
    </ParentStack.Navigator>
  );
}

function AuthNavigator() {
  const headerOpts = useStackHeaderOptions();
  return (
    <AuthStack.Navigator screenOptions={headerOpts}>
      <AuthStack.Screen
        name="RoleSelect"
        component={RoleSelectScreen}
        options={{ headerShown: false }}
      />
      <AuthStack.Screen
        name="StudentAuth"
        component={StudentAuthScreen}
        options={{ title: "Student Portal" }}
      />
      <AuthStack.Screen
        name="ParentAuth"
        component={ParentAuthScreen}
        options={{ title: "Parent Portal" }}
      />
    </AuthStack.Navigator>
  );
}

export function AppNavigator() {
  const { user, loading } = useAuth();
  const { isDark, colors } = useTheme();

  const navTheme = useMemo(() => {
    const base = isDark ? DarkTheme : DefaultTheme;
    return {
      ...base,
      colors: {
        ...base.colors,
        primary: colors.primary,
        background: colors.bg,
        card: colors.surface,
        text: colors.text,
        border: colors.border,
        notification: colors.accent,
      },
    };
  }, [colors, isDark]);

  if (loading) {
    return <LoadingState label="Restoring EyeLock StudyGuard session..." />;
  }

  return (
    <NavigationContainer theme={navTheme}>
      {!user ? (
        <AuthNavigator />
      ) : user.role === "student" ? (
        <StudentNavigator />
      ) : (
        <ParentNavigator />
      )}
    </NavigationContainer>
  );
}
